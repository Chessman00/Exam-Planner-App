"""Thin adapter layer between UI pages and ``core/`` algorithms.

This module adds NO algorithm logic. It provides:
(a) In-process quick calls: cleaning, validation, readiness, clash handling, previews.
(b) Queued Generate jobs backed by LocalDatabase, LocalJobQueue, LocalStorage, and
    the single LocalWorker thread. Only Generate uses the queue.
"""

from __future__ import annotations

import json
import math
import re
import threading
import uuid
from collections import defaultdict
from datetime import date, datetime, time
from typing import Any, Callable, Optional
from zoneinfo import ZoneInfo

from cloud.config import AppConfig, load_config
from cloud.database import LocalDatabase
from cloud.interfaces import (
    Database,
    JobQueue,
    OUTCOME_FAILED,
    OUTCOME_SUCCESS,
    Storage,
    TOOL_SEATING,
    TOOL_TIMETABLE,
    map_solver_outcome,
    summarize_violations,
)
from cloud.logging_setup import JobLogger
from cloud.queue import LocalJobQueue
from cloud.storage import LocalStorage
from cloud.worker import (
    LocalWorker,
    aggregate_worker_health,
    get_global_workers,
    get_worker_health,
    start_worker_once,
)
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
    OUTCOME_VERIFIED,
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
    courses = [
        Course(
            course_code=str(c["course_code"]),
            duration_minutes=int(c["duration_minutes"]),
            section=str(c.get("section", "") or ""),
            teacher_name=str(c.get("teacher_name", "") or ""),
        )
        for c in data["courses"]
    ]
    return ExamInputs(
        buildings=[Building(**b) for b in data["buildings"]],
        rooms=[Room(**r) for r in data["rooms"]],
        blocked=[BlockedSeat(**s) for s in data["blocked"]],
        courses=courses,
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
        "col_gap": int(getattr(settings, "col_gap", 0)),
        "seating_layout": str(getattr(settings, "seating_layout", "row_alternating")),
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
        col_gap=int(data.get("col_gap", 0)),
        seating_layout=str(data.get("seating_layout") or "row_alternating"),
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
            "section": str(getattr(e, "section", "") or ""),
            "teacher_name": str(getattr(e, "teacher_name", "") or ""),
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
            section=str(item.get("section", "") or ""),
            teacher_name=str(item.get("teacher_name", "") or ""),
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


def _natural_sort_key(text: Any) -> list[tuple[int, Any]]:
    """Natural sort key that orders embedded numbers numerically."""
    parts = re.split(r"(\d+)", str(text).strip())
    return [(0, int(p)) if p.isdigit() else (1, p.casefold()) for p in parts]


def compute_timetable_room_allocations(
    inputs: ExamInputs,
    settings: TimetableSettings,
    timetable: list[TimetableEntry],
) -> dict[str, Any]:
    """Compute verified room allocations (Building, Floor, Room(s)) for a timetable.

    Solves each session using the MRV + forward-checking seating solver (with GA
    fallback on search limit) under ``settings.gap``, ``settings.col_gap``, and
    ``settings.max_courses_per_room``. Only verified seating results are recorded.
    """
    gap = int(getattr(settings, "gap", 1))
    col_gap = int(getattr(settings, "col_gap", 0))
    max_c = int(getattr(settings, "max_courses_per_room", 2))
    seating_layout = str(getattr(settings, "seating_layout", "row_alternating"))

    building_names = {str(b.building_id): str(b.name).strip() for b in inputs.buildings}
    room_floors = {
        (str(r.building_id), str(r.room_id)): int(r.floor) for r in inputs.rooms
    }
    course_meta = {
        str(c.course_code): (
            str(getattr(c, "section", "") or "").strip(),
            str(getattr(c, "teacher_name", "") or "").strip(),
        )
        for c in inputs.courses
    }
    for entry in timetable:
        code = str(entry.course_code)
        prev_sec, prev_teacher = course_meta.get(code, ("", ""))
        sec = prev_sec or str(getattr(entry, "section", "") or "").strip()
        teacher = prev_teacher or str(getattr(entry, "teacher_name", "") or "").strip()
        course_meta[code] = (sec, teacher)

    by_session: dict[tuple[date, time], list[TimetableEntry]] = defaultdict(list)
    for entry in timetable:
        by_session[(entry.date, entry.start)].append(entry)

    all_verified = True
    room_blocks: list[dict[str, Any]] = []
    rooms_per_course: dict[str, dict[tuple[str, str], int]] = defaultdict(dict)
    distinct_rooms: set[tuple[str, str]] = set()

    for day, start_t in sorted(by_session):
        sess_entries = by_session[(day, start_t)]
        active = [e for e in sess_entries if inputs.attendance.get(e.course_code)]
        if not active:
            continue

        res = core_seat_bt.solve_mrv_fc(
            inputs,
            sess_entries,
            gap=gap,
            max_courses_per_room=max_c,
            col_gap=col_gap,
            time_limit_seconds=2.0,
            seating_layout=seating_layout,
        )
        if res.outcome != OUTCOME_VERIFIED or not res.plan:
            ga_res = core_seat_ga.solve_ga(
                inputs,
                sess_entries,
                gap=gap,
                max_courses_per_room=max_c,
                col_gap=col_gap,
                time_limit_seconds=2.0,
                seed=42,
                seating_layout=seating_layout,
            )
            if ga_res.outcome == OUTCOME_VERIFIED and ga_res.plan:
                res = ga_res

        if res.outcome != OUTCOME_VERIFIED or not res.plan:
            all_verified = False
            continue

        entry_by_code = {str(e.course_code): e for e in sess_entries}
        grouped: dict[tuple[str, str, str], list[Any]] = defaultdict(list)
        for seat in res.plan:
            grouped[(str(seat.building_id), str(seat.room_id), str(seat.course_code))].append(seat)

        for (b_id, r_id, code), seats in sorted(
            grouped.items(),
            key=lambda item: (
                _natural_sort_key(item[0][0]),
                room_floors.get((item[0][0], item[0][1]), 0),
                _natural_sort_key(item[0][1]),
                _natural_sort_key(item[0][2]),
            ),
        ):
            distinct_rooms.add((b_id, r_id))
            b_name = building_names.get(b_id, "")
            b_display = f"{b_id} — {b_name}" if b_name else b_id
            fl = room_floors.get((b_id, r_id), 0)
            entry_obj = entry_by_code.get(code)
            sec, teacher = course_meta.get(code, ("", ""))
            rows_used = ", ".join(str(r) for r in sorted({int(s.row) for s in seats}))
            rooms_per_course[code][(b_id, r_id)] = int(fl)
            room_blocks.append(
                {
                    "date": day.isoformat(),
                    "session_index": int(entry_obj.session_index) if entry_obj else -1,
                    "start": format_time(start_t),
                    "end": format_time(entry_obj.end) if entry_obj else format_time(start_t),
                    "building_id": b_id,
                    "building_name": b_name,
                    "building_display": b_display,
                    "floor": int(fl),
                    "room_id": r_id,
                    "room_label": f"{b_id}-{r_id}",
                    "course_code": code,
                    "section": sec,
                    "teacher_name": teacher,
                    "students_seated": len(seats),
                    "rows_used": rows_used,
                }
            )

    by_course: dict[str, dict[str, Any]] = {}
    for entry in timetable:
        code = str(entry.course_code)
        sec, teacher = course_meta.get(code, ("", ""))
        assigned = sorted(
            rooms_per_course.get(code, {}).items(),
            key=lambda item: (
                _natural_sort_key(item[0][0]),
                item[1],
                _natural_sort_key(item[0][1]),
            ),
        )
        building_ids = sorted({b_id for (b_id, _r_id), _fl in assigned}, key=_natural_sort_key)
        buildings_disp = [
            f"{b_id} — {building_names[b_id]}" if building_names.get(b_id) else b_id
            for b_id in building_ids
        ]
        floors = sorted({int(fl) for (_br, fl) in assigned})
        room_labels = [
            f"{b_id}-{r_id}" for (b_id, r_id), _fl in assigned
        ]
        if len(building_ids) == 1:
            room_display = ", ".join(r_id for (_b_id, r_id), _fl in assigned)
        else:
            room_display = ", ".join(room_labels)

        # Compact venue string for visual chips (e.g. "B1 · F0 · R001, R002")
        if not assigned:
            venue_short = ""
        elif len(building_ids) == 1 and len(floors) == 1:
            venue_short = f"{building_ids[0]} · F{floors[0]} · {room_display}"
        else:
            grouped_bf: dict[tuple[str, int], list[str]] = defaultdict(list)
            for (b_id, r_id), fl in assigned:
                grouped_bf[(b_id, int(fl))].append(r_id)
            venue_short = " | ".join(
                f"{b_id} F{fl}: {', '.join(r_ids)}"
                for (b_id, fl), r_ids in sorted(
                    grouped_bf.items(), key=lambda it: (_natural_sort_key(it[0][0]), it[0][1])
                )
            )

        by_course[code] = {
            "course_code": code,
            "section": sec,
            "teacher_name": teacher,
            "building_ids": building_ids,
            "buildings": buildings_disp,
            "building_display": ", ".join(buildings_disp) if buildings_disp else "",
            "floors": floors,
            "floor_display": ", ".join(str(f) for f in floors) if floors else "",
            "rooms": room_labels,
            "room_display": room_display,
            "venue_short": venue_short,
            "verified": bool(assigned) and all_verified,
        }

    return {
        "by_course": by_course,
        "room_blocks": room_blocks,
        "rooms_used": len(distinct_rooms),
        "verified": all_verified,
    }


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


def clamp_time_limit(requested: float, cfg: AppConfig) -> float:
    """Validate that ``requested`` is finite and > 0, and cap at ``cfg.job_timeout_seconds``."""
    if isinstance(requested, bool):
        raise ValueError(
            f"time_limit_seconds must be a finite positive number, got {requested!r}"
        )
    try:
        value = float(requested)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"time_limit_seconds must be a finite positive number, got {requested!r}"
        ) from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError(
            f"time_limit_seconds must be a finite positive number, got {requested!r}"
        )
    return min(value, float(cfg.job_timeout_seconds))


def solve_sample_timetable(
    inputs: ExamInputs,
    settings: TimetableSettings,
    time_limit_seconds: float = 10.0,
) -> list[TimetableEntry]:
    """Solve the built-in sample timetable in-process via MRV+FC for UI preview caching."""
    result = core_tt_bt.solve_mrv_fc(
        inputs, settings, time_limit_seconds=float(time_limit_seconds)
    )
    return list(result.plan) if result.plan else []


def execute_job_payload(
    job: dict[str, Any],
    storage: Storage,
    progress_callback: Optional[Callable[[float, Optional[int]], None]] = None,
    timezone_name: str = "Asia/Karachi",
    max_time_limit_seconds: Optional[float] = None,
) -> dict[str, Any]:
    """Run the requested core solver for ``job`` and persist verified outputs only."""
    payload = job.get("payload") or {}
    tool = str(job["tool"])
    method = str(job["method"])
    seed = int(job.get("seed", 42))
    raw_limit = float(payload.get("time_limit_seconds", 60.0))
    if not math.isfinite(raw_limit) or raw_limit <= 0:
        raise ValueError(
            f"time_limit_seconds must be a finite positive number, got {raw_limit!r}"
        )
    time_limit = (
        min(raw_limit, float(max_time_limit_seconds))
        if max_time_limit_seconds is not None
        else raw_limit
    )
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
        col_gap = int(payload.get("col_gap", 0))
        seating_layout = str(payload.get("seating_layout") or "row_alternating")
        if method == "plain":
            result = core_seat_bt.solve_plain(
                inputs,
                timetable,
                gap=gap,
                max_courses_per_room=max_courses_per_room,
                col_gap=col_gap,
                time_limit_seconds=time_limit,
                seating_layout=seating_layout,
            )
        elif method == "mrv_fc":
            result = core_seat_bt.solve_mrv_fc(
                inputs,
                timetable,
                gap=gap,
                max_courses_per_room=max_courses_per_room,
                col_gap=col_gap,
                time_limit_seconds=time_limit,
                seating_layout=seating_layout,
            )
        elif method == "ga":
            result = core_seat_ga.solve_ga(
                inputs,
                timetable,
                gap=gap,
                max_courses_per_room=max_courses_per_room,
                col_gap=col_gap,
                time_limit_seconds=time_limit,
                seed=seed,
                progress_callback=_ga_cb,
                seating_layout=seating_layout,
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
            settings = deserialize_settings(payload["settings"])
            allocations = compute_timetable_room_allocations(inputs, settings, result.plan)
            xlsx_name = f"timetable_{run_date}.xlsx"
            schedule_xlsx_name = f"timetable_schedule_{run_date}.xlsx"
            csv_name = f"timetable_{run_date}.csv"
            pdf_name = f"timetable_{run_date}.pdf"
            storage.save_file(
                run_id, xlsx_name, core_excel.timetable_xlsx(result.plan, inputs=inputs)
            )
            storage.save_file(
                run_id,
                schedule_xlsx_name,
                core_excel.timetable_schedule_xlsx(
                    result.plan, inputs=inputs, allocations=allocations
                ),
            )
            storage.save_file(run_id, csv_name, core_excel.timetable_csv(result.plan))
            storage.save_file(
                run_id,
                pdf_name,
                core_pdf.timetable_pdf(
                    result.plan,
                    method=core_excel.human_method_name(result.method),
                    duration_seconds=result.duration_seconds,
                    inputs=inputs,
                    allocations=allocations,
                ),
            )
            snapshot = {
                "tool": TOOL_TIMETABLE,
                "run_date": run_date,
                "plan": serialize_timetable(result.plan),
                "allocations": allocations,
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
    """Initialize process-wide Storage, Database, Queue, Logger, and Worker(s).

    Selects local SQLite/filesystem backends for ``MODE=local`` (zero external
    dependencies) or AWS S3/PostgreSQL/SQS backends for ``MODE=cloud``.
    """
    global _services
    with _services_lock:
        if _services is not None and config is None:
            return _services

        cfg = config if config is not None else load_config()
        if cfg.mode == "cloud":
            from cloud.aws_database import PostgresDatabase
            from cloud.aws_queue import SQSJobQueue
            from cloud.aws_storage import S3Storage

            storage: Storage = S3Storage(
                bucket=cfg.cloud_storage_bucket,
                prefix=cfg.cloud_storage_prefix,
                region_name=cfg.aws_region,
                endpoint_url=cfg.aws_endpoint_url or None,
            )
            database: Database = PostgresDatabase(db_url=cfg.cloud_db_url)
            queue: JobQueue = SQSJobQueue(
                database=database,
                queue_url=cfg.cloud_queue_url,
                region_name=cfg.aws_region,
                endpoint_url=cfg.aws_endpoint_url or None,
            )
        else:
            storage = LocalStorage(cfg.runs_dir)
            database = LocalDatabase(cfg.db_path)
            queue = LocalJobQueue(database)

        job_logger = JobLogger(cfg.log_dir, log_to_stdout=cfg.log_to_stdout)

        def _executor(
            job: dict[str, Any],
            stor: Storage,
            cb: Callable[[float, Optional[int]], None],
        ) -> dict[str, Any]:
            return execute_job_payload(
                job,
                stor,
                progress_callback=cb,
                timezone_name=cfg.timezone,
                max_time_limit_seconds=cfg.job_timeout_seconds,
            )

        worker: Optional[LocalWorker] = None
        workers: list[LocalWorker] = []
        if start_worker and cfg.worker_enabled:
            worker = start_worker_once(
                config=cfg,
                database=database,
                storage=storage,
                queue=queue,
                job_logger=job_logger,
                executor=_executor,
            )
            workers = get_global_workers()

        _services = {
            "config": cfg,
            "storage": storage,
            "database": database,
            "queue": queue,
            "logger": job_logger,
            "worker": worker,
            "workers": workers,
        }
        return _services


ensure_services = ensure_local_services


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
    db: Database = svc["database"]
    queue: JobQueue = svc["queue"]
    logger: JobLogger = svc["logger"]

    effective_time_limit = clamp_time_limit(time_limit_seconds, cfg)
    run_id = _new_run_id(TOOL_TIMETABLE, cfg.timezone)
    resolved_method = (
        core_clash.recommend_timetable_method(inputs, settings, effective_time_limit)[0]
        if method == "auto"
        else method
    )
    serialized_settings = serialize_settings(settings)
    payload = {
        "tool": TOOL_TIMETABLE,
        "method": resolved_method,
        "seed": int(seed),
        "time_limit_seconds": effective_time_limit,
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
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> str:
    """Create and enqueue a Seating Arrangement Generate job; returns ``run_id``."""
    svc = services or ensure_local_services()
    cfg: AppConfig = svc["config"]
    db: Database = svc["database"]
    queue: JobQueue = svc["queue"]
    logger: JobLogger = svc["logger"]

    layout = str(seating_layout or "row_alternating")
    effective_time_limit = clamp_time_limit(time_limit_seconds, cfg)
    run_id = _new_run_id(TOOL_SEATING, cfg.timezone)
    resolved_method = (
        core_clash.recommend_seating_method(
            inputs,
            timetable,
            gap=gap,
            max_courses_per_room=max_courses_per_room,
            col_gap=col_gap,
            time_limit_seconds=effective_time_limit,
            seating_layout=layout,
        )[0]
        if method == "auto"
        else method
    )
    job_settings = {
        "gap": int(gap),
        "col_gap": int(col_gap),
        "max_courses_per_room": int(max_courses_per_room),
        "seating_layout": layout,
        "time_limit_seconds": effective_time_limit,
    }
    payload = {
        "tool": TOOL_SEATING,
        "method": resolved_method,
        "seed": int(seed),
        "time_limit_seconds": effective_time_limit,
        "gap": int(gap),
        "col_gap": int(col_gap),
        "max_courses_per_room": int(max_courses_per_room),
        "seating_layout": layout,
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
    db: Database = svc["database"]
    queue: JobQueue = svc["queue"]
    logger: JobLogger = svc["logger"]

    old = db.get_job(source_run_id, include_payload=True)
    if old is None:
        raise KeyError(f"Job not found: {source_run_id}")
    raw_payload = old.get("payload")
    if not raw_payload:
        raise ValueError(f"Job {source_run_id} has no stored payload to resubmit.")

    payload = dict(raw_payload)
    if "time_limit_seconds" in payload:
        payload["time_limit_seconds"] = clamp_time_limit(
            payload["time_limit_seconds"], cfg
        )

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
    workers = svc.get("workers")
    if workers:
        health = aggregate_worker_health(list(workers))
    elif svc.get("worker") is not None:
        health = svc["worker"].health()
    elif cfg.mode == "cloud" and not cfg.worker_enabled:
        health = {
            "healthy": True,
            "status": "healthy (external worker)",
            "current_run_id": None,
            "worker_id": "external",
        }
    else:
        health = get_worker_health()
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
export_seating_detailed_xlsx = core_excel.seating_detailed_xlsx
export_seating_room_schedule_xlsx = core_excel.seating_room_schedule_xlsx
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
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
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
        col_gap=int(col_gap),
        seating_layout=str(seating_layout or "row_alternating"),
    )


def check_timetable_readiness(
    inputs: ExamInputs,
    settings: TimetableSettings,
    services: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """Run timetable readiness check using the configured timezone."""
    cfg = services["config"] if services else load_config()
    return core_clash.timetable_readiness(inputs, settings, timezone_name=cfg.timezone)
