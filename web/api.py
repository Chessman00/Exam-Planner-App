"""Starlette HTTP/JSON API wrapping ``cloud/jobs.py`` for the HTML/CSS/JS frontend.

All CSP solving, validation, cleaning, verification, Excel/PDF exports, and
queued job execution go strictly through ``cloud/jobs.py``. No solver or
verifier logic is duplicated here.
"""

from __future__ import annotations

import dataclasses
import io
import json
import math
import re
import threading
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import pandas as pd
from starlette.applications import Starlette
from starlette.datastructures import UploadFile
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from cloud import jobs
from cloud.config import AppConfig, load_config
from cloud.interfaces import OUTCOME_SUCCESS, STATUS_DONE
from core import theme, user_guide
from core.models import Course, ExamInputs, format_time
from web.session_store import WebSessionStore, is_public_demo_mode, sanitize_session_id

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
ASSETS_DIR = PROJECT_ROOT / "assets"

ALLOWED_TEMPLATE_NAMES: dict[str, str] = {
    "buildings.csv": "buildings.csv",
    "rooms.csv": "rooms.csv",
    "blocked.csv": "blocked.csv",
    "courses.csv": "courses.csv",
    "students.csv": "students.csv",
    "attendance_C001.csv": "attendance_<course_code>.csv",
    "attendance_<course_code>.csv": "attendance_<course_code>.csv",
    "timetable.csv": "timetable.csv",
    "timetable_upload.csv": "timetable_upload.csv",
}


class _NamedBytesIO(io.BytesIO):
    """BytesIO carrying a `.name` attribute expected by ``jobs`` upload helpers."""

    def __init__(self, data: bytes, name: str) -> None:
        super().__init__(data)
        self.name = name


class _SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach basic browser hardening headers to every response."""

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            response.headers.setdefault("Cache-Control", "no-cache, must-revalidate")
        return response


_SAMPLE_TIMETABLE_LOCK = threading.Lock()
_SAMPLE_TIMETABLE_CACHE: Optional[list[dict[str, Any]]] = None


def _get_cached_sample_timetable(inputs: ExamInputs, settings: Any) -> list[dict[str, Any]]:
    global _SAMPLE_TIMETABLE_CACHE
    if _SAMPLE_TIMETABLE_CACHE is not None:
        return [dict(item) for item in _SAMPLE_TIMETABLE_CACHE]
    with _SAMPLE_TIMETABLE_LOCK:
        if _SAMPLE_TIMETABLE_CACHE is None:
            solve_sample = getattr(jobs, "solve_sample_timetable", None)
            if callable(solve_sample):
                plan = solve_sample(inputs, settings, time_limit_seconds=10.0)
            else:
                tt_res = jobs.core_tt_bt.solve_mrv_fc(inputs, settings, time_limit_seconds=10.0)
                plan = tt_res.plan or []
            _SAMPLE_TIMETABLE_CACHE = jobs.serialize_timetable(plan) if plan else []
        return [dict(item) for item in _SAMPLE_TIMETABLE_CACHE]


def _parse_time_limit(
    raw: Any,
    cap_seconds: Optional[float] = None,
) -> tuple[Optional[float], Optional[JSONResponse]]:
    """Validate time_limit_seconds as a finite positive float and cap to cfg.job_timeout_seconds."""
    if isinstance(raw, bool):
        return None, JSONResponse(
            {"error": "Time limit must be a positive number."},
            status_code=400,
        )
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None, JSONResponse(
            {"error": "Time limit must be a positive number."},
            status_code=400,
        )
    if not math.isfinite(val) or val <= 0.0:
        return None, JSONResponse(
            {"error": "Time limit must be a positive number."},
            status_code=400,
        )
    if cap_seconds is not None:
        val = min(val, float(cap_seconds))
    return val, None


VALID_SEATING_LAYOUTS = ("row_alternating", "column_alternating")


def _validate_seating_layout(raw: Any) -> tuple[str, Optional[JSONResponse]]:
    """Validate optional seating_layout ('row_alternating' or 'column_alternating')."""
    if raw is None or str(raw).strip() == "":
        return "row_alternating", None
    val = str(raw).strip().lower()
    if val not in VALID_SEATING_LAYOUTS:
        return (
            "row_alternating",
            JSONResponse(
                {
                    "error": "Seating layout must be 'row_alternating' or 'column_alternating'."
                },
                status_code=400,
            ),
        )
    return val, None


def _validate_gaps(
    gap_raw: Any,
    col_gap_raw: Any,
    *,
    allow_zero_col_gap: bool = False,
    seating_layout: str = "row_alternating",
) -> Optional[JSONResponse]:
    try:
        gap_val = int(gap_raw)
    except (TypeError, ValueError):
        return JSONResponse(
            {"error": "Row gap must be an integer between 0 and 5."},
            status_code=400,
        )
    if gap_val < 0 or gap_val > 5:
        return JSONResponse(
            {"error": "Row gap must be between 0 and 5."},
            status_code=400,
        )
    zero_allowed = bool(allow_zero_col_gap) or seating_layout == "column_alternating"
    min_col_gap = 0 if zero_allowed else 1
    col_err_msg = (
        "Column gap must be between 0 and 5."
        if zero_allowed
        else "Column gap must be at least 1 (1–5)."
    )
    try:
        col_gap_val = int(col_gap_raw)
    except (TypeError, ValueError):
        return JSONResponse(
            {"error": col_err_msg},
            status_code=400,
        )
    if col_gap_val < min_col_gap or col_gap_val > 5:
        return JSONResponse(
            {"error": col_err_msg},
            status_code=400,
        )
    return None


def _validate_preferences(alpha_raw: Any, beta_raw: Any) -> Optional[JSONResponse]:
    """Validate timetable scheduling preferences: alpha in 0..5 (whole), beta in 0..3 (step 0.5)."""
    try:
        alpha_val = float(alpha_raw)
    except (TypeError, ValueError):
        return JSONResponse(
            {"error": "Keep the exam week short must be a whole level between 0 and 5."},
            status_code=400,
        )
    if (
        not math.isfinite(alpha_val)
        or alpha_val < 0.0
        or alpha_val > 5.0
        or abs(alpha_val - round(alpha_val)) > 1e-9
    ):
        return JSONResponse(
            {"error": "Keep the exam week short must be a whole level between 0 and 5."},
            status_code=400,
        )

    try:
        beta_val = float(beta_raw)
    except (TypeError, ValueError):
        return JSONResponse(
            {"error": "Rest days between exams must be between 0 and 3 days in 0.5-day increments."},
            status_code=400,
        )
    if (
        not math.isfinite(beta_val)
        or beta_val < 0.0
        or beta_val > 3.0
        or abs(beta_val * 2.0 - round(beta_val * 2.0)) > 1e-9
    ):
        return JSONResponse(
            {"error": "Rest days between exams must be between 0 and 3 days in 0.5-day increments."},
            status_code=400,
        )
    return None


def _parse_web_settings(
    raw_settings: dict[str, Any],
    *,
    allow_zero_col_gap: bool = False,
) -> tuple[Optional[Any], Optional[JSONResponse]]:
    layout, layout_err = _validate_seating_layout(raw_settings.get("seating_layout"))
    if layout_err is not None:
        return None, layout_err
    default_col_gap = 0 if (allow_zero_col_gap or layout == "column_alternating") else 1
    err = _validate_gaps(
        raw_settings.get("gap", 0),
        raw_settings.get("col_gap", default_col_gap),
        allow_zero_col_gap=allow_zero_col_gap,
        seating_layout=layout,
    )
    if err is not None:
        return None, err
    pref_err = _validate_preferences(
        raw_settings.get("alpha", 1.0), raw_settings.get("beta", 1.0)
    )
    if pref_err is not None:
        return None, pref_err
    normalized = dict(raw_settings)
    normalized["seating_layout"] = layout
    normalized.setdefault("gap", 0)
    normalized.setdefault("col_gap", default_col_gap)
    normalized["alpha"] = float(int(round(float(normalized.get("alpha", 1.0)))))
    normalized["beta"] = round(float(normalized.get("beta", 1.0)) * 2.0) / 2.0
    return jobs.deserialize_settings(normalized), None


def _natural_roll_key(roll_no: str) -> list[Any]:
    parts = re.split(r"(\d+)", str(roll_no).strip())
    return [int(p) if p.isdigit() else p.casefold() for p in parts]


def _empty_blocked_df() -> pd.DataFrame:
    return pd.DataFrame(columns=["building_id", "room_id", "row", "column"], dtype=str)


def _df_to_payload(df: pd.DataFrame) -> dict[str, Any]:
    return {
        "columns": [str(c) for c in df.columns],
        "rows": [["" if pd.isna(v) else str(v) for v in row] for row in df.values.tolist()],
    }


def _payload_to_df(data: dict[str, Any]) -> pd.DataFrame:
    columns = [str(c) for c in data.get("columns", [])]
    rows = [[str(cell) for cell in row] for row in data.get("rows", [])]
    return pd.DataFrame(rows, columns=columns, dtype=str)


def _courses_to_df(courses_data: list[dict[str, Any]]) -> pd.DataFrame:
    rows = [
        [
            str(c.get("course_code", "")).strip(),
            str(c.get("duration_minutes", "")).strip(),
            str(c.get("section", "") or "").strip(),
            str(c.get("teacher_name", "") or "").strip(),
        ]
        for c in courses_data
    ]
    return pd.DataFrame(
        rows,
        columns=["course_code", "duration_minutes", "section", "teacher_name"],
        dtype=str,
    )


def _inputs_to_dataframes(inputs: ExamInputs) -> dict[str, Any]:
    buildings_df = pd.DataFrame(
        [
            [
                b.building_id,
                b.name,
                str(b.floors),
                "true" if b.medical_assistance else "false",
                "true" if b.ramp else "false",
            ]
            for b in inputs.buildings
        ],
        columns=["building_id", "name", "floors", "medical_assistance", "ramp"],
        dtype=str,
    )
    rooms_df = pd.DataFrame(
        [
            [r.building_id, r.room_id, str(r.floor), str(r.rows), str(r.columns)]
            for r in inputs.rooms
        ],
        columns=["building_id", "room_id", "floor", "rows", "columns"],
        dtype=str,
    )
    blocked_df = pd.DataFrame(
        [
            [s.building_id, s.room_id, str(s.row), str(s.column)]
            for s in inputs.blocked
        ],
        columns=["building_id", "room_id", "row", "column"],
        dtype=str,
    )
    students_df = pd.DataFrame(
        [
            [
                s.roll_no,
                s.name,
                "true" if s.requires_accessible_ground_floor else "false",
            ]
            for s in inputs.students
        ],
        columns=["roll_no", "name", "requires_accessible_ground_floor"],
        dtype=str,
    )
    attendance_dfs = {
        code: pd.DataFrame([[r] for r in rolls], columns=["roll_no"], dtype=str)
        for code, rolls in inputs.attendance.items()
    }
    return {
        "buildings": buildings_df,
        "rooms": rooms_df,
        "blocked": blocked_df,
        "students": students_df,
        "attendance": attendance_dfs,
    }


def _number_sessions(entries: list[Any], attendance: dict[str, list[str]]) -> list[Any]:
    starts_by_day: dict[Any, set[Any]] = {}
    for entry in entries:
        starts_by_day.setdefault(entry.date, set()).add(entry.start)
    result = []
    for entry in entries:
        order = sorted(starts_by_day[entry.date])
        result.append(
            dataclasses.replace(
                entry,
                session_index=order.index(entry.start),
                student_count=len(set(attendance.get(entry.course_code, []))),
            )
        )
    return result


def _build_seating_inputs(
    timetable: list[Any],
    campus: dict[str, Any],
    people: dict[str, Any],
    courses_meta: Optional[list[dict[str, Any]]] = None,
) -> tuple[ExamInputs, list[Any]]:
    meta_by_code: dict[str, tuple[str, str]] = {}
    for item in courses_meta or []:
        if isinstance(item, dict) and item.get("course_code"):
            code = str(item["course_code"]).strip().upper()
            meta_by_code[code] = (
                str(item.get("section", "") or "").strip(),
                str(item.get("teacher_name", "") or "").strip(),
            )
    courses = []
    for entry in timetable:
        start_min = entry.start.hour * 60 + entry.start.minute
        end_min = entry.end.hour * 60 + entry.end.minute
        m_sec, m_teacher = meta_by_code.get(str(entry.course_code).upper(), ("", ""))
        sec = str(getattr(entry, "section", "") or "").strip() or m_sec
        teacher = str(getattr(entry, "teacher_name", "") or "").strip() or m_teacher
        courses.append(Course(entry.course_code, max(1, end_min - start_min), sec, teacher))
    codes = [c.course_code for c in courses]
    attendance = {code: people["attendance"].get(code, []) for code in codes}
    inputs = ExamInputs(
        campus["buildings"],
        campus["rooms"],
        campus["blocked"],
        courses,
        people["students"],
        attendance,
    )
    return inputs, _number_sessions(timetable, attendance)


def _serialize_campus(campus: dict[str, Any]) -> dict[str, Any]:
    return {
        "buildings": [dict(vars(b)) for b in campus["buildings"]],
        "rooms": [dict(vars(r)) for r in campus["rooms"]],
        "blocked": [dict(vars(s)) for s in campus["blocked"]],
    }


def _deserialize_campus(data: dict[str, Any]) -> dict[str, Any]:
    from core.models import BlockedSeat, Building, Room

    return {
        "buildings": [Building(**b) for b in data["buildings"]],
        "rooms": [Room(**r) for r in data["rooms"]],
        "blocked": [BlockedSeat(**s) for s in data.get("blocked", [])],
    }


def _serialize_people(people: dict[str, Any]) -> dict[str, Any]:
    return {
        "students": [dict(vars(s)) for s in people["students"]],
        "attendance": {str(k): [str(r) for r in v] for k, v in people["attendance"].items()},
    }


def _deserialize_people(data: dict[str, Any]) -> dict[str, Any]:
    from core.models import Student

    return {
        "students": [Student(**s) for s in data["students"]],
        "attendance": {str(k): [str(r) for r in v] for k, v in data["attendance"].items()},
    }


def _fill_uploaded_entries(entries: list[Any], inputs: ExamInputs, settings: Any) -> list[Any]:
    filled = []
    for entry in entries:
        idx = jobs.session_index_for_start(settings, inputs.courses, entry.start)
        filled.append(
            dataclasses.replace(
                entry,
                session_index=-1 if idx is None else idx,
                student_count=len(set(inputs.attendance.get(entry.course_code, []))),
            )
        )
    return filled


def _evaluate_timetable_state(
    inputs: ExamInputs,
    settings: Any,
    timetable: list[Any],
    skipped: list[str],
    allocations: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    clashes = jobs.find_timetable_clashes(inputs, settings, timetable, skipped)
    violations = (
        [] if clashes else jobs.verify_timetable_entries(inputs, settings, timetable, skipped)
    )
    verified = not clashes and not violations
    colors = theme.course_color_map(e.course_code for e in timetable)
    longest = jobs.longest_duration(inputs.courses)
    raw_slots = jobs.session_times(
        settings.day_start, settings.day_end, longest, settings.wait_minutes
    )
    day_slots = [
        {"index": idx, "start": format_time(s_start), "end": format_time(s_end)}
        for idx, (s_start, s_end) in enumerate(raw_slots)
    ]
    date_options = sorted(
        {d.isoformat() for d in settings.dates} | {e.date.isoformat() for e in timetable}
    )
    session_options = sorted(
        {idx + 1 for idx in range(max(1, len(day_slots)))}
        | {int(e.session_index) + 1 for e in timetable if int(e.session_index) >= 0}
    )

    course_meta = {
        str(c.course_code): (
            str(getattr(c, "section", "") or "").strip(),
            str(getattr(c, "teacher_name", "") or "").strip(),
        )
        for c in inputs.courses
    }
    course_sections = {code: sec for code, (sec, _t) in course_meta.items()}

    if verified:
        alloc = (
            allocations
            if isinstance(allocations, dict) and "by_course" in allocations
            else jobs.compute_timetable_room_allocations(inputs, settings, timetable)
        )
    else:
        alloc = {"by_course": {}, "room_blocks": [], "rooms_used": 0, "verified": False}

    by_course_alloc = alloc.get("by_course") or {}
    serialized_tt = []
    for item in jobs.serialize_timetable(timetable):
        code = item["course_code"]
        c_sec, c_teacher = course_meta.get(code, ("", ""))
        item["section"] = c_sec or item.get("section", "")
        item["teacher_name"] = c_teacher or item.get("teacher_name", "")
        a_info = by_course_alloc.get(code) or {}
        item["building_display"] = str(a_info.get("building_display") or "")
        item["floor_display"] = str(a_info.get("floor_display") or "")
        item["room_display"] = str(a_info.get("room_display") or "")
        item["venue_short"] = str(a_info.get("venue_short") or "")
        item["rooms"] = list(a_info.get("rooms") or [])
        serialized_tt.append(item)

    serialized_clashes = []
    for item in clashes:
        slots_out = []
        for day, idx in item.get("valid_slots", []):
            start_t = jobs.session_start(settings, inputs.courses, idx)
            slots_out.append(
                {
                    "date": day.isoformat(),
                    "session_index": int(idx),
                    "label": f"{day.isoformat()}, session {idx + 1} ({start_t.strftime('%H:%M')})",
                }
            )
        serialized_clashes.append(
            {
                "course_code": item["course_code"],
                "rule": item["rule"],
                "detail": item["detail"],
                "valid_slots": slots_out,
            }
        )

    return {
        "timetable": serialized_tt,
        "skipped": list(skipped),
        "clashes": serialized_clashes,
        "violations": violations,
        "verified": verified,
        "colors": colors,
        "day_slots": day_slots,
        "date_options": date_options,
        "session_options": session_options,
        "room_allocations": list(alloc.get("room_blocks") or []),
        "allocations_by_course": by_course_alloc,
        "rooms_used": int(alloc.get("rooms_used") or 0),
        "course_sections": course_sections,
    }


def _room_schedule_rows(
    timetable: list[Any],
    assignments: list[Any],
    inputs: Optional[ExamInputs] = None,
) -> list[dict[str, Any]]:
    end_by_exam = {(e.date, e.start, e.course_code): format_time(e.end) for e in timetable}
    end_by_day_course = {(e.date, e.course_code): format_time(e.end) for e in timetable}
    building_names = (
        {str(b.building_id): str(b.name).strip() for b in inputs.buildings}
        if inputs is not None
        else {}
    )
    room_floors = (
        {(str(r.building_id), str(r.room_id)): int(r.floor) for r in inputs.rooms}
        if inputs is not None
        else {}
    )
    course_meta: dict[str, tuple[str, str]] = {}
    for e in timetable:
        sec = str(getattr(e, "section", "") or "").strip()
        teacher = str(getattr(e, "teacher_name", "") or "").strip()
        if sec or teacher or e.course_code not in course_meta:
            course_meta[str(e.course_code)] = (sec, teacher)
    if inputs is not None:
        for c in inputs.courses:
            prev_sec, prev_teacher = course_meta.get(str(c.course_code), ("", ""))
            course_meta[str(c.course_code)] = (
                str(getattr(c, "section", "") or "").strip() or prev_sec,
                str(getattr(c, "teacher_name", "") or "").strip() or prev_teacher,
            )

    grouped: dict[tuple[Any, str, str, str, str], list[Any]] = {}
    for seat in assignments:
        key = (seat.date, format_time(seat.start), seat.building_id, seat.room_id, seat.course_code)
        grouped.setdefault(key, []).append(seat)

    def _nat(val: Any) -> list[tuple[int, Any]]:
        parts = re.split(r"(\d+)", str(val).strip())
        return [(0, int(p)) if p.isdigit() else (1, p.casefold()) for p in parts]

    rows = []
    sorted_items = sorted(
        grouped.items(),
        key=lambda item: (
            item[0][0],
            item[0][1],
            _nat(item[0][2]),
            room_floors.get((str(item[0][2]), str(item[0][3])), 0),
            _nat(item[0][3]),
            _nat(item[0][4]),
        ),
    )
    for (day, start_s, b_id, r_id, course), seats in sorted_items:
        rows_used = ", ".join(str(r) for r in sorted({s.row for s in seats}))
        end_s = end_by_exam.get(
            (day, seats[0].start, course),
            end_by_day_course.get((day, course), start_s),
        )
        b_name = building_names.get(str(b_id), "")
        b_display = f"{b_id} — {b_name}" if b_name else str(b_id)
        fl = room_floors.get((str(b_id), str(r_id)))
        sec, teacher = course_meta.get(str(course), ("", ""))
        rows.append(
            {
                "date": day.isoformat(),
                "start": start_s,
                "end": end_s,
                "building_id": b_id,
                "building_name": b_name,
                "building_display": b_display,
                "floor": int(fl) if fl is not None else 0,
                "room_id": r_id,
                "room_label": f"{b_id}-{r_id}",
                "course_code": course,
                "section": sec,
                "teacher_name": teacher,
                "students_seated": len(seats),
                "rows_used": rows_used,
            }
        )
    return rows


def _evaluate_seating_state(
    inputs: ExamInputs,
    timetable: list[Any],
    assignments: list[Any],
    gap: int,
    max_courses_per_room: int,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> dict[str, Any]:
    violations = jobs.verify_seating_assignments(
        inputs,
        timetable,
        assignments,
        gap=int(gap),
        max_courses_per_room=int(max_courses_per_room),
        col_gap=int(col_gap),
        seating_layout=seating_layout,
    )
    verified = not violations
    sessions_count = len({(e.date, e.start) for e in timetable})
    rooms_used = len({(s.building_id, s.room_id) for s in assignments})
    total_seats = sum(r.rows * r.columns for r in inputs.rooms)
    util_pct = (
        (len(assignments) / (total_seats * max(1, sessions_count)) * 100.0)
        if total_seats
        else 0.0
    )
    students_seated = len({s.roll_no for s in assignments})

    sorted_assignments = sorted(
        assignments,
        key=lambda s: (_natural_roll_key(s.roll_no), s.date, s.start, s.course_code),
    )
    end_by_exam = {(e.date, e.start, e.course_code): format_time(e.end) for e in timetable}
    end_by_day_course = {(e.date, e.course_code): format_time(e.end) for e in timetable}
    course_sections = {
        str(c.course_code): str(getattr(c, "section", "") or "").strip()
        for c in inputs.courses
    }
    course_teachers = {
        str(c.course_code): str(getattr(c, "teacher_name", "") or "").strip()
        for c in inputs.courses
    }
    student_rows = [
        {
            "roll_no": str(s.roll_no),
            "name": str(s.name),
            "course_code": str(s.course_code),
            "section": course_sections.get(str(s.course_code), ""),
            "teacher_name": course_teachers.get(str(s.course_code), ""),
            "date": s.date.isoformat(),
            "start": format_time(s.start),
            "end": end_by_exam.get(
                (s.date, s.start, s.course_code),
                end_by_day_course.get((s.date, s.course_code), format_time(s.start)),
            ),
            "building_id": str(s.building_id),
            "room_id": str(s.room_id),
            "room_label": f"{s.building_id}-{s.room_id}",
            "row": int(s.row),
            "column": int(s.column),
        }
        for s in sorted_assignments
    ]

    building_names = {
        b.building_id: (b.name or b.building_id) for b in inputs.buildings
    }
    buildings_summary = [
        {
            "building_id": b.building_id,
            "name": b.name,
            "floors": int(b.floors),
        }
        for b in sorted(inputs.buildings, key=lambda bld: bld.building_id.casefold())
    ]

    room_options = [
        {
            "label": f"{r.building_id}-{r.room_id}",
            "building_id": r.building_id,
            "building_name": building_names.get(r.building_id, r.building_id),
            "room_id": r.room_id,
            "floor": int(r.floor),
            "rows": int(r.rows),
            "columns": int(r.columns),
        }
        for r in sorted(
            inputs.rooms,
            key=lambda rm: (rm.building_id.casefold(), rm.floor, rm.room_id.casefold()),
        )
    ]

    colors = theme.course_color_map(s.course_code for s in assignments)
    return {
        "verified": verified,
        "violations": violations,
        "stats": {
            "sessions_count": sessions_count,
            "rooms_used": rooms_used,
            "util_pct": round(util_pct, 1),
            "students_seated": students_seated,
        },
        "colors": colors,
        "room_schedule": _room_schedule_rows(timetable, sorted_assignments, inputs=inputs),
        "student_seats": student_rows,
        "assignments": jobs.serialize_seating(sorted_assignments),
        "buildings": buildings_summary,
        "room_options": room_options,
        "blocked": [dict(vars(b)) for b in inputs.blocked],
        "course_sections": course_sections,
    }


async def _read_upload_bytes(upload: UploadFile, max_bytes: int) -> bytes:
    raw = await upload.read()
    if len(raw) > max_bytes:
        raise ValueError(
            f"File '{upload.filename}' exceeds maximum allowed size ({max_bytes // (1024 * 1024)} MB)."
        )
    return raw


def _parse_attendance_filename(name: str) -> Optional[str]:
    lower = name.lower()
    if lower.startswith("attendance_") and lower.endswith(".csv") and len(name) > 15:
        return name[len("attendance_") : -len(".csv")].strip().upper()
    return None


def _session_id_from_request(request: Request) -> Optional[str]:
    return sanitize_session_id(request.headers.get("X-Session-Id"))


def _today_in_tz(cfg: AppConfig) -> str:
    return datetime.now(ZoneInfo(cfg.timezone)).date().isoformat()


def create_app(
    config: Optional[AppConfig] = None,
    services: Optional[dict[str, Any]] = None,
    start_worker: bool = True,
) -> Starlette:
    """Create the Starlette ASGI app serving the REST API and HTML/CSS/JS frontend."""
    svc = services or jobs.ensure_local_services(config=config, start_worker=start_worker)
    cfg: AppConfig = svc["config"]
    max_bytes = int(cfg.max_upload_mb) * 1024 * 1024
    cloud_db_url = str(getattr(cfg, "cloud_db_url", "") or "").strip()
    if cfg.mode == "cloud" and cloud_db_url:
        session_store = WebSessionStore(db_url=cloud_db_url)
    else:
        session_store = WebSessionStore(cfg.db_path)
    public_demo = is_public_demo_mode()

    def _load_stored_run(
        request: Request,
        run_id_raw: Any,
        expected_tool: str,
    ) -> tuple[
        Optional[dict[str, Any]],
        Optional[dict[str, Any]],
        Optional[dict[str, Any]],
        Optional[JSONResponse],
    ]:
        rid = str(run_id_raw or "").strip()
        if not rid:
            return None, None, None, None
        if public_demo and not session_store.owns_run(rid, _session_id_from_request(request)):
            return (
                None,
                None,
                None,
                JSONResponse({"error": "Run not found in your browser session."}, status_code=404),
            )
        job = jobs.get_run_job_payload(rid, services=svc)
        if job is None:
            return None, None, None, JSONResponse({"error": "Run not found."}, status_code=404)
        if str(job.get("tool") or "") != expected_tool:
            return (
                None,
                None,
                None,
                JSONResponse({"error": f"Run {rid} is not a {expected_tool} run."}, status_code=400),
            )
        payload = job.get("payload") or {}
        snap = jobs.get_run_plan_snapshot(rid, services=svc)
        return job, payload, snap, None

    @asynccontextmanager
    async def lifespan(_app: Starlette):
        # Ensure worker is running when launched via ASGI server
        jobs.ensure_local_services(config=cfg, start_worker=start_worker)
        yield

    # ------------------------------------------------------------------
    # Core / Bootstrap / Status / Templates / Sample
    # ------------------------------------------------------------------

    async def api_health(_request: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "mode": cfg.mode})

    async def api_bootstrap(_request: Request) -> JSONResponse:
        status = jobs.get_system_status(services=svc)
        return JSONResponse(
            {
                "public_demo": public_demo,
                "max_upload_mb": cfg.max_upload_mb,
                "timezone": cfg.timezone,
                "today": _today_in_tz(cfg),
                "status": status,
                "theme": {
                    "theme": theme.THEME,
                    "light": theme.LIGHT_PALETTE,
                    "dark": theme.DARK_PALETTE,
                    "okabe_ito": list(theme.OKABE_ITO),
                    "hero_svg": theme.hero_svg(),
                    "empty_state_svg": theme.empty_state_svg(),
                },
                "guide": {
                    "app_name": user_guide.APP_NAME,
                    "tagline": user_guide.TAGLINE,
                    "how_it_works": user_guide.HOW_IT_WORKS,
                    "how_it_works_steps": user_guide.HOW_IT_WORKS_STEPS,
                    "quick_start": user_guide.QUICK_START,
                    "seating_excel_sheets": user_guide.SEATING_EXCEL_SHEETS,
                    "glossary": user_guide.GLOSSARY,
                    "rule_codes": user_guide.RULE_CODES,
                    "timetable_steps": user_guide.TIMETABLE_STEPS,
                    "seating_steps": user_guide.SEATING_STEPS,
                    "help": user_guide.HELP,
                    "empty_state_hint": user_guide.EMPTY_STATE_HINT,
                    "looks_good": user_guide.LOOKS_GOOD,
                    "outcome_help": user_guide.OUTCOME_HELP,
                    "not_verified_note": user_guide.NOT_VERIFIED_NOTE,
                    "clash_help": user_guide.CLASH_HELP,
                    "no_valid_slot": user_guide.NO_VALID_SLOT,
                    "skip_option": user_guide.SKIP_OPTION,
                    "badge_help": user_guide.BADGE_HELP,
                    "home_tool_cards": user_guide.HOME_TOOL_CARDS,
                    "msg": user_guide.MSG,
                },
            }
        )

    async def api_status(_request: Request) -> JSONResponse:
        return JSONResponse(jobs.get_system_status(services=svc))

    async def api_sample(_request: Request) -> JSONResponse:
        inputs, raw_settings = jobs.load_sample_data()
        settings = dataclasses.replace(raw_settings, gap=0, col_gap=1)
        readiness = jobs.check_timetable_readiness(inputs, settings, services=svc)
        sample_timetable = _get_cached_sample_timetable(inputs, settings)
        longest = jobs.longest_duration(inputs.courses)
        times = jobs.session_times(
            settings.day_start, settings.day_end, longest, int(settings.wait_minutes)
        )
        per_day = jobs.sessions_per_day(
            settings.day_start, settings.day_end, longest, int(settings.wait_minutes)
        )
        return JSONResponse(
            {
                "inputs": jobs.serialize_inputs(inputs),
                "settings": jobs.serialize_settings(settings),
                "readiness": readiness,
                "sample_timetable": sample_timetable,
                "session_preview": {
                    "longest": int(longest),
                    "wait_minutes": int(settings.wait_minutes),
                    "per_day": int(per_day),
                    "sessions": [
                        {"session": idx + 1, "start": format_time(s), "end": format_time(e)}
                        for idx, (s, e) in enumerate(times)
                    ],
                },
                "summary": {
                    "students": len(inputs.students),
                    "courses": len(inputs.courses),
                    "rooms": len(inputs.rooms),
                    "buildings": len(inputs.buildings),
                    "dates": len(settings.dates),
                },
            }
        )

    async def api_template(request: Request) -> Response:
        name = request.path_params["name"]
        template_key = ALLOWED_TEMPLATE_NAMES.get(name)
        if not template_key:
            return JSONResponse({"error": "Unknown template name."}, status_code=404)
        templates = jobs.get_csv_templates()
        raw = templates[template_key]
        out_name = template_key.replace("<course_code>", "C001")
        return Response(
            content=raw,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{out_name}"'},
        )

    # ------------------------------------------------------------------
    # Timetable Scheduler routes
    # ------------------------------------------------------------------

    async def api_tt_session_preview(request: Request) -> JSONResponse:
        body = await request.json()
        day_start = jobs.deserialize_settings(
            {
                "dates": [],
                "day_start": body["day_start"],
                "day_end": body["day_end"],
                "wait_minutes": int(body.get("wait_minutes", 15)),
            }
        )
        courses = [
            Course(str(c["course_code"]).strip().upper(), int(c["duration_minutes"]))
            for c in body.get("courses", [])
            if str(c.get("course_code", "")).strip() and int(c.get("duration_minutes", 0) or 0) > 0
        ]
        if not courses:
            return JSONResponse({"longest": 0, "per_day": 0, "sessions": []})
        longest = jobs.longest_duration(courses)
        times = jobs.session_times(
            day_start.day_start, day_start.day_end, longest, int(day_start.wait_minutes)
        )
        per_day = jobs.sessions_per_day(
            day_start.day_start, day_start.day_end, longest, int(day_start.wait_minutes)
        )
        return JSONResponse(
            {
                "longest": int(longest),
                "wait_minutes": int(day_start.wait_minutes),
                "per_day": int(per_day),
                "sessions": [
                    {"session": idx + 1, "start": format_time(s), "end": format_time(e)}
                    for idx, (s, e) in enumerate(times)
                ],
            }
        )

    async def api_tt_validate_courses(request: Request) -> JSONResponse:
        content_type = request.headers.get("content-type", "")
        if "multipart/form-data" in content_type:
            form = await request.form()
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                return JSONResponse({"valid": False, "errors": [{"file": "courses.csv", "row": "", "column": "", "message": "No file uploaded.", "fix": "Select courses.csv."}]})
            try:
                raw = await _read_upload_bytes(upload, max_bytes)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=413)
            courses, errors = jobs.validate_courses(
                _NamedBytesIO(raw, upload.filename or "courses.csv"), "courses.csv"
            )
        else:
            body = await request.json()
            df = _courses_to_df(body.get("courses", []))
            courses, errors = jobs.validate_courses_table(df, "courses.csv")

        if errors or not courses:
            return JSONResponse({"valid": False, "errors": errors, "courses": []})

        return JSONResponse(
            {
                "valid": True,
                "errors": [],
                "courses": [dict(vars(c)) for c in courses],
            }
        )

    def _run_tt_validation_from_frames(
        cleaned_tables: dict[str, Any],
        courses_list: list[dict[str, Any]],
        name_errors: list[dict[str, Any]],
    ) -> dict[str, Any]:
        att_dfs = cleaned_tables.get("attendance") or {}
        files_bundle = {
            "buildings": cleaned_tables.get("buildings"),
            "rooms": cleaned_tables.get("rooms"),
            "blocked": cleaned_tables.get("blocked")
            if cleaned_tables.get("blocked") is not None
            else _empty_blocked_df(),
            "courses": _courses_to_df(courses_list),
            "students": cleaned_tables.get("students"),
            "attendance": att_dfs,
        }
        new_inputs, errors = jobs.validate_all_inputs(files_bundle)
        all_errors = list(name_errors) + list(errors)
        if all_errors or new_inputs is None:
            return {"valid": False, "errors": all_errors, "inputs": None}
        return {
            "valid": True,
            "errors": [],
            "inputs": jobs.serialize_inputs(new_inputs),
            "summary": {
                "students": len(new_inputs.students),
                "courses": len(new_inputs.courses),
                "rooms": len(new_inputs.rooms),
                "buildings": len(new_inputs.buildings),
            },
        }

    async def api_tt_upload_data(request: Request) -> JSONResponse:
        form = await request.form()
        courses_raw = form.get("courses_json")
        courses_list = json.loads(str(courses_raw)) if courses_raw else []
        existing_raw = form.get("existing_inputs_json")
        existing_dfs = (
            _inputs_to_dataframes(jobs.deserialize_inputs(json.loads(str(existing_raw))))
            if existing_raw
            else {}
        )

        read_errors: list[dict[str, Any]] = []
        raw_tables: dict[str, Any] = {}

        for field_name, table_key, csv_name in (
            ("students", "students", "students.csv"),
            ("buildings", "buildings", "buildings.csv"),
            ("rooms", "rooms", "rooms.csv"),
            ("blocked", "blocked", "blocked.csv"),
        ):
            item = form.get(field_name)
            if isinstance(item, UploadFile) and item.filename:
                try:
                    raw = await _read_upload_bytes(item, max_bytes)
                except ValueError as exc:
                    return JSONResponse({"error": str(exc)}, status_code=413)
                df, err = jobs.read_csv_raw(_NamedBytesIO(raw, csv_name), csv_name)
                if err:
                    read_errors.append(
                        {"file": csv_name, "row": "", "column": "", "message": err, "fix": "Save as UTF-8 CSV."}
                    )
                elif df is not None:
                    raw_tables[table_key] = df
            elif table_key in existing_dfs:
                raw_tables[table_key] = existing_dfs[table_key]

        name_errors: list[dict[str, Any]] = []
        att_tables: dict[str, pd.DataFrame] = {}
        uploaded_att = [v for v in form.getlist("attendance") if isinstance(v, UploadFile) and v.filename]
        if uploaded_att:
            for item in uploaded_att:
                fname = item.filename or ""
                code = _parse_attendance_filename(fname)
                if not code:
                    name_errors.append(
                        {
                            "file": fname,
                            "row": "",
                            "column": "",
                            "message": "The file name does not match attendance_<course_code>.csv.",
                            "fix": "Rename it, for example attendance_C001.csv.",
                        }
                    )
                    continue
                try:
                    raw = await _read_upload_bytes(item, max_bytes)
                except ValueError as exc:
                    return JSONResponse({"error": str(exc)}, status_code=413)
                df, err = jobs.read_csv_raw(_NamedBytesIO(raw, fname), fname)
                if err:
                    read_errors.append(
                        {"file": fname, "row": "", "column": "", "message": err, "fix": "Save as UTF-8 CSV."}
                    )
                elif df is not None:
                    att_tables[code] = df
        elif "attendance" in existing_dfs:
            att_tables = dict(existing_dfs["attendance"])

        if att_tables:
            raw_tables["attendance"] = att_tables

        if read_errors:
            return JSONResponse({"valid": False, "errors": read_errors})

        cleaned_tables, changes = jobs.clean_all_inputs(raw_tables)
        if changes:
            serialized_tables: dict[str, Any] = {}
            for k in ("buildings", "rooms", "blocked", "students"):
                if k in cleaned_tables and cleaned_tables[k] is not None:
                    serialized_tables[k] = _df_to_payload(cleaned_tables[k])
            serialized_tables["attendance"] = {
                code: _df_to_payload(df)
                for code, df in (cleaned_tables.get("attendance") or {}).items()
            }
            return JSONResponse(
                {
                    "valid": False,
                    "needs_clean_confirm": True,
                    "changes": changes,
                    "cleaned_tables": serialized_tables,
                    "name_errors": name_errors,
                }
            )

        return JSONResponse(_run_tt_validation_from_frames(cleaned_tables, courses_list, name_errors))

    async def api_tt_confirm_cleaned(request: Request) -> JSONResponse:
        body = await request.json()
        raw_ct = body.get("cleaned_tables") or {}
        cleaned_tables: dict[str, Any] = {}
        for k in ("buildings", "rooms", "blocked", "students"):
            if k in raw_ct and raw_ct[k] is not None:
                cleaned_tables[k] = _payload_to_df(raw_ct[k])
        cleaned_tables["attendance"] = {
            code: _payload_to_df(tbl)
            for code, tbl in (raw_ct.get("attendance") or {}).items()
        }
        return JSONResponse(
            _run_tt_validation_from_frames(
                cleaned_tables,
                body.get("courses", []),
                body.get("name_errors", []),
            )
        )

    async def api_tt_readiness(request: Request) -> JSONResponse:
        body = await request.json()
        inputs = jobs.deserialize_inputs(body["inputs"])
        settings, err = _parse_web_settings(body["settings"])
        if err is not None:
            return err
        time_limit, tl_err = _parse_time_limit(
            body.get("time_limit_seconds", 60.0),
            cap_seconds=float(cfg.job_timeout_seconds),
        )
        if tl_err is not None or time_limit is None:
            return tl_err or JSONResponse({"error": "Invalid time limit."}, status_code=400)
        items = jobs.check_timetable_readiness(inputs, settings, services=svc)
        rec_code, rec_reason = jobs.recommend_timetable_method(inputs, settings, time_limit)
        return JSONResponse(
            {
                "items": items,
                "recommendation": {
                    "method": rec_code,
                    "method_name": jobs.human_method_name(rec_code),
                    "reason": rec_reason,
                },
            }
        )

    async def api_tt_check_upload(request: Request) -> JSONResponse:
        form = await request.form()
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return JSONResponse(
                {"valid": False, "errors": [{"file": "timetable", "row": "", "column": "", "message": user_guide.MSG["tt_upload_first"], "fix": "Select a .csv or .xlsx timetable file."}]}
            )
        try:
            raw = await _read_upload_bytes(upload, max_bytes)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=413)

        inputs = jobs.deserialize_inputs(json.loads(str(form["inputs_json"])))
        settings, err = _parse_web_settings(json.loads(str(form["settings_json"])))
        if err is not None:
            return err
        codes = [c.course_code for c in inputs.courses]
        entries, errors = jobs.validate_timetable_upload(
            _NamedBytesIO(raw, upload.filename), upload.filename, codes
        )
        if errors or entries is None:
            return JSONResponse({"valid": False, "errors": errors})

        filled = _fill_uploaded_entries(entries, inputs, settings)
        evaluated = _evaluate_timetable_state(inputs, settings, filled, [])
        return JSONResponse(
            {
                "valid": True,
                "errors": [],
                "method": user_guide.MSG["tt_check_method"],
                "method_name": user_guide.MSG["tt_check_method"],
                "duration_seconds": 0.0,
                "worker_id": "in-process-check",
                "check_count": len(evaluated["clashes"]),
                "fixed_count": 0,
                **evaluated,
            }
        )

    async def api_tt_submit(request: Request) -> JSONResponse:
        body = await request.json()
        inputs = jobs.deserialize_inputs(body["inputs"])
        settings, err = _parse_web_settings(body["settings"])
        if err is not None:
            return err
        time_limit, tl_err = _parse_time_limit(
            body.get("time_limit_seconds", 60.0),
            cap_seconds=float(cfg.job_timeout_seconds),
        )
        if tl_err is not None or time_limit is None:
            return tl_err or JSONResponse({"error": "Invalid time limit."}, status_code=400)
        method = str(body.get("method", "auto"))
        seed = int(body.get("seed", 42))
        run_id = jobs.submit_timetable_job(
            inputs=inputs,
            settings=settings,
            method=method,
            time_limit_seconds=time_limit,
            seed=seed,
            services=svc,
        )
        session_store.bind_run(run_id, _session_id_from_request(request))
        return JSONResponse({"run_id": run_id, "job": jobs.get_job(run_id, services=svc)})

    async def api_tt_evaluate(request: Request) -> JSONResponse:
        body = await request.json()
        run_id = str(body.get("run_id") or "").strip() or None
        _job, stored_payload, snap, load_err = _load_stored_run(request, run_id, "timetable")
        if load_err is not None:
            return load_err

        raw_inputs = (
            body["inputs"]
            if body.get("inputs") is not None
            else (stored_payload.get("inputs") if stored_payload else None)
        )
        raw_settings = (
            body["settings"]
            if body.get("settings") is not None
            else (stored_payload.get("settings") if stored_payload else None)
        )
        raw_timetable = (
            body["timetable"]
            if body.get("timetable") is not None
            else (snap.get("plan") if snap else None)
        )
        if raw_inputs is None or raw_settings is None or raw_timetable is None:
            return JSONResponse(
                {"error": "Missing inputs, settings, or timetable for evaluation."},
                status_code=400,
            )

        inputs = jobs.deserialize_inputs(raw_inputs)
        settings, err = _parse_web_settings(raw_settings, allow_zero_col_gap=bool(run_id))
        if err is not None:
            return err
        timetable = jobs.deserialize_timetable(raw_timetable)
        skipped = [str(c) for c in body.get("skipped", [])]
        cached_allocs = (
            snap.get("allocations")
            if snap
            and body.get("timetable") is None
            and body.get("settings") is None
            and not skipped
            else None
        )
        return JSONResponse(
            _evaluate_timetable_state(
                inputs, settings, timetable, skipped, allocations=cached_allocs
            )
        )

    async def api_tt_move(request: Request) -> JSONResponse:
        body = await request.json()
        run_id = str(body.get("run_id") or "").strip() or None
        _job, stored_payload, snap, load_err = _load_stored_run(request, run_id, "timetable")
        if load_err is not None:
            return load_err

        raw_inputs = (
            body["inputs"]
            if body.get("inputs") is not None
            else (stored_payload.get("inputs") if stored_payload else None)
        )
        raw_settings = (
            body["settings"]
            if body.get("settings") is not None
            else (stored_payload.get("settings") if stored_payload else None)
        )
        raw_timetable = (
            body["timetable"]
            if body.get("timetable") is not None
            else (snap.get("plan") if snap else None)
        )
        if raw_inputs is None or raw_settings is None or raw_timetable is None:
            return JSONResponse(
                {"error": "Missing inputs, settings, or timetable for move."},
                status_code=400,
            )

        inputs = jobs.deserialize_inputs(raw_inputs)
        settings, err = _parse_web_settings(raw_settings, allow_zero_col_gap=bool(run_id))
        if err is not None:
            return err
        timetable = jobs.deserialize_timetable(raw_timetable)
        skipped = [str(c) for c in body.get("skipped", [])]
        course_code = str(body["course_code"])
        raw_choice = body["choice"]

        if raw_choice == "skip":
            choice: Any = "skip"
        else:
            choice = (date.fromisoformat(str(raw_choice["date"])), int(raw_choice["session_index"]))

        try:
            updated_tt, updated_skipped = jobs.apply_clash_choice(
                inputs, settings, timetable, skipped, course_code, choice
            )
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        evaluated = _evaluate_timetable_state(inputs, settings, updated_tt, updated_skipped)
        return JSONResponse(evaluated)

    async def api_tt_export(request: Request) -> Response:
        fmt = request.path_params["fmt"]
        body = await request.json()
        run_id = str(body.get("run_id") or "").strip() or None
        job, stored_payload, snap, load_err = _load_stored_run(request, run_id, "timetable")
        if load_err is not None:
            return load_err

        raw_inputs = (
            body["inputs"]
            if body.get("inputs") is not None
            else (stored_payload.get("inputs") if stored_payload else None)
        )
        raw_settings = (
            body["settings"]
            if body.get("settings") is not None
            else (stored_payload.get("settings") if stored_payload else None)
        )
        raw_timetable = (
            body["timetable"]
            if body.get("timetable") is not None
            else (snap.get("plan") if snap else None)
        )
        if raw_inputs is None or raw_settings is None or raw_timetable is None:
            return JSONResponse(
                {"error": "Missing inputs, settings, or timetable for export."},
                status_code=400,
            )

        inputs = jobs.deserialize_inputs(raw_inputs)
        settings, err = _parse_web_settings(raw_settings, allow_zero_col_gap=bool(run_id))
        if err is not None:
            return err
        timetable = jobs.deserialize_timetable(raw_timetable)
        skipped = [str(c) for c in body.get("skipped", [])]
        method = str(
            body["method"]
            if body.get("method") is not None
            else (job.get("method") if job else "mrv_fc")
        )
        duration_seconds = float(
            body["duration_seconds"]
            if body.get("duration_seconds") is not None
            else (job.get("duration_seconds") or 0.0 if job else 0.0)
        )

        clashes = jobs.find_timetable_clashes(inputs, settings, timetable, skipped)
        violations = (
            [] if clashes else jobs.verify_timetable_entries(inputs, settings, timetable, skipped)
        )
        if clashes or violations:
            return JSONResponse(
                {"error": "Timetable is not verified; exports are disabled until all clashes are fixed."},
                status_code=400,
            )

        run_date = _today_in_tz(cfg)
        if (
            snap
            and body.get("timetable") is None
            and body.get("settings") is None
            and not skipped
            and isinstance(snap.get("allocations"), dict)
            and "by_course" in snap["allocations"]
        ):
            allocations = snap["allocations"]
        else:
            allocations = jobs.compute_timetable_room_allocations(inputs, settings, timetable)
        if fmt == "schedule_xlsx":
            data = jobs.export_timetable_schedule_xlsx(
                timetable, skipped, inputs=inputs, allocations=allocations
            )
            fname = f"timetable_schedule_{run_date}.xlsx"
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif fmt == "xlsx":
            data = jobs.export_timetable_xlsx(timetable, skipped, inputs=inputs)
            fname = f"timetable_{run_date}.xlsx"
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif fmt == "pdf":
            data = jobs.export_timetable_pdf(
                timetable,
                skipped,
                method=jobs.human_method_name(method),
                duration_seconds=duration_seconds,
                inputs=inputs,
                allocations=allocations,
            )
            fname = f"timetable_{run_date}.pdf"
            mime = "application/pdf"
        elif fmt == "csv":
            data = jobs.export_timetable_csv(timetable)
            fname = f"timetable_{run_date}.csv"
            mime = "text/csv; charset=utf-8"
        else:
            return JSONResponse({"error": f"Unknown export format: {fmt}"}, status_code=404)

        return Response(
            content=data,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    # ------------------------------------------------------------------
    # Seating Arrangement routes
    # ------------------------------------------------------------------

    async def api_se_validate_timetable(request: Request) -> JSONResponse:
        form = await request.form()
        upload = form.get("file")
        if not isinstance(upload, UploadFile) or not upload.filename:
            return JSONResponse(
                {"valid": False, "errors": [{"file": "timetable", "row": "", "column": "", "message": user_guide.MSG["se_upload_first"], "fix": "Select a .csv or .xlsx timetable file."}]}
            )
        try:
            raw = await _read_upload_bytes(upload, max_bytes)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=413)

        entries, errors = jobs.validate_timetable_upload(
            _NamedBytesIO(raw, upload.filename), upload.filename, None
        )
        if errors or entries is None:
            return JSONResponse({"valid": False, "errors": errors})

        return JSONResponse(
            {
                "valid": True,
                "errors": [],
                "timetable": jobs.serialize_timetable(entries),
            }
        )

    def _validate_campus_tables(cleaned_tables: dict[str, Any]) -> dict[str, Any]:
        campus, errors = jobs.validate_campus(
            cleaned_tables.get("buildings"),
            cleaned_tables.get("rooms"),
            cleaned_tables.get("blocked")
            if cleaned_tables.get("blocked") is not None
            else _empty_blocked_df(),
        )
        if errors or campus is None:
            return {"valid": False, "errors": errors, "campus": None}
        return {
            "valid": True,
            "errors": [],
            "campus": _serialize_campus(campus),
            "summary": {
                "buildings": len(campus["buildings"]),
                "rooms": len(campus["rooms"]),
                "blocked": len(campus["blocked"]),
            },
        }

    async def api_se_upload_campus(request: Request) -> JSONResponse:
        form = await request.form()
        read_errors: list[dict[str, Any]] = []
        raw_tables: dict[str, Any] = {}
        missing_errs: list[dict[str, Any]] = []

        for field_name, table_key, csv_name, required in (
            ("buildings", "buildings", "buildings.csv", True),
            ("rooms", "rooms", "rooms.csv", True),
            ("blocked", "blocked", "blocked.csv", False),
        ):
            item = form.get(field_name)
            if isinstance(item, UploadFile) and item.filename:
                try:
                    raw = await _read_upload_bytes(item, max_bytes)
                except ValueError as exc:
                    return JSONResponse({"error": str(exc)}, status_code=413)
                df, err = jobs.read_csv_raw(_NamedBytesIO(raw, csv_name), csv_name)
                if err:
                    read_errors.append(
                        {"file": csv_name, "row": "", "column": "", "message": err, "fix": "Save as UTF-8 CSV."}
                    )
                elif df is not None:
                    raw_tables[table_key] = df
            elif required:
                missing_errs.append(
                    {
                        "file": csv_name,
                        "row": "",
                        "column": "",
                        "message": user_guide.MSG["file_missing"],
                        "fix": user_guide.MSG["upload_file_fix"] % csv_name,
                    }
                )

        if missing_errs:
            return JSONResponse({"valid": False, "errors": missing_errs})
        if read_errors:
            return JSONResponse({"valid": False, "errors": read_errors})

        cleaned_tables, changes = jobs.clean_all_inputs(raw_tables)
        if changes:
            serialized = {
                k: _df_to_payload(cleaned_tables[k])
                for k in ("buildings", "rooms", "blocked")
                if k in cleaned_tables and cleaned_tables[k] is not None
            }
            return JSONResponse(
                {
                    "valid": False,
                    "needs_clean_confirm": True,
                    "changes": changes,
                    "cleaned_tables": serialized,
                }
            )
        return JSONResponse(_validate_campus_tables(cleaned_tables))

    async def api_se_confirm_campus(request: Request) -> JSONResponse:
        body = await request.json()
        raw_ct = body.get("cleaned_tables") or {}
        cleaned_tables = {
            k: _payload_to_df(raw_ct[k])
            for k in ("buildings", "rooms", "blocked")
            if k in raw_ct and raw_ct[k] is not None
        }
        return JSONResponse(_validate_campus_tables(cleaned_tables))

    def _validate_people_tables(
        cleaned_tables: dict[str, Any],
        course_codes: list[str],
        name_errors: list[dict[str, Any]],
    ) -> dict[str, Any]:
        att_dfs = cleaned_tables.get("attendance") or {}
        people, errors = jobs.validate_students_and_attendance(
            cleaned_tables.get("students"), att_dfs, course_codes
        )
        all_errors = list(name_errors) + list(errors)
        if all_errors or people is None:
            return {"valid": False, "errors": all_errors, "people": None}
        return {
            "valid": True,
            "errors": [],
            "people": _serialize_people(people),
            "summary": {"students": len(people["students"])},
        }

    async def api_se_upload_students(request: Request) -> JSONResponse:
        form = await request.form()
        course_codes = json.loads(str(form.get("course_codes_json") or "[]"))
        s_file = form.get("students")
        if not isinstance(s_file, UploadFile) or not s_file.filename:
            return JSONResponse(
                {
                    "valid": False,
                    "errors": [
                        {
                            "file": "students.csv",
                            "row": "",
                            "column": "",
                            "message": user_guide.MSG["file_missing"],
                            "fix": user_guide.MSG["upload_file_fix"] % "students.csv",
                        }
                    ],
                }
            )

        raw_tables: dict[str, Any] = {}
        read_errors: list[dict[str, Any]] = []
        try:
            s_raw = await _read_upload_bytes(s_file, max_bytes)
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=413)
        s_df, s_err = jobs.read_csv_raw(_NamedBytesIO(s_raw, "students.csv"), "students.csv")
        if s_err:
            read_errors.append(
                {"file": "students.csv", "row": "", "column": "", "message": s_err, "fix": "Save as UTF-8 CSV."}
            )
        elif s_df is not None:
            raw_tables["students"] = s_df

        name_errors: list[dict[str, Any]] = []
        att_tables: dict[str, pd.DataFrame] = {}
        for item in form.getlist("attendance"):
            if not isinstance(item, UploadFile) or not item.filename:
                continue
            fname = item.filename
            code = _parse_attendance_filename(fname)
            if not code:
                name_errors.append(
                    {
                        "file": fname,
                        "row": "",
                        "column": "",
                        "message": "The file name does not match attendance_<course_code>.csv.",
                        "fix": "Rename it, for example attendance_C001.csv.",
                    }
                )
                continue
            try:
                raw = await _read_upload_bytes(item, max_bytes)
            except ValueError as exc:
                return JSONResponse({"error": str(exc)}, status_code=413)
            df, err = jobs.read_csv_raw(_NamedBytesIO(raw, fname), fname)
            if err:
                read_errors.append(
                    {"file": fname, "row": "", "column": "", "message": err, "fix": "Save as UTF-8 CSV."}
                )
            elif df is not None:
                att_tables[code] = df
        raw_tables["attendance"] = att_tables

        if read_errors:
            return JSONResponse({"valid": False, "errors": read_errors})

        cleaned_tables, changes = jobs.clean_all_inputs(raw_tables)
        if changes:
            serialized = {
                "students": _df_to_payload(cleaned_tables["students"]),
                "attendance": {
                    code: _df_to_payload(df)
                    for code, df in (cleaned_tables.get("attendance") or {}).items()
                },
            }
            return JSONResponse(
                {
                    "valid": False,
                    "needs_clean_confirm": True,
                    "changes": changes,
                    "cleaned_tables": serialized,
                    "course_codes": course_codes,
                    "name_errors": name_errors,
                }
            )
        return JSONResponse(_validate_people_tables(cleaned_tables, course_codes, name_errors))

    async def api_se_confirm_students(request: Request) -> JSONResponse:
        body = await request.json()
        raw_ct = body.get("cleaned_tables") or {}
        cleaned_tables = {
            "students": _payload_to_df(raw_ct["students"]),
            "attendance": {
                code: _payload_to_df(tbl)
                for code, tbl in (raw_ct.get("attendance") or {}).items()
            },
        }
        return JSONResponse(
            _validate_people_tables(
                cleaned_tables,
                body.get("course_codes", []),
                body.get("name_errors", []),
            )
        )

    async def api_se_readiness(request: Request) -> JSONResponse:
        body = await request.json()
        seating_layout, layout_err = _validate_seating_layout(body.get("seating_layout"))
        if layout_err is not None:
            return layout_err
        default_col_gap = 0 if seating_layout == "column_alternating" else 1
        default_gap = 1 if seating_layout == "column_alternating" else 0
        gap_err = _validate_gaps(
            body.get("gap", default_gap),
            body.get("col_gap", default_col_gap),
            seating_layout=seating_layout,
        )
        if gap_err is not None:
            return gap_err
        time_limit, tl_err = _parse_time_limit(
            body.get("time_limit_seconds", 60.0),
            cap_seconds=float(cfg.job_timeout_seconds),
        )
        if tl_err is not None or time_limit is None:
            return tl_err or JSONResponse({"error": "Invalid time limit."}, status_code=400)
        timetable = jobs.deserialize_timetable(body["timetable"])
        campus = _deserialize_campus(body["campus"])
        people = _deserialize_people(body["people"])
        gap = int(body.get("gap", default_gap))
        col_gap = int(body.get("col_gap", default_col_gap))
        max_c = int(body.get("max_courses_per_room", 2))
        source = str(body.get("source", "upload"))

        inputs, run_tt = _build_seating_inputs(
            timetable, campus, people, courses_meta=body.get("courses")
        )
        items = jobs.check_seating_readiness(
            inputs,
            run_tt,
            gap=gap,
            max_courses_per_room=max_c,
            col_gap=col_gap,
            seating_layout=seating_layout,
        )
        rule_breaks: list[dict[str, Any]] = []
        if source == "upload":
            rule_breaks = jobs.verify_uploaded_seating_timetable(inputs, run_tt)

        rec_code, rec_reason = jobs.recommend_seating_method(
            inputs,
            run_tt,
            gap=gap,
            max_courses_per_room=max_c,
            col_gap=col_gap,
            time_limit_seconds=time_limit,
            seating_layout=seating_layout,
        )
        return JSONResponse(
            {
                "inputs": jobs.serialize_inputs(inputs),
                "run_timetable": jobs.serialize_timetable(run_tt),
                "items": items,
                "rule_breaks": rule_breaks,
                "blocked": bool(rule_breaks),
                "seating_layout": seating_layout,
                "recommendation": {
                    "method": rec_code,
                    "method_name": jobs.human_method_name(rec_code),
                    "reason": rec_reason,
                },
            }
        )

    async def api_se_submit(request: Request) -> JSONResponse:
        body = await request.json()
        seating_layout, layout_err = _validate_seating_layout(body.get("seating_layout"))
        if layout_err is not None:
            return layout_err
        default_col_gap = 0 if seating_layout == "column_alternating" else 1
        default_gap = 1 if seating_layout == "column_alternating" else 0
        gap_err = _validate_gaps(
            body.get("gap", default_gap),
            body.get("col_gap", default_col_gap),
            seating_layout=seating_layout,
        )
        if gap_err is not None:
            return gap_err
        time_limit, tl_err = _parse_time_limit(
            body.get("time_limit_seconds", 60.0),
            cap_seconds=float(cfg.job_timeout_seconds),
        )
        if tl_err is not None or time_limit is None:
            return tl_err or JSONResponse({"error": "Invalid time limit."}, status_code=400)
        inputs = jobs.deserialize_inputs(body["inputs"])
        run_timetable = jobs.deserialize_timetable(body["run_timetable"])
        method = str(body.get("method", "auto"))
        gap = int(body.get("gap", default_gap))
        col_gap = int(body.get("col_gap", default_col_gap))
        max_c = int(body.get("max_courses_per_room", 2))
        seed = int(body.get("seed", 42))

        run_id = jobs.submit_seating_job(
            inputs=inputs,
            timetable=run_timetable,
            method=method,
            gap=gap,
            max_courses_per_room=max_c,
            col_gap=col_gap,
            seating_layout=seating_layout,
            time_limit_seconds=time_limit,
            seed=seed,
            services=svc,
        )
        session_store.bind_run(run_id, _session_id_from_request(request))
        return JSONResponse({"run_id": run_id, "job": jobs.get_job(run_id, services=svc)})

    async def api_se_evaluate(request: Request) -> JSONResponse:
        body = await request.json()
        run_id = str(body.get("run_id") or "").strip() or None
        _job, stored_payload, snap, load_err = _load_stored_run(request, run_id, "seating")
        if load_err is not None:
            return load_err

        raw_layout = (
            body["seating_layout"]
            if body.get("seating_layout") is not None
            else (stored_payload.get("seating_layout", "row_alternating") if stored_payload else "row_alternating")
        )
        seating_layout, layout_err = _validate_seating_layout(raw_layout)
        if layout_err is not None:
            return layout_err

        raw_gap = (
            body["gap"]
            if body.get("gap") is not None
            else (stored_payload.get("gap", 0) if stored_payload else 0)
        )
        raw_col_gap = (
            body["col_gap"]
            if body.get("col_gap") is not None
            else (
                stored_payload.get("col_gap", 0)
                if stored_payload
                else (0 if seating_layout == "column_alternating" else 1)
            )
        )
        gap_err = _validate_gaps(
            raw_gap,
            raw_col_gap,
            allow_zero_col_gap=bool(run_id),
            seating_layout=seating_layout,
        )
        if gap_err is not None:
            return gap_err

        raw_inputs = (
            body["inputs"]
            if body.get("inputs") is not None
            else (stored_payload.get("inputs") if stored_payload else None)
        )
        raw_run_tt = (
            body["run_timetable"]
            if body.get("run_timetable") is not None
            else (
                snap.get("timetable")
                if snap and snap.get("timetable") is not None
                else (stored_payload.get("timetable") if stored_payload else None)
            )
        )
        raw_assignments = (
            body["assignments"]
            if body.get("assignments") is not None
            else (snap.get("plan") if snap else None)
        )
        if raw_inputs is None or raw_run_tt is None or raw_assignments is None:
            return JSONResponse(
                {"error": "Missing inputs, run_timetable, or assignments for evaluation."},
                status_code=400,
            )

        inputs = jobs.deserialize_inputs(raw_inputs)
        run_timetable = jobs.deserialize_timetable(raw_run_tt)
        assignments = jobs.deserialize_seating(raw_assignments)
        gap = int(raw_gap)
        col_gap = int(raw_col_gap)
        max_c = int(
            body["max_courses_per_room"]
            if body.get("max_courses_per_room") is not None
            else (stored_payload.get("max_courses_per_room", 2) if stored_payload else 2)
        )
        return JSONResponse(
            _evaluate_seating_state(
                inputs,
                run_timetable,
                assignments,
                gap,
                max_c,
                col_gap=col_gap,
                seating_layout=seating_layout,
            )
        )

    async def api_se_export(request: Request) -> Response:
        fmt = request.path_params["fmt"]
        body = await request.json()
        run_id = str(body.get("run_id") or "").strip() or None
        job, stored_payload, snap, load_err = _load_stored_run(request, run_id, "seating")
        if load_err is not None:
            return load_err

        raw_layout = (
            body["seating_layout"]
            if body.get("seating_layout") is not None
            else (stored_payload.get("seating_layout", "row_alternating") if stored_payload else "row_alternating")
        )
        seating_layout, layout_err = _validate_seating_layout(raw_layout)
        if layout_err is not None:
            return layout_err

        raw_gap = (
            body["gap"]
            if body.get("gap") is not None
            else (stored_payload.get("gap", 0) if stored_payload else 0)
        )
        raw_col_gap = (
            body["col_gap"]
            if body.get("col_gap") is not None
            else (
                stored_payload.get("col_gap", 0)
                if stored_payload
                else (0 if seating_layout == "column_alternating" else 1)
            )
        )
        gap_err = _validate_gaps(
            raw_gap,
            raw_col_gap,
            allow_zero_col_gap=bool(run_id),
            seating_layout=seating_layout,
        )
        if gap_err is not None:
            return gap_err

        raw_inputs = (
            body["inputs"]
            if body.get("inputs") is not None
            else (stored_payload.get("inputs") if stored_payload else None)
        )
        raw_run_tt = (
            body["run_timetable"]
            if body.get("run_timetable") is not None
            else (
                snap.get("timetable")
                if snap and snap.get("timetable") is not None
                else (stored_payload.get("timetable") if stored_payload else None)
            )
        )
        raw_assignments = (
            body["assignments"]
            if body.get("assignments") is not None
            else (snap.get("plan") if snap else None)
        )
        if raw_inputs is None or raw_run_tt is None or raw_assignments is None:
            return JSONResponse(
                {"error": "Missing inputs, run_timetable, or assignments for export."},
                status_code=400,
            )

        inputs = jobs.deserialize_inputs(raw_inputs)
        run_timetable = jobs.deserialize_timetable(raw_run_tt)
        assignments = jobs.deserialize_seating(raw_assignments)
        gap = int(raw_gap)
        col_gap = int(raw_col_gap)
        max_c = int(
            body["max_courses_per_room"]
            if body.get("max_courses_per_room") is not None
            else (stored_payload.get("max_courses_per_room", 2) if stored_payload else 2)
        )
        method = str(
            body["method"]
            if body.get("method") is not None
            else (job.get("method") if job else "mrv_fc")
        )
        duration_seconds = float(
            body["duration_seconds"]
            if body.get("duration_seconds") is not None
            else (job.get("duration_seconds") or 0.0 if job else 0.0)
        )

        violations = jobs.verify_seating_assignments(
            inputs,
            run_timetable,
            assignments,
            gap=gap,
            max_courses_per_room=max_c,
            col_gap=col_gap,
            seating_layout=seating_layout,
        )
        if violations:
            return JSONResponse(
                {"error": "Seating plan has verification violations; exports are disabled."},
                status_code=400,
            )

        run_date = _today_in_tz(cfg)
        if fmt == "room_schedule_xlsx":
            data = jobs.export_seating_room_schedule_xlsx(run_timetable, assignments, inputs)
            fname = f"room_schedule_{run_date}.xlsx"
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif fmt == "xlsx":
            data = jobs.export_seating_detailed_xlsx(run_timetable, assignments, inputs)
            fname = f"seating_{run_date}.xlsx"
            mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif fmt == "pdf":
            data = jobs.export_seating_pdf(
                run_timetable,
                assignments,
                inputs,
                method=jobs.human_method_name(method),
                duration_seconds=duration_seconds,
            )
            fname = f"seating_{run_date}.pdf"
            mime = "application/pdf"
        else:
            return JSONResponse({"error": f"Unknown export format: {fmt}"}, status_code=404)

        return Response(
            content=data,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )

    # ------------------------------------------------------------------
    # Jobs / Run History routes
    # ------------------------------------------------------------------

    async def api_get_job(request: Request) -> JSONResponse:
        run_id = request.path_params["run_id"]
        if public_demo and not session_store.owns_run(run_id, _session_id_from_request(request)):
            return JSONResponse({"error": "Job not found in your browser session."}, status_code=404)
        job = jobs.get_job(run_id, services=svc)
        if job is None:
            return JSONResponse({"error": "Job not found."}, status_code=404)
        snap = None
        if job["status"] == STATUS_DONE and job.get("outcome") == OUTCOME_SUCCESS:
            snap = jobs.get_run_plan_snapshot(run_id, services=svc)
        return JSONResponse({"job": job, "has_snapshot": snap is not None})

    async def api_restore_run(request: Request) -> JSONResponse:
        run_id = request.path_params["run_id"]
        if public_demo and not session_store.owns_run(run_id, _session_id_from_request(request)):
            return JSONResponse({"error": "Run not found in your browser session."}, status_code=404)
        job = jobs.get_run_job_payload(run_id, services=svc)
        if job is None:
            return JSONResponse({"error": "Run not found."}, status_code=404)

        payload = job.get("payload") or {}
        snap = jobs.get_run_plan_snapshot(run_id, services=svc)
        job_meta = {k: v for k, v in job.items() if k != "payload"}

        out: dict[str, Any] = {
            "job": job_meta,
            "payload": payload,
            "snapshot": snap,
        }
        if snap and job["status"] == STATUS_DONE and job.get("outcome") == OUTCOME_SUCCESS:
            inputs = jobs.deserialize_inputs(payload["inputs"])
            if job["tool"] == "timetable":
                settings = jobs.deserialize_settings(payload["settings"])
                entries = jobs.deserialize_timetable(snap["plan"])
                out["evaluated"] = _evaluate_timetable_state(
                    inputs, settings, entries, [], allocations=snap.get("allocations")
                )
            else:
                run_tt = (
                    jobs.deserialize_timetable(snap["timetable"])
                    if snap.get("timetable")
                    else jobs.deserialize_timetable(payload["timetable"])
                )
                seats = jobs.deserialize_seating(snap["plan"])
                gap = int(payload.get("gap", 1))
                col_gap = int(payload.get("col_gap", 0))
                max_c = int(payload.get("max_courses_per_room", 2))
                seating_layout = str(payload.get("seating_layout") or "row_alternating")
                out["evaluated"] = _evaluate_seating_state(
                    inputs,
                    run_tt,
                    seats,
                    gap,
                    max_c,
                    col_gap=col_gap,
                    seating_layout=seating_layout,
                )
        return JSONResponse(out)

    async def api_list_runs(request: Request) -> JSONResponse:
        tool = request.query_params.get("tool") or None
        status = request.query_params.get("status") or None
        scope = request.query_params.get("scope") or ("mine" if public_demo else "all")
        if public_demo:
            scope = "mine"
        limit = min(200, max(1, int(request.query_params.get("limit", "100"))))

        rows = jobs.list_run_history(
            limit=limit,
            tool=None if tool in (None, "", "All") else tool,
            status=None if status in (None, "", "All") else status,
            services=svc,
        )
        if scope == "mine":
            owned = session_store.list_session_run_ids(_session_id_from_request(request))
            rows = [r for r in rows if r["run_id"] in owned]
        return JSONResponse({"runs": rows, "scope": scope, "public_demo": public_demo})

    async def api_resubmit_run(request: Request) -> JSONResponse:
        run_id = request.path_params["run_id"]
        if public_demo and not session_store.owns_run(run_id, _session_id_from_request(request)):
            return JSONResponse({"error": "Run not found in your browser session."}, status_code=404)
        try:
            new_id = jobs.resubmit_job(run_id, services=svc)
        except (KeyError, ValueError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        session_store.bind_run(new_id, _session_id_from_request(request))
        return JSONResponse({"run_id": new_id, "job": jobs.get_job(new_id, services=svc)})

    # ------------------------------------------------------------------
    # Frontend entry
    # ------------------------------------------------------------------

    async def serve_index(_request: Request) -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    routes: list[Any] = [
        Route("/api/health", api_health, methods=["GET"]),
        Route("/api/bootstrap", api_bootstrap, methods=["GET"]),
        Route("/api/status", api_status, methods=["GET"]),
        Route("/api/sample", api_sample, methods=["GET"]),
        Route("/api/templates/{name}", api_template, methods=["GET"]),
        Route("/api/timetable/session-preview", api_tt_session_preview, methods=["POST"]),
        Route("/api/timetable/validate-courses", api_tt_validate_courses, methods=["POST"]),
        Route("/api/timetable/upload-data", api_tt_upload_data, methods=["POST"]),
        Route("/api/timetable/confirm-cleaned", api_tt_confirm_cleaned, methods=["POST"]),
        Route("/api/timetable/readiness", api_tt_readiness, methods=["POST"]),
        Route("/api/timetable/check-upload", api_tt_check_upload, methods=["POST"]),
        Route("/api/timetable/submit", api_tt_submit, methods=["POST"]),
        Route("/api/timetable/evaluate", api_tt_evaluate, methods=["POST"]),
        Route("/api/timetable/move", api_tt_move, methods=["POST"]),
        Route("/api/timetable/export/{fmt}", api_tt_export, methods=["POST"]),
        Route("/api/seating/validate-timetable", api_se_validate_timetable, methods=["POST"]),
        Route("/api/seating/upload-campus", api_se_upload_campus, methods=["POST"]),
        Route("/api/seating/confirm-campus", api_se_confirm_campus, methods=["POST"]),
        Route("/api/seating/upload-students", api_se_upload_students, methods=["POST"]),
        Route("/api/seating/confirm-students", api_se_confirm_students, methods=["POST"]),
        Route("/api/seating/readiness", api_se_readiness, methods=["POST"]),
        Route("/api/seating/submit", api_se_submit, methods=["POST"]),
        Route("/api/seating/evaluate", api_se_evaluate, methods=["POST"]),
        Route("/api/seating/export/{fmt}", api_se_export, methods=["POST"]),
        Route("/api/jobs/{run_id}", api_get_job, methods=["GET"]),
        Route("/api/runs", api_list_runs, methods=["GET"]),
        Route("/api/runs/{run_id}/restore", api_restore_run, methods=["GET"]),
        Route("/api/runs/{run_id}/resubmit", api_resubmit_run, methods=["POST"]),
        Route("/", serve_index, methods=["GET"]),
    ]

    if ASSETS_DIR.is_dir():
        routes.append(Mount("/assets", app=StaticFiles(directory=str(ASSETS_DIR)), name="assets"))
    if STATIC_DIR.is_dir():
        routes.append(Mount("/static", app=StaticFiles(directory=str(STATIC_DIR)), name="static"))

    app = Starlette(routes=routes, lifespan=lifespan)
    app.add_middleware(_SecurityHeadersMiddleware)
    return app
