"""Seating Arrangement: the seven steps of G4.

st.session_state keys (prefix se_ = this page; shared keys are written by app.py / the scheduler)
-------------------------------------------------------------------------------------------------
se_step          int 1-7, the step being shown.
se_valid         dict step -> bool; Next is enabled only when the current step is True.
se_timetable     list[TimetableEntry] | None, the timetable to seat (D7).
se_source        "handoff" | "upload", where se_timetable came from.
se_campus        dict {buildings, rooms, blocked} | None, validated campus files (step 2).
se_people        dict {students, attendance} | None, validated students and attendance (step 3).
se_inputs        ExamInputs | None, built from the timetable (courses, duration = end - start),
                 the campus and the people.
se_run_timetable list[TimetableEntry] | None, se_timetable with session numbers and counts filled in.
se_errors        list[dict], CSV errors of the last failed check.
se_gap           int >= 1, the empty-row gap (step 4).
se_method_label  str, method chosen in step 4 (shown again in step 6).
se_limit         float, time limit chosen in step 4.
se_seed          int, GA seed.
se_method        widget key (radio) of the method in step 6.
se_time_limit    widget key (number input) of the time limit in seconds in step 6.
se_readiness     dict {"items": list of readiness lines} (step 5).
se_result        SolverResult | None, the last seating run.
Widget keys (inside forms unless noted):
se_sample_1, se_sample_2, se_sample_3   "Load sample data" buttons of the empty states (outside forms).
se_form_timetable, se_form_campus, se_form_students, se_form_settings, se_form_generate   step forms.
tpl_<file name>          template download buttons (outside forms).
se_source_choice         radio, scheduler timetable or upload (step 1).
se_method_setting        radio, method (step 4); copied to se_method_label on Save settings.
se_time_limit_setting    number input, seconds (step 4); copied to se_limit.
se_seed_setting          number input, GA seed (step 4); copied to se_seed.
se_method                radio, method (step 6).
se_time_limit            number input, seconds (step 6).
se_day                   selectbox "Day" of the seating preview (step 7, outside forms).
dl_<file name>           download buttons of the downloads card (step 7, and the run report of a failed run).
se_step_back, se_step_next   Back / Next buttons made by nav_buttons.
Shared:
sample_loaded, handoff_timetable and handoff_inputs (written by the scheduler / the sample button).
"""

import copy
import html

import streamlit as st

from core import clash, user_guide
from core.excel_export import human_method_name, human_outcome, run_report_txt, seating_xlsx
from core.models import OUTCOME_VERIFIED
from core.seating_backtracking import solve_mrv_fc, solve_plain
from core.seating_ga import MAX_GENERATIONS, solve_ga
from core.models import timetable_to_dicts, to_raw_inputs
from core.theme import (build_seating_inputs, downloads_card, fresh_valid, inject_css,
                        load_sample_into_state, nav_buttons, render_sidebar, render_stepper,
                        reset_seating_results, seating_frame, sessions_of, severity_badge,
                        show_errors, show_help_example, show_looks_good, show_readiness,
                        step_intro, uploads_to_attendance)
from core.verifier import verify_timetable
from core.validate_input import (csv_templates, validate_campus,
                                 validate_students_and_attendance, validate_timetable_upload)

st.set_page_config(page_title="Smart Exam Planner", page_icon=":material/event_available:",
                   layout="wide")
inject_css()
render_sidebar("Seating Arrangement")

STEPS = user_guide.SEATING_STEPS
HELP = user_guide.HELP
MSG = user_guide.MSG
METHODS = {"Plain backtracking": "plain", "MRV + forward checking": "mrv_fc",
           "Genetic algorithm": "ga"}
SOURCE_HANDOFF = "Use the timetable from the Timetable Scheduler"
SOURCE_UPLOAD = "Upload a timetable file"

DEFAULTS = {
    "se_step": 1, "se_timetable": None, "se_source": "upload", "se_campus": None,
    "se_people": None, "se_inputs": None, "se_run_timetable": None, "se_errors": [],
    "se_gap": 1, "se_method_label": "MRV + forward checking", "se_limit": 60.0, "se_seed": 42,
    "se_readiness": {}, "se_result": None, "sample_loaded": False,
    "handoff_timetable": None, "handoff_inputs": None,
}
for key, value in DEFAULTS.items():
    st.session_state.setdefault(key, copy.copy(value))
if "se_valid" not in st.session_state:
    st.session_state["se_valid"] = fresh_valid()

state = st.session_state
valid = state["se_valid"]


def adopt_handoff():
    """D7: start from the scheduler's clash-free timetable and its campus and people."""
    timetable, inputs = state["handoff_timetable"], state["handoff_inputs"]
    state["se_timetable"] = timetable
    state["se_source"] = "handoff"
    valid[1] = True
    if inputs is not None:
        state["se_campus"] = {"buildings": inputs.buildings, "rooms": inputs.rooms,
                              "blocked": inputs.blocked}
        state["se_people"] = {"students": inputs.students, "attendance": inputs.attendance}
        valid[2] = valid[3] = valid[4] = True
    state["se_inputs"] = None
    reset_seating_results()


def drop_handoff():
    """D7: the scheduler withdrew its timetable (its inputs changed), so forget it here too."""
    state["se_timetable"] = None
    state["se_source"] = "upload"
    state["se_inputs"] = None
    valid[1] = False
    valid[5] = False
    reset_seating_results()
    state["se_step"] = 1


# A new or changed hand-off replaces an earlier hand-off timetable (never an uploaded one).
handoff = state["handoff_timetable"]
if handoff and (state["se_timetable"] is None or
                (state["se_source"] == "handoff" and state["se_timetable"] is not handoff)):
    adopt_handoff()
elif not handoff and state["se_source"] == "handoff" and state["se_timetable"] is not None:
    drop_handoff()


def sync_inputs():
    """Build the seating ExamInputs from timetable + campus + people (courses from the timetable)."""
    if state["se_timetable"] and state["se_campus"] and state["se_people"]:
        inputs, filled = build_seating_inputs(state["se_timetable"], state["se_campus"], state["se_people"])
        state["se_inputs"], state["se_run_timetable"] = inputs, filled
    else:
        state["se_inputs"], state["se_run_timetable"] = None, None


def sample_shortcut(key):
    """U8: friendly hint and a Load sample data button for empty states."""
    st.info(user_guide.EMPTY_STATE_HINT)
    if st.button("Load sample data", key=key, help=user_guide.SAMPLE_BUTTON_HELP):
        with st.spinner(user_guide.SAMPLE_SPINNER):
            load_sample_into_state()
        st.rerun()


def template_row(names):
    """G5: template download buttons (outside forms)."""
    templates = csv_templates()
    for column, name in zip(st.columns(len(names)), names):
        file_name = name.replace("<course_code>", "C001")
        column.download_button("Template: " + file_name, data=templates[name], file_name=file_name,
                               mime="text/csv", key="tpl_" + name, width="stretch")


# ---------------------------------------------------------------------------
# Steps 1-5
# ---------------------------------------------------------------------------

def show_sessions(timetable):
    """Show the sessions found in a timetable (S1: same date and start time = one session)."""
    rows = []
    for day, start in sessions_of(timetable):
        codes = [e.course_code for e in timetable if e.date == day and e.start == start]
        rows.append({"Date": day.isoformat(), "Start": start.strftime("%H:%M"),
                     "Courses": ", ".join(sorted(codes))})
    st.dataframe(rows, hide_index=True, width="stretch")


def step_timetable():
    """Step 1 (S1, D7): the scheduler's timetable or an upload."""
    if state["se_timetable"] is None and not state["sample_loaded"]:
        sample_shortcut("se_sample_1")
    options = [SOURCE_HANDOFF, SOURCE_UPLOAD] if state["handoff_timetable"] else [SOURCE_UPLOAD]
    with st.form("se_form_timetable"):
        source = st.radio("Where is the timetable?", options, key="se_source_choice", help=HELP["source"][0])
        show_help_example("source")
        upload = st.file_uploader("Timetable file", type=["csv", "xlsx"], help=HELP["timetable_file"][0])
        show_help_example("timetable_file")
        submitted = st.form_submit_button("Load timetable", type="primary")
    template_row(["timetable_upload.csv"])
    if submitted:
        if source == SOURCE_HANDOFF:
            adopt_handoff()
        elif upload is None:
            valid[1] = False
            st.error(MSG["se_upload_first"])
        else:
            entries, errors = validate_timetable_upload(upload, upload.name, None)
            if errors:
                valid[1] = False
                show_errors(errors)
            else:
                state["se_timetable"], state["se_source"] = entries, "upload"
                state["se_inputs"] = None
                valid[1] = True
                people = state["se_people"]
                if people and not all(e.course_code in people["attendance"] for e in entries):
                    valid[3] = False  # attendance for the new courses is needed
                reset_seating_results()
    if valid[1] and state["se_timetable"]:
        timetable = state["se_timetable"]
        show_looks_good(MSG["se_timetable_ok"] % (len(timetable), len(sessions_of(timetable))))
        show_sessions(timetable)


def step_campus():
    """Step 2 (S2, D6): campus files, prefilled from the scheduler or the sample."""
    if state["se_campus"] is None and not state["sample_loaded"]:
        sample_shortcut("se_sample_2")
    template_row(["buildings.csv", "rooms.csv", "blocked.csv"])
    with st.form("se_form_campus"):
        buildings_file = st.file_uploader("buildings.csv", type="csv", help=HELP["buildings_file"][0])
        show_help_example("buildings_file")
        rooms_file = st.file_uploader("rooms.csv", type="csv", help=HELP["rooms_file"][0])
        show_help_example("rooms_file")
        blocked_file = st.file_uploader("blocked.csv", type="csv", help=HELP["blocked_file"][0])
        show_help_example("blocked_file")
        submitted = st.form_submit_button("Check campus files", type="primary")
    if submitted:
        if buildings_file is None and rooms_file is None and blocked_file is None and state["se_campus"]:
            st.info(MSG["no_new_campus"])
        else:
            campus, errors = validate_campus(buildings_file, rooms_file, blocked_file) \
                if None not in (buildings_file, rooms_file, blocked_file) else (None, [])
            if None in (buildings_file, rooms_file, blocked_file):
                names = ["buildings.csv", "rooms.csv", "blocked.csv"]
                files = [buildings_file, rooms_file, blocked_file]
                errors = [{"file": n, "row": "", "column": "", "message": MSG["file_missing"],
                           "fix": MSG["upload_file_fix"] % n} for n, f in zip(names, files) if f is None]
            if errors:
                state["se_campus"], valid[2] = None, False
                show_errors(errors)
            else:
                state["se_campus"], valid[2] = campus, True
                state["se_inputs"] = None
                reset_seating_results()
    if valid[2] and state["se_campus"]:
        campus = state["se_campus"]
        show_looks_good(MSG["se_campus_ok"] % (len(campus["buildings"]), len(campus["rooms"])))


def step_students():
    """Step 3 (S2, S6): students and attendance for the courses on the timetable."""
    if state["se_people"] is None and not state["sample_loaded"]:
        sample_shortcut("se_sample_3")
    codes = sorted(set(e.course_code for e in state["se_timetable"]))
    st.caption(MSG["se_need_files"] + ", ".join("attendance_%s.csv" % c for c in codes))
    template_row(["students.csv", "attendance_<course_code>.csv"])
    with st.form("se_form_students"):
        students_file = st.file_uploader("students.csv", type="csv", help=HELP["students_file"][0])
        show_help_example("students_file")
        attendance_files = st.file_uploader("Attendance files (one per course)", type="csv",
                                            accept_multiple_files=True, help=HELP["attendance_files"][0])
        show_help_example("attendance_files")
        submitted = st.form_submit_button("Check files", type="primary")
    if submitted:
        if students_file is None and not attendance_files and state["se_people"] \
                and all(c in state["se_people"]["attendance"] for c in codes):
            st.info(MSG["no_new_people"])
            valid[3] = True
        else:
            attendance, name_errors = uploads_to_attendance(attendance_files)
            if students_file is None:
                people, errors = None, [{"file": "students.csv", "row": "", "column": "",
                                         "message": MSG["file_missing"],
                                         "fix": MSG["upload_file_fix"] % "students.csv"}]
                errors += name_errors
            else:
                people, errors = validate_students_and_attendance(students_file, attendance, codes)
                errors = name_errors + errors
            if errors or people is None:
                state["se_people"], valid[3] = None, False
                show_errors(errors)
            else:
                state["se_people"], valid[3] = people, True
                state["se_inputs"] = None
                reset_seating_results()
    if valid[3] and state["se_people"]:
        people = state["se_people"]
        show_looks_good(MSG["se_students_ok"] % len(people["students"]))


def step_settings():
    """Step 4 (S4): empty-row gap, method, time limit, seed."""
    with st.form("se_form_settings"):
        gap = st.number_input("Empty-row gap", min_value=1, value=int(state["se_gap"]), step=1,
                              help=HELP["gap"][0])
        show_help_example("gap")
        method = st.radio("Method", list(METHODS), index=list(METHODS).index(state["se_method_label"]),
                          key="se_method_setting", help=HELP["method"][0])
        show_help_example("method")
        left, right = st.columns(2)
        limit = left.number_input("Time limit (seconds)", min_value=1, max_value=3600,
                                  value=int(state["se_limit"]), step=5, key="se_time_limit_setting",
                                  help=HELP["time_limit"][0])
        left.caption(HELP["time_limit"][1])
        seed = right.number_input("GA seed", min_value=0, value=int(state["se_seed"]), step=1,
                                  key="se_seed_setting", help=HELP["seed"][0])
        right.caption(HELP["seed"][1])
        submitted = st.form_submit_button("Save settings", type="primary")
    if submitted:
        changed = int(gap) != int(state["se_gap"])
        state["se_gap"], state["se_method_label"] = int(gap), method
        state["se_limit"], state["se_seed"] = float(limit), int(seed)
        valid[4] = True
        if changed:
            reset_seating_results()
    if valid[4]:
        show_looks_good(MSG["se_settings_ok"] % (state["se_gap"], state["se_method_label"],
                                                    int(state["se_limit"])))


def step_readiness():
    """Step 5 (D19): readiness lines from core.clash with severity badges."""
    sync_inputs()
    if state["se_inputs"] is None:
        # U8: timetable, campus or students missing; show the empty-state hint, not an error.
        valid[5] = False
        sample_shortcut("se_sample_5")
        return
    items = clash.seating_readiness(state["se_inputs"], state["se_run_timetable"], state["se_gap"])
    state["se_readiness"] = {"items": items}
    show_readiness(items)
    blocked = any(item["level"] == "error" for item in items)
    # D19: an uploaded timetable has not been checked by this app, so run the independent
    # verifier on it (T3/T4: overlaps, at most 2 exams a day) and block on its violations.
    if state["se_source"] == "upload" and state["se_inputs"] is not None:
        rule_breaks = verify_timetable(to_raw_inputs(state["se_inputs"], None),
                                       timetable_to_dicts(state["se_run_timetable"]), ())
        for item in rule_breaks:
            badge = severity_badge("hard", item.get("rule", "T4"))
            st.markdown('<div class="issue-line">' + badge + html.escape(
                str(item.get("detail", item))) + "</div>", unsafe_allow_html=True)
        if rule_breaks:
            blocked = True
            st.error(MSG["se_upload_overlap"])
    valid[5] = not blocked
    if blocked:
        st.error(MSG["fix_red"])
    else:
        show_looks_good(MSG["ready_seating"])


# ---------------------------------------------------------------------------
# Step 6: generate
# ---------------------------------------------------------------------------

def run_seating(method, limit, seed):
    """Run the chosen seating solver with a status line and, for the GA, a progress bar (U4)."""
    inputs, timetable, gap = state["se_inputs"], state["se_run_timetable"], state["se_gap"]
    name = human_method_name(method)
    sessions = len(sessions_of(timetable))
    with st.status("Solving with %s…" % name, expanded=True) as status:
        st.write(MSG["se_solving_note"] % sessions)
        if method == "ga":
            bar = st.progress(0.0, text="Session 1 of %d" % sessions)
            progress = {"session": 1, "last": -1}

            def show_progress(generation, best_violations, best_rooms):
                """GA progress callback. The generation restarts for every session."""
                if generation <= progress["last"]:
                    progress["session"] += 1
                progress["last"] = generation
                fraction = (progress["session"] - 1 + min(generation / MAX_GENERATIONS, 1.0)) / sessions
                bar.progress(min(fraction, 1.0), text="Session %d of %d, generation %d" % (
                    min(progress["session"], sessions), sessions, generation))

            result = solve_ga(inputs, timetable, gap, limit, seed, show_progress)
        elif method == "mrv_fc":
            result = solve_mrv_fc(inputs, timetable, gap, limit)
        else:
            result = solve_plain(inputs, timetable, gap, limit)
        status.update(label="Finished: " + human_outcome(result.outcome), state="complete")
    return result


def step_generate():
    """Step 6: Generate seating (S7: all sessions in one run)."""
    sync_inputs()
    st.write(MSG["se_gap_note"] % state["se_gap"])
    with st.form("se_form_generate"):
        method_label = st.radio("Method", list(METHODS), index=list(METHODS).index(state["se_method_label"]),
                                key="se_method", help=HELP["method"][0])
        show_help_example("method")
        limit = st.number_input("Time limit (seconds)", min_value=1, max_value=3600,
                                value=int(state["se_limit"]), step=5, key="se_time_limit",
                                help=HELP["time_limit"][0])
        show_help_example("time_limit")
        submitted = st.form_submit_button("Generate seating", type="primary")
    if submitted:
        state["se_method_label"], state["se_limit"] = method_label, float(limit)
        result = run_seating(METHODS[method_label], float(limit), int(state["se_seed"]))
        state["se_result"] = result
        valid[6] = result.outcome == OUTCOME_VERIFIED
        if valid[6]:
            state["se_step"] = 7
            st.rerun()
    result = state["se_result"]
    if result is not None and result.outcome != OUTCOME_VERIFIED:
        st.error(human_outcome(result.outcome))
        st.write(user_guide.OUTCOME_HELP[result.outcome])
        st.write(user_guide.NOT_VERIFIED_NOTE)
        for item in (result.violations or [])[:5]:
            st.caption(str(item.get("detail", item)) if isinstance(item, dict) else str(item))
        # A run_report.txt is offered for every run, also when no plan was found.
        st.caption(MSG["se_failed_card"])
        downloads_card([("Run report", "run_report.txt",
                         run_report_txt(result, "Seating Arrangement", 0, 0, []), "text/plain")])


# ---------------------------------------------------------------------------
# Step 7: review and download
# ---------------------------------------------------------------------------

def step_review():
    """Step 7: verification result, What happened, seating per day, downloads."""
    result, timetable = state["se_result"], state["se_run_timetable"]
    sessions = len(sessions_of(timetable))
    st.success(MSG["se_verified"] % sessions)
    with st.container(border=True):
        st.markdown("**What happened**")
        st.write("Method: %s. Time taken: %.1f seconds. Outcome: %s." % (
            human_method_name(result.method), result.duration_seconds, human_outcome(result.outcome)))
        st.write(user_guide.OUTCOME_HELP[result.outcome])
        st.write(MSG["se_what_happened"] % (
            len(set(seat.roll_no for seat in result.plan)), sessions))

    st.markdown("#### " + MSG["se_by_day"])
    frame = seating_frame(result.plan)
    days = sorted(set(seat.date for seat in result.plan))
    picked = st.selectbox("Day", days, format_func=lambda d: d.isoformat(), key="se_day",
                          help=HELP["seat_day"][0])
    st.caption(HELP["seat_day"][1])
    seats_that_day = [seat for seat in result.plan if seat.date == picked]
    day_frame = seating_frame(seats_that_day).sort_values(["Start", "Room", "Row", "Seat"])
    st.dataframe(day_frame, hide_index=True, width="stretch",
                 column_config={"Row": st.column_config.NumberColumn("Row", format="%d"),
                                "Seat": st.column_config.NumberColumn("Seat", format="%d")})
    st.caption(MSG["se_seats_that_day"] % (len(seats_that_day), picked.isoformat(), len(frame)))

    report = run_report_txt(result, "Seating Arrangement", 0, 0, [])
    files = [("Seating (Excel)", "seating.xlsx", seating_xlsx(timetable, result.plan),
              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
             ("Run report", "run_report.txt", report, "text/plain")]
    for name, data in csv_templates().items():
        files.append(("CSV template", name.replace("<course_code>", "C001"), data, "text/csv"))
    downloads_card(files)


# ---------------------------------------------------------------------------
# Page body
# ---------------------------------------------------------------------------

st.title("Seating Arrangement")
step = state["se_step"]
if step == 7 and (state["se_result"] is None or state["se_result"].outcome != OUTCOME_VERIFIED
                  or state["se_run_timetable"] is None):
    step = state["se_step"] = 6
RENDERERS = {1: step_timetable, 2: step_campus, 3: step_students, 4: step_settings,
             5: step_readiness, 6: step_generate, 7: step_review}
render_stepper(step, [s["short"] for s in STEPS])
step_intro(STEPS, step)
RENDERERS[step]()
st.divider()
nav_buttons("se_step", valid[step])
