"""Timetable Scheduler: the seven steps of G3.

st.session_state keys (prefix tt_ = this page; the shared keys are written by app.py)
-------------------------------------------------------------------------------------
tt_step         int 1-7, the step being shown.
tt_valid        dict step -> bool; Next is enabled only when the current step is True.
tt_dates        list[date], the exam dates chosen in step 1.
tt_day_start    time, daily start (step 2).
tt_day_end      time, daily end (step 2).
tt_wait         int, waiting period in minutes (step 2).
tt_alpha        float, T6 cost of each exam day (step 2).
tt_beta         float, T6 cost of each student with exams on the same or consecutive days.
tt_courses      DataFrame course_code, duration_minutes (step 3).
tt_inputs       ExamInputs | None, validated students, attendance and campus (step 4).
tt_errors       list[dict], the CSV errors of the last failed check (file,row,column,message,fix).
tt_readiness    dict {"items": list of readiness lines} (step 5).
tt_mode         "generate" | "upload", chosen in step 6.
tt_method       widget key (radio) of the method in step 6.
tt_time_limit   widget key (number input) of the time limit in seconds in step 6.
tt_seed         int, GA seed used by the last run (step 6 widget keeps its own value).
tt_result       SolverResult | None, the last run (or the check of an uploaded timetable).
tt_timetable    list[TimetableEntry] | None, the current timetable (changes only when the user applies a fix).
tt_clashes      list[dict], clashes of tt_timetable (T7), recomputed after every change.
tt_skipped      list[str], course codes the user chose to skip (D15).
tt_fixed_count  int, how many clash fixes the user applied.
tt_check_count  int, how many clashes were found in total (for "What happened").
Widget keys (all inside forms unless noted; Streamlit keeps their values itself):
tt_sample_1, tt_sample_4   "Load sample data" buttons of the empty states (outside forms).
tt_form_dates, tt_form_times, tt_form_courses, tt_form_students, tt_form_generate   the step forms.
tpl_<file name>            template download buttons (outside forms).
tt_mode_choice  radio, "Generate a new timetable" or "Check my own timetable" (step 6).
tt_method       radio, method (step 6).
tt_time_limit   number input, seconds (step 6).
tt_seed_input   number input, GA seed (step 6).
tt_choice_<n>_<course>_<rule>   selectbox "Move this exam to" of clash n (step 7).
tt_apply_<n>_<course>_<rule>    "Apply" button of clash n (step 7).
dl_<file name>  download buttons of the downloads card (step 7, and the run report of a failed run).
tt_step_back, tt_step_next   Back / Next buttons made by nav_buttons.
Shared:
sample_loaded, handoff_timetable (set here when the timetable is clash-free and verified,
cleared when an earlier input changes or step 7 shows clashes),
handoff_inputs (the ExamInputs behind it).
"""

import copy
from datetime import date, time

import pandas as pd
import streamlit as st

from core import clash, user_guide
from core.excel_export import (human_method_name, human_outcome, run_report_txt,
                               timetable_xlsx)
from core.models import OUTCOME_VERIFIED, SolverResult, TimetableSettings
from core.scheduler_backtracking import solve_mrv_fc, solve_plain
from core.scheduler_ga import MAX_GENERATIONS, solve_ga
from core.sessions import longest_duration, session_times, sessions_per_day
from core.theme import (courses_to_frame, dates_between, downloads_card, fill_uploaded_entries,
                        fresh_valid, inject_css, load_sample_into_state, nav_buttons,
                        render_sidebar, render_stepper, reset_timetable_results, severity_badge,
                        show_errors, show_help_example, show_looks_good, show_readiness,
                        slot_label, step_intro, timetable_frame, uploads_to_attendance,
                        verify_entries)
from core.validate_input import (csv_templates, validate_all, validate_courses,
                                 validate_courses_table, validate_timetable_upload)

st.set_page_config(page_title="Smart Exam Planner", page_icon=":material/event_available:",
                   layout="wide")
inject_css()
render_sidebar("Timetable Scheduler")

STEPS = user_guide.TIMETABLE_STEPS
HELP = user_guide.HELP
MSG = user_guide.MSG
METHODS = {"Plain backtracking": "plain", "MRV + forward checking": "mrv_fc",
           "Genetic algorithm": "ga"}
MODE_GENERATE = "Generate a new timetable"
MODE_CHECK = "Check my own timetable"
NOT_VERIFIED = "not_verified"   # honest label for a timetable that still has clashes

DEFAULTS = {
    "tt_step": 1, "tt_dates": [], "tt_day_start": time(9, 0), "tt_day_end": time(18, 0),
    "tt_wait": 30, "tt_alpha": 1.0, "tt_beta": 1.0, "tt_courses": None, "tt_inputs": None,
    "tt_errors": [], "tt_readiness": {}, "tt_mode": "generate", "tt_seed": 42,
    "tt_result": None, "tt_timetable": None, "tt_clashes": [], "tt_skipped": [],
    "tt_fixed_count": 0, "tt_check_count": 0, "sample_loaded": False,
    "handoff_timetable": None, "handoff_inputs": None,
}
for key, value in DEFAULTS.items():
    st.session_state.setdefault(key, copy.copy(value))
if "tt_valid" not in st.session_state:
    st.session_state["tt_valid"] = fresh_valid()

state = st.session_state
valid = state["tt_valid"]


def current_settings():
    """Build the TimetableSettings from the values saved in steps 1 and 2."""
    return TimetableSettings(list(state["tt_dates"]), state["tt_day_start"], state["tt_day_end"],
                             int(state["tt_wait"]), float(state["tt_alpha"]), float(state["tt_beta"]))


def invalidate_from_courses():
    """A change of courses makes the uploaded data and every result stale."""
    state["tt_inputs"] = None
    valid[4] = False
    valid[5] = False
    reset_timetable_results()


def sample_shortcut(key):
    """U8: friendly hint and a Load sample data button for empty states."""
    st.info(user_guide.EMPTY_STATE_HINT)
    if st.button("Load sample data", key=key, help=user_guide.SAMPLE_BUTTON_HELP):
        with st.spinner(user_guide.SAMPLE_SPINNER):
            load_sample_into_state()
        st.rerun()


def template_row(names):
    """G5: template download buttons for the files of a step (outside forms)."""
    templates = csv_templates()
    columns = st.columns(len(names))
    for column, name in zip(columns, names):
        file_name = name.replace("<course_code>", "C001")
        column.download_button("Template: " + file_name, data=templates[name], file_name=file_name,
                               mime="text/csv", key="tpl_" + name, width="stretch")


# ---------------------------------------------------------------------------
# Steps 1-5: inputs
# ---------------------------------------------------------------------------

def step_dates():
    """Step 1 (T1): choose the exam dates."""
    if not valid[1] and not state["sample_loaded"]:
        sample_shortcut("tt_sample_1")
    dates = state["tt_dates"]
    with st.form("tt_form_dates"):
        first, last = st.columns(2)
        start = first.date_input("First exam day", value=dates[0] if dates else date.today(),
                                 help=HELP["start_date"][0])
        first.caption(HELP["start_date"][1])
        end = last.date_input("Last exam day", value=dates[-1] if dates else date.today(),
                              help=HELP["end_date"][0])
        last.caption(HELP["end_date"][1])
        weekends = st.checkbox("Include weekends", value=any(d.weekday() >= 5 for d in dates),
                               help=HELP["weekends"][0])
        show_help_example("weekends")
        submitted = st.form_submit_button("Save dates", type="primary")
    if submitted:
        chosen = dates_between(start, end, weekends) if end >= start else []
        if end < start:
            valid[1] = False
            st.error(MSG["tt_last_before_first"])
        elif not chosen:
            valid[1] = False
            st.error(MSG["tt_no_weekday"])
        else:
            if chosen != state["tt_dates"]:
                reset_timetable_results()
            state["tt_dates"] = chosen
            valid[1] = True
    if valid[1] and state["tt_dates"]:
        show_looks_good(MSG["tt_dates_ok"] % len(state["tt_dates"]))
        st.write(", ".join(d.strftime("%a %Y-%m-%d") for d in state["tt_dates"]))


def step_times():
    """Step 2 (T1, T2, T6): daily window, waiting period, alpha and beta."""
    with st.form("tt_form_times"):
        left, right = st.columns(2)
        day_start = left.time_input("Day starts", value=state["tt_day_start"], step=900,
                                    help=HELP["day_start"][0])
        left.caption(HELP["day_start"][1])
        day_end = right.time_input("Day ends", value=state["tt_day_end"], step=900,
                                   help=HELP["day_end"][0])
        right.caption(HELP["day_end"][1])
        wait = st.number_input("Waiting period (minutes)", min_value=0, max_value=600,
                               value=int(state["tt_wait"]), step=5, help=HELP["wait"][0])
        show_help_example("wait")
        alpha_col, beta_col = st.columns(2)
        alpha = alpha_col.number_input("alpha: cost per exam day", min_value=0.0, value=float(state["tt_alpha"]),
                                       step=0.5, help=HELP["alpha"][0])
        alpha_col.caption(HELP["alpha"][1])
        beta = beta_col.number_input("beta: cost per student with close exams", min_value=0.0,
                                     value=float(state["tt_beta"]), step=0.5, help=HELP["beta"][0])
        beta_col.caption(HELP["beta"][1])
        submitted = st.form_submit_button("Save times", type="primary")
    if submitted:
        if day_end <= day_start:
            valid[2] = False
            st.error(MSG["tt_day_before_start"])
        else:
            changed = (day_start, day_end, wait) != (state["tt_day_start"], state["tt_day_end"], state["tt_wait"])
            # T6: a timetable optimised for other weights is stale too (the readiness
            # check does not use alpha/beta, so it stays valid).
            weights_changed = (float(alpha), float(beta)) != (float(state["tt_alpha"]), float(state["tt_beta"]))
            state["tt_day_start"], state["tt_day_end"] = day_start, day_end
            state["tt_wait"], state["tt_alpha"], state["tt_beta"] = int(wait), float(alpha), float(beta)
            if changed or weights_changed:
                reset_timetable_results()
            if changed:
                valid[5] = False
            valid[2] = True
    if valid[2]:
        show_looks_good(MSG["tt_times_ok"] % (
            state["tt_day_start"].strftime("%H:%M"), state["tt_day_end"].strftime("%H:%M"),
            state["tt_wait"]))


def show_session_preview(courses):
    """Step 3: the sessions of one day for the saved times and the longest exam (T2)."""
    longest = longest_duration(courses)
    times = session_times(state["tt_day_start"], state["tt_day_end"], longest, int(state["tt_wait"]))
    per_day = sessions_per_day(state["tt_day_start"], state["tt_day_end"], longest, int(state["tt_wait"]))
    st.markdown(MSG["tt_session_preview"] % (longest, state["tt_wait"], per_day))
    if not times:
        st.warning(MSG["tt_day_too_short"])
        return
    preview = pd.DataFrame({"Session": [i + 1 for i in range(len(times))],
                            "Start": [s.strftime("%H:%M") for s, _ in times],
                            "End": [e.strftime("%H:%M") for _, e in times]})
    st.dataframe(preview, hide_index=True, width="stretch")


def step_courses():
    """Step 3 (T1): courses table or courses.csv, then the session preview."""
    saved = state["tt_courses"]
    if saved is None:
        table = pd.DataFrame({"course_code": pd.Series(dtype=str),
                              "duration_minutes": pd.Series(dtype=int)})
    else:
        table = saved
    template_row(["courses.csv"])
    with st.form("tt_form_courses"):
        st.markdown("**Course table** (add rows with the + at the bottom)")
        edited = st.data_editor(
            table, num_rows="dynamic", hide_index=True, width="stretch",
            column_config={
                "course_code": st.column_config.TextColumn("Course code", help=HELP["courses_table"][0]),
                "duration_minutes": st.column_config.NumberColumn(
                    "Duration (minutes)", min_value=1, step=5, help=HELP["courses_table"][0])})
        show_help_example("courses_table")
        uploaded = st.file_uploader("Or upload courses.csv", type="csv", help=HELP["courses_file"][0])
        show_help_example("courses_file")
        submitted = st.form_submit_button("Save courses", type="primary")
    if submitted:
        if uploaded is not None:
            courses, errors = validate_courses(uploaded, "courses.csv")
        else:
            courses, errors = validate_courses_table(edited.copy(), "courses.csv")
        if errors:
            valid[3] = False
            show_errors(errors)
        else:
            frame = courses_to_frame(courses)
            if saved is None or not frame.equals(saved):
                state["tt_courses"] = frame
                invalidate_from_courses()
            valid[3] = True
            if uploaded is not None:
                st.rerun()  # show the uploaded rows in the table
    if valid[3] and state["tt_courses"] is not None:
        count = len(state["tt_courses"])
        show_looks_good(MSG["tt_courses_ok"] % count)
        courses, _ = validate_courses_table(state["tt_courses"], "courses.csv")
        show_session_preview(courses)


def step_students():
    """Step 4 (T1, T5, D6): students, attendance and the campus."""
    inputs = state["tt_inputs"]
    if inputs is None and not state["sample_loaded"]:
        sample_shortcut("tt_sample_4")
    st.markdown(MSG["tt_templates"])
    template_row(["students.csv", "attendance_<course_code>.csv"])
    template_row(["buildings.csv", "rooms.csv", "blocked.csv"])
    with st.form("tt_form_students"):
        st.markdown("##### Students and attendance")
        students_file = st.file_uploader("students.csv", type="csv", help=HELP["students_file"][0])
        show_help_example("students_file")
        attendance_files = st.file_uploader("Attendance files (one per course)", type="csv",
                                            accept_multiple_files=True, help=HELP["attendance_files"][0])
        show_help_example("attendance_files")
        st.markdown("##### Campus (buildings, rooms, blocked seats)")
        buildings_file = st.file_uploader("buildings.csv", type="csv", help=HELP["buildings_file"][0])
        show_help_example("buildings_file")
        rooms_file = st.file_uploader("rooms.csv", type="csv", help=HELP["rooms_file"][0])
        show_help_example("rooms_file")
        blocked_file = st.file_uploader("blocked.csv", type="csv", help=HELP["blocked_file"][0])
        show_help_example("blocked_file")
        submitted = st.form_submit_button("Check files", type="primary")
    if submitted:
        nothing = (students_file is None and not attendance_files and buildings_file is None
                   and rooms_file is None and blocked_file is None)
        if nothing and inputs is not None:
            st.info(MSG["no_new_files"])
        else:
            attendance, name_errors = uploads_to_attendance(attendance_files)
            files = {"buildings": buildings_file, "rooms": rooms_file, "blocked": blocked_file,
                     "courses": state["tt_courses"], "students": students_file,
                     "attendance": attendance}
            new_inputs, errors = validate_all(files)
            errors = name_errors + errors
            if errors or new_inputs is None:
                state["tt_errors"] = errors
                state["tt_inputs"] = None
                valid[4] = False
                valid[5] = False
                show_errors(errors)
            else:
                state["tt_errors"] = []
                state["tt_inputs"] = new_inputs
                valid[4] = True
                reset_timetable_results()
    inputs = state["tt_inputs"]
    if valid[4] and inputs is not None:
        show_looks_good(MSG["tt_students_ok"] % (
            len(inputs.students), len(inputs.courses), len(inputs.rooms)))


def step_readiness():
    """Step 5 (T2, T4, T5): readiness lines from core.clash with severity badges."""
    items = clash.timetable_readiness(state["tt_inputs"], current_settings())
    state["tt_readiness"] = {"items": items}
    show_readiness(items)
    blocked = any(item["level"] == "error" for item in items)
    valid[5] = not blocked
    if blocked:
        st.error(MSG["fix_red"])
    else:
        show_looks_good(MSG["ready_timetable"])


# ---------------------------------------------------------------------------
# Step 6: generate or check
# ---------------------------------------------------------------------------

def run_generate(method, limit, seed, settings):
    """Run the chosen solver with a plain-language status line and, for the GA, a progress bar (U4)."""
    inputs = state["tt_inputs"]
    name = human_method_name(method)
    slots = len(settings.dates) * sessions_per_day(settings.day_start, settings.day_end,
                                                   longest_duration(inputs.courses), settings.wait_minutes)
    with st.status("Solving with %s…" % name, expanded=True) as status:
        st.write(MSG["tt_solving_note"] % slots)
        if method == "ga":
            bar = st.progress(0.0, text="Generation 0 of %d" % MAX_GENERATIONS)

            def show_progress(generation, best_violations, best_cost):
                """GA progress callback: update the bar once per generation."""
                bar.progress(min(generation / MAX_GENERATIONS, 1.0),
                             text="Generation %d of %d, rule breaks left: %s" % (
                                 generation, MAX_GENERATIONS, best_violations))

            result = solve_ga(inputs, settings, limit, seed, show_progress)
        elif method == "mrv_fc":
            result = solve_mrv_fc(inputs, settings, limit)
        else:
            result = solve_plain(inputs, settings, limit)
        status.update(label="Finished: " + human_outcome(result.outcome), state="complete")
    return result


def adopt_timetable(result, timetable, found):
    """Store a new timetable and its clashes, then go to step 7."""
    state["tt_result"] = result
    state["tt_timetable"] = timetable
    state["tt_skipped"] = []
    state["tt_fixed_count"] = 0
    state["tt_check_count"] = found
    valid[6] = True
    state["tt_step"] = 7
    st.rerun()


def step_generate():
    """Step 6: mode, method, time limit, seed and the Generate button."""
    inputs = state["tt_inputs"]
    settings = current_settings()
    with st.form("tt_form_generate"):
        mode = st.radio("What do you want to do?", [MODE_GENERATE, MODE_CHECK], key="tt_mode_choice",
                        help=HELP["mode"][0])
        show_help_example("mode")
        method_label = st.radio("Method", list(METHODS), index=1, key="tt_method", help=HELP["method"][0])
        show_help_example("method")
        left, right = st.columns(2)
        limit = left.number_input("Time limit (seconds)", min_value=1, max_value=3600, value=60,
                                  step=5, key="tt_time_limit", help=HELP["time_limit"][0])
        left.caption(HELP["time_limit"][1])
        seed = right.number_input("GA seed", min_value=0, value=42, step=1, key="tt_seed_input",
                                  help=HELP["seed"][0])
        right.caption(HELP["seed"][1])
        upload = st.file_uploader("Your timetable (only for 'Check my own timetable')",
                                  type=["csv", "xlsx"], help=HELP["timetable_file"][0])
        show_help_example("timetable_file")
        submitted = st.form_submit_button("Generate", type="primary")
    template_row(["timetable_upload.csv"])

    if submitted:
        state["tt_seed"] = int(seed)
        if mode == MODE_CHECK:
            state["tt_mode"] = "upload"
            if upload is None:
                st.error(MSG["tt_upload_first"])
                return
            codes = [c.course_code for c in inputs.courses]
            entries, errors = validate_timetable_upload(upload, upload.name, codes)
            if errors:
                show_errors(errors)  # no solver runs
                return
            timetable = fill_uploaded_entries(entries, inputs, settings)
            clashes = clash.find_clashes(inputs, settings, timetable, [])
            violations = [] if clashes else verify_entries(inputs, settings, timetable, [])
            if not clashes and not violations:
                result = SolverResult(OUTCOME_VERIFIED, MSG["tt_check_method"], timetable, [], 0.0,
                                      {"exams": len(timetable)})
            else:
                # Honest label: not verified yet. It is not invalid_input (the files were fine).
                result = SolverResult(NOT_VERIFIED, MSG["tt_check_method"], None,
                                      violations or clash_reasons(clashes), 0.0,
                                      {"exams": len(timetable)})
            adopt_timetable(result, timetable, len(clashes))
        else:
            state["tt_mode"] = "generate"
            result = run_generate(METHODS[method_label], float(limit), int(seed), settings)
            state["tt_result"] = result
            if result.outcome == OUTCOME_VERIFIED:
                adopt_timetable(result, list(result.plan), 0)
            valid[6] = False
    result = state["tt_result"]
    if result is not None and result.outcome in user_guide.OUTCOME_HELP \
            and result.outcome != OUTCOME_VERIFIED:
        explain_outcome(result, settings)


def explain_outcome(result, settings):
    """G7/OUTCOMES: plain-language reason when no verified plan exists, and the run report
    (a run_report.txt is offered for every run). No plan and no Excel file is shown."""
    st.error(human_outcome(result.outcome))
    st.write(user_guide.OUTCOME_HELP[result.outcome])
    st.write(user_guide.NOT_VERIFIED_NOTE)
    for item in (result.violations or [])[:5]:
        st.caption(str(item.get("detail", item)) if isinstance(item, dict) else str(item))
    report = run_report_txt(result, "Timetable Scheduler", 0, 0, state["tt_skipped"])
    st.caption(MSG["tt_failed_card"])
    downloads_card([("Run report", "run_report.txt", report, "text/plain")])


def clash_reasons(clashes):
    """Describe clashes as reason dicts for run_report_txt (its Reason(s) path)."""
    return [{"rule": c["rule"], "detail": c["detail"]} for c in clashes]


# ---------------------------------------------------------------------------
# Step 7: review, fix, download
# ---------------------------------------------------------------------------

def style_timetable(frame, clash_codes):
    """U5: clashes red, user-moved exams amber."""
    def colour(row):
        if row["Course"] in clash_codes:
            return ["background-color: #F8D7D3"] * len(row)
        if row["Moved by you"]:
            return ["background-color: #FCF0C8"] * len(row)
        return [""] * len(row)
    return frame.style.apply(colour, axis=1)


def apply_fix(clash_item, choice, settings):
    """T7: apply the user's choice, then re-run all checks."""
    inputs = state["tt_inputs"]
    before = len(state["tt_clashes"])
    timetable, skipped = clash.apply_choice(inputs, settings, state["tt_timetable"],
                                            state["tt_skipped"], clash_item["course_code"], choice)
    state["tt_timetable"], state["tt_skipped"] = timetable, skipped
    after = clash.find_clashes(inputs, settings, timetable, skipped)
    state["tt_fixed_count"] += 1
    state["tt_check_count"] += max(0, len(after) - (before - 1))
    st.rerun()


def show_clash(index, item, settings):
    """One clash: badge, rule code, detail, slot picker and Apply button (T7)."""
    inputs = state["tt_inputs"]
    with st.container(border=True):
        st.markdown(severity_badge("hard", item["rule"]) + "**" + item["course_code"] + "**: "
                    + item["detail"], unsafe_allow_html=True)
        slots = item["valid_slots"]
        labels = [slot_label(settings, inputs, slot) for slot in slots] + [user_guide.SKIP_OPTION]
        if not slots:
            st.caption(user_guide.NO_VALID_SLOT)
        key = "tt_choice_%d_%s_%s" % (index, item["course_code"], item["rule"])
        pick_col, apply_col = st.columns([3, 1])
        picked = pick_col.selectbox("Move this exam to", labels, key=key, help=HELP["clash_choice"][0])
        pick_col.caption(HELP["clash_choice"][1])
        if apply_col.button("Apply", key="tt_apply_%d_%s_%s" % (index, item["course_code"], item["rule"]),
                            width="stretch"):
            choice = "skip" if picked == user_guide.SKIP_OPTION else slots[labels.index(picked)]
            apply_fix(item, choice, settings)


def step_review():
    """Step 7: What happened, timetable, clashes, downloads, hand-off to Seating."""
    inputs, settings = state["tt_inputs"], current_settings()
    timetable, skipped = state["tt_timetable"], state["tt_skipped"]
    result = state["tt_result"]
    clashes = clash.find_clashes(inputs, settings, timetable, skipped)
    state["tt_clashes"] = clashes
    violations = [] if clashes else verify_entries(inputs, settings, timetable, skipped)
    clean = not clashes and not violations
    valid[7] = clean

    # G7: What happened, from the CURRENT state (after a check or after fixes), not tt_result.
    if clean:
        outcome_text, outcome_help = human_outcome(OUTCOME_VERIFIED), user_guide.OUTCOME_HELP[OUTCOME_VERIFIED]
    else:
        outcome_text = MSG["tt_not_verified_outcome"] % max(len(clashes), len(violations))
        outcome_help = MSG["tt_not_verified_help"]
    with st.container(border=True):
        st.markdown("**What happened**")
        st.write(MSG["tt_what_happened"] % (human_method_name(result.method),
                                            result.duration_seconds, outcome_text))
        st.write(outcome_help)
        st.write(MSG["tt_what_counts"] % (state["tt_check_count"], state["tt_fixed_count"], len(skipped)))
    if state["tt_mode"] == "upload" and clashes and state["tt_fixed_count"] == 0:
        st.warning(MSG["tt_upload_clashes"] % len(clashes))

    if clean:
        st.markdown("#### " + MSG["tt_heading"])
    else:
        st.markdown("#### " + MSG["tt_heading_unverified"] % max(len(clashes), len(violations)))
    frame = timetable_frame(timetable)
    st.dataframe(style_timetable(frame, set(c["course_code"] for c in clashes)),
                 hide_index=True, width="stretch",
                 column_config={"Students": st.column_config.NumberColumn("Students", format="%d"),
                                "Moved by you": st.column_config.CheckboxColumn("Moved by you")})
    if skipped:
        st.warning(MSG["tt_skipped"] + ", ".join(skipped))

    if clashes:
        st.markdown("#### " + MSG["tt_clashes_heading"])
        st.caption(user_guide.CLASH_HELP)
        for index, item in enumerate(clashes):
            show_clash(index, item, settings)
    elif violations:
        st.error(MSG["tt_verifier_breaks"])
        for item in violations[:5]:
            st.caption(str(item.get("detail", item)))
    else:
        st.success(MSG["tt_all_good"])

    # Run report from the current state: verified once the checks pass, otherwise the clashes
    # are listed under "Reason(s)" (outcome is not invalid_input: the files were fine).
    if clean:
        report_result = SolverResult(OUTCOME_VERIFIED, result.method, timetable, [],
                                     result.duration_seconds, result.stats)
        report = run_report_txt(report_result, "Timetable Scheduler", state["tt_check_count"],
                                state["tt_fixed_count"], skipped)
    else:
        report_result = SolverResult("not_verified", result.method, None,
                                     violations or clash_reasons(clashes),
                                     result.duration_seconds, result.stats)
        report = run_report_txt(report_result, "Timetable Scheduler", state["tt_check_count"],
                                state["tt_fixed_count"], skipped)
    files = []
    if clean:
        files.append(("Timetable (Excel)", "timetable.xlsx", timetable_xlsx(timetable, skipped),
                      "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
    else:
        st.info(MSG["tt_xlsx_later"])
    files.append(("Run report", "run_report.txt", report, "text/plain"))
    for name, data in csv_templates().items():
        files.append(("CSV template", name.replace("<course_code>", "C001"), data, "text/csv"))
    downloads_card(files)

    if not clean:
        # D7: a timetable with clashes is never handed to Seating.
        state["handoff_timetable"] = None
        state["handoff_inputs"] = None
    if clean:
        state["handoff_timetable"] = timetable
        state["handoff_inputs"] = inputs
        st.page_link("pages/2_Seating_Arrangement.py", label=MSG["tt_continue"],
                     icon=":material/arrow_forward:")


# ---------------------------------------------------------------------------
# Page body
# ---------------------------------------------------------------------------

st.title("Timetable Scheduler")
step = state["tt_step"]
if step == 7 and (state["tt_timetable"] is None or state["tt_inputs"] is None or state["tt_result"] is None):
    step = state["tt_step"] = 6
render_stepper(step, [s["short"] for s in STEPS])
step_intro(STEPS, step)

RENDERERS = {1: step_dates, 2: step_times, 3: step_courses, 4: step_students, 5: step_readiness,
             6: step_generate, 7: step_review}
RENDERERS[step]()
st.divider()
nav_buttons("tt_step", valid[step])
