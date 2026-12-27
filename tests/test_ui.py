"""Phase 4 UI tests with streamlit.testing.v1.AppTest (queued jobs, WCAG AA, ?run= restore)."""

from __future__ import annotations

import ast
import re
import time as pytime
from datetime import time as _time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from cloud import jobs
from cloud.config import load_config
from cloud.worker import stop_global_worker
from core import theme, user_guide

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = 90
HOME = str(ROOT / "app.py")
TT_PAGE = "pages/1_Timetable_Scheduler.py"
SE_PAGE = "pages/2_Seating_Arrangement.py"
RH_PAGE = "pages/3_Run_History.py"
SS_PAGE = "pages/4_System_Status.py"
GUIDE_PAGE = "pages/5_User_Guide.py"


@pytest.fixture(autouse=True)
def isolated_services(tmp_path_factory):
    """Isolate SQLite DB, runs/, and logs/ in a temp dir for every UI test."""
    tmp = tmp_path_factory.mktemp("ui_jobs")
    stop_global_worker()
    jobs.reset_services_for_tests()
    cfg = load_config(
        env={
            "MODE": "local",
            "TIMEZONE": "Asia/Karachi",
            "DB_PATH": str(tmp / "planner.db"),
            "RUNS_DIR": str(tmp / "runs"),
            "LOG_DIR": str(tmp / "logs"),
            "WORKER_ENABLED": "true",
            "WORKER_HEARTBEAT_SECONDS": "1.0",
            "STALE_HEARTBEAT_SECONDS": "120",
            "JOB_TIMEOUT_SECONDS": "60",
            "MAX_ATTEMPTS": "3",
        },
        env_file=tmp / "missing.env",
    )
    jobs.ensure_local_services(config=cfg, start_worker=True)
    yield cfg
    stop_global_worker()
    jobs.reset_services_for_tests()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def new_app(page=None):
    at = AppTest.from_file(HOME, default_timeout=TIMEOUT)
    at.run()
    if page:
        at.switch_page(page)
        at.run()
    return at


def html_pieces(at):
    pieces = [m.value for m in at.markdown]
    pieces += [h.value for h in at.get("html")]
    return pieces


def page_text(at):
    parts = html_pieces(at)
    for kind in ("title", "header", "subheader", "caption", "text", "error", "warning", "info", "success"):
        parts += [getattr(e, "value", "") for e in at.get(kind)]
    parts += [e.label for e in at.expander]
    parts += [e.label for e in at.button]
    parts += [e.label for e in at.get("page_link")]
    return " ".join(str(p) for p in parts).lower()


def all_buttons(at):
    return list(at.button) + list(at.get("form_submit_button"))


def find_button(at, label, exact=True):
    for button in all_buttons(at):
        text = button.label.strip()
        if (text == label) if exact else text.startswith(label):
            return button
    return None


def step_class_counts(at):
    text = " ".join(html_pieces(at))
    counts = {}
    for name in ("step-done", "step-current", "step-todo"):
        pattern = r"class\s*=\s*[\"'][^\"']*(?<![\w-])" + name + r"(?![\w-])"
        counts[name] = len(re.findall(pattern, text))
    return counts


def choose_mrv(at, key):
    for widget in list(at.radio) + list(at.selectbox):
        if widget.key == key:
            for option in widget.options:
                if "mrv" in str(option).lower():
                    widget.set_value(option)
                    return
    raise AssertionError(f"No widget {key} with an MRV option")


def set_time_limit(at, key, seconds):
    for widget in list(at.number_input) + list(at.slider):
        if widget.key == key:
            widget.set_value(seconds)


def click_next_until(at, state_key, target):
    for _ in range(10):
        if at.session_state[state_key] >= target:
            break
        button = find_button(at, "Next")
        assert button is not None and not button.disabled, (
            f"Next unusable at step {at.session_state[state_key]}"
        )
        button.click().run()
        assert not at.exception, [e.value for e in at.exception]
    assert at.session_state[state_key] == target


def wait_for_job_done(run_id: str, timeout: float = 30.0):
    deadline = pytime.monotonic() + timeout
    while pytime.monotonic() < deadline:
        job = jobs.get_job(run_id)
        if job and job["status"] in ("done", "failed"):
            return job
        pytime.sleep(0.1)
    raise AssertionError(f"Timed out waiting for job {run_id}")


def download_labels(at):
    return [b.label for b in at.get("download_button")]


def form_submit(at, label):
    for button in at.get("form_submit_button"):
        if button.label.strip() == label:
            return button
    raise AssertionError(f"No form button {label}")


# ---------------------------------------------------------------------------
# Pure theme, contrast ratios, and user_guide hygiene
# ---------------------------------------------------------------------------

def test_theme_and_user_guide_have_no_streamlit_cloud_or_io():
    for fname in ("theme.py", "user_guide.py"):
        path = ROOT / "core" / fname
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            else:
                names = []
            assert "streamlit" not in names, f"{fname} must not import streamlit"
            assert "cloud" not in names, f"{fname} must not import cloud"
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "open", f"{fname} must not call open()"


def test_wcag_aa_contrast_ratios_light_and_dark():
    light = theme.LIGHT_PALETTE
    dark = theme.DARK_PALETTE
    for name in ("primary", "accent", "success", "warning", "danger"):
        assert theme.contrast_ratio("#FFFFFF", light[name]) >= 4.5, f"light white on {name}"
        assert theme.contrast_ratio(light[name], light["card"]) >= 4.5, f"light {name} on card"
        assert theme.contrast_ratio(dark[name], dark["bg"]) >= 4.5, f"dark {name} on bg"
        assert theme.contrast_ratio(dark[name], dark["card"]) >= 4.5, f"dark {name} on card"
    assert theme.contrast_ratio(light["text"], light["bg"]) >= 4.5
    assert theme.contrast_ratio(light["muted"], light["bg"]) >= 4.5
    assert theme.contrast_ratio(dark["text"], dark["bg"]) >= 4.5
    assert theme.contrast_ratio(dark["muted"], dark["bg"]) >= 4.5

    for colour in theme.OKABE_ITO:
        fg = theme.contrast_text_color(colour)
        assert theme.contrast_ratio(fg, colour) >= 4.5, f"Okabe-Ito {colour}"

    # >8 courses recycle cyclically with repeat marker and dark border
    cmap = theme.course_color_map([f"C{i:02d}" for i in range(10)])
    assert cmap["C08"]["repeat"] is True
    assert "(2)" in cmap["C08"]["legend_label"]


@pytest.mark.parametrize("current", [1, 2, 3, 4, 5, 6, 7])
def test_stepper_marks_current_step(current):
    steps = ["One", "Two", "Three", "Four", "Five", "Six", "Seven"]
    html_out = theme.build_stepper_html(current, steps)
    assert f"Step {current} of 7" in html_out
    assert html_out.count("step-current") == 1
    assert html_out.count("step-done") == current - 1
    assert html_out.count("step-todo") == 7 - current


def test_user_guide_markdown_contains_both_tools_and_seating_sheets():
    md = user_guide.render_user_manual_markdown()
    assert "Timetable Scheduler" in md
    assert "Seating Arrangement" in md
    assert "Room schedule" in md
    assert "Student seats" in md
    assert "Autoscaling" in md
    assert "Presigned URL" in md
    assert "Local mode" in md
    manual_path = ROOT / "USER_MANUAL.md"
    assert manual_path.exists(), "USER_MANUAL.md must exist at repository root"
    assert manual_path.read_text(encoding="utf-8") == md


# ---------------------------------------------------------------------------
# All 6 pages load cleanly with sidebar glossary and LOCAL status bar
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("page", [None, TT_PAGE, SE_PAGE, RH_PAGE, SS_PAGE, GUIDE_PAGE])
def test_every_page_renders_with_glossary_and_status_bar(page):
    at = new_app(page)
    assert not at.exception, [e.value for e in at.exception]
    labels = " ".join(e.label.lower() for e in at.sidebar.expander)
    assert "glossary" in labels or "help" in labels
    text = page_text(at)
    assert "mode: local" in text
    assert "worker:" in text


def test_home_page_hero_cards_and_quick_start():
    at = new_app()
    assert not at.exception, [e.value for e in at.exception]
    text = page_text(at)
    assert "smart exam planner" in text
    assert "how it works" in text
    assert find_button(at, "Load sample data") is not None
    links = " ".join(e.label.lower() for e in at.get("page_link"))
    assert "timetable scheduler" in links
    assert "seating arrangement" in links


@pytest.mark.parametrize("page,steps_name", [(TT_PAGE, "TIMETABLE_STEPS"), (SE_PAGE, "SEATING_STEPS")])
def test_tool_page_stepper_and_next_gating(page, steps_name):
    steps = getattr(user_guide, steps_name)
    at = new_app(page)
    assert not at.exception, [e.value for e in at.exception]
    text = page_text(at)
    assert steps[0]["title"].lower() in text
    assert "what does this mean?" in [e.label.strip().lower() for e in at.expander]
    assert "step 1 of 7" in text
    counts = step_class_counts(at)
    assert counts["step-current"] == 1 and counts["step-todo"] == 6 and counts["step-done"] == 0
    nxt = find_button(at, "Next")
    assert nxt is not None and nxt.disabled
    assert find_button(at, "Back") is None


def test_times_step_validation():
    at = new_app(TT_PAGE)
    at.session_state["tt_step"] = 2
    at.run()
    assert find_button(at, "Next").disabled
    start = [w for w in at.get("time_input") if w.label == "Day starts"][0]
    end = [w for w in at.get("time_input") if w.label == "Day ends"][0]
    start.set_value(_time(15, 0))
    end.set_value(_time(10, 0))
    form_submit(at, "Save times").click().run()
    assert find_button(at, "Next").disabled

    start = [w for w in at.get("time_input") if w.label == "Day starts"][0]
    end = [w for w in at.get("time_input") if w.label == "Day ends"][0]
    start.set_value(_time(9, 0))
    end.set_value(_time(17, 0))
    form_submit(at, "Save times").click().run()
    assert not find_button(at, "Next").disabled


# ---------------------------------------------------------------------------
# End-to-end queued jobs: Timetable -> Send to Seating -> Seating -> ?run= restore
# ---------------------------------------------------------------------------

def test_sample_data_end_to_end_queued_both_tools_and_run_restore():
    # 1. Load sample data from Home
    at = new_app()
    find_button(at, "Load sample data").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["sample_loaded"] is True

    # 2. Timetable Scheduler steps 1..6 -> queued job
    at.switch_page(TT_PAGE)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    click_next_until(at, "tt_step", 6)
    choose_mrv(at, "tt_method")
    set_time_limit(at, "tt_time_limit", 15)
    find_button(at, "Generate", exact=False).click().run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]

    tt_run_id = at.session_state["tt_active_run_id"]
    assert tt_run_id
    tt_job = wait_for_job_done(tt_run_id, timeout=30.0)
    assert tt_job["outcome"] == "success"

    # Re-run page so finished job transitions to Step 7
    at.run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["tt_step"] == 7
    assert find_button(at, "Next") is None
    tt_labels = " ".join(download_labels(at)).lower()
    assert re.search(r"timetable_schedule_\d{4}-\d{2}-\d{2}\.xlsx", tt_labels)
    assert re.search(r"timetable_\d{4}-\d{2}-\d{2}\.xlsx", tt_labels)
    assert re.search(r"timetable_\d{4}-\d{2}-\d{2}\.csv", tt_labels)
    assert re.search(r"timetable_\d{4}-\d{2}-\d{2}\.pdf", tt_labels)
    assert "run_report.txt" not in tt_labels
    assert at.session_state["handoff_timetable"]

    # 3. Seating Arrangement receives handoff & runs queued job
    at.switch_page(SE_PAGE)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["se_step"] == 1
    click_next_until(at, "se_step", 6)
    choose_mrv(at, "se_method")
    set_time_limit(at, "se_time_limit", 15)
    find_button(at, "Generate seating", exact=False).click().run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]

    se_run_id = at.session_state["se_active_run_id"]
    assert se_run_id
    se_job = wait_for_job_done(se_run_id, timeout=30.0)
    assert se_job["outcome"] == "success"

    at.run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["se_step"] == 7
    se_labels = " ".join(download_labels(at)).lower()
    assert re.search(r"seating_\d{4}-\d{2}-\d{2}\.xlsx", se_labels)
    assert re.search(r"seating_\d{4}-\d{2}-\d{2}\.pdf", se_labels)
    assert "run_report.txt" not in se_labels
    assert "room schedule" in page_text(at)
    assert "student seats" in page_text(at)

    # 4. Run History & System Status show both completed jobs
    at.switch_page(RH_PAGE)
    at.run()
    assert not at.exception
    assert len(jobs.list_run_history()) == 2

    at.switch_page(SS_PAGE)
    at.run()
    assert not at.exception
    assert "100.0%" in page_text(at)

    # 5. Reopening via ?run=<tt_run_id> restores the timetable run on a fresh AppTest
    restored = AppTest.from_file(HOME, default_timeout=TIMEOUT)
    restored.run(timeout=TIMEOUT)
    restored.query_params["run"] = tt_run_id
    restored.switch_page(TT_PAGE)
    restored.run(timeout=TIMEOUT)
    assert not restored.exception, [e.value for e in restored.exception]
    assert restored.session_state["tt_step"] == 7
    restored_labels = " ".join(download_labels(restored)).lower()
    assert re.search(r"timetable_\d{4}-\d{2}-\d{2}\.xlsx", restored_labels)
    assert re.search(r"timetable_\d{4}-\d{2}-\d{2}\.csv", restored_labels)
    assert re.search(r"timetable_\d{4}-\d{2}-\d{2}\.pdf", restored_labels)


def test_step7_day_broken_editable_table_updates_visuals_and_reset():
    at = new_app()
    find_button(at, "Load sample data").click().run()
    at.switch_page(TT_PAGE)
    at.run()
    click_next_until(at, "tt_step", 6)
    choose_mrv(at, "tt_method")
    set_time_limit(at, "tt_time_limit", 15)
    find_button(at, "Generate", exact=False).click().run(timeout=TIMEOUT)
    tt_run_id = at.session_state["tt_active_run_id"]
    assert wait_for_job_done(tt_run_id, timeout=30.0)["outcome"] == "success"
    at.run(timeout=TIMEOUT)
    assert at.session_state["tt_step"] == 7

    tt_before = list(at.session_state["tt_timetable"])
    distinct_days = sorted({e.date for e in tt_before})
    # One editable table per changing day
    assert len(at.data_editor) == len(distinct_days)

    # Pick the first day's editor and move its first course to session 2 on the same day
    first_day = distinct_days[0]
    first_course = sorted(
        (e for e in tt_before if e.date == first_day),
        key=lambda e: (e.start, e.course_code),
    )[0]
    target_session = 2 if first_course.session_index == 0 else 1
    rev = int(at.session_state["tt_editor_rev"])
    editor_key = f"tt_day_editor_{first_day.isoformat()}_{rev}"
    at.session_state[editor_key] = {
        "edited_rows": {0: {"Session": target_session}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]

    tt_after = list(at.session_state["tt_timetable"])
    moved = [e for e in tt_after if e.course_code == first_course.course_code][0]
    assert moved.session_index == target_session - 1
    assert moved.pinned is True
    assert at.session_state["tt_fixed_count"] >= 1
    # Calendar grid reflects the new session row for that course
    cal_html = "".join(html_pieces(at))
    assert f"S{target_session}" in cal_html

    # Reset manual edits restores the original schedule
    find_button(at, "Reset edits").click().run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    tt_reset = list(at.session_state["tt_timetable"])
    restored_entry = [e for e in tt_reset if e.course_code == first_course.course_code][0]
    assert restored_entry.session_index == first_course.session_index
    assert restored_entry.pinned is False


def test_seating_step7_day_broken_editable_table_updates_and_reset():
    at = new_app()
    find_button(at, "Load sample data").click().run()
    at.switch_page(TT_PAGE)
    at.run()
    click_next_until(at, "tt_step", 6)
    choose_mrv(at, "tt_method")
    set_time_limit(at, "tt_time_limit", 15)
    find_button(at, "Generate", exact=False).click().run(timeout=TIMEOUT)
    tt_run_id = at.session_state["tt_active_run_id"]
    assert wait_for_job_done(tt_run_id, timeout=30.0)["outcome"] == "success"
    at.run(timeout=TIMEOUT)

    at.switch_page(SE_PAGE)
    at.run()
    click_next_until(at, "se_step", 6)
    choose_mrv(at, "se_method")
    set_time_limit(at, "se_time_limit", 15)
    find_button(at, "Generate seating", exact=False).click().run(timeout=TIMEOUT)
    se_run_id = at.session_state["se_active_run_id"]
    assert wait_for_job_done(se_run_id, timeout=30.0)["outcome"] == "success"
    at.run(timeout=TIMEOUT)
    assert at.session_state["se_step"] == 7

    seats_before = list(at.session_state["se_result"].plan)
    distinct_days = sorted({s.date for s in seats_before})
    assert len(at.data_editor) == len(distinct_days)

    # Edit row 0 of the first day's Student seats table to seat 99 (triggers S2 violation & withholds downloads)
    first_day = distinct_days[0]
    rev = int(at.session_state["se_editor_rev"])
    editor_key = f"se_day_editor_{first_day.isoformat()}_{rev}"
    at.session_state[editor_key] = {
        "edited_rows": {0: {"Seat": 99}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at.run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    assert "not verified" in page_text(at)
    result_downloads = [lbl for lbl in download_labels(at) if not lbl.startswith("Template:")]
    assert result_downloads == []

    # Reset edits restores verified state and both Excel + PDF downloads
    find_button(at, "Reset edits").click().run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    se_labels = " ".join(download_labels(at)).lower()
    assert re.search(r"seating_\d{4}-\d{2}-\d{2}\.xlsx", se_labels)
    assert re.search(r"seating_\d{4}-\d{2}-\d{2}\.pdf", se_labels)


def test_failed_run_offers_zero_downloads_and_busy_disables_generate():
    svc = jobs.ensure_local_services()
    svc["database"].create_job(
        {
            "run_id": "tt-failed-1",
            "tool": "timetable",
            "method": "mrv_fc",
            "settings": {},
            "seed": 42,
        }
    )
    svc["database"].complete_job(
        "tt-failed-1",
        outcome="infeasible",
        duration_seconds=0.1,
        violations=[{"check_id": "VT4", "message": "No room capacity."}],
        error="No room capacity.",
    )
    at = new_app()
    find_button(at, "Load sample data").click().run()
    at.switch_page(TT_PAGE)
    at.session_state["tt_step"] = 6
    at.session_state["tt_active_run_id"] = "tt-failed-1"
    at.run()
    assert not at.exception
    result_downloads = [lbl for lbl in download_labels(at) if not lbl.startswith("Template:")]
    assert result_downloads == []
    assert "did not verify" in page_text(at)

    # Active pending job disables Generate on both tool pages
    svc["database"].create_job(
        {
            "run_id": "active-pending-1",
            "tool": "timetable",
            "method": "plain",
            "settings": {},
            "seed": 1,
        }
    )
    at.run()
    gen_btn = find_button(at, "Generate", exact=False)
    assert gen_btn is not None and gen_btn.disabled


def test_auto_method_selection_runs_both_tools_without_manual_choice():
    at = new_app()
    find_button(at, "Load sample data").click().run()

    # Timetable Scheduler defaults to Auto and displays recommendation
    at.switch_page(TT_PAGE)
    at.run()
    click_next_until(at, "tt_step", 6)
    assert "auto solver:" in page_text(at)
    assert at.session_state["tt_method_label"] == "Auto (best for dataset)"
    find_button(at, "Generate", exact=False).click().run(timeout=TIMEOUT)
    tt_run_id = at.session_state["tt_active_run_id"]
    tt_job = wait_for_job_done(tt_run_id, timeout=30.0)
    assert tt_job["outcome"] == "success"
    assert tt_job["method"] in ("plain", "mrv_fc", "ga")

    at.run(timeout=TIMEOUT)
    assert at.session_state["tt_step"] == 7

    # Seating Arrangement defaults to Auto and displays recommendation
    at.switch_page(SE_PAGE)
    at.run()
    click_next_until(at, "se_step", 6)
    assert "auto solver:" in page_text(at)
    assert at.session_state["se_method_label"] == "Auto (best for dataset)"
    find_button(at, "Generate seating", exact=False).click().run(timeout=TIMEOUT)
    se_run_id = at.session_state["se_active_run_id"]
    se_job = wait_for_job_done(se_run_id, timeout=30.0)
    assert se_job["outcome"] == "success"
    assert se_job["method"] in ("plain", "mrv_fc", "ga")

