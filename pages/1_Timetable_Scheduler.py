"""Timetable Scheduler: 7-step queued workflow calling core/ only via cloud/jobs.py.

st.session_state keys (prefix tt_ = this page; shared keys documented in app.py)
--------------------------------------------------------------------------------
tt_step                  int 1..7, active wizard step.
tt_valid                 dict step -> bool, controls Next button gating.
tt_dates                 list[date], distinct exam dates (step 1).
tt_day_start             time, daily start time (step 2).
tt_day_end               time, daily end time (step 2).
tt_wait                  int, waiting period 0..120 minutes (step 2).
tt_alpha                 float >= 0, penalty per distinct exam date (step 2).
tt_beta                  float >= 0, penalty per affected student (step 2).
tt_courses               DataFrame(course_code, duration_minutes) (step 3).
tt_inputs                ExamInputs | None, validated students/attendance/campus (step 4).
tt_clean_pending         dict | None, pending formatting fixes awaiting Apply fixes.
tt_errors                list[dict], CSV validation errors from last submit.
tt_gap                   int 0..5, empty-row gap setting (step 5).
tt_max_courses_per_room  int 1..4, max courses per room (step 5).
tt_readiness             dict {"items": list}, informational readiness checks (step 5).
tt_mode                  "generate" | "upload" (step 6).
tt_method_label          str, selected method label.
tt_time_limit_val        int, time limit 5..600 s.
tt_seed                  int, GA seed.
tt_active_run_id         str | None, currently polled/displayed queued run_id.
tt_result                SolverResult | None, latest verified or checked result.
tt_timetable             list[TimetableEntry] | None, current schedule.
tt_original_timetable    list[TimetableEntry] | None, pre-edit schedule for Reset.
tt_editor_rev            int, revision counter for resetting day-editor keys.
tt_clashes               list[dict], detected clashes (T6).
tt_skipped               list[str], exams explicitly skipped by user.
tt_fixed_count           int, count of applied clash fixes.
tt_check_count           int, count of clashes originally found.
tt_worker_id             str, worker that completed the current run.
Shared: sample_loaded, handoff_timetable, handoff_inputs.
"""

from __future__ import annotations

import copy
import dataclasses
from datetime import date, time
from typing import Any

import pandas as pd
import streamlit as st

from cloud import jobs
from cloud.interfaces import OUTCOME_SUCCESS, STATUS_DONE, STATUS_FAILED, STATUS_PENDING, STATUS_RUNNING
from core import theme, user_guide
from ui_components import (
    confirm_load_sample_dialog,
    confirm_start_over_dialog,
    courses_to_frame,
    dates_between,
    detect_manual_timetable_edits,
    downloads_card,
    empty_state_card,
    ensure_services,
    fresh_valid,
    inject_css,
    load_sample_into_state,
    nav_buttons,
    render_cleaning_fixes_card,
    render_sidebar,
    render_status_bar,
    render_stepper,
    reset_timetable_results,
    show_errors,
    show_help_example,
    show_looks_good,
    show_readiness,
    step_intro,
    timetable_frames_by_day,
    uploads_to_attendance,
)

STEPS = user_guide.TIMETABLE_STEPS
HELP = user_guide.HELP
MSG = user_guide.MSG
METHODS = {
    "Auto (best for dataset)": "auto",
    "Plain backtracking": "plain",
    "MRV + forward checking": "mrv_fc",
    "Genetic algorithm": "ga",
}
MODE_GENERATE = "Generate a new timetable"
MODE_CHECK = "Check my own timetable"
NOT_VERIFIED = "not_verified"


def init_state() -> None:
    """Initialize every session_state key used by Timetable Scheduler."""
    defaults: dict[str, Any] = {
        "tt_step": 1,
        "tt_dates": [],
        "tt_day_start": time(9, 0),
        "tt_day_end": time(17, 0),
        "tt_wait": 15,
        "tt_alpha": 1.0,
        "tt_beta": 1.0,
        "tt_courses": None,
        "tt_inputs": None,
        "tt_clean_pending": None,
        "tt_errors": [],
        "tt_gap": 1,
        "tt_max_courses_per_room": 2,
        "tt_readiness": {},
        "tt_mode": "generate",
        "tt_method_label": "Auto (best for dataset)",
        "tt_time_limit_val": 60,
        "tt_seed": 42,
        "tt_active_run_id": None,
        "tt_result": None,
        "tt_timetable": None,
        "tt_original_timetable": None,
        "tt_editor_rev": 0,
        "tt_clashes": [],
        "tt_skipped": [],
        "tt_fixed_count": 0,
        "tt_check_count": 0,
        "tt_worker_id": "local-worker",
        "sample_loaded": False,
        "handoff_timetable": None,
        "handoff_inputs": None,
    }
    for key, val in defaults.items():
        st.session_state.setdefault(key, copy.copy(val))
    st.session_state.setdefault("tt_valid", fresh_valid())


st.set_page_config(
    page_title="Smart Exam Planner — Timetable Scheduler",
    page_icon=":material/calendar_month:",
    layout="wide",
)
init_state()
svc = ensure_services()
inject_css()
render_sidebar("Timetable Scheduler")

state = st.session_state
valid = state["tt_valid"]


def _current_settings() -> Any:
    return jobs.make_timetable_settings(
        list(state["tt_dates"]),
        state["tt_day_start"],
        state["tt_day_end"],
        int(state["tt_wait"]),
        float(state["tt_alpha"]),
        float(state["tt_beta"]),
        int(state["tt_gap"]),
        int(state["tt_max_courses_per_room"]),
    )


def _start_over() -> None:
    for key in list(st.session_state.keys()):
        if key.startswith("tt_"):
            del st.session_state[key]
    st.session_state["handoff_timetable"] = None
    st.session_state["handoff_inputs"] = None
    if "run" in st.query_params:
        del st.query_params["run"]
    init_state()


def _restore_from_query_param() -> None:
    run_id = st.query_params.get("run")
    if not run_id or run_id == state.get("tt_active_run_id"):
        return
    job = jobs.get_run_job_payload(run_id, services=svc)
    if job is None or job["tool"] != "timetable":
        return
    state["tt_active_run_id"] = run_id
    state["tt_worker_id"] = str(job.get("worker_id") or "local-worker")
    payload = job.get("payload") or {}
    if payload.get("inputs") and payload.get("settings"):
        inputs = jobs.deserialize_inputs(payload["inputs"])
        settings = jobs.deserialize_settings(payload["settings"])
        state["tt_inputs"] = inputs
        state["tt_courses"] = courses_to_frame(inputs.courses)
        state["tt_dates"] = list(settings.dates)
        state["tt_day_start"] = settings.day_start
        state["tt_day_end"] = settings.day_end
        state["tt_wait"] = settings.wait_minutes
        state["tt_alpha"] = settings.alpha
        state["tt_beta"] = settings.beta
        state["tt_gap"] = settings.gap
        state["tt_max_courses_per_room"] = settings.max_courses_per_room
        for s in range(1, 6):
            valid[s] = True
    snap = jobs.get_run_plan_snapshot(run_id, services=svc)
    if job["status"] == STATUS_DONE and job["outcome"] == OUTCOME_SUCCESS and snap:
        entries = jobs.deserialize_timetable(snap["plan"])
        state["tt_timetable"] = entries
        state["tt_original_timetable"] = [dataclasses.replace(e) for e in entries]
        state["tt_editor_rev"] = int(state.get("tt_editor_rev", 0)) + 1
        state["tt_result"] = jobs.make_solver_result(
            "verified",
            job["method"],
            entries,
            [],
            float(job.get("duration_seconds") or 0.0),
            snap.get("stats") or {},
        )
        valid[6] = True
        state["tt_step"] = 7
    elif job["status"] in (STATUS_PENDING, STATUS_RUNNING):
        state["tt_step"] = 6


def _slot_label(settings: Any, inputs: Any, slot: tuple[Any, int]) -> str:
    day, idx = slot
    start = jobs.session_start(settings, inputs.courses, idx)
    return f"{day.isoformat()}, session {idx + 1} ({start.strftime('%H:%M')})"


def _fill_uploaded_entries(entries: list[Any], inputs: Any, settings: Any) -> list[Any]:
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


def _template_row(names: list[str]) -> None:
    templates = jobs.get_csv_templates()
    cols = st.columns(len(names))
    for col, name in zip(cols, names):
        out_name = name.replace("<course_code>", "C001")
        col.download_button(
            f"Template: {out_name}",
            data=templates[name],
            file_name=out_name,
            mime="text/csv",
            key=f"tt_tpl_{name}",
            width="stretch",
        )


def _sample_shortcut(key: str) -> None:
    empty_state_card(user_guide.EMPTY_STATE_HINT)
    if st.button("Load sample data", key=key, help=user_guide.SAMPLE_BUTTON_HELP):
        if state["sample_loaded"] or state["tt_inputs"] is not None:
            confirm_load_sample_dialog(load_sample_into_state)
        else:
            with st.spinner(user_guide.SAMPLE_SPINNER):
                load_sample_into_state()
            st.rerun()


def _invalidate_from_courses() -> None:
    state["tt_inputs"] = None
    valid[4] = False
    valid[5] = False
    reset_timetable_results()


# ---------------------------------------------------------------------------
# Steps 1–5
# ---------------------------------------------------------------------------

def step_dates() -> None:
    if not valid[1] and not state["sample_loaded"]:
        _sample_shortcut("tt_sample_1")
    dates = state["tt_dates"]
    with st.form("tt_form_dates"):
        first, last = st.columns(2)
        start = first.date_input(
            "First exam day",
            value=dates[0] if dates else date.today(),
            help=HELP["start_date"][0],
        )
        first.caption(HELP["start_date"][1])
        end = last.date_input(
            "Last exam day",
            value=dates[-1] if dates else date.today(),
            help=HELP["end_date"][0],
        )
        last.caption(HELP["end_date"][1])
        weekends = st.checkbox(
            "Include weekends",
            value=any(d.weekday() >= 5 for d in dates),
            help=HELP["weekends"][0],
        )
        show_help_example("weekends")
        submitted = st.form_submit_button("Save dates", type="primary")
    if submitted:
        chosen = sorted(set(dates_between(start, end, weekends))) if end >= start else []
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
            if any(d < date.today() for d in chosen):
                st.warning("One or more selected exam dates are in the past.")
    if valid[1] and state["tt_dates"]:
        show_looks_good(MSG["tt_dates_ok"] % len(state["tt_dates"]))
        st.write(", ".join(d.strftime("%a %Y-%m-%d") for d in state["tt_dates"]))


def step_times() -> None:
    with st.form("tt_form_times"):
        left, right = st.columns(2)
        day_start = left.time_input(
            "Day starts", value=state["tt_day_start"], step=900, help=HELP["day_start"][0]
        )
        left.caption(HELP["day_start"][1])
        day_end = right.time_input(
            "Day ends", value=state["tt_day_end"], step=900, help=HELP["day_end"][0]
        )
        right.caption(HELP["day_end"][1])
        wait = st.number_input(
            "Break between exams (waiting period in minutes)",
            min_value=0,
            max_value=120,
            value=min(120, int(state["tt_wait"])),
            step=5,
            help=HELP["wait"][0],
        )
        show_help_example("wait")
        with st.expander("Advanced: scheduling preferences (optional)", expanded=False):
            a_col, b_col = st.columns(2)
            alpha = a_col.number_input(
                "Keep the exam week short (importance)",
                min_value=0.0,
                value=float(state["tt_alpha"]),
                step=0.5,
                help=HELP["alpha"][0],
            )
            a_col.caption(HELP["alpha"][1])
            beta = b_col.number_input(
                "Give students rest days between exams (importance)",
                min_value=0.0,
                value=float(state["tt_beta"]),
                step=0.5,
                help=HELP["beta"][0],
            )
            b_col.caption(HELP["beta"][1])
        submitted = st.form_submit_button("Save times", type="primary")
    if submitted:
        if day_end <= day_start:
            valid[2] = False
            st.error(MSG["tt_day_before_start"])
        else:
            changed = (day_start, day_end, int(wait)) != (
                state["tt_day_start"],
                state["tt_day_end"],
                int(state["tt_wait"]),
            )
            weights_changed = (float(alpha), float(beta)) != (
                float(state["tt_alpha"]),
                float(state["tt_beta"]),
            )
            state["tt_day_start"], state["tt_day_end"] = day_start, day_end
            state["tt_wait"] = int(wait)
            state["tt_alpha"], state["tt_beta"] = float(alpha), float(beta)
            if changed or weights_changed:
                reset_timetable_results()
            if changed:
                valid[5] = False
            valid[2] = True
    if valid[2]:
        show_looks_good(
            MSG["tt_times_ok"]
            % (
                state["tt_day_start"].strftime("%H:%M"),
                state["tt_day_end"].strftime("%H:%M"),
                state["tt_wait"],
            )
        )


def _show_session_preview(courses: list[Any]) -> None:
    longest = jobs.longest_duration(courses)
    times = jobs.session_times(
        state["tt_day_start"], state["tt_day_end"], longest, int(state["tt_wait"])
    )
    per_day = jobs.sessions_per_day(
        state["tt_day_start"], state["tt_day_end"], longest, int(state["tt_wait"])
    )
    st.markdown(MSG["tt_session_preview"] % (longest, state["tt_wait"], per_day))
    if not times:
        st.warning(MSG["tt_day_too_short"])
        return
    preview = pd.DataFrame(
        {
            "Session": [i + 1 for i in range(len(times))],
            "Start": [s.strftime("%H:%M") for s, _ in times],
            "End": [e.strftime("%H:%M") for _, e in times],
        }
    )
    st.dataframe(preview, hide_index=True, width="stretch")


def step_courses() -> None:
    saved = state["tt_courses"]
    table = (
        saved
        if saved is not None
        else pd.DataFrame(
            {"course_code": pd.Series(dtype=str), "duration_minutes": pd.Series(dtype=int)}
        )
    )
    _template_row(["courses.csv"])
    with st.form("tt_form_courses"):
        edited = st.data_editor(
            table,
            num_rows="dynamic",
            hide_index=True,
            width="stretch",
            column_config={
                "course_code": st.column_config.TextColumn("Course code", help=HELP["courses_table"][0]),
                "duration_minutes": st.column_config.NumberColumn(
                    "Duration (minutes)", min_value=1, max_value=600, step=5, help=HELP["courses_table"][0]
                ),
            },
        )
        show_help_example("courses_table")
        uploaded = st.file_uploader("Or upload courses.csv", type="csv", help=HELP["courses_file"][0])
        show_help_example("courses_file")
        submitted = st.form_submit_button("Save courses", type="primary")
    if submitted:
        if uploaded is not None:
            courses, errors = jobs.validate_courses(uploaded, "courses.csv")
        else:
            courses, errors = jobs.validate_courses_table(edited.copy(), "courses.csv")
        if errors:
            valid[3] = False
            show_errors(errors)
        else:
            frame = courses_to_frame(courses)
            if saved is None or not frame.equals(saved):
                state["tt_courses"] = frame
                _invalidate_from_courses()
            valid[3] = True
            if uploaded is not None:
                st.rerun()
    if valid[3] and state["tt_courses"] is not None:
        show_looks_good(MSG["tt_courses_ok"] % len(state["tt_courses"]))
        courses, _ = jobs.validate_courses_table(state["tt_courses"], "courses.csv")
        _show_session_preview(courses)


def _validate_and_store_files(files_dict: dict[str, Any], name_errors: list[dict[str, Any]]) -> None:
    new_inputs, errors = jobs.validate_all_inputs(files_dict)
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
        state["tt_clean_pending"] = None
        valid[4] = True
        reset_timetable_results()


def step_students() -> None:
    inputs = state["tt_inputs"]
    if inputs is None and not state["sample_loaded"]:
        _sample_shortcut("tt_sample_4")
    st.caption("1. Download blank templates below · 2. Fill them in Excel and save as CSV · 3. Upload the files.")
    _template_row(["students.csv", "attendance_<course_code>.csv"])
    _template_row(["buildings.csv", "rooms.csv", "blocked.csv"])
    with st.form("tt_form_students"):
        st.markdown("##### Students and class attendance")
        students_file = st.file_uploader(
            "Student list (students.csv)", type="csv", help=HELP["students_file"][0]
        )
        show_help_example("students_file")
        attendance_files = st.file_uploader(
            "Class attendance lists (one file per course: attendance_<course>.csv)",
            type="csv",
            accept_multiple_files=True,
            help=HELP["attendance_files"][0],
        )
        show_help_example("attendance_files")
        st.markdown("##### Campus buildings and exam rooms")
        buildings_file = st.file_uploader(
            "Campus buildings (buildings.csv)", type="csv", help=HELP["buildings_file"][0]
        )
        show_help_example("buildings_file")
        rooms_file = st.file_uploader(
            "Exam rooms (rooms.csv)", type="csv", help=HELP["rooms_file"][0]
        )
        show_help_example("rooms_file")
        blocked_file = st.file_uploader(
            "Unavailable or broken seats — optional (blocked.csv)",
            type="csv",
            help=HELP["blocked_file"][0],
        )
        show_help_example("blocked_file")
        submitted = st.form_submit_button("Check files", type="primary")

    if submitted:
        nothing = (
            students_file is None
            and not attendance_files
            and buildings_file is None
            and rooms_file is None
            and blocked_file is None
        )
        if nothing and inputs is not None:
            st.info(MSG["no_new_files"])
        else:
            attendance, name_errors = uploads_to_attendance(attendance_files)
            raw_frames: dict[str, Any] = {}
            read_errors: list[dict[str, Any]] = []
            file_map = {
                "students.csv": students_file,
                "buildings.csv": buildings_file,
                "rooms.csv": rooms_file,
                "blocked.csv": blocked_file,
            }
            for fname, src in file_map.items():
                if src is not None:
                    df, err = jobs.read_csv_raw(src, fname)
                    if err:
                        read_errors.append({"file": fname, "row": "", "column": "", "message": err, "fix": "Save as UTF-8 CSV."})
                    elif df is not None:
                        raw_frames[fname] = df
            for code, src in attendance.items():
                fname = f"attendance_{code}.csv"
                df, err = jobs.read_csv_raw(src, fname)
                if err:
                    read_errors.append({"file": fname, "row": "", "column": "", "message": err, "fix": "Save as UTF-8 CSV."})
                elif df is not None:
                    raw_frames[fname] = df

            if read_errors:
                valid[4] = False
                show_errors(read_errors)
            else:
                cleaned_frames, changes = jobs.clean_all_inputs(raw_frames)
                if changes:
                    state["tt_clean_pending"] = {
                        "frames": cleaned_frames,
                        "changes": changes,
                        "name_errors": name_errors,
                    }
                    valid[4] = False
                else:
                    att_dfs = {
                        k[len("attendance_"):-4].upper(): v
                        for k, v in cleaned_frames.items()
                        if k.startswith("attendance_")
                    }
                    _validate_and_store_files(
                        {
                            "buildings": cleaned_frames.get("buildings.csv"),
                            "rooms": cleaned_frames.get("rooms.csv"),
                            "blocked": cleaned_frames.get("blocked.csv"),
                            "courses": state["tt_courses"],
                            "students": cleaned_frames.get("students.csv"),
                            "attendance": att_dfs,
                        },
                        name_errors,
                    )

    if state.get("tt_clean_pending"):
        pending = state["tt_clean_pending"]

        def _apply() -> None:
            cf = pending["frames"]
            att_dfs = {
                k[len("attendance_"):-4].upper(): v
                for k, v in cf.items()
                if k.startswith("attendance_")
            }
            _validate_and_store_files(
                {
                    "buildings": cf.get("buildings.csv"),
                    "rooms": cf.get("rooms.csv"),
                    "blocked": cf.get("blocked.csv"),
                    "courses": state["tt_courses"],
                    "students": cf.get("students.csv"),
                    "attendance": att_dfs,
                },
                pending["name_errors"],
            )

        render_cleaning_fixes_card(pending["changes"], _apply, key="tt_apply_fixes")

    if valid[4] and state["tt_inputs"] is not None:
        inp = state["tt_inputs"]
        show_looks_good(MSG["tt_students_ok"] % (len(inp.students), len(inp.courses), len(inp.rooms)))


def step_readiness() -> None:
    if state["tt_inputs"] is None:
        valid[5] = False
        _sample_shortcut("tt_sample_5")
        return

    with st.form("tt_form_settings_ready"):
        c1, c2 = st.columns(2)
        gap = c1.number_input(
            "Empty-row gap",
            min_value=0,
            max_value=5,
            value=int(state["tt_gap"]),
            step=1,
            help=HELP["gap"][0],
        )
        c1.caption(HELP["gap"][1])
        max_c = c2.number_input(
            "Max courses per room",
            min_value=1,
            max_value=4,
            value=int(state["tt_max_courses_per_room"]),
            step=1,
            help=HELP["max_courses_per_room"][0],
        )
        c2.caption(HELP["max_courses_per_room"][1])
        if st.form_submit_button("Save settings & recheck", type="primary"):
            if int(gap) != int(state["tt_gap"]) or int(max_c) != int(state["tt_max_courses_per_room"]):
                reset_timetable_results()
            state["tt_gap"] = int(gap)
            state["tt_max_courses_per_room"] = int(max_c)

    items = jobs.check_timetable_readiness(state["tt_inputs"], _current_settings(), services=svc)
    state["tt_readiness"] = {"items": items}
    show_readiness(items)
    # Per SPEC: readiness is informational — warnings do not block Next.
    valid[5] = True
    show_looks_good(MSG["ready_timetable"])


# ---------------------------------------------------------------------------
# Step 6: queued job submission + live 1 s fragment polling
# ---------------------------------------------------------------------------

def _render_job_status_panel(run_id: str) -> None:
    job = jobs.get_job(run_id, services=svc)
    if job is None:
        st.warning(f"Job `{run_id}` was not found in the local database.")
        return

    st_name = job["status"]
    q_pos = job.get("queue_position")
    progress = float(job.get("progress") or 0.0)
    gen = job.get("generation")

    if st_name == STATUS_PENDING:
        label = f"Queued (position {q_pos or 1} in queue)…"
        state_val = "running"
    elif st_name == STATUS_RUNNING:
        label = f"Solving & verifying run {run_id}…"
        state_val = "running"
    elif st_name == STATUS_DONE:
        label = f"Finished: {jobs.human_outcome(job.get('outcome') or '')}"
        state_val = "complete"
    else:
        label = "Failed"
        state_val = "error"

    with st.status(label, expanded=True, state=state_val):
        st.write(
            f"Run ID: `{run_id}` · Status: **{st_name}** · "
            f"Queue position: **{q_pos if q_pos is not None else '—'}** · "
            f"Worker: `{job.get('worker_id') or 'waiting'}`"
        )
        if st_name in (STATUS_PENDING, STATUS_RUNNING) or gen is not None:
            bar_text = f"Progress: {int(progress * 100)}%"
            if gen is not None:
                bar_text += f" (GA generation {gen})"
            st.progress(max(0.0, min(1.0, progress)), text=bar_text)

    if st_name == STATUS_DONE:
        state["tt_worker_id"] = str(job.get("worker_id") or "local-worker")
        if job.get("outcome") == OUTCOME_SUCCESS:
            snap = jobs.get_run_plan_snapshot(run_id, services=svc)
            if snap:
                entries = jobs.deserialize_timetable(snap["plan"])
                state["tt_timetable"] = entries
                state["tt_original_timetable"] = [dataclasses.replace(e) for e in entries]
                state["tt_editor_rev"] = int(state.get("tt_editor_rev", 0)) + 1
                state["tt_result"] = jobs.make_solver_result(
                    "verified",
                    job["method"],
                    entries,
                    [],
                    float(job.get("duration_seconds") or 0.0),
                    snap.get("stats") or {},
                )
                valid[6] = True
                state["tt_step"] = 7
                st.rerun()
        else:
            outcome = str(job.get("outcome") or "limit_reached")
            st.error(f"Run did not verify: {outcome}")
            st.write(user_guide.OUTCOME_HELP.get(outcome, user_guide.NOT_VERIFIED_NOTE))
            if job.get("error"):
                st.caption(str(job["error"]))
            st.info(MSG["tt_failed_card"])
    elif st_name == STATUS_FAILED:
        st.error("Job failed after maximum attempts.")
        st.write(user_guide.OUTCOME_HELP["failed"])
        if job.get("error"):
            st.caption(str(job["error"]))
        st.info(MSG["tt_failed_card"])


@st.fragment(run_every=1)
def _poll_active_job(run_id: str) -> None:
    _render_job_status_panel(run_id)


def step_generate() -> None:
    inputs = state["tt_inputs"]
    settings = _current_settings()
    active_busy = jobs.has_active_job(services=svc)
    btn_label = "Generate (busy — another job is active)" if active_busy else "Generate"
    btn_help = (
        "Single local worker runs one job at a time. Wait for the active job to finish."
        if active_busy
        else "Submit this run to the local background worker queue."
    )

    rec_code, rec_reason = jobs.recommend_timetable_method(
        inputs, settings, float(state["tt_time_limit_val"])
    )
    st.info(
        f"**Auto solver:** {jobs.human_method_name(rec_code)} — {rec_reason}",
        icon=":material/auto_awesome:",
    )

    with st.form("tt_form_generate"):
        mode = st.radio(
            "What do you want to do?", [MODE_GENERATE, MODE_CHECK], key="tt_mode_choice", help=HELP["mode"][0]
        )
        show_help_example("mode")
        with st.expander("Check an existing timetable file (only needed if checking your own)", expanded=False):
            upload = st.file_uploader(
                "Your timetable (for 'Check my own timetable')",
                type=["csv", "xlsx"],
                help=HELP["timetable_file"][0],
            )
            show_help_example("timetable_file")
        with st.expander("Advanced options (solver, time limit & seed)", expanded=False):
            current_method = (
                state["tt_method_label"]
                if state["tt_method_label"] in METHODS
                else "Auto (best for dataset)"
            )
            method_label = st.radio(
                "Method", list(METHODS), index=list(METHODS).index(current_method), key="tt_method", help=HELP["method"][0]
            )
            show_help_example("method")
            l_col, r_col = st.columns(2)
            limit = l_col.number_input(
                "Time limit (seconds)",
                min_value=5,
                max_value=600,
                value=max(5, min(600, int(state["tt_time_limit_val"]))),
                step=5,
                key="tt_time_limit",
                help=HELP["time_limit"][0],
            )
            l_col.caption(HELP["time_limit"][1])
            seed = r_col.number_input(
                "GA seed", min_value=0, value=int(state["tt_seed"]), step=1, key="tt_seed_input", help=HELP["seed"][0]
            )
            r_col.caption(HELP["seed"][1])
        submitted = st.form_submit_button(
            btn_label, type="primary", disabled=active_busy, help=btn_help
        )
    _template_row(["timetable_upload.csv"])

    if submitted:
        state["tt_method_label"] = method_label
        state["tt_time_limit_val"] = int(limit)
        state["tt_seed"] = int(seed)
        if mode == MODE_CHECK:
            state["tt_mode"] = "upload"
            if upload is None:
                st.error(MSG["tt_upload_first"])
                return
            codes = [c.course_code for c in inputs.courses]
            entries, errors = jobs.validate_timetable_upload(upload, upload.name, codes)
            if errors:
                show_errors(errors)
                return
            filled = _fill_uploaded_entries(entries, inputs, settings)
            clashes = jobs.find_timetable_clashes(inputs, settings, filled, [])
            violations = [] if clashes else jobs.verify_timetable_entries(inputs, settings, filled, [])
            state["tt_timetable"] = filled
            state["tt_original_timetable"] = [dataclasses.replace(e) for e in filled]
            state["tt_editor_rev"] = int(state.get("tt_editor_rev", 0)) + 1
            state["tt_skipped"] = []
            state["tt_fixed_count"] = 0
            state["tt_check_count"] = len(clashes)
            state["tt_worker_id"] = "in-process-check"
            state["tt_result"] = jobs.make_solver_result(
                "verified" if not clashes and not violations else NOT_VERIFIED,
                MSG["tt_check_method"],
                filled if not clashes and not violations else None,
                violations or [{"rule": c["rule"], "detail": c["detail"]} for c in clashes],
                0.0,
                {"exams": len(filled)},
            )
            valid[6] = True
            state["tt_step"] = 7
            st.rerun()
        else:
            state["tt_mode"] = "generate"
            run_id = jobs.submit_timetable_job(
                inputs=inputs,
                settings=settings,
                method=METHODS[method_label],
                time_limit_seconds=float(limit),
                seed=int(seed),
                services=svc,
            )
            state["tt_active_run_id"] = run_id
            st.query_params["run"] = run_id
            st.rerun()

    active_id = state.get("tt_active_run_id")
    if active_id:
        job = jobs.get_job(active_id, services=svc)
        if job and job["status"] in (STATUS_PENDING, STATUS_RUNNING):
            _poll_active_job(active_id)
        else:
            _render_job_status_panel(active_id)


# ---------------------------------------------------------------------------
# Step 7: review, calendar grid, clash fixing, Send to Seating, downloads
# ---------------------------------------------------------------------------

def _show_clash(index: int, item: dict[str, Any], settings: Any) -> None:
    inputs = state["tt_inputs"]
    with st.container(border=True):
        st.markdown(
            theme.severity_badge("hard", item["rule"])
            + f" **{item['course_code']}**: {item['detail']}",
            unsafe_allow_html=True,
        )
        slots = item["valid_slots"]
        labels = [_slot_label(settings, inputs, s) for s in slots] + [user_guide.SKIP_OPTION]
        if not slots:
            st.caption(user_guide.NO_VALID_SLOT)
        pick_col, apply_col = st.columns([3, 1])
        picked = pick_col.selectbox(
            "Move this exam to",
            labels,
            key=f"tt_choice_{index}_{item['course_code']}_{item['rule']}",
            help=HELP["clash_choice"][0],
        )
        if apply_col.button(
            "Apply",
            key=f"tt_apply_{index}_{item['course_code']}_{item['rule']}",
            width="stretch",
        ):
            choice = "skip" if picked == user_guide.SKIP_OPTION else slots[labels.index(picked)]
            tt, skipped = jobs.apply_clash_choice(
                inputs, settings, state["tt_timetable"], state["tt_skipped"], item["course_code"], choice
            )
            state["tt_timetable"], state["tt_skipped"] = tt, skipped
            state["tt_fixed_count"] += 1
            st.rerun()


def step_review() -> None:
    inputs, settings = state["tt_inputs"], _current_settings()
    timetable, skipped = state["tt_timetable"], state["tt_skipped"]
    result = state["tt_result"]

    clashes = jobs.find_timetable_clashes(inputs, settings, timetable, skipped)
    state["tt_clashes"] = clashes
    violations = [] if clashes else jobs.verify_timetable_entries(inputs, settings, timetable, skipped)
    clean = not clashes and not violations
    valid[7] = clean

    distinct_days = len({e.date for e in timetable}) if timetable else 0
    kpis = [
        ("Method", jobs.human_method_name(result.method)),
        ("Time", f"{result.duration_seconds:.2f} s"),
        ("Days used", str(distinct_days)),
        ("Exams", str(len(timetable))),
        ("Clashes fixed", str(state["tt_fixed_count"])),
    ]
    st.markdown(theme.build_kpi_cards_html(kpis), unsafe_allow_html=True)

    outcome_text = "Verified" if clean else (MSG["tt_not_verified_outcome"] % max(len(clashes), len(violations)))
    with st.container(border=True):
        st.markdown("**What happened**")
        st.write(
            MSG["tt_what_happened"]
            % (
                jobs.human_method_name(result.method),
                result.duration_seconds,
                outcome_text,
                state.get("tt_worker_id") or "local-worker",
            )
        )
        st.write(MSG["tt_what_counts"] % (state["tt_check_count"], state["tt_fixed_count"], len(skipped)))

    if clean:
        st.success(MSG["tt_all_good"])
    else:
        st.error(MSG["tt_heading_unverified"] % max(len(clashes), len(violations)))

    colors = theme.course_color_map(e.course_code for e in timetable)
    clash_codes = {c["course_code"] for c in clashes}
    cal_col, tbl_col = st.columns([1, 1])
    with cal_col:
        st.markdown("#### Calendar grid")
        st.markdown(theme.build_calendar_grid_html(timetable, colors=colors), unsafe_allow_html=True)
    with tbl_col:
        hdr_l, hdr_r = st.columns([3, 1], vertical_alignment="bottom")
        hdr_l.markdown("#### Schedule table")
        if any(e.pinned for e in timetable) and state.get("tt_original_timetable"):
            if hdr_r.button("Reset edits", key="tt_reset_edits", width="stretch"):
                state["tt_timetable"] = [
                    dataclasses.replace(e) for e in state["tt_original_timetable"]
                ]
                state["tt_skipped"] = []
                state["tt_fixed_count"] = 0
                state["tt_editor_rev"] = int(state.get("tt_editor_rev", 0)) + 1
                st.rerun()

        longest = jobs.longest_duration(inputs.courses)
        day_slots = jobs.session_times(
            settings.day_start, settings.day_end, longest, settings.wait_minutes
        )
        if day_slots:
            pills = "".join(
                f'<span class="sep-slot-pill">S{idx + 1} · {s_start.strftime("%H:%M")}</span>'
                for idx, (s_start, _) in enumerate(day_slots)
            )
            st.caption("Broken by exam day. Edit Date or Session to move an exam — visuals and checks update automatically.")
            st.markdown(f'<div class="sep-slot-strip">{pills}</div>', unsafe_allow_html=True)
        else:
            st.caption("Broken by exam day. Edit Date or Session to move an exam.")

        date_options = sorted(
            {d.isoformat() for d in settings.dates} | {e.date.isoformat() for e in timetable}
        )
        session_options = sorted(
            {idx + 1 for idx in range(max(1, len(day_slots)))}
            | {int(e.session_index) + 1 for e in timetable if int(e.session_index) >= 0}
        )
        rev = int(state.get("tt_editor_rev", 0))
        known_codes = {c.course_code for c in inputs.courses}
        pending_moves: list[tuple[str, Any, int]] = []

        for day, day_df in timetable_frames_by_day(timetable):
            day_courses = set(day_df["Course"].astype(str))
            day_clashes = sorted(day_courses & clash_codes)
            day_moved = bool(day_df["Moved by you"].any())
            day_students = int(day_df["Students"].sum())

            with st.container(border=True):
                badges = ""
                if day_clashes:
                    badges = theme.severity_badge("hard", "Clash")
                elif day_moved:
                    badges = theme.severity_badge("soft", "Edited")
                st.markdown(
                    theme.build_day_banner_html(
                        f"{day.isoformat()} ({day.strftime('%A')})",
                        f"{len(day_df)} exam(s) · {day_students} student seats",
                        badges,
                    ),
                    unsafe_allow_html=True,
                )
                edited_df = st.data_editor(
                    day_df,
                    key=f"tt_day_editor_{day.isoformat()}_{rev}",
                    hide_index=True,
                    width="stretch",
                    height="content",
                    disabled=["Start", "End", "Course", "Students", "Moved by you"],
                    column_config={
                        "Date": st.column_config.SelectboxColumn(
                            "Date",
                            options=date_options,
                            required=True,
                            help="Move exam to another chosen exam date.",
                        ),
                        "Session": st.column_config.SelectboxColumn(
                            "Session",
                            options=session_options,
                            required=True,
                            help="Move exam to another session slot on that day.",
                        ),
                        "Moved by you": st.column_config.CheckboxColumn("Moved by you"),
                    },
                    alt=f"Editable exam schedule for {day.isoformat()}",
                )
                pending_moves.extend(detect_manual_timetable_edits(day_df, edited_df))

        if pending_moves:
            if state.get("tt_original_timetable") is None:
                state["tt_original_timetable"] = [dataclasses.replace(e) for e in timetable]
            updated_tt, updated_skipped = timetable, skipped
            moved_applied = 0
            for code, new_day, new_sess_idx in pending_moves:
                if code not in known_codes:
                    st.error(f"Course '{code}' is not in courses.csv and cannot be moved.")
                    continue
                try:
                    updated_tt, updated_skipped = jobs.apply_clash_choice(
                        inputs, settings, updated_tt, updated_skipped, code, (new_day, new_sess_idx)
                    )
                    moved_applied += 1
                except ValueError as exc:
                    st.error(str(exc))
            if moved_applied > 0:
                state["tt_timetable"] = updated_tt
                state["tt_skipped"] = updated_skipped
                state["tt_fixed_count"] += moved_applied
                state["tt_editor_rev"] = rev + 1
                st.rerun()

    if skipped:
        st.warning(MSG["tt_skipped"] + ", ".join(skipped))

    if clashes:
        st.markdown(f"#### {MSG['tt_clashes_heading']}")
        st.caption(user_guide.CLASH_HELP)
        for idx, item in enumerate(clashes):
            _show_clash(idx, item, settings)
    elif violations:
        st.error(MSG["tt_verifier_breaks"])
        for item in violations[:5]:
            st.caption(str(item.get("message") or item.get("detail") or item))

    if clean:
        state["handoff_timetable"] = timetable
        state["handoff_inputs"] = inputs
        run_date = date.today().isoformat()
        files = [
            (
                "Timetable Schedule (Excel — all days)",
                f"timetable_schedule_{run_date}.xlsx",
                jobs.export_timetable_schedule_xlsx(timetable, skipped),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            (
                "Timetable (Excel — per-day tabs)",
                f"timetable_{run_date}.xlsx",
                jobs.export_timetable_xlsx(timetable, skipped),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
            (
                "Timetable Visual Report (PDF)",
                f"timetable_{run_date}.pdf",
                jobs.export_timetable_pdf(
                    timetable,
                    skipped,
                    method=jobs.human_method_name(result.method),
                    duration_seconds=result.duration_seconds,
                ),
                "application/pdf",
            ),
            (
                "Timetable (CSV — Seating re-upload)",
                f"timetable_{run_date}.csv",
                jobs.export_timetable_csv(timetable),
                "text/csv",
            ),
        ]
        downloads_card(files)
        st.page_link(
            "pages/2_Seating_Arrangement.py",
            label=MSG["tt_continue"],
            icon=":material/arrow_forward:",
        )
    else:
        state["handoff_timetable"] = None
        state["handoff_inputs"] = None
        st.info(MSG["tt_xlsx_later"])


# ---------------------------------------------------------------------------
# Page body
# ---------------------------------------------------------------------------

_restore_from_query_param()
render_status_bar(state.get("tt_active_run_id"))

hdr_col, rst_col = st.columns([4, 1])
hdr_col.title("Timetable Scheduler")
if rst_col.button("Start over", key="tt_start_over", width="stretch"):
    confirm_start_over_dialog("Timetable Scheduler", _start_over)

step = int(state["tt_step"])
if step == 7 and (state["tt_timetable"] is None or state["tt_inputs"] is None or state["tt_result"] is None):
    step = state["tt_step"] = 6

render_stepper(step, [s["short"] for s in STEPS])
step_intro(STEPS, step)

RENDERERS = {
    1: step_dates,
    2: step_times,
    3: step_courses,
    4: step_students,
    5: step_readiness,
    6: step_generate,
    7: step_review,
}
RENDERERS[step]()
st.divider()
nav_buttons("tt_step", bool(valid[step]))
