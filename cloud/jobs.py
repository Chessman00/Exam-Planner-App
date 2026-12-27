"""Thin adapter layer between UI pages and ``core/`` algorithms.

This module adds NO algorithm logic. It provides:
(a) In-process quick calls: cleaning, validation, readiness, clash handling, previews.
(b) Queued Generate jobs backed by LocalDatabase, LocalJobQueue, LocalStorage, and
    the single LocalWorker thread. Only Generate uses the queue.
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import date, datetime, time
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from cloud.config import AppConfig, load_config
from cloud.database import LocalDatabase
from cloud.interfaces import (
    OUTCOME_FAILED,
    OUTCOME_SUCCESS,
    TOOL_SEATING,
    TOOL_TIMETABLE,
    map_solver_outcome,
    summarize_violations,
)
from cloud.logging_setup import JobLogger
from cloud.queue import LocalJobQueue
from cloud.storage import LocalStorage
from cloud.worker import LocalWorker, get_worker_health, start_worker_once
from core import clash as core_clash
from core import clean_input as core_clean
from core import excel_export as core_excel
from core import generator as core_generator
from core import pdf_export as core_pdf
from core import scheduler_backtracking as core_tt_bt
from core import scheduler_ga as core_tt_ga
from core import seating_backtracking as core_seat_bt
from core import seating_ga as core_seat_ga
from core import sessions as core_sessions
from core import validate_input as core_validate
from core.models import (
    BlockedSeat,
    Building,
    Course,
    ExamInputs,
    Room,
    SolverResult,
    Student,
    TimetableEntry,
    TimetableSettings,
    format_time,
)

# ---------------------------------------------------------------------------
# Process-wide LOCAL service container (initialized once per app process)
# ---------------------------------------------------------------------------

_services_lock = threading.Lock()
_services: Optional[dict[str, Any]] = None


def _today_in_timezone(tz_name: str) -> date:
    """Return today's date in the configured timezone."""
    return datetime.now(ZoneInfo(tz_name)).date()


def _new_run_id(tool: str, tz_name: str) -> str:
    """Generate a unique, filesystem-safe run_id."""
    prefix = "tt" if tool == TOOL_TIMETABLE else "st"
    stamp = datetime.now(ZoneInfo(tz_name)).strftime("%Y%m%d_%H%M%S")
    return f"{prefix}_{stamp}_{uuid.uuid4().hex[:8]}"


# ---------------------------------------------------------------------------
# JSON serialization helpers (so job payloads persist cleanly in SQLite)
# ---------------------------------------------------------------------------


def serialize_inputs(inputs: ExamInputs) -> dict[str, Any]:
    """Convert ExamInputs dataclass to a JSON-serializable dict."""
    return {
        "buildings": [dict(vars(b)) for b in inputs.buildings],
        "rooms": [dict(vars(r)) for r in inputs.rooms],
        "blocked": [dict(vars(s)) for s in inputs.blocked],
        "courses": [dict(vars(c)) for c in inputs.courses],
        "students": [dict(vars(s)) for s in inputs.students],
        "attendance": {code: list(rolls) for code, rolls in inputs.attendance.items()},
    }


def deserialize_inputs(data: dict[str, Any]) -> ExamInputs:
    """Reconstruct ExamInputs from a serialized dict."""
    return ExamInputs(
        buildings=[Building(**b) for b in data["buildings"]],
        rooms=[Room(**r) for r in data["rooms"]],
        blocked=[BlockedSeat(**s) for s in data["blocked"]],
        courses=[Course(**c) for c in data["courses"]],
        students=[Student(**s) for s in data["students"]],
        attendance={str(k): [str(r) for r in v] for k, v in data["attendance"].items()},
    )


def serialize_settings(settings: TimetableSettings) -> dict[str, Any]:
    """Convert TimetableSettings dataclass to a JSON-serializable dict."""
    return {
        "dates": [d.isoformat() for d in settings.dates],
        "day_start": format_time(settings.day_start),
        "day_end": format_time(settings.day_end),
        "wait_minutes": int(settings.wait_minutes),
        "alpha": float(settings.alpha),
        "beta": float(settings.beta),
        "gap": int(settings.gap),
        "max_courses_per_room": int(settings.max_courses_per_room),
    }


def deserialize_settings(data: dict[str, Any]) -> TimetableSettings:
    """Reconstruct TimetableSettings from a serialized dict."""
    return TimetableSettings(
        dates=[date.fromisoformat(d) for d in data["dates"]],
        day_start=time.fromisoformat(data["day_start"]),
        day_end=time.fromisoformat(data["day_end"]),
        wait_minutes=int(data["wait_minutes"]),
        alpha=float(data.get("alpha", 1.0)),
        beta=float(data.get("beta", 1.0)),
        gap=int(data.get("gap", 1)),
        max_courses_per_room=int(data.get("max_courses_per_room", 2)),
    )


def serialize_timetable(entries: list[TimetableEntry]) -> list[dict[str, Any]]:
    """Convert TimetableEntry list to JSON-serializable dicts."""
    return [
        {
            "course_code": str(e.course_code),
            "date": e.date.isoformat(),
            "session_index": int(e.session_index),
            "start": format_time(e.start),
            "end": format_time(e.end),
            "student_count": int(e.student_count),
            "pinned": bool(e.pinned),
        }
        for e in entries
    ]


def deserialize_timetable(items: list[dict[str, Any]]) -> list[TimetableEntry]:
    """Reconstruct TimetableEntry list from serialized dicts."""
    return [
        TimetableEntry(
            course_code=str(item["course_code"]),
            date=date.fromisoformat(item["date"]),
            session_index=int(item["session_index"]),
            start=time.fromisoformat(item["start"]),
            end=time.fromisoformat(item["end"]),
            student_count=int(item["student_count"]),
            pinned=bool(item.get("pinned", False)),
        )
        for item in items
    ]


def serialize_seating(assignments: list[Any]) -> list[dict[str, Any]]:
    """Convert SeatAssignment list to JSON-serializable dicts for UI restore."""
    return [
        {
            "date": s.date.isoformat(),
            "start": format_time(s.start),
            "course_code": str(s.course_code),
            "building_id": str(s.building_id),
            "room_id": str(s.room_id),
            "row": int(s.row),
            "column": int(s.column),
            "roll_no": str(s.roll_no),
            "name": str(s.name),
        }
        for s in assignments
    ]


def deserialize_seating(items: list[dict[str, Any]]) -> list[Any]:
    """Reconstruct SeatAssignment list from serialized JSON dicts."""
    from core.models import SeatAssignment

    return [
        SeatAssignment(
            date=date.fromisoformat(item["date"]),
            start=time.fromisoformat(item["start"]),
            course_code=str(item["course_code"]),
            building_id=str(item["building_id"]),
            room_id=str(item["room_id"]),
            row=int(item["row"]),
            column=int(item["column"]),
            roll_no=str(item["roll_no"]),
            name=str(item["name"]),
        )
        for item in items
    ]


def get_run_plan_snapshot(
    run_id: str, services: Optional[dict[str, Any]] = None
) -> Optional[dict[str, Any]]:
    """Load internal UI restore snapshot (plan.json) for a verified run."""
    svc = services or ensure_local_services()
    try:
        raw = svc["storage"].get_file(run_id, "plan.json")
    except FileNotFoundError:
        return None
    return json.loads(raw.decode("utf-8"))


def get_run_job_payload(
    run_id: str, services: Optional[dict[str, Any]] = None
) -> Optional[dict[str, Any]]:
    """Load the persisted job row including payload for ?run= restoration."""
    svc = services or ensure_local_services()
    return svc["database"].get_job(run_id, include_payload=True)


# ---------------------------------------------------------------------------
# Solver dispatch and output export (called by the worker)
# ---------------------------------------------------------------------------


def execute_job_payload(
    job: dict[str, Any],
    storage: LocalStorage,
    progress_callback: Optional[Callable[[float, Optional[int]], None]] = None,
    timezone_name: str = "Asia/Karachi",
) -> dict[str, Any]:
    """Run the requested core solver for ``job`` and persist verified outputs only."""
    payload = job.get("payload") or {}
    tool = str(job["tool"])
    method = str(job["method"])
    seed = int(job.get("seed", 42))
    time_limit = float(payload.get("time_limit_seconds", 60.0))
    run_id = str(job["run_id"])
    inputs = deserialize_inputs(payload["inputs"])

    def _ga_cb(generation: int, _best_v: Any, _best_c: Any) -> None:
        if progress_callback is not None:
            # Estimate progress linearly across the 500-generation GA budget.
            progress_callback(min(0.99, (generation + 1) / 500.0), int(generation))

    if tool == TOOL_TIMETABLE:
        settings = deserialize_settings(payload["settings"])
        if method == "plain":
            result: SolverResult = core_tt_bt.solve_plain(
                inputs, settings, time_limit_seconds=time_limit
            )
        elif method == "mrv_fc":
            result = core_tt_bt.solve_mrv_fc(
                inputs, settings, time_limit_seconds=time_limit
            )
        elif method == "ga":
            result = core_tt_ga.solve_ga(
                inputs,
                settings,
                time_limit_seconds=time_limit,
                seed=seed,
                progress_callback=_ga_cb,
            )
        else:
            raise ValueError(f"Unknown timetable solver method: {method!r}")
    elif tool == TOOL_SEATING:
        timetable = deserialize_timetable(payload["timetable"])
        gap = int(payload.get("gap", 1))
        max_courses_per_room = int(payload.get("max_courses_per_room", 2))
        if method == "plain":
            result = core_seat_bt.solve_plain(
                inputs,
                timetable,
                gap=gap,
                max_courses_per_room=max_courses_per_room,
                time_limit_seconds=time_limit,
            )
        elif method == "mrv_fc":
            result = core_seat_bt.solve_mrv_fc(
                inputs,
                timetable,
                gap=gap,
                max_courses_per_room=max_courses_per_room,
                time_limit_seconds=time_limit,
            )
        elif method == "ga":
            result = core_seat_ga.solve_ga(
                inputs,
                timetable,
                gap=gap,
                max_courses_per_room=max_courses_per_room,
                time_limit_seconds=time_limit,
                seed=seed,
                progress_callback=_ga_cb,
            )
        else:
            raise ValueError(f"Unknown seating solver method: {method!r}")
    else:
        raise ValueError(f"Unknown tool: {tool!r}")

    outcome = map_solver_outcome(result.outcome)
    run_date = _today_in_timezone(timezone_name).isoformat()
    output_files: list[str] = []

    if outcome == OUTCOME_SUCCESS and result.plan is not None:
        if tool == TOOL_TIMETABLE:
            xlsx_name = f"timetable_{run_date}.xlsx"
            schedule_xlsx_name = f"timetable_schedule_{run_date}.xlsx"
            csv_name = f"timetable_{run_date}.csv"
            pdf_name = f"timetable_{run_date}.pdf"
            storage.save_file(run_id, xlsx_name, core_excel.timetable_xlsx(result.plan))
            storage.save_file(
                run_id, schedule_xlsx_name, core_excel.timetable_schedule_xlsx(result.plan)
            )
            storage.save_file(run_id, csv_name, core_excel.timetable_csv(result.plan))
            storage.save_file(
                run_id,
                pdf_name,
                core_pdf.timetable_pdf(
                    result.plan,
                    method=core_excel.human_method_name(result.method),
                    duration_seconds=result.duration_seconds,
                ),
            )
            snapshot = {
                "tool": TOOL_TIMETABLE,
                "run_date": run_date,
                "plan": serialize_timetable(result.plan),
                "stats": result.stats,
                "output_files": [schedule_xlsx_name, xlsx_name, csv_name, pdf_name],
            }
            storage.save_file(run_id, "plan.json", json.dumps(snapshot).encode("utf-8"))
            output_files = [schedule_xlsx_name, xlsx_name, csv_name, pdf_name]
        else:
            timetable = deserialize_timetable(payload["timetable"])
            xlsx_name = f"seating_{run_date}.xlsx"
            storage.save_file(
                run_id, xlsx_name, core_excel.seating_xlsx(timetable, result.plan)
            )
            snapshot = {
                "tool": TOOL_SEATING,
                "run_date": run_date,
                "timetable": serialize_timetable(timetable),
                "plan": serialize_seating(result.plan),
                "stats": result.stats,
                "output_files": [xlsx_name],
            }
            storage.save_file(run_id, "plan.json", json.dumps(snapshot).encode("utf-8"))
            output_files = [xlsx_name]

    if progress_callback is not None:
        progress_callback(1.0, result.stats.get("generations"))

    error_msg = None
    if outcome not in (OUTCOME_SUCCESS,) and result.violations:
        first = result.violations[0]
        if isinstance(first, dict):
            error_msg = str(first.get("message") or first.get("detail") or "")
        else:
            error_msg = str(first)

    return {
        "outcome": outcome if result.outcome != "failed" else OUTCOME_FAILED,
        "duration_seconds": float(result.duration_seconds),
        "violations": summarize_violations(result.violations),
        "error": error_msg,
        "output_files": output_files,
        "stats": result.stats,
    }


def ensure_local_services(
    config: Optional[AppConfig] = None,
    start_worker: bool = True,
) -> dict[str, Any]:
    """Initialize process-wide local Storage, Database, Queue, Logger, and Worker."""
    global _services
    with _services_lock:
        if _services is not None and config is None:
            return _services

        cfg = config if config is not None else load_config()
        storage = LocalStorage(cfg.runs_dir)
        database = LocalDatabase(cfg.db_path)
        queue = LocalJobQueue(database)
        job_logger = JobLogger(cfg.log_dir)

        def _executor(
            job: dict[str, Any],
            stor: LocalStorage,
            cb: Callable[[float, Optional[int]], None],
        ) -> dict[str, Any]:
            return execute_job_payload(
                job, stor, progress_callback=cb, timezone_name=cfg.timezone
            )

        worker: Optional[LocalWorker] = None
        if start_worker and cfg.worker_enabled:
            worker = start_worker_once(
                config=cfg,
                database=database,
                storage=storage,
                queue=queue,
                job_logger=job_logger,
                executor=_executor,
            )

        _services = {
            "config": cfg,
            "storage": storage,
            "database": database,
            "queue": queue,
            "logger": job_logger,
            "worker": worker,
        }
        return _services


def reset_services_for_tests() -> None:
    """Clear the cached service container (used by tests to isolate temp dirs)."""
    global _services
    with _services_lock:
        if _services is not None:
            db = _services.get("database")
            if db is not None and hasattr(db, "close"):
                db.close()
        _services = None


# ---------------------------------------------------------------------------
# (b) Queued Generate jobs API (only Generate uses the queue)
# ---------------------------------------------------------------------------


def submit_timetable_job(
    inputs: ExamInputs,
    settings: TimetableSettings,
    method: str,
    time_limit_seconds: float = 60.0,
    seed: int = 42,
    services: Optional[dict[str, Any]] = None,
) -> str:
    """Create and enqueue a Timetable Scheduler Generate job; returns ``run_id``."""
    svc = services or ensure_local_services()
    cfg: AppConfig = svc["config"]
    db: LocalDatabase = svc["database"]
    queue: LocalJobQueue = svc["queue"]
    logger: JobLogger = svc["logger"]

    run_id = _new_run_id(TOOL_TIMETABLE, cfg.timezone)
    resolved_method = (
        core_clash.recommend_timetable_method(inputs, settings, time_limit_seconds)[0]
        if method == "auto"
        else method
    )
    serialized_settings = serialize_settings(settings)
    payload = {
        "tool": TOOL_TIMETABLE,
        "method": resolved_method,
        "seed": int(seed),
        "time_limit_seconds": float(time_limit_seconds),
        "settings": serialized_settings,
        "inputs": serialize_inputs(inputs),
    }
    db.create_job(
        {
            "run_id": run_id,
            "tool": TOOL_TIMETABLE,
            "method": resolved_method,
            "settings": serialized_settings,
            "seed": int(seed),
        }
    )
    queue.enqueue(run_id, payload)
    logger.log_event(
        "submitted",
        run_id,
        counts={
            "courses": len(inputs.courses),
            "students": len(inputs.students),
            "rooms": len(inputs.rooms),
        },
        tool=TOOL_TIMETABLE,
        method=resolved_method,
        seed=int(seed),
    )
    return run_id


def submit_seating_job(
    inputs: ExamInputs,
    timetable: list[TimetableEntry],
    method: str,
    gap: int = 1,
    max_courses_per_room: int = 2,
    time_limit_seconds: float = 60.0,
    seed: int = 42,
    services: Optional[dict[str, Any]] = None,
) -> str:
    """Create and enqueue a Seating Arrangement Generate job; returns ``run_id``."""
    svc = services or ensure_local_services()
    cfg: AppConfig = svc["config"]
    db: LocalDatabase = svc["database"]
    queue: LocalJobQueue = svc["queue"]
    logger: JobLogger = svc["logger"]

    run_id = _new_run_id(TOOL_SEATING, cfg.timezone)
    resolved_method = (
        core_clash.recommend_seating_method(
            inputs,
            timetable,
            gap=gap,
            max_courses_per_room=max_courses_per_room,
            time_limit_seconds=time_limit_seconds,
        )[0]
        if method == "auto"
        else method
    )
    job_settings = {
        "gap": int(gap),
        "max_courses_per_room": int(max_courses_per_room),
        "time_limit_seconds": float(time_limit_seconds),
    }
    payload = {
        "tool": TOOL_SEATING,
        "method": resolved_method,
        "seed": int(seed),
        "time_limit_seconds": float(time_limit_seconds),
        "gap": int(gap),
        "max_courses_per_room": int(max_courses_per_room),
        "settings": job_settings,
        "inputs": serialize_inputs(inputs),
        "timetable": serialize_timetable(timetable),
    }
    db.create_job(
        {
            "run_id": run_id,
            "tool": TOOL_SEATING,
            "method": resolved_method,
            "settings": job_settings,
            "seed": int(seed),
        }
    )
    queue.enqueue(run_id, payload)
    logger.log_event(
        "submitted",
        run_id,
        counts={
            "courses": len(inputs.courses),
            "students": len(inputs.students),
            "rooms": len(inputs.rooms),
        },
        tool=TOOL_SEATING,
        method=resolved_method,
        seed=int(seed),
    )
    return run_id


def resubmit_job(
    source_run_id: str,
    services: Optional[dict[str, Any]] = None,
) -> str:
    """Resubmit an existing/dead-lettered job as a brand-new ``run_id``."""
    svc = services or ensure_local_services()
    cfg: AppConfig = svc["config"]
    db: LocalDatabase = svc["database"]
    queue: LocalJobQueue = svc["queue"]
    logger: JobLogger = svc["logger"]

    old = db.get_job(source_run_id, include_payload=True)
    if old is None:
        raise KeyError(f"Job not found: {source_run_id}")
    payload = old.get("payload")
    if not payload:
        raise ValueError(f"Job {source_run_id} has no stored payload to resubmit.")

    new_id = _new_run_id(str(old["tool"]), cfg.timezone)
    db.create_job(
        {
            "run_id": new_id,
            "tool": old["tool"],
            "method": old["method"],
            "settings": old["settings"],
            "seed": int(old["seed"]),
        }
    )
    queue.enqueue(new_id, payload)
    inputs_data = payload.get("inputs") or {}
    logger.log_event(
        "submitted",
        new_id,
        counts={
            "courses": len(inputs_data.get("courses") or []),
            "students": len(inputs_data.get("students") or []),
            "rooms": len(inputs_data.get("rooms") or []),
        },
        tool=old["tool"],
        method=old["method"],
        seed=int(old["seed"]),
    )
    return new_id


def get_job(
    run_id: str, services: Optional[dict[str, Any]] = None
) -> Optional[dict[str, Any]]:
    """Return metadata and queue_position for ``run_id`` (no raw payload)."""
    svc = services or ensure_local_services()
    return svc["database"].get_job(run_id)


def list_run_history(
    limit: int = 100,
    status: Optional[str] = None,
    tool: Optional[str] = None,
    services: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Return Run History metadata rows (newest first)."""
    svc = services or ensure_local_services()
    return svc["database"].list_jobs(limit=limit, status=status, tool=tool)


def has_active_job(services: Optional[dict[str, Any]] = None) -> bool:
    """Return True if any job is currently pending or running."""
    svc = services or ensure_local_services()
    return bool(svc["database"].has_active_job())


def get_run_files(
    run_id: str, services: Optional[dict[str, Any]] = None
) -> list[str]:
    """List verified downloadable output filenames stored for ``run_id``."""
    svc = services or ensure_local_services()
    return [name for name in svc["storage"].list_files(run_id) if name != "plan.json"]


def get_run_file(
    run_id: str, name: str, services: Optional[dict[str, Any]] = None
) -> bytes:
    """Fetch bytes of one output file for ``run_id``."""
    svc = services or ensure_local_services()
    return svc["storage"].get_file(run_id, name)


def get_system_status(services: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """Return mode, worker health, queue length, counts, success rate, and timings."""
    svc = services or ensure_local_services()
    cfg: AppConfig = svc["config"]
    summary = svc["database"].get_status_summary()
    worker = svc.get("worker")
    health = worker.health() if worker is not None else get_worker_health()
    return {
        "mode": cfg.mode.upper(),
        "worker_health": health,
        **summary,
    }


# ---------------------------------------------------------------------------
# (a) In-process quick calls (thin pass-throughs to core/; NO queue used)
# ---------------------------------------------------------------------------

read_csv_raw = core_clean.read_csv_raw
clean_all_inputs = core_clean.clean_all
validate_campus = core_validate.validate_campus
validate_courses = core_validate.validate_courses
validate_courses_table = core_validate.validate_courses_table
validate_students_and_attendance = core_validate.validate_students_and_attendance
validate_all_inputs = core_validate.validate_all
validate_seating_inputs = core_validate.validate_seating_inputs
validate_timetable_upload = core_validate.validate_timetable_upload
get_csv_templates = core_validate.csv_templates
find_timetable_clashes = core_clash.find_clashes
apply_clash_choice = core_clash.apply_choice
check_seating_readiness = core_clash.seating_readiness
recommend_timetable_method = core_clash.recommend_timetable_method
recommend_seating_method = core_clash.recommend_seating_method
compute_all_sessions = core_sessions.all_sessions
compute_overlapping_sessions = core_sessions.group_overlapping_sessions
sessions_per_day = core_sessions.sessions_per_day
session_times = core_sessions.session_times
session_start = core_sessions.session_start
session_index_for_start = core_sessions.session_index_for_start
exam_end = core_sessions.exam_end
longest_duration = core_sessions.longest_duration
generate_sample_dataset = core_generator.generate_dataset
load_sample_data = core_generator.load_sample_data
dataset_to_inputs = core_generator.dataset_to_inputs
export_timetable_xlsx = core_excel.timetable_xlsx
export_timetable_schedule_xlsx = core_excel.timetable_schedule_xlsx
export_timetable_csv = core_excel.timetable_csv
export_timetable_pdf = core_pdf.timetable_pdf
export_seating_xlsx = core_excel.seating_xlsx
export_seating_pdf = core_pdf.seating_pdf
human_method_name = core_excel.human_method_name
human_outcome = core_excel.human_outcome
make_timetable_settings = TimetableSettings
make_solver_result = SolverResult


def verify_timetable_entries(
    inputs: ExamInputs,
    settings: TimetableSettings,
    timetable: list[TimetableEntry],
    skipped: list[str] = (),  # type: ignore[assignment]
) -> list[dict[str, Any]]:
    """Verify timetable entries through the independent verifier (in-process)."""
    from core.models import timetable_to_dicts, to_raw_inputs
    from core.verifier import verify_timetable

    return verify_timetable(
        to_raw_inputs(inputs, settings),
        timetable_to_dicts(timetable),
        list(skipped),
    )


def verify_uploaded_seating_timetable(
    inputs: ExamInputs,
    timetable: list[TimetableEntry],
) -> list[dict[str, Any]]:
    """Verify an uploaded timetable against seating inputs (in-process)."""
    from core.models import timetable_to_dicts, to_raw_inputs
    from core.verifier import verify_timetable

    return verify_timetable(to_raw_inputs(inputs, None), timetable_to_dicts(timetable), ())


def verify_seating_assignments(
    inputs: ExamInputs,
    timetable: list[TimetableEntry],
    assignments: list[Any],
    gap: int = 1,
    max_courses_per_room: int = 2,
) -> list[dict[str, Any]]:
    """Verify seating assignments through the independent verifier (in-process)."""
    from core.models import seating_to_dicts, timetable_to_dicts, to_raw_inputs
    from core.verifier import verify_seating

    return verify_seating(
        to_raw_inputs(inputs, None),
        timetable_to_dicts(timetable),
        seating_to_dicts(assignments),
        gap=int(gap),
        max_courses_per_room=int(max_courses_per_room),
    )


def check_timetable_readiness(
    inputs: ExamInputs,
    settings: TimetableSettings,
    services: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Run timetable readiness check using the configured timezone."""
    cfg = services["config"] if services else load_config()
    return core_clash.timetable_readiness(inputs, settings, timezone_name=cfg.timezone)
