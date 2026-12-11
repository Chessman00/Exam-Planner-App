"""Look and feel of Smart Exam Planner (U1-U3, U5, U6): palette, CSS and shared components.

It also holds the session-state helpers shared by both pages (reset functions, sample
loading, uploaded-timetable completion and the display tables).
All custom CSS lives in CSS below. Pages call inject_css() once, render_sidebar() once and
then use the small components in this file, so both tools look and behave the same.
"""

import dataclasses
import html
from datetime import timedelta

import pandas as pd
import streamlit as st

from core import clash, scheduler_backtracking, user_guide
from core.generator import load_sample_data
from core.models import Course, ExamInputs, timetable_to_dicts, to_raw_inputs
from core.sessions import session_index_for_start, session_start, time_to_minutes
from core.validate_input import INVALID_INPUT_MESSAGE
from core.verifier import verify_timetable

# U1: the whole palette, defined once.
THEME = {
    "primary": "#1F4E79",   # navy: headings, current step, primary buttons
    "accent": "#1A9E8F",    # teal: highlights, links, cards
    "success": "#2E8B57",   # green: done steps, "Looks good", verified
    "warning": "#E0A100",   # amber: soft costs and warnings
    "danger": "#C0392B",    # red: hard violations and errors
}

INFO_BLUE = "#2F80ED"       # info badges only (not part of the five-colour palette)

CSS = """
<style>
.block-container { padding-top: 2rem; max-width: 1100px; }
h1, h2, h3 { color: %(primary)s; }
.app-header { background: linear-gradient(135deg, %(primary)s, %(accent)s); color: #fff;
  padding: 1.4rem 1.6rem; border-radius: 14px; margin-bottom: 1.2rem; }
.app-header h1 { color: #fff; margin: 0; font-size: 2rem; }
.app-header p { margin: .3rem 0 0 0; font-size: 1.05rem; opacity: .95; }
.tool-card { padding: .4rem .2rem; }
.tool-card h3 { margin: 0 0 .4rem 0; }
.tool-card.timetable h3 { color: %(primary)s; }
.tool-card.seating h3 { color: %(accent)s; }
.tool-card .icon { font-size: 2.2rem; }
.stepper { display: flex; flex-wrap: wrap; gap: .5rem; align-items: flex-start; margin: .5rem 0 .2rem 0; }
.stepper .step { display: flex; flex-direction: column; align-items: center; flex: 1 1 70px; min-width: 56px; }
.stepper .circle { width: 34px; height: 34px; border-radius: 50%%; display: flex; align-items: center;
  justify-content: center; font-weight: 700; border: 2px solid #C5CCD6; color: #7A8594; background: #fff; }
.stepper .label { font-size: .75rem; text-align: center; margin-top: .25rem; color: #7A8594; }
.stepper .step-done .circle { background: %(success)s; border-color: %(success)s; color: #fff; }
.stepper .step-done .label { color: %(success)s; }
.stepper .step-current .circle { background: %(primary)s; border-color: %(primary)s; color: #fff;
  box-shadow: 0 0 0 4px rgba(31,78,121,.2); }
.stepper .step-current .label { color: %(primary)s; font-weight: 700; }
.stepper .step-todo .circle { background: #EEF0F3; }
.step-count { color: #5B6573; font-size: .9rem; margin-bottom: .6rem; }
@media (max-width: 640px) {
  .stepper .label { display: none; }
  .stepper .step { flex: 1 1 36px; min-width: 36px; }
  .stepper .circle { width: 28px; height: 28px; font-size: .8rem; }
  .app-header h1 { font-size: 1.5rem; }
}
.badge { display: inline-block; padding: .1rem .55rem; border-radius: 999px; font-size: .78rem;
  font-weight: 700; color: #fff; margin-right: .4rem; }
.badge-hard { background: %(danger)s; }
.badge-soft { background: %(warning)s; color: #1C2833; }
.badge-info { background: %(info)s; }
.badge-ok { background: %(success)s; }
.nav-current { background: %(primary)s; color: #fff; border-radius: 8px; padding: .4rem .7rem;
  font-weight: 700; margin: .15rem 0; }
.issue-line { margin: .3rem 0; }
</style>
""" % dict(THEME, info=INFO_BLUE)

NAV_PAGES = [
    ("Home", "app.py"),
    ("Timetable Scheduler", "pages/1_Timetable_Scheduler.py"),
    ("Seating Arrangement", "pages/2_Seating_Arrangement.py"),
    ("User Guide", "pages/3_User_Guide.py"),
]


def inject_css():
    """Add the app's CSS to the page (U1). Call once per page run."""
    st.markdown(CSS, unsafe_allow_html=True)


def render_sidebar(current_page):
    """U2/G6: slim navigation with the current page highlighted, then a collapsed glossary.

    current_page is one of "Home", "Timetable Scheduler", "Seating Arrangement", "User Guide".
    """
    with st.sidebar:
        st.markdown("**" + user_guide.APP_NAME + "**")
        for label, path in NAV_PAGES:
            if label == current_page:
                st.markdown('<div class="nav-current">' + html.escape(label) + "</div>",
                            unsafe_allow_html=True)
            else:
                st.page_link(path, label=label)
        with st.expander("Help — Glossary", expanded=False):
            for term, text in user_guide.GLOSSARY.items():
                st.markdown("**" + term + "**: " + text)


def render_header(title, subtitle):
    """Page header band with the title and a one-line subtitle."""
    st.markdown('<div class="app-header"><h1>' + html.escape(title) + "</h1><p>"
                + html.escape(subtitle) + "</p></div>", unsafe_allow_html=True)


def render_stepper(current_step, steps):
    """U3: numbered circles; done = green check, current = highlighted, todo = grey.

    current_step is 1-based; steps is the list of short labels. Also prints "Step k of n".
    """
    pieces = ['<div class="stepper">']
    for number, label in enumerate(steps, start=1):
        if number < current_step:
            state, symbol = "step-done", "&#10003;"
        elif number == current_step:
            state, symbol = "step-current", str(number)
        else:
            state, symbol = "step-todo", str(number)
        pieces.append('<div class="step %s"><div class="circle">%s</div><div class="label">%s</div></div>'
                      % (state, symbol, html.escape(str(label))))
    pieces.append("</div>")
    pieces.append('<div class="step-count">Step %d of %d</div>' % (current_step, len(steps)))
    st.markdown("".join(pieces), unsafe_allow_html=True)


def severity_badge(kind, rule_code):
    """U5: HTML pill with the rule code. kind: "hard" (red), "soft" (amber), "info" (blue);
    "ok" (green) is used for passed checks."""
    if kind not in ("hard", "soft", "info", "ok"):
        kind = "info"
    names = {"hard": "Hard", "soft": "Soft", "info": "Info", "ok": "OK"}
    return '<span class="badge badge-%s" title="%s">%s %s</span>' % (
        kind, names[kind] + " rule", html.escape(str(rule_code)), names[kind].lower())


def format_size(number_of_bytes):
    """File size such as '8.2 KB'."""
    if number_of_bytes < 1024:
        return "%d B" % number_of_bytes
    return "%.1f KB" % (number_of_bytes / 1024)


def downloads_card(files):
    """U6: one bordered "Download your files" card, one st.download_button per file.

    files = list of (label, file_name, data, mime). The button text shows the file name and size.
    """
    with st.container(border=True):
        st.subheader("Download your files")
        for label, file_name, data, mime in files:
            size = len(data) if isinstance(data, (bytes, bytearray)) else len(str(data).encode("utf-8"))
            left, right = st.columns([2, 3])
            left.markdown("**" + label + "**")
            right.download_button(file_name + " · " + format_size(size), data=data,
                                  file_name=file_name, mime=mime, key="dl_" + file_name,
                                  width="stretch")


def step_intro(steps, step_number):
    """Title, one-sentence explanation and the "What does this mean?" expander of a step."""
    info = steps[step_number - 1]
    st.subheader("Step %d. %s" % (step_number, info["title"]))
    st.write(info["explain"])
    with st.expander("What does this mean?"):
        st.write(info["meaning"])


def show_help_example(key):
    """One-line example caption under a widget (U7)."""
    st.caption(user_guide.HELP[key][1])


def show_errors(errors):
    """G5: styled error table (file, row, column, message, fix) under the invalid-input message."""
    st.error(INVALID_INPUT_MESSAGE)
    rows = []
    for error in errors:
        rows.append({"File": error.get("file", ""), "Row": str(error.get("row", "")),
                     "Column": error.get("column", ""), "Problem": error.get("message", ""),
                     "How to fix": error.get("fix", "")})
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def show_looks_good(text=""):
    """U7: green confirmation after a valid Submit."""
    st.success(user_guide.LOOKS_GOOD + (" " + text if text else ""))


def show_readiness(items):
    """Readiness lines with severity badges: error = hard, warning = soft, ok = ok."""
    kinds = {"error": "hard", "warning": "soft", "ok": "ok"}
    for item in items:
        badge = severity_badge(kinds.get(item["level"], "info"), item["rule"])
        st.markdown('<div class="issue-line">' + badge + html.escape(item["message"]) + "</div>",
                    unsafe_allow_html=True)


def nav_buttons(step_key, is_valid, last_step=7):
    """Back and Next buttons. Back is hidden on step 1, Next is hidden on the last step (U9);
    Next is disabled until the step is valid (G2)."""
    step = st.session_state[step_key]
    back_col, next_col = st.columns(2)
    if step > 1:
        if back_col.button("Back", key=step_key + "_back"):
            st.session_state[step_key] = step - 1
            st.rerun()
    if step < last_step:
        if next_col.button("Next", key=step_key + "_next", type="primary", disabled=not is_valid):
            st.session_state[step_key] = step + 1
            st.rerun()


# ---------------------------------------------------------------------------
# Session-state helpers shared by both tool pages (formerly core/ui_helpers.py)
# ---------------------------------------------------------------------------

STEP_COUNT = 7


def fresh_valid():
    """A step -> bool dict with every step invalid."""
    return {step: False for step in range(1, STEP_COUNT + 1)}


def reset_timetable_results():
    """Forget any generated timetable (used when an earlier input changes).

    The hand-off to Seating is forgotten too (D7): Seating may only use the timetable
    the scheduler currently shows as verified, never one made from older inputs.
    """
    st.session_state["handoff_timetable"] = None
    st.session_state["handoff_inputs"] = None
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
    """T7: complete an uploaded timetable using the settings (session_index, student_count).

    The uploaded end time is KEPT, so an end that is not start + duration is reported as a
    T2 clash instead of being changed silently. Exams that do not start on a session start
    get session_index -1; the clash module reports them as T2 clashes. No exam_end call is
    made here, so an exam passing midnight cannot crash. Returns NEW entries.
    """
    filled = []
    for entry in entries:
        index = session_index_for_start(settings, inputs.courses, entry.start)
        filled.append(dataclasses.replace(
            entry, session_index=-1 if index is None else index,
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
