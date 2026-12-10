"""Small helpers for the Streamlit pages. They only call core APIs; no rule logic lives here.

- load_sample_into_state(): the "Load sample data" button (G1, U8) for BOTH tools.
- Converters between uploaded files / tables and the core objects.
"""

import dataclasses
from datetime import timedelta

import pandas as pd
import streamlit as st

from core import clash, scheduler_backtracking
from core.generator import load_sample_data
from core.models import Course, ExamInputs, timetable_to_dicts, to_raw_inputs
from core.sessions import exam_end, session_index_for_start, session_start, time_to_minutes
from core.verifier import verify_timetable

STEP_COUNT = 7


def fresh_valid():
    """A step -> bool dict with every step invalid."""
    return {step: False for step in range(1, STEP_COUNT + 1)}


def reset_timetable_results():
    """Forget any generated timetable (used when an earlier input changes)."""
    st.session_state["tt_result"] = None
    st.session_state["tt_timetable"] = None
    st.session_state["tt_clashes"] = []
    st.session_state["tt_skipped"] = []
    st.session_state["tt_fixed_count"] = 0
    st.session_state["tt_check_count"] = 0
    st.session_state["tt_valid"][6] = False
    st.session_state["tt_valid"][7] = False


def reset_seating_results():
    """Forget any generated seating plan."""
    st.session_state["se_result"] = None
    st.session_state["se_valid"][6] = False
    st.session_state["se_valid"][7] = False


def courses_to_frame(courses):
    """List of Course -> DataFrame with the two course columns (as text, like the CSV)."""
    return pd.DataFrame({"course_code": [c.course_code for c in courses],
                         "duration_minutes": [c.duration_minutes for c in courses]})


def dates_between(start, end, include_weekends):
    """T1: every date from start to end; Saturdays and Sundays only if include_weekends."""
    days = []
    current = start
    while current <= end:
        if include_weekends or current.weekday() < 5:
            days.append(current)
        current = current + timedelta(days=1)
    return days


def uploads_to_attendance(uploaded_files):
    """Map attendance_<code>.csv uploads to {code: file}. Returns (dict, errors)."""
    mapping, errors = {}, []
    for uploaded in uploaded_files or []:
        name = uploaded.name
        if name.startswith("attendance_") and name.endswith(".csv") and len(name) > 15:
            mapping[name[len("attendance_"):-len(".csv")]] = uploaded
        else:
            errors.append({"file": name, "row": "", "column": "",
                           "message": "The file name does not match attendance_<course_code>.csv.",
                           "fix": "Rename it, for example attendance_C001.csv."})
    return mapping, errors


def fill_uploaded_entries(entries, inputs, settings):
    """T7: complete an uploaded timetable using the settings (session_index, student_count, end).

    Exams that do not start on a session start get session_index -1; the clash module
    reports them as T2 clashes. Returns NEW entries.
    """
    durations = {c.course_code: c.duration_minutes for c in inputs.courses}
    filled = []
    for entry in entries:
        index = session_index_for_start(settings, inputs.courses, entry.start)
        filled.append(dataclasses.replace(
            entry, session_index=-1 if index is None else index,
            end=exam_end(entry.start, durations[entry.course_code]),
            student_count=len(set(inputs.attendance.get(entry.course_code, [])))))
    return filled


def number_sessions(entries, attendance):
    """Seating: give an uploaded timetable session numbers (0, 1, ... per date, by start time)
    and enrolment counts so the Excel file is complete. Returns NEW entries."""
    starts_by_day = {}
    for entry in entries:
        starts_by_day.setdefault(entry.date, set()).add(entry.start)
    result = []
    for entry in entries:
        order = sorted(starts_by_day[entry.date])
        result.append(dataclasses.replace(
            entry, session_index=order.index(entry.start),
            student_count=len(set(attendance.get(entry.course_code, [])))))
    return result


def build_seating_inputs(timetable, campus, people):
    """Seating-only ExamInputs: courses come from the timetable (duration = end - start).

    Only courses on the timetable are kept (skipped exams are not seated, D15).
    Returns (ExamInputs, timetable with counts and session numbers filled in).
    """
    courses = []
    for entry in timetable:
        minutes = time_to_minutes(entry.end) - time_to_minutes(entry.start)
        courses.append(Course(entry.course_code, minutes))
    codes = [c.course_code for c in courses]
    attendance = {code: people["attendance"].get(code, []) for code in codes}
    inputs = ExamInputs(campus["buildings"], campus["rooms"], campus["blocked"],
                        courses, people["students"], attendance)
    return inputs, number_sessions(timetable, attendance)


def verify_entries(inputs, settings, timetable, skipped):
    """Run the independent verifier on a timetable; returns its list of violations."""
    return verify_timetable(to_raw_inputs(inputs, settings), timetable_to_dicts(timetable),
                            list(skipped))


def slot_label(settings, inputs, slot):
    """Plain text for a (date, session_index) slot, e.g. '2027-01-12, session 2 (11:30)'."""
    day, index = slot
    start = session_start(settings, inputs.courses, index)
    return "%s, session %d (%s)" % (day.isoformat(), index + 1, start.strftime("%H:%M"))


def timetable_frame(timetable):
    """Timetable as a DataFrame for display (U5)."""
    rows = []
    for entry in sorted(timetable, key=lambda e: (e.date, e.start, e.course_code)):
        rows.append({"Date": entry.date.isoformat(), "Session": entry.session_index + 1,
                     "Start": entry.start.strftime("%H:%M"), "End": entry.end.strftime("%H:%M"),
                     "Course": entry.course_code, "Students": entry.student_count,
                     "Moved by you": entry.pinned})
    return pd.DataFrame(rows)


def seating_frame(assignments):
    """Seat assignments as a DataFrame without any accessibility flag (EXCEL OUTPUT)."""
    rows = []
    for seat in assignments:
        rows.append({"Start": seat.start.strftime("%H:%M"), "Course": seat.course_code,
                     "Room": seat.building_id + " / " + seat.room_id, "Row": seat.row,
                     "Seat": seat.column, "Roll No": seat.roll_no, "Name": seat.name})
    return pd.DataFrame(rows)


def sessions_of(timetable):
    """Sorted distinct (date, start) pairs of a timetable (S1)."""
    return sorted(set((e.date, e.start) for e in timetable))


def load_sample_into_state():
    """G1/U8: preload BOTH tools from sample_data/ so every step 1-5 is already valid.

    Timetable side: dates, times, waiting period, alpha/beta, courses, inputs.
    Seating side: campus, students, attendance and a timetable made by MRV + FC.
    """
    state = st.session_state
    inputs, settings = load_sample_data()
    state["tt_dates"] = list(settings.dates)
    state["tt_day_start"] = settings.day_start
    state["tt_day_end"] = settings.day_end
    state["tt_wait"] = settings.wait_minutes
    state["tt_alpha"] = settings.alpha
    state["tt_beta"] = settings.beta
    state["tt_courses"] = courses_to_frame(inputs.courses)
    state["tt_inputs"] = inputs
    state["tt_errors"] = []
    state["tt_valid"] = fresh_valid()
    for step in range(1, 5):
        state["tt_valid"][step] = True
    readiness = clash.timetable_readiness(inputs, settings)
    state["tt_readiness"] = {"items": readiness}
    state["tt_valid"][5] = not any(item["level"] == "error" for item in readiness)
    state["tt_step"] = 1
    state["tt_mode"] = "generate"
    reset_timetable_results()

    # A fast solver gives the seating tool a ready timetable.
    result = scheduler_backtracking.solve_mrv_fc(inputs, settings, time_limit_seconds=20)
    timetable = result.plan if result.outcome == "verified" else None
    state["handoff_timetable"] = timetable
    state["handoff_inputs"] = inputs if timetable else None
    state["se_step"] = 1
    state["se_valid"] = fresh_valid()
    state["se_result"] = None
    state["se_errors"] = []
    state["se_gap"] = 1
    state["se_seed"] = 42
    if timetable:
        state["se_timetable"] = timetable
        state["se_source"] = "handoff"
        state["se_campus"] = {"buildings": inputs.buildings, "rooms": inputs.rooms,
                              "blocked": inputs.blocked}
        state["se_people"] = {"students": inputs.students, "attendance": inputs.attendance}
        seating_inputs, filled = build_seating_inputs(timetable, state["se_campus"], state["se_people"])
        state["se_inputs"] = seating_inputs
        for step in range(1, 5):
            state["se_valid"][step] = True
        items = clash.seating_readiness(seating_inputs, filled, 1)
        state["se_readiness"] = {"items": items}
        state["se_valid"][5] = not any(item["level"] == "error" for item in items)
    state["sample_loaded"] = True
