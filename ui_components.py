"""Shared Streamlit UI helpers used by ``app.py`` and ``pages/1..5``.

All algorithm, validation, cleaning, readiness, export, and job calls go
strictly through ``cloud/jobs.py``. Only pure display constants/strings are
imported from ``core/theme.py`` and ``core/user_guide.py``.
"""

from __future__ import annotations

import base64
import dataclasses
import html
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

import pandas as pd
import streamlit as st

from cloud import jobs
from core import theme, user_guide
from core.models import Course, ExamInputs, format_time

ASSETS_FONT_PATH = Path(__file__).resolve().parent / "assets" / "fonts" / "SourceSans3-Regular.woff2"
STEP_COUNT = 7

NAV_PAGES: list[tuple[str, str]] = [
    ("Home", "app.py"),
    ("Timetable Scheduler", "pages/1_Timetable_Scheduler.py"),
    ("Seating Arrangement", "pages/2_Seating_Arrangement.py"),
    ("Run History", "pages/3_Run_History.py"),
    ("System Status", "pages/4_System_Status.py"),
    ("User Guide", "pages/5_User_Guide.py"),
]


@st.cache_data(show_spinner=False)
def _bundled_font_face_css() -> str:
    """Base64-inline the local Source Sans 3 woff2 font (no CDN / no internet)."""
    if not ASSETS_FONT_PATH.is_file():
        return ""
    encoded = base64.b64encode(ASSETS_FONT_PATH.read_bytes()).decode("ascii")
    return (
        "@font-face {"
        "  font-family: 'Source Sans 3';"
        "  font-style: normal;"
        "  font-weight: 200 900;"
        "  font-display: swap;"
        f"  src: url('data:font/woff2;base64,{encoded}') format('woff2');"
        "}"
    )


def inject_css() -> None:
    """Inject bundled font-face and light/dark CSS tokens once per page run."""
    st.markdown(theme.build_css(_bundled_font_face_css()), unsafe_allow_html=True)


def ensure_services() -> dict[str, Any]:
    """Ensure local SQLite/storage/queue/worker services are initialized once."""
    return jobs.ensure_local_services()


def render_status_bar(current_run_id: Optional[str] = None) -> dict[str, Any]:
    """Render the persistent status bar (mode, worker health, current run_id)."""
    svc = ensure_services()
    status = jobs.get_system_status(services=svc)
    health = status["worker_health"]
    bar_html = theme.build_status_bar_html(
        mode=status["mode"],
        worker_status=health["status"],
        worker_healthy=bool(health["healthy"]),
        current_run_id=current_run_id or health.get("current_run_id"),
    )
    st.markdown(bar_html, unsafe_allow_html=True)
    return status


def render_sidebar(current_page: str) -> None:
    """Draw the 6-item sidebar navigation with current page highlighted + glossary."""
    with st.sidebar:
        st.markdown(f"**{user_guide.APP_NAME}**")
        for label, path in NAV_PAGES:
            if label == current_page:
                st.markdown(
                    f'<div class="nav-current">{html.escape(label)}</div>',
                    unsafe_allow_html=True,
                )
            else:
                st.page_link(path, label=label)
        st.divider()
        with st.expander("Help — Glossary", expanded=False):
            for term, text in user_guide.GLOSSARY.items():
                st.markdown(f"**{term}**: {text}")


def render_header(title: str, subtitle: str) -> None:
    """Render the gradient hero header with inline SVG illustration."""
    st.markdown(theme.build_hero_html(title, subtitle), unsafe_allow_html=True)


def render_stepper(current_step: int, steps: list[str]) -> None:
    """Render the connected 1..N stepper with text state labels."""
    st.markdown(theme.build_stepper_html(current_step, steps), unsafe_allow_html=True)


def step_intro(steps: list[dict[str, str]], step_number: int) -> None:
    """Render step title, one-sentence explanation, and 'What does this mean?' expander."""
    info = steps[step_number - 1]
    st.subheader(f"Step {step_number}. {info['title']}")
    st.write(info["explain"])
    with st.expander("What does this mean?"):
        st.write(info["meaning"])


def show_help_example(key: str) -> None:
    """Render one-line example caption under an input widget."""
    st.caption(user_guide.HELP[key][1])


def show_looks_good(text: str = "") -> None:
    """Show green confirmation banner after valid submission."""
    st.success(user_guide.LOOKS_GOOD + (f" {text}" if text else ""))


def show_errors(errors: list[dict[str, Any]]) -> None:
    """Show styled CSV validation errors under the standard invalid-input message."""
    st.error("No plan can be generated. Fix the CSV errors below and upload the corrected files.")
    rows = [
        {
            "File": err.get("file", ""),
            "Row": str(err.get("row", "")),
            "Column": err.get("column", ""),
            "Problem": err.get("message", ""),
            "How to fix": err.get("fix", ""),
        }
        for err in errors
    ]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def show_readiness(items: list[dict[str, Any]]) -> None:
    """Render readiness items with accessible icon+text badges."""
    kinds = {"error": "hard", "warning": "soft", "info": "info", "ok": "ok"}
    for item in items:
        badge = theme.severity_badge(kinds.get(item.get("level", "info"), "info"), item.get("rule", "INFO"))
        st.markdown(
            f'<div class="issue-line">{badge}{html.escape(str(item.get("message", "")))}</div>',
            unsafe_allow_html=True,
        )


def format_size(number_of_bytes: int) -> str:
    """Format file size cleanly as B or KB."""
    if number_of_bytes < 1024:
        return f"{number_of_bytes} B"
    return f"{number_of_bytes / 1024:.1f} KB"


def downloads_card(files: list[tuple[str, str, bytes, str]]) -> None:
    """Render Download card with one download button per ``(label, file_name, data, mime)``."""
    with st.container(border=True):
        st.subheader("Download your files")
        for label, file_name, data, mime in files:
            raw = data if isinstance(data, (bytes, bytearray)) else str(data).encode("utf-8")
            left, right = st.columns([2, 3])
            left.markdown(f"**{label}**")
            right.download_button(
                f"{file_name} · {format_size(len(raw))}",
                data=raw,
                file_name=file_name,
                mime=mime,
                key=f"dl_{file_name}",
                width="stretch",
            )


def empty_state_card(message: str) -> None:
    """Render an inline-SVG empty state card."""
    st.markdown(
        '<div class="sep-empty-state">'
        f'{theme.empty_state_svg()}'
        f'<div>{html.escape(message)}</div>'
        '</div>',
        unsafe_allow_html=True,
    )


def nav_buttons(step_key: str, is_valid: bool, last_step: int = STEP_COUNT) -> None:
    """Back (hidden on step 1) and Next (hidden on last step, disabled until valid)."""
    step = int(st.session_state[step_key])
    back_col, next_col = st.columns(2)
    if step > 1:
        if back_col.button("Back", key=f"{step_key}_back"):
            st.session_state[step_key] = step - 1
            st.rerun()
    if step < last_step:
        if next_col.button("Next", key=f"{step_key}_next", type="primary", disabled=not is_valid):
            st.session_state[step_key] = step + 1
            st.rerun()


# ---------------------------------------------------------------------------
# Confirmation dialogs (st.dialog) for destructive actions
# ---------------------------------------------------------------------------

@st.dialog("Confirm: Load sample data")
def confirm_load_sample_dialog(on_confirm: Callable[[], None]) -> None:
    """Confirm before replacing current session inputs with the sample dataset."""
    st.write("Loading sample data will replace any current inputs and results in both tools. Continue?")
    c1, c2 = st.columns(2)
    if c1.button("Yes, load sample data", type="primary", width="stretch"):
        on_confirm()
        st.rerun()
    if c2.button("Cancel", width="stretch"):
        st.rerun()


@st.dialog("Confirm: Start over")
def confirm_start_over_dialog(label: str, on_confirm: Callable[[], None]) -> None:
    """Confirm before clearing one tool's session state."""
    st.write(f"Start over in **{label}**? Current inputs and results on this page will be cleared.")
    c1, c2 = st.columns(2)
    if c1.button("Yes, start over", type="primary", width="stretch"):
        on_confirm()
        st.rerun()
    if c2.button("Cancel", width="stretch"):
        st.rerun()


# ---------------------------------------------------------------------------
# Shared session-state & table helpers
# ---------------------------------------------------------------------------

def fresh_valid() -> dict[int, bool]:
    """Return step -> False dict for steps 1..7."""
    return {step: False for step in range(1, STEP_COUNT + 1)}


def natural_roll_key(roll_no: str) -> list[Any]:
    """Sort roll numbers naturally so numeric chunks compare numerically (A2 < A10)."""
    parts = re.split(r"(\d+)", str(roll_no).strip())
    return [int(p) if p.isdigit() else p.casefold() for p in parts]


def courses_to_frame(courses: list[Course]) -> pd.DataFrame:
    """Convert Course list into a DataFrame matching courses.csv columns."""
    return pd.DataFrame(
        {
            "course_code": [c.course_code for c in courses],
            "duration_minutes": [int(c.duration_minutes) for c in courses],
        }
    )


def dates_between(start: Any, end: Any, include_weekends: bool) -> list[Any]:
    """Return all dates from start to end inclusive (skipping weekends if requested)."""
    days = []
    current = start
    while current <= end:
        if include_weekends or current.weekday() < 5:
            days.append(current)
        current = current + timedelta(days=1)
    return days


def uploads_to_attendance(uploaded_files: Any) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Map ``attendance_<code>.csv`` uploads (case-insensitive prefix/suffix)."""
    mapping: dict[str, Any] = {}
    errors: list[dict[str, str]] = []
    for uploaded in uploaded_files or []:
        name = uploaded.name
        lower = name.lower()
        if lower.startswith("attendance_") and lower.endswith(".csv") and len(name) > 15:
            code = name[len("attendance_"):-len(".csv")].strip().upper()
            mapping[code] = uploaded
        else:
            errors.append(
                {
                    "file": name,
                    "row": "",
                    "column": "",
                    "message": "The file name does not match attendance_<course_code>.csv.",
                    "fix": "Rename it, for example attendance_C001.csv.",
                }
            )
    return mapping, errors


def number_sessions(entries: list[Any], attendance: dict[str, list[str]]) -> list[Any]:
    """Assign 0-based session_index per date and enrolment count for Seating."""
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


def build_seating_inputs(
    timetable: list[Any], campus: dict[str, Any], people: dict[str, Any]
) -> tuple[ExamInputs, list[Any]]:
    """Build seating ExamInputs from timetable + campus + people."""
    courses = []
    for entry in timetable:
        start_min = entry.start.hour * 60 + entry.start.minute
        end_min = entry.end.hour * 60 + entry.end.minute
        courses.append(Course(entry.course_code, max(1, end_min - start_min)))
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
    return inputs, number_sessions(timetable, attendance)


def sessions_of(timetable: list[Any]) -> list[tuple[Any, Any]]:
    """Return sorted distinct ``(date, start)`` pairs."""
    return sorted({(e.date, e.start) for e in timetable})


def timetable_frame(timetable: list[Any]) -> pd.DataFrame:
    """Timetable list as a styled-ready DataFrame."""
    rows = []
    for entry in sorted(timetable, key=lambda e: (e.date, e.start, e.course_code)):
        rows.append(
            {
                "Date": entry.date.isoformat(),
                "Session": entry.session_index + 1,
                "Start": format_time(entry.start),
                "End": format_time(entry.end),
                "Course": entry.course_code,
                "Students": int(entry.student_count),
                "Moved by you": bool(entry.pinned),
            }
        )
    return pd.DataFrame(rows)


def timetable_frames_by_day(timetable: list[Any]) -> list[tuple[date, pd.DataFrame]]:
    """Split a timetable into one DataFrame per distinct sorted exam day."""
    days = sorted({e.date for e in timetable})
    grouped: list[tuple[date, pd.DataFrame]] = []
    for day in days:
        day_entries = [e for e in timetable if e.date == day]
        grouped.append((day, timetable_frame(day_entries)))
    return grouped


def detect_manual_timetable_edits(
    original_df: pd.DataFrame, edited_df: pd.DataFrame
) -> list[tuple[str, date, int]]:
    """Return ``[(course_code, new_date, new_session_index), ...]`` for edited rows."""
    moves: list[tuple[str, date, int]] = []
    for idx in range(min(len(original_df), len(edited_df))):
        orig = original_df.iloc[idx]
        curr = edited_df.iloc[idx]
        orig_date = str(orig["Date"]).strip()
        curr_date = str(curr["Date"]).strip()
        orig_sess = int(orig["Session"])
        curr_sess = int(curr["Session"])
        if curr_date != orig_date or curr_sess != orig_sess:
            moves.append((str(orig["Course"]), date.fromisoformat(curr_date), curr_sess - 1))
    return moves


def build_room_schedule_df(timetable: list[Any], assignments: list[Any]) -> pd.DataFrame:
    """Build the 'Room schedule' table matching the Excel sheet specification."""
    end_by_exam = {(e.date, e.start, e.course_code): format_time(e.end) for e in timetable}
    grouped: dict[tuple[Any, str, str, str, str], list[Any]] = {}
    for seat in assignments:
        key = (seat.date, format_time(seat.start), seat.building_id, seat.room_id, seat.course_code)
        grouped.setdefault(key, []).append(seat)

    rows = []
    for (day, start_s, b_id, r_id, course), seats in sorted(grouped.items()):
        rows_used = ", ".join(str(r) for r in sorted({s.row for s in seats}))
        end_s = end_by_exam.get((day, seats[0].start, course), start_s)
        rows.append(
            {
                "Date": day.isoformat(),
                "Start": start_s,
                "End": end_s,
                "Building": b_id,
                "Room": r_id,
                "Course": course,
                "Students seated": len(seats),
                "Rows used": rows_used,
            }
        )
    return pd.DataFrame(rows)


def room_schedule_frames_by_day(
    timetable: list[Any], assignments: list[Any]
) -> list[tuple[date, pd.DataFrame]]:
    """Split the Room schedule table into one DataFrame per distinct sorted exam day."""
    days = sorted({s.date for s in assignments})
    grouped: list[tuple[date, pd.DataFrame]] = []
    for day in days:
        day_seats = [s for s in assignments if s.date == day]
        grouped.append((day, build_room_schedule_df(timetable, day_seats)))
    return grouped


def build_student_seats_df(timetable: list[Any], assignments: list[Any]) -> pd.DataFrame:
    """Build the 'Student seats' table (natural roll order, zero accessibility data)."""
    end_by_exam = {(e.date, e.start, e.course_code): format_time(e.end) for e in timetable}
    ordered = sorted(
        assignments,
        key=lambda s: (natural_roll_key(s.roll_no), s.date, s.start, s.course_code),
    )
    rows = [
        {
            "Roll No": str(s.roll_no),
            "Name": str(s.name),
            "Course": str(s.course_code),
            "Date": s.date.isoformat(),
            "Start": format_time(s.start),
            "End": end_by_exam.get((s.date, s.start, s.course_code), format_time(s.start)),
            "Building": str(s.building_id),
            "Room": str(s.room_id),
            "Row": int(s.row),
            "Seat": int(s.column),
        }
        for s in ordered
    ]
    return pd.DataFrame(rows)


def student_seats_frames_by_day(
    timetable: list[Any],
    assignments: list[Any],
    edited_keys: Optional[set[tuple[str, str, str, str]]] = None,
) -> list[tuple[date, pd.DataFrame]]:
    """Split Student seats into editable per-day DataFrames (one per distinct date)."""
    end_by_exam = {(e.date, e.start, e.course_code): format_time(e.end) for e in timetable}
    edited_set = edited_keys or set()
    days = sorted({s.date for s in assignments})
    grouped: list[tuple[date, pd.DataFrame]] = []
    for day in days:
        day_seats = sorted(
            (s for s in assignments if s.date == day),
            key=lambda s: (natural_roll_key(s.roll_no), s.start, s.course_code),
        )
        rows = [
            {
                "Roll No": str(s.roll_no),
                "Name": str(s.name),
                "Course": str(s.course_code),
                "Start": format_time(s.start),
                "End": end_by_exam.get((day, s.start, s.course_code), format_time(s.start)),
                "Room": f"{s.building_id}-{s.room_id}",
                "Row": int(s.row),
                "Seat": int(s.column),
                "Edited": (day.isoformat(), format_time(s.start), str(s.course_code), str(s.roll_no))
                in edited_set,
            }
            for s in day_seats
        ]
        grouped.append((day, pd.DataFrame(rows)))
    return grouped


def detect_manual_seating_edits(
    day: date,
    original_df: pd.DataFrame,
    edited_df: pd.DataFrame,
    room_lookup: dict[str, tuple[str, str]],
) -> list[tuple[date, str, str, str, str, str, int, int]]:
    """Return ``[(day, start_str, course, roll, b_id, r_id, row, col), ...]`` for edited rows."""
    changes: list[tuple[date, str, str, str, str, str, int, int]] = []
    for idx in range(min(len(original_df), len(edited_df))):
        orig = original_df.iloc[idx]
        curr = edited_df.iloc[idx]
        orig_room = str(orig["Room"]).strip()
        curr_room = str(curr["Room"]).strip()
        orig_row = int(orig["Row"])
        curr_row = int(curr["Row"])
        orig_col = int(orig["Seat"])
        curr_col = int(curr["Seat"])
        if curr_room != orig_room or curr_row != orig_row or curr_col != orig_col:
            if curr_room not in room_lookup:
                continue
            b_id, r_id = room_lookup[curr_room]
            changes.append(
                (
                    day,
                    str(orig["Start"]),
                    str(orig["Course"]),
                    str(orig["Roll No"]),
                    b_id,
                    r_id,
                    curr_row,
                    curr_col,
                )
            )
    return changes


def reset_timetable_results() -> None:
    """Clear generated timetable results and withdraw Seating handoff."""
    st.session_state["handoff_timetable"] = None
    st.session_state["handoff_inputs"] = None
    st.session_state["tt_result"] = None
    st.session_state["tt_timetable"] = None
    st.session_state["tt_original_timetable"] = None
    st.session_state["tt_editor_rev"] = int(st.session_state.get("tt_editor_rev", 0)) + 1
    st.session_state["tt_clashes"] = []
    st.session_state["tt_skipped"] = []
    st.session_state["tt_fixed_count"] = 0
    st.session_state["tt_check_count"] = 0
    st.session_state["tt_active_run_id"] = None
    if "tt_valid" in st.session_state:
        st.session_state["tt_valid"][6] = False
        st.session_state["tt_valid"][7] = False


def reset_seating_results() -> None:
    """Clear generated seating plan results."""
    st.session_state["se_result"] = None
    st.session_state["se_original_assignments"] = None
    st.session_state["se_edited_keys"] = set()
    st.session_state["se_editor_rev"] = int(st.session_state.get("se_editor_rev", 0)) + 1
    st.session_state["se_active_run_id"] = None
    if "se_valid" in st.session_state:
        st.session_state["se_valid"][6] = False
        st.session_state["se_valid"][7] = False


@st.cache_data(show_spinner=False)
def _cached_sample_data() -> tuple[ExamInputs, Any]:
    return jobs.load_sample_data()


def load_sample_into_state() -> None:
    """Preload BOTH tools from ``sample_data/`` via ``cloud/jobs.py``."""
    state = st.session_state
    inputs, settings = _cached_sample_data()

    state["tt_dates"] = list(settings.dates)
    state["tt_day_start"] = settings.day_start
    state["tt_day_end"] = settings.day_end
    state["tt_wait"] = int(settings.wait_minutes)
    state["tt_alpha"] = float(settings.alpha)
    state["tt_beta"] = float(settings.beta)
    state["tt_gap"] = int(settings.gap)
    state["tt_max_courses_per_room"] = int(settings.max_courses_per_room)
    state["tt_courses"] = courses_to_frame(inputs.courses)
    state["tt_inputs"] = inputs
    state["tt_errors"] = []
    state["tt_valid"] = fresh_valid()
    for step in range(1, 5):
        state["tt_valid"][step] = True
    readiness = jobs.check_timetable_readiness(inputs, settings)
    state["tt_readiness"] = {"items": readiness}
    state["tt_valid"][5] = True
    state["tt_step"] = 1
    state["tt_mode"] = "generate"
    reset_timetable_results()

    state["se_campus"] = {
        "buildings": inputs.buildings,
        "rooms": inputs.rooms,
        "blocked": inputs.blocked,
    }
    state["se_people"] = {"students": inputs.students, "attendance": inputs.attendance}
    state["se_gap"] = int(settings.gap)
    state["se_max_courses_per_room"] = int(settings.max_courses_per_room)
    state["se_seed"] = 42
    state["se_valid"] = fresh_valid()
    state["se_valid"][2] = True
    state["se_valid"][3] = True
    state["se_valid"][4] = True
    state["se_step"] = 1
    state["se_result"] = None
    state["se_errors"] = []
    state["se_active_run_id"] = None
    state["sample_loaded"] = True


def render_cleaning_fixes_card(
    changes: list[dict[str, Any]],
    on_apply: Callable[[], None],
    key: str = "apply_fixes",
) -> None:
    """Show Formatting fixes card; nothing is applied until the user clicks Apply fixes."""
    with st.container(border=True):
        st.markdown(f"**Formatting fixes suggested ({len(changes)})**")
        st.caption("Formatting only (trimming, casing, booleans, dates, times, dedupe). Originals are never overwritten.")
        st.dataframe(pd.DataFrame(changes), hide_index=True, width="stretch")
        if st.button("Apply fixes", type="primary", key=key):
            on_apply()
            st.rerun()
