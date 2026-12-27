"""Seating Arrangement: 7-step queued workflow calling core/ only via cloud/jobs.py.

st.session_state keys (prefix se_ = this page; shared keys documented in app.py)
--------------------------------------------------------------------------------
se_step                  int 1..7, active wizard step.
se_valid                 dict step -> bool, controls Next button gating.
se_timetable             list[TimetableEntry] | None, timetable to seat.
se_source                "handoff" | "upload".
se_campus                dict {buildings, rooms, blocked} | None (step 2).
se_people                dict {students, attendance} | None (step 3).
se_inputs                ExamInputs | None, built from timetable + campus + people.
se_run_timetable         list[TimetableEntry] | None, numbered sessions & counts.
se_clean_pending         dict | None, pending formatting fixes awaiting Apply fixes.
se_errors                list[dict], CSV validation errors.
se_gap                   int 0..5, empty-row gap (default 1).
se_max_courses_per_room  int 1..4, max courses per room (default 2).
se_method_label          str, chosen solver method.
se_limit                 int, time limit 5..600 s.
se_seed                  int, GA seed.
se_readiness             dict {"items": list}, informational readiness checks.
se_active_run_id         str | None, currently polled/displayed queued run_id.
se_result                SolverResult | None, latest verified seating result.
se_original_assignments  list[SeatAssignment] | None, pre-edit baseline for Reset.
se_edited_keys           set[tuple[str, str, str, str]], manually edited seat keys.
se_editor_rev            int, revision counter for resetting day-editor keys.
se_worker_id             str, worker that completed the run.
Shared: sample_loaded, handoff_timetable, handoff_inputs.
"""

from __future__ import annotations

import copy
import dataclasses
import html
from datetime import date
from typing import Any

import streamlit as st

from cloud import jobs
from cloud.interfaces import OUTCOME_SUCCESS, STATUS_DONE, STATUS_FAILED, STATUS_PENDING, STATUS_RUNNING
from core import theme, user_guide
from ui_components import (
    build_seating_inputs,
    confirm_load_sample_dialog,
    confirm_start_over_dialog,
    detect_manual_seating_edits,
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
    reset_seating_results,
    room_schedule_frames_by_day,
    sessions_of,
    show_errors,
    show_help_example,
    show_looks_good,
    show_readiness,
    step_intro,
    student_seats_frames_by_day,
    uploads_to_attendance,
)

STEPS = user_guide.SEATING_STEPS
HELP = user_guide.HELP
MSG = user_guide.MSG
METHODS = {
    "Auto (best for dataset)": "auto",
    "Plain backtracking": "plain",
    "MRV + forward checking": "mrv_fc",
    "Genetic algorithm": "ga",
}
SOURCE_HANDOFF = "Use the timetable from the Timetable Scheduler"
SOURCE_UPLOAD = "Upload a timetable file"


def init_state() -> None:
    """Initialize every session_state key used by Seating Arrangement."""
    defaults: dict[str, Any] = {
        "se_step": 1,
        "se_timetable": None,
        "se_source": "upload",
        "se_campus": None,
        "se_people": None,
        "se_inputs": None,
        "se_run_timetable": None,
        "se_clean_pending": None,
        "se_clean_campus_pending": None,
        "se_errors": [],
        "se_gap": 1,
        "se_max_courses_per_room": 2,
        "se_method_label": "Auto (best for dataset)",
        "se_limit": 60,
        "se_seed": 42,
        "se_readiness": {},
        "se_active_run_id": None,
        "se_result": None,
        "se_original_assignments": None,
        "se_edited_keys": set(),
        "se_editor_rev": 0,
        "se_worker_id": "local-worker",
        "sample_loaded": False,
        "handoff_timetable": None,
        "handoff_inputs": None,
    }
    for key, val in defaults.items():
        st.session_state.setdefault(key, copy.copy(val))
    st.session_state.setdefault("se_valid", fresh_valid())


st.set_page_config(
    page_title="Smart Exam Planner — Seating Arrangement",
    page_icon=":material/chair:",
    layout="wide",
)
init_state()
svc = ensure_services()
inject_css()
render_sidebar("Seating Arrangement")

state = st.session_state
valid = state["se_valid"]


def _start_over() -> None:
    for key in list(st.session_state.keys()):
        if key.startswith("se_"):
            del st.session_state[key]
    if "run" in st.query_params:
        del st.query_params["run"]
    init_state()


def _adopt_handoff() -> None:
    tt, inp = state["handoff_timetable"], state["handoff_inputs"]
    state["se_timetable"] = tt
    state["se_source"] = "handoff"
    valid[1] = True
    if inp is not None:
        state["se_campus"] = {"buildings": inp.buildings, "rooms": inp.rooms, "blocked": inp.blocked}
        state["se_people"] = {"students": inp.students, "attendance": inp.attendance}
        valid[2] = valid[3] = valid[4] = True
    state["se_inputs"] = None
    reset_seating_results()


def _drop_handoff() -> None:
    state["se_timetable"] = None
    state["se_source"] = "upload"
    state["se_inputs"] = None
    valid[1] = False
    valid[5] = False
    reset_seating_results()
    state["se_step"] = 1


def _restore_from_query_param() -> None:
    run_id = st.query_params.get("run")
    if not run_id or run_id == state.get("se_active_run_id"):
        return
    job = jobs.get_run_job_payload(run_id, services=svc)
    if job is None or job["tool"] != "seating":
        return
    state["se_active_run_id"] = run_id
    state["se_worker_id"] = str(job.get("worker_id") or "local-worker")
    payload = job.get("payload") or {}
    if payload.get("inputs") and payload.get("timetable"):
        inp = jobs.deserialize_inputs(payload["inputs"])
        tt = jobs.deserialize_timetable(payload["timetable"])
        state["se_inputs"] = inp
        state["se_timetable"] = tt
        state["se_run_timetable"] = tt
        state["se_campus"] = {"buildings": inp.buildings, "rooms": inp.rooms, "blocked": inp.blocked}
        state["se_people"] = {"students": inp.students, "attendance": inp.attendance}
        state["se_gap"] = int(payload.get("gap", 1))
        state["se_max_courses_per_room"] = int(payload.get("max_courses_per_room", 2))
        for s in range(1, 6):
            valid[s] = True
    snap = jobs.get_run_plan_snapshot(run_id, services=svc)
    if job["status"] == STATUS_DONE and job["outcome"] == OUTCOME_SUCCESS and snap:
        seats = jobs.deserialize_seating(snap["plan"])
        if snap.get("timetable"):
            state["se_run_timetable"] = jobs.deserialize_timetable(snap["timetable"])
        state["se_original_assignments"] = [dataclasses.replace(s) for s in seats]
        state["se_edited_keys"] = set()
        state["se_editor_rev"] = int(state.get("se_editor_rev", 0)) + 1
        state["se_result"] = jobs.make_solver_result(
            "verified",
            job["method"],
            seats,
            [],
            float(job.get("duration_seconds") or 0.0),
            snap.get("stats") or {},
        )
        valid[6] = True
        state["se_step"] = 7
    elif job["status"] in (STATUS_PENDING, STATUS_RUNNING):
        state["se_step"] = 6


# Sync handoff automatically
handoff = state["handoff_timetable"]
if handoff and (
    state["se_timetable"] is None
    or (state["se_source"] == "handoff" and state["se_timetable"] is not handoff)
):
    _adopt_handoff()
elif not handoff and state["se_source"] == "handoff" and state["se_timetable"] is not None:
    _drop_handoff()


def _sync_inputs() -> None:
    if state["se_timetable"] and state["se_campus"] and state["se_people"]:
        inp, filled = build_seating_inputs(
            state["se_timetable"], state["se_campus"], state["se_people"]
        )
        state["se_inputs"], state["se_run_timetable"] = inp, filled
    else:
        state["se_inputs"], state["se_run_timetable"] = None, None


def _sample_shortcut(key: str) -> None:
    empty_state_card(user_guide.EMPTY_STATE_HINT)
    if st.button("Load sample data", key=key, help=user_guide.SAMPLE_BUTTON_HELP):
        if state["sample_loaded"] or state["se_campus"] is not None:
            confirm_load_sample_dialog(load_sample_into_state)
        else:
            with st.spinner(user_guide.SAMPLE_SPINNER):
                load_sample_into_state()
            st.rerun()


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
            key=f"se_tpl_{name}",
            width="stretch",
        )


# ---------------------------------------------------------------------------
# Steps 1–5
# ---------------------------------------------------------------------------

def step_timetable() -> None:
    if state["se_timetable"] is None and not state["sample_loaded"]:
        _sample_shortcut("se_sample_1")
    options = [SOURCE_HANDOFF, SOURCE_UPLOAD] if state["handoff_timetable"] else [SOURCE_UPLOAD]
    with st.form("se_form_timetable"):
        source = st.radio("Where is the timetable?", options, key="se_source_choice", help=HELP["source"][0])
        show_help_example("source")
        upload = st.file_uploader("Timetable file", type=["csv", "xlsx"], help=HELP["timetable_file"][0])
        show_help_example("timetable_file")
        submitted = st.form_submit_button("Load timetable", type="primary")
    _template_row(["timetable_upload.csv"])
    if submitted:
        if source == SOURCE_HANDOFF:
            _adopt_handoff()
        elif upload is None:
            valid[1] = False
            st.error(MSG["se_upload_first"])
        else:
            entries, errors = jobs.validate_timetable_upload(upload, upload.name, None)
            if errors:
                valid[1] = False
                show_errors(errors)
            else:
                state["se_timetable"], state["se_source"] = entries, "upload"
                state["se_inputs"] = None
                valid[1] = True
                people = state["se_people"]
                if people and not all(e.course_code in people["attendance"] for e in entries):
                    valid[3] = False
                reset_seating_results()
    if valid[1] and state["se_timetable"]:
        tt = state["se_timetable"]
        show_looks_good(MSG["se_timetable_ok"] % (len(tt), len(sessions_of(tt))))
        rows = [
            {
                "Date": day.isoformat(),
                "Start": start.strftime("%H:%M"),
                "Courses": ", ".join(sorted(e.course_code for e in tt if e.date == day and e.start == start)),
            }
            for day, start in sessions_of(tt)
        ]
        st.dataframe(rows, hide_index=True, width="stretch")


def _read_uploaded_csvs(file_map: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Read uploaded CSVs into raw DataFrames via cloud/jobs.read_csv_raw."""
    frames: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    for fname, src in file_map.items():
        if src is None:
            continue
        df, err = jobs.read_csv_raw(src, fname)
        if err:
            errors.append(
                {"file": fname, "row": "", "column": "", "message": err, "fix": "Save as UTF-8 CSV."}
            )
        elif df is not None:
            frames[fname] = df
    return frames, errors


def _store_campus_frames(frames: dict[str, Any]) -> None:
    campus, errors = jobs.validate_campus(
        frames.get("buildings.csv"), frames.get("rooms.csv"), frames.get("blocked.csv")
    )
    if errors:
        state["se_campus"], valid[2] = None, False
        show_errors(errors)
    else:
        state["se_campus"], valid[2] = campus, True
        state["se_clean_campus_pending"] = None
        state["se_inputs"] = None
        reset_seating_results()


def step_campus() -> None:
    if state["se_campus"] is None and not state["sample_loaded"]:
        _sample_shortcut("se_sample_2")
    st.caption("1. Download blank templates below · 2. Fill them in Excel and save as CSV · 3. Upload below.")
    _template_row(["buildings.csv", "rooms.csv", "blocked.csv"])
    with st.form("se_form_campus"):
        b_file = st.file_uploader(
            "Campus buildings (buildings.csv)", type="csv", help=HELP["buildings_file"][0]
        )
        show_help_example("buildings_file")
        r_file = st.file_uploader(
            "Exam rooms (rooms.csv)", type="csv", help=HELP["rooms_file"][0]
        )
        show_help_example("rooms_file")
        bl_file = st.file_uploader(
            "Unavailable or broken seats — optional (blocked.csv)",
            type="csv",
            help=HELP["blocked_file"][0],
        )
        show_help_example("blocked_file")
        submitted = st.form_submit_button("Check campus files", type="primary")
    if submitted:
        if b_file is None and r_file is None and bl_file is None and state["se_campus"]:
            st.info(MSG["no_new_campus"])
        elif b_file is None or r_file is None:
            errs = [
                {"file": n, "row": "", "column": "", "message": MSG["file_missing"], "fix": MSG["upload_file_fix"] % n}
                for n, f in (("buildings.csv", b_file), ("rooms.csv", r_file))
                if f is None
            ]
            valid[2] = False
            show_errors(errs)
        else:
            raw_frames, read_errors = _read_uploaded_csvs(
                {"buildings.csv": b_file, "rooms.csv": r_file, "blocked.csv": bl_file}
            )
            if read_errors:
                valid[2] = False
                show_errors(read_errors)
            else:
                cleaned_frames, changes = jobs.clean_all_inputs(raw_frames)
                if changes:
                    state["se_clean_campus_pending"] = {"frames": cleaned_frames, "changes": changes}
                    valid[2] = False
                else:
                    _store_campus_frames(cleaned_frames)

    if state.get("se_clean_campus_pending"):
        pending = state["se_clean_campus_pending"]
        render_cleaning_fixes_card(
            pending["changes"],
            lambda: _store_campus_frames(pending["frames"]),
            key="se_apply_campus_fixes",
        )

    if valid[2] and state["se_campus"]:
        c = state["se_campus"]
        show_looks_good(MSG["se_campus_ok"] % (len(c["buildings"]), len(c["rooms"])))


def _store_people_frames(
    frames: dict[str, Any], codes: list[str], name_errors: list[dict[str, Any]]
) -> None:
    att_dfs = {
        k[len("attendance_"):-4].upper(): v
        for k, v in frames.items()
        if k.startswith("attendance_")
    }
    people, errors = jobs.validate_students_and_attendance(
        frames.get("students.csv"), att_dfs, codes
    )
    errors = name_errors + errors
    if errors or people is None:
        state["se_people"], valid[3] = None, False
        show_errors(errors)
    else:
        state["se_people"], valid[3] = people, True
        state["se_clean_pending"] = None
        state["se_inputs"] = None
        reset_seating_results()


def step_students() -> None:
    if state["se_people"] is None and not state["sample_loaded"]:
        _sample_shortcut("se_sample_3")
    codes = sorted({e.course_code for e in (state["se_timetable"] or [])})
    if codes:
        st.caption(MSG["se_need_files"] + ", ".join(f"attendance_{c}.csv" for c in codes))
    _template_row(["students.csv", "attendance_<course_code>.csv"])
    with st.form("se_form_students"):
        s_file = st.file_uploader(
            "Student list (students.csv)", type="csv", help=HELP["students_file"][0]
        )
        show_help_example("students_file")
        att_files = st.file_uploader(
            "Class attendance lists (one file per course: attendance_<course>.csv)",
            type="csv",
            accept_multiple_files=True,
            help=HELP["attendance_files"][0],
        )
        show_help_example("attendance_files")
        submitted = st.form_submit_button("Check files", type="primary")
    if submitted:
        if (
            s_file is None
            and not att_files
            and state["se_people"]
            and all(c in state["se_people"]["attendance"] for c in codes)
        ):
            st.info(MSG["no_new_people"])
            valid[3] = True
        else:
            attendance, name_errors = uploads_to_attendance(att_files)
            if s_file is None:
                valid[3] = False
                show_errors(
                    [{"file": "students.csv", "row": "", "column": "", "message": MSG["file_missing"], "fix": MSG["upload_file_fix"] % "students.csv"}]
                    + name_errors
                )
            else:
                file_map: dict[str, Any] = {"students.csv": s_file}
                for code, src in attendance.items():
                    file_map[f"attendance_{code}.csv"] = src
                raw_frames, read_errors = _read_uploaded_csvs(file_map)
                if read_errors:
                    valid[3] = False
                    show_errors(read_errors)
                else:
                    cleaned_frames, changes = jobs.clean_all_inputs(raw_frames)
                    if changes:
                        state["se_clean_pending"] = {
                            "frames": cleaned_frames,
                            "changes": changes,
                            "codes": codes,
                            "name_errors": name_errors,
                        }
                        valid[3] = False
                    else:
                        _store_people_frames(cleaned_frames, codes, name_errors)

    if state.get("se_clean_pending"):
        pending = state["se_clean_pending"]
        render_cleaning_fixes_card(
            pending["changes"],
            lambda: _store_people_frames(
                pending["frames"], pending["codes"], pending["name_errors"]
            ),
            key="se_apply_people_fixes",
        )

    if valid[3] and state["se_people"]:
        show_looks_good(MSG["se_students_ok"] % len(state["se_people"]["students"]))


def step_settings() -> None:
    with st.form("se_form_settings"):
        c1, c2 = st.columns(2)
        gap = c1.number_input(
            "Empty-row gap",
            min_value=0,
            max_value=5,
            value=int(state["se_gap"]),
            step=1,
            help=HELP["gap"][0],
        )
        c1.caption(HELP["gap"][1])
        max_c = c2.number_input(
            "Max courses per room",
            min_value=1,
            max_value=4,
            value=int(state["se_max_courses_per_room"]),
            step=1,
            help=HELP["max_courses_per_room"][0],
        )
        c2.caption(HELP["max_courses_per_room"][1])
        with st.expander("Advanced: solver & timing options (optional)", expanded=False):
            current_method = (
                state["se_method_label"]
                if state["se_method_label"] in METHODS
                else "Auto (best for dataset)"
            )
            method = st.radio(
                "Method",
                list(METHODS),
                index=list(METHODS).index(current_method),
                key="se_method_setting",
                help=HELP["method"][0],
            )
            show_help_example("method")
            l_col, r_col = st.columns(2)
            limit = l_col.number_input(
                "Time limit (seconds)",
                min_value=5,
                max_value=600,
                value=max(5, min(600, int(state["se_limit"]))),
                step=5,
                key="se_time_limit_setting",
                help=HELP["time_limit"][0],
            )
            l_col.caption(HELP["time_limit"][1])
            seed = r_col.number_input(
                "GA seed",
                min_value=0,
                value=int(state["se_seed"]),
                step=1,
                key="se_seed_setting",
                help=HELP["seed"][0],
            )
            r_col.caption(HELP["seed"][1])
        submitted = st.form_submit_button("Save settings", type="primary")
    if submitted:
        changed = int(gap) != int(state["se_gap"]) or int(max_c) != int(state["se_max_courses_per_room"])
        state["se_gap"] = int(gap)
        state["se_max_courses_per_room"] = int(max_c)
        state["se_method_label"] = method
        state["se_limit"] = int(limit)
        state["se_seed"] = int(seed)
        valid[4] = True
        if changed:
            reset_seating_results()
    if valid[4]:
        show_looks_good(
            MSG["se_settings_ok"]
            % (state["se_gap"], state["se_max_courses_per_room"], state["se_method_label"], state["se_limit"])
        )


def step_readiness() -> None:
    _sync_inputs()
    if state["se_inputs"] is None:
        valid[5] = False
        _sample_shortcut("se_sample_5")
        return
    items = jobs.check_seating_readiness(
        state["se_inputs"],
        state["se_run_timetable"],
        gap=int(state["se_gap"]),
        max_courses_per_room=int(state["se_max_courses_per_room"]),
    )
    state["se_readiness"] = {"items": items}
    show_readiness(items)
    blocked = False
    if state["se_source"] == "upload":
        rule_breaks = jobs.verify_uploaded_seating_timetable(
            state["se_inputs"], state["se_run_timetable"]
        )
        for item in rule_breaks:
            badge = theme.severity_badge("hard", item.get("check_id") or item.get("rule", "T4"))
            st.markdown(
                f'<div class="issue-line">{badge}{html.escape(str(item.get("message") or item.get("detail") or item))}</div>',
                unsafe_allow_html=True,
            )
        if rule_breaks:
            blocked = True
            st.error(MSG["se_upload_overlap"])
    # Informational capacity warnings do not block Next; invalid uploaded timetable does.
    valid[5] = not blocked
    if blocked:
        st.error(MSG["fix_red"])
    else:
        show_looks_good(MSG["ready_seating"])


# ---------------------------------------------------------------------------
# Step 6: queued job submission + live 1 s polling
# ---------------------------------------------------------------------------

def _render_seating_job_panel(run_id: str) -> None:
    job = jobs.get_job(run_id, services=svc)
    if job is None:
        st.warning(f"Job `{run_id}` was not found.")
        return
    st_name = job["status"]
    q_pos = job.get("queue_position")
    progress = float(job.get("progress") or 0.0)
    gen = job.get("generation")

    if st_name == STATUS_PENDING:
        label = f"Queued (position {q_pos or 1} in queue)…"
        state_val = "running"
    elif st_name == STATUS_RUNNING:
        label = f"Seating & verifying run {run_id}…"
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
        state["se_worker_id"] = str(job.get("worker_id") or "local-worker")
        if job.get("outcome") == OUTCOME_SUCCESS:
            snap = jobs.get_run_plan_snapshot(run_id, services=svc)
            if snap:
                seats = jobs.deserialize_seating(snap["plan"])
                if snap.get("timetable"):
                    state["se_run_timetable"] = jobs.deserialize_timetable(snap["timetable"])
                state["se_original_assignments"] = [dataclasses.replace(s) for s in seats]
                state["se_edited_keys"] = set()
                state["se_editor_rev"] = int(state.get("se_editor_rev", 0)) + 1
                state["se_result"] = jobs.make_solver_result(
                    "verified",
                    job["method"],
                    seats,
                    [],
                    float(job.get("duration_seconds") or 0.0),
                    snap.get("stats") or {},
                )
                valid[6] = True
                state["se_step"] = 7
                st.rerun()
        else:
            outcome = str(job.get("outcome") or "limit_reached")
            st.error(f"Run did not verify: {outcome}")
            st.write(user_guide.OUTCOME_HELP.get(outcome, user_guide.NOT_VERIFIED_NOTE))
            if job.get("error"):
                st.caption(str(job["error"]))
            st.info(MSG["se_failed_card"])
    elif st_name == STATUS_FAILED:
        st.error("Job failed after maximum attempts.")
        st.write(user_guide.OUTCOME_HELP["failed"])
        if job.get("error"):
            st.caption(str(job["error"]))
        st.info(MSG["se_failed_card"])


@st.fragment(run_every=1)
def _poll_seating_job(run_id: str) -> None:
    _render_seating_job_panel(run_id)


def step_generate() -> None:
    _sync_inputs()
    active_busy = jobs.has_active_job(services=svc)
    btn_label = "Generate seating (busy — another job is active)" if active_busy else "Generate seating"
    btn_help = (
        "Single local worker runs one job at a time. Wait for the active job to finish."
        if active_busy
        else "Queue all sessions for solving and verification in one run."
    )
    st.write(
        f"Empty-row gap: **{state['se_gap']}** · Max courses/room: **{state['se_max_courses_per_room']}**"
    )
    if state["se_inputs"] is not None and state["se_run_timetable"]:
        rec_code, rec_reason = jobs.recommend_seating_method(
            state["se_inputs"],
            state["se_run_timetable"],
            gap=int(state["se_gap"]),
            max_courses_per_room=int(state["se_max_courses_per_room"]),
            time_limit_seconds=float(state["se_limit"]),
        )
        st.info(
            f"**Auto solver:** {jobs.human_method_name(rec_code)} — {rec_reason}",
            icon=":material/auto_awesome:",
        )

    with st.form("se_form_generate"):
        with st.expander("Advanced options (solver & time limit)", expanded=False):
            current_method = (
                state["se_method_label"]
                if state["se_method_label"] in METHODS
                else "Auto (best for dataset)"
            )
            method_label = st.radio(
                "Method",
                list(METHODS),
                index=list(METHODS).index(current_method),
                key="se_method",
                help=HELP["method"][0],
            )
            show_help_example("method")
            limit = st.number_input(
                "Time limit (seconds)",
                min_value=5,
                max_value=600,
                value=max(5, min(600, int(state["se_limit"]))),
                step=5,
                key="se_time_limit",
                help=HELP["time_limit"][0],
            )
            show_help_example("time_limit")
        submitted = st.form_submit_button(
            btn_label, type="primary", disabled=active_busy, help=btn_help
        )
    if submitted:
        if state["se_inputs"] is None or not state["se_run_timetable"]:
            st.error("Complete steps 1–3 before generating seating.")
            return
        state["se_method_label"] = method_label
        state["se_limit"] = int(limit)
        run_id = jobs.submit_seating_job(
            inputs=state["se_inputs"],
            timetable=state["se_run_timetable"],
            method=METHODS[method_label],
            gap=int(state["se_gap"]),
            max_courses_per_room=int(state["se_max_courses_per_room"]),
            time_limit_seconds=float(limit),
            seed=int(state["se_seed"]),
            services=svc,
        )
        state["se_active_run_id"] = run_id
        st.query_params["run"] = run_id
        st.rerun()

    active_id = state.get("se_active_run_id")
    if active_id:
        job = jobs.get_job(active_id, services=svc)
        if job and job["status"] in (STATUS_PENDING, STATUS_RUNNING):
            _poll_seating_job(active_id)
        else:
            _render_seating_job_panel(active_id)


# ---------------------------------------------------------------------------
# Step 7: verification KPIs, HTML/CSS room seat map, Room schedule & Student seats
# ---------------------------------------------------------------------------

def step_review() -> None:
    result, timetable, inputs = state["se_result"], state["se_run_timetable"], state["se_inputs"]
    assignments = result.plan or []
    violations = jobs.verify_seating_assignments(
        inputs,
        timetable,
        assignments,
        gap=int(state["se_gap"]),
        max_courses_per_room=int(state["se_max_courses_per_room"]),
    )
    clean = not violations
    valid[7] = clean

    sessions_count = len(sessions_of(timetable))
    rooms_used = len({(s.building_id, s.room_id) for s in assignments})
    total_seats = sum(r.rows * r.columns for r in inputs.rooms) if inputs else 0
    util_pct = (len(assignments) / (total_seats * max(1, sessions_count)) * 100.0) if total_seats else 0.0

    kpis = [
        ("Method", jobs.human_method_name(result.method)),
        ("Time", f"{result.duration_seconds:.2f} s"),
        ("Rooms used", str(rooms_used)),
        ("Utilisation", f"{util_pct:.1f}%"),
        ("Students seated", str(len({s.roll_no for s in assignments}))),
    ]
    st.markdown(theme.build_kpi_cards_html(kpis), unsafe_allow_html=True)

    if clean:
        st.success(MSG["se_verified"] % sessions_count)
    else:
        st.error(f"Not verified: {len(violations)} seating rule violation(s) found after manual edits.")
        for viol in violations[:6]:
            rule = str(viol.get("rule") or viol.get("check_id") or "S2")
            detail = str(viol.get("message") or viol.get("detail") or viol)
            st.markdown(
                theme.severity_badge("hard", rule) + " " + html.escape(detail),
                unsafe_allow_html=True,
            )

    with st.container(border=True):
        st.markdown("**What happened**")
        st.write(
            f"Method: {jobs.human_method_name(result.method)} · Time: {result.duration_seconds:.2f} s · "
            f"Outcome: {'Verified' if clean else 'Not verified'} · Worker: {state.get('se_worker_id') or 'local-worker'}."
        )
        st.write(MSG["se_what_happened"] % (len({s.roll_no for s in assignments}), sessions_count))

    # Room seat map viewer (reacts live to manual edits)
    st.markdown(f"#### {MSG['se_by_day']}")
    session_keys = sorted({(s.date, s.start) for s in assignments})
    if session_keys and inputs is not None:
        s_col, r_col = st.columns(2)
        picked_sess = s_col.selectbox(
            "Session",
            session_keys,
            format_func=lambda pair: f"{pair[0].isoformat()} · {pair[1].strftime('%H:%M')}",
            key="se_preview_session",
        )
        sess_seats = [s for s in assignments if (s.date, s.start) == picked_sess]
        room_keys = sorted({(s.building_id, s.room_id) for s in sess_seats})
        picked_room = r_col.selectbox(
            "Room",
            room_keys,
            format_func=lambda pair: f"{pair[0]}-{pair[1]}",
            key="se_preview_room",
        )
        room_obj = next(r for r in inputs.rooms if (r.building_id, r.room_id) == picked_room)
        room_seats = {(s.row, s.column): s for s in sess_seats if (s.building_id, s.room_id) == picked_room}
        blocked_pos = {
            (b.row, b.column) for b in inputs.blocked if (b.building_id, b.room_id) == picked_room
        }
        colors = theme.course_color_map(s.course_code for s in sess_seats)
        st.markdown(
            theme.build_room_seat_map_html(
                room_rows=room_obj.rows,
                room_cols=room_obj.columns,
                seats_by_pos=room_seats,
                blocked_positions=blocked_pos,
                colors=colors,
                heading=f"{picked_room[0]}-{picked_room[1]} · {picked_sess[0].isoformat()} {picked_sess[1].strftime('%H:%M')}",
            ),
            unsafe_allow_html=True,
        )

    # Day-broken Room schedule & editable Student seats tables
    left_tab, right_tab = st.tabs(["Room schedule", "Student seats"])
    with left_tab:
        st.caption("Broken by exam day. Automatically reflects any manual seat adjustments.")
        for day, day_df in room_schedule_frames_by_day(timetable, assignments):
            total_day = int(day_df["Students seated"].sum())
            with st.container(border=True):
                st.markdown(
                    theme.build_day_banner_html(
                        f"{day.isoformat()} ({day.strftime('%A')})",
                        f"{len(day_df)} room block(s) · {total_day} student seatings",
                    ),
                    unsafe_allow_html=True,
                )
                st.dataframe(
                    day_df,
                    hide_index=True,
                    width="stretch",
                    height="content",
                    alt=f"Room schedule for {day.isoformat()}",
                )

    with right_tab:
        hdr_l, hdr_r = st.columns([3, 1], vertical_alignment="bottom")
        hdr_l.caption(
            "Broken by exam day. Edit Room, Row, or Seat to adjust placements — seat maps, checks, and exports update automatically."
        )
        edited_keys: set[tuple[str, str, str, str]] = set(state.get("se_edited_keys") or set())
        if edited_keys and state.get("se_original_assignments"):
            if hdr_r.button("Reset edits", key="se_reset_edits", width="stretch"):
                restored_seats = [
                    dataclasses.replace(s) for s in state["se_original_assignments"]
                ]
                state["se_result"] = dataclasses.replace(result, plan=restored_seats)
                state["se_edited_keys"] = set()
                state["se_editor_rev"] = int(state.get("se_editor_rev", 0)) + 1
                st.rerun()

        room_lookup = {
            f"{r.building_id}-{r.room_id}": (r.building_id, r.room_id)
            for r in sorted(inputs.rooms, key=lambda rm: (rm.building_id.casefold(), rm.floor, rm.room_id.casefold()))
        }
        room_options = list(room_lookup.keys())
        max_rows = max((int(r.rows) for r in inputs.rooms), default=1)
        max_cols = max((int(r.columns) for r in inputs.rooms), default=1)
        rev = int(state.get("se_editor_rev", 0))
        pending_seat_edits: list[tuple[date, str, str, str, str, str, int, int]] = []

        for day, day_df in student_seats_frames_by_day(timetable, assignments, edited_keys):
            day_edited = bool(day_df["Edited"].any()) if not day_df.empty else False
            badge = ""
            if not clean:
                badge = theme.severity_badge("hard", "Check")
            elif day_edited:
                badge = theme.severity_badge("soft", "Edited")
            with st.container(border=True):
                st.markdown(
                    theme.build_day_banner_html(
                        f"{day.isoformat()} ({day.strftime('%A')})",
                        f"{len(day_df)} student seat(s)",
                        badge,
                    ),
                    unsafe_allow_html=True,
                )
                edited_df = st.data_editor(
                    day_df,
                    key=f"se_day_editor_{day.isoformat()}_{rev}",
                    hide_index=True,
                    width="stretch",
                    height="content",
                    disabled=["Roll No", "Name", "Course", "Start", "End", "Edited"],
                    column_config={
                        "Room": st.column_config.SelectboxColumn(
                            "Room",
                            options=room_options,
                            required=True,
                            help="Assign student to another campus room.",
                        ),
                        "Row": st.column_config.NumberColumn(
                            "Row", min_value=1, max_value=max_rows, step=1, required=True
                        ),
                        "Seat": st.column_config.NumberColumn(
                            "Seat", min_value=1, max_value=max_cols, step=1, required=True
                        ),
                        "Edited": st.column_config.CheckboxColumn("Edited"),
                    },
                    alt=f"Editable student seating table for {day.isoformat()}",
                )
                pending_seat_edits.extend(
                    detect_manual_seating_edits(day, day_df, edited_df, room_lookup)
                )

        if pending_seat_edits:
            if state.get("se_original_assignments") is None:
                state["se_original_assignments"] = [dataclasses.replace(s) for s in assignments]
            edit_map = {
                (d, start_s, course, roll): (b_id, r_id, row_i, col_i)
                for d, start_s, course, roll, b_id, r_id, row_i, col_i in pending_seat_edits
            }
            new_seats = []
            for seat in assignments:
                k = (seat.date, seat.start.strftime("%H:%M"), str(seat.course_code), str(seat.roll_no))
                if k in edit_map:
                    b_id, r_id, row_i, col_i = edit_map[k]
                    new_seats.append(
                        dataclasses.replace(
                            seat,
                            building_id=b_id,
                            room_id=r_id,
                            row=int(row_i),
                            column=int(col_i),
                        )
                    )
                    edited_keys.add(
                        (seat.date.isoformat(), seat.start.strftime("%H:%M"), str(seat.course_code), str(seat.roll_no))
                    )
                else:
                    new_seats.append(seat)
            state["se_result"] = dataclasses.replace(result, plan=new_seats)
            state["se_edited_keys"] = edited_keys
            state["se_editor_rev"] = rev + 1
            st.rerun()

    # Verified downloads only: seating_YYYY-MM-DD.xlsx and seating_YYYY-MM-DD.pdf
    if clean:
        run_date = date.today().isoformat()
        xlsx_bytes = jobs.export_seating_xlsx(timetable, assignments)
        pdf_bytes = jobs.export_seating_pdf(
            timetable,
            assignments,
            inputs,
            method=jobs.human_method_name(result.method),
            duration_seconds=result.duration_seconds,
        )
        downloads_card(
            [
                (
                    "Seating (Excel)",
                    f"seating_{run_date}.xlsx",
                    xlsx_bytes,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
                (
                    "Seating Visual Report (PDF)",
                    f"seating_{run_date}.pdf",
                    pdf_bytes,
                    "application/pdf",
                ),
            ]
        )
    else:
        st.info(user_guide.NOT_VERIFIED_NOTE)


# ---------------------------------------------------------------------------
# Page body
# ---------------------------------------------------------------------------

_restore_from_query_param()
render_status_bar(state.get("se_active_run_id"))

hdr_col, rst_col = st.columns([4, 1])
hdr_col.title("Seating Arrangement")
if rst_col.button("Start over", key="se_start_over", width="stretch"):
    confirm_start_over_dialog("Seating Arrangement", _start_over)

step = int(state["se_step"])
if step == 7 and (
    state["se_result"] is None
    or state["se_result"].outcome != "verified"
    or state["se_run_timetable"] is None
):
    step = state["se_step"] = 6

RENDERERS = {
    1: step_timetable,
    2: step_campus,
    3: step_students,
    4: step_settings,
    5: step_readiness,
    6: step_generate,
    7: step_review,
}
render_stepper(step, [s["short"] for s in STEPS])
step_intro(STEPS, step)
RENDERERS[step]()
st.divider()
nav_buttons("se_step", bool(valid[step]))
