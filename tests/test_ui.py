"""UI tests with streamlit.testing.v1.AppTest (SPEC U1-U9, G1-G8, TESTS).

UI CONTRACT these tests assume (ui-builder: please follow it)
------------------------------------------------------------
Files        app.py (home), pages/1_Timetable_Scheduler.py, pages/2_Seating_Arrangement.py,
             pages/3_User_Guide.py, core/theme.py, core/user_guide.py.
core.theme   THEME is a dict of 4-6 colour strings starting with "#".
             render_stepper(current_step, steps) emits HTML (st.markdown/st.html) in which
             each step carries a class attribute containing exactly one of
             "step-done" (steps before current), "step-current", "step-todo" (after).
             The words only count inside class="..." attributes (CSS text is ignored).
             downloads_card(files) -> one st.download_button per (label, file_name, data,
             mime) tuple; the button label contains the tuple's label or file name.
Home         title "Smart Exam Planner"; a "How it works" section (heading/markdown/expander
             text); a button labelled "Load sample data" (st.button) which sets
             sample_loaded=True and preloads BOTH tools (tt_* inputs/settings/valid flags,
             handoff_inputs) so every step 1-5 is already valid; two tool entry points
             (st.button or st.page_link) whose labels contain "Timetable Scheduler" and
             "Seating Arrangement".
Tool pages   Start at tt_step / se_step = 1. A stepper (markdown containing the classes
             above and the text "Step 1 of 7"), the current step's title and one-sentence
             explanation from core.user_guide (TIMETABLE_STEPS / SEATING_STEPS), and an
             expander labelled "What does this mean?". Buttons "Next" and "Back"
             (st.button). Next is disabled until the step is valid; Back is NOT rendered on
             step 1; Next is NOT rendered on step 7. Step 6 holds a form whose submit
             button label starts with "Generate" ("Generate" for the timetable,
             "Generate seating" for seating) and a widget with key tt_method / se_method
             (radio or selectbox) with an option containing "MRV"; tt_time_limit /
             se_time_limit are number inputs (seconds). A verified run stores the result in
             tt_result / se_result (SolverResult) and moves to step 7 (tt_step = 7) on the
             rerun. A scheduler run also sets handoff_timetable so the seating page can
             start from it with Next enabled. Step 7 shows download buttons whose labels
             contain "timetable.xlsx" / "seating.xlsx" and "run_report.txt".
Sidebar      Every page has an expander in the sidebar whose label contains "Glossary" or
             "Help".
User Guide   Page renders, no exception, shows the step titles of both tools.
No page raises an exception (at.exception is empty).
"""

import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parent.parent
TIMEOUT = 90
HOME = str(ROOT / "app.py")
TT_PAGE = "pages/1_Timetable_Scheduler.py"
SE_PAGE = "pages/2_Seating_Arrangement.py"
GUIDE_PAGE = "pages/3_User_Guide.py"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def new_app(page=None):
    """Start the home page, optionally jump to another page, run it."""
    at = AppTest.from_file(HOME, default_timeout=TIMEOUT)
    at.run()
    if page:
        at.switch_page(page)
        at.run()
    return at


def html_pieces(at):
    """All markdown / html text on the page (main area and sidebar)."""
    pieces = [m.value for m in at.markdown]
    pieces += [h.value for h in at.get("html")]
    return pieces


def page_text(at):
    """One lowercase string of every text-like element, for loose 'is it shown' checks."""
    parts = html_pieces(at)
    for kind in ("title", "header", "subheader", "caption", "text"):
        parts += [getattr(e, "value", "") for e in at.get(kind)]
    parts += [e.label for e in at.expander]
    parts += [e.label for e in at.button]
    parts += [e.label for e in at.get("page_link")]
    return " ".join(str(p) for p in parts).lower()


def all_buttons(at):
    """Normal buttons plus form submit buttons."""
    return list(at.button) + list(at.get("form_submit_button"))


def find_button(at, label, exact=True):
    for button in all_buttons(at):
        text = button.label.strip()
        if (text == label) if exact else text.startswith(label):
            return button
    return None


def step_class_counts(at):
    """Count class="... step-done/current/todo" attributes in the rendered HTML."""
    text = " ".join(html_pieces(at))
    counts = {}
    for name in ("step-done", "step-current", "step-todo"):
        pattern = r"class\s*=\s*[\"'][^\"']*(?<![\w-])" + name + r"(?![\w-])"
        counts[name] = len(re.findall(pattern, text))
    return counts


def step_title(steps, index):
    """Title of guide step number index (0-based) whatever container user_guide uses."""
    item = steps[index]
    if isinstance(item, dict):
        return item.get("title") or list(item.values())[0]
    if isinstance(item, (tuple, list)):
        return item[0]
    return getattr(item, "title")


def choose_mrv(at, key):
    """Select the MRV + forward checking option of the method widget."""
    for widget in list(at.radio) + list(at.selectbox):
        if widget.key == key:
            for option in widget.options:
                if "mrv" in str(option).lower():
                    widget.set_value(option)
                    return
    raise AssertionError("no widget " + key + " with an MRV option")


def set_time_limit(at, key, seconds):
    """Shorten the time limit when the widget exists (keeps the tests fast)."""
    for widget in list(at.number_input) + list(at.slider):
        if widget.key == key:
            widget.set_value(seconds)


def click_next_until(at, state_key, target):
    """Click Next until session_state[state_key] == target (max 10 clicks)."""
    for _ in range(10):
        if at.session_state[state_key] >= target:
            break
        button = find_button(at, "Next")
        assert button is not None and not button.disabled, "Next unusable at step " + str(
            at.session_state[state_key])
        button.click().run()
        assert not at.exception, [e.value for e in at.exception]
    assert at.session_state[state_key] == target


def download_labels(at):
    return [b.label for b in at.get("download_button")]


# ---------------------------------------------------------------------------
# Theme, stepper, downloads card
# ---------------------------------------------------------------------------

def test_theme_imports_with_small_palette():
    from core.theme import THEME
    assert 4 <= len(THEME) <= 6
    assert all(isinstance(v, str) and v.startswith("#") for v in THEME.values())


def stepper_script(current, steps):
    from core.theme import render_stepper
    render_stepper(current, steps)


def downloads_script():
    from core.theme import downloads_card
    downloads_card([
        ("Download timetable", "timetable.xlsx", b"abc", "application/octet-stream"),
        ("Download seating", "seating.xlsx", b"abcd", "application/octet-stream"),
        ("Download report", "run_report.txt", b"hello", "text/plain"),
    ])


@pytest.mark.parametrize("current", [1, 2, 3, 4, 5, 6, 7])
def test_stepper_marks_current_step(current):
    steps = ["One", "Two", "Three", "Four", "Five", "Six", "Seven"]
    at = AppTest.from_function(stepper_script, args=(current, steps), default_timeout=TIMEOUT)
    at.run()
    assert not at.exception
    counts = step_class_counts(at)
    assert counts["step-current"] == 1
    assert counts["step-done"] == current - 1
    assert counts["step-todo"] == 7 - current


def test_downloads_card_one_button_per_file():
    at = AppTest.from_function(downloads_script, default_timeout=TIMEOUT).run()
    assert not at.exception
    buttons = at.get("download_button")
    assert len(buttons) == 3
    text = " ".join(b.label for b in buttons).lower()
    for name in ("timetable.xlsx", "seating.xlsx", "run_report.txt"):
        assert name in text or name.split(".")[0] in text


# ---------------------------------------------------------------------------
# Pages load
# ---------------------------------------------------------------------------

def test_home_page_content():
    at = new_app()
    assert not at.exception, [e.value for e in at.exception]
    text = page_text(at)
    assert "smart exam planner" in text
    assert "how it works" in text
    assert find_button(at, "Load sample data") is not None
    assert "timetable scheduler" in text and "seating arrangement" in text
    entries = [b for b in all_buttons(at) if b.label.strip() != "Load sample data"]
    entries += list(at.get("page_link"))
    labels = " ".join(e.label.lower() for e in entries)
    assert "timetable scheduler" in labels and "seating arrangement" in labels


@pytest.mark.parametrize("page,steps_name", [(TT_PAGE, "TIMETABLE_STEPS"),
                                              (SE_PAGE, "SEATING_STEPS")])
def test_tool_page_shows_guide_and_stepper(page, steps_name):
    from core import user_guide
    steps = getattr(user_guide, steps_name)
    assert len(steps) == 7
    at = new_app(page)
    assert not at.exception, [e.value for e in at.exception]
    text = page_text(at)
    assert step_title(steps, 0).lower() in text
    assert "what does this mean?" in [e.label.strip().lower() for e in at.expander]
    assert "step 1 of 7" in text
    counts = step_class_counts(at)
    assert counts["step-current"] == 1 and counts["step-todo"] == 6 and counts["step-done"] == 0


@pytest.mark.parametrize("page", [TT_PAGE, SE_PAGE])
def test_next_disabled_and_back_hidden_on_step_one(page):
    at = new_app(page)
    nxt = find_button(at, "Next")
    assert nxt is not None and nxt.disabled
    assert find_button(at, "Back") is None


@pytest.mark.parametrize("page", [None, TT_PAGE, SE_PAGE, GUIDE_PAGE])
def test_sidebar_glossary_on_every_page(page):
    at = new_app(page)
    assert not at.exception, [e.value for e in at.exception]
    labels = " ".join(e.label.lower() for e in at.sidebar.expander)
    assert "glossary" in labels or "help" in labels


def test_user_guide_page_renders():
    from core import user_guide
    at = new_app(GUIDE_PAGE)
    assert not at.exception, [e.value for e in at.exception]
    text = page_text(at)
    assert step_title(user_guide.TIMETABLE_STEPS, 0).lower() in text
    assert step_title(user_guide.SEATING_STEPS, 0).lower() in text


# ---------------------------------------------------------------------------
# Load sample data runs both tools end to end
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def sample_run():
    """Home -> Load sample data -> timetable page -> generate (MRV + FC) -> step 7."""
    at = new_app()
    button = find_button(at, "Load sample data")
    assert button is not None
    button.click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["sample_loaded"] is True
    at.switch_page(TT_PAGE)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_sample_data_timetable_end_to_end(sample_run):
    at = sample_run
    assert at.session_state["tt_step"] == 1
    next_button = find_button(at, "Next")
    assert next_button is not None and not next_button.disabled  # sample data is valid
    click_next_until(at, "tt_step", 6)
    choose_mrv(at, "tt_method")
    set_time_limit(at, "tt_time_limit", 10)
    generate = find_button(at, "Generate", exact=False)
    assert generate is not None
    generate.click().run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    result = at.session_state["tt_result"]
    assert result.outcome == "verified" and result.violations == []
    if at.session_state["tt_step"] != 7:
        at.run()
    assert at.session_state["tt_step"] == 7
    labels = " ".join(download_labels(at)).lower()
    assert "timetable.xlsx" in labels
    assert "run_report.txt" in labels
    assert find_button(at, "Next") is None  # hidden on the last step
    assert find_button(at, "Back") is not None


def test_sample_data_seating_end_to_end(sample_run):
    at = sample_run  # continues from the verified timetable (module fixture, runs after)
    assert at.session_state["tt_result"].outcome == "verified"
    at.switch_page(SE_PAGE)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["se_step"] == 1
    click_next_until(at, "se_step", 6)
    choose_mrv(at, "se_method")
    set_time_limit(at, "se_time_limit", 10)
    generate = find_button(at, "Generate", exact=False)
    assert generate is not None
    generate.click().run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    result = at.session_state["se_result"]
    assert result.outcome == "verified" and result.violations == []
    if at.session_state["se_step"] != 7:
        at.run()
    assert at.session_state["se_step"] == 7
    labels = " ".join(download_labels(at)).lower()
    assert "seating.xlsx" in labels
    assert "run_report.txt" in labels


# ---------------------------------------------------------------------------
# Timetable page: Next after Submit, clashing step 7, failed run
# ---------------------------------------------------------------------------

from datetime import time as _time  # noqa: E402


def form_submit(at, label):
    for button in at.get("form_submit_button"):
        if button.label.strip() == label:
            return button
    raise AssertionError("no form button " + label)


def times_page():
    """Timetable page at step 2 with fresh state."""
    at = new_app(TT_PAGE)
    at.session_state["tt_step"] = 2
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def test_next_enabled_after_valid_times_submit():
    at = times_page()
    assert find_button(at, "Next").disabled
    form_submit(at, "Save times").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert not find_button(at, "Next").disabled


def test_next_stays_disabled_after_end_before_start():
    at = times_page()
    start = [w for w in at.get("time_input") if w.label == "Day starts"][0]
    end = [w for w in at.get("time_input") if w.label == "Day ends"][0]
    start.set_value(_time(15, 0))
    end.set_value(_time(10, 0))
    form_submit(at, "Save times").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert find_button(at, "Next").disabled


def sample_timetable_page():
    """Sample data loaded and the timetable page open at step 1 with a verified run."""
    at = new_app()
    find_button(at, "Load sample data").click().run()
    at.switch_page(TT_PAGE)
    at.run()
    click_next_until(at, "tt_step", 6)
    choose_mrv(at, "tt_method")
    set_time_limit(at, "tt_time_limit", 10)
    find_button(at, "Generate", exact=False).click().run(timeout=TIMEOUT)
    assert at.session_state["tt_result"].outcome == "verified"
    return at


def test_step7_with_clashes_has_report_but_no_timetable_xlsx():
    import dataclasses
    at = sample_timetable_page()
    timetable = [dataclasses.replace(e) for e in at.session_state["tt_timetable"]]
    # put the first two exams on the same date and start so some rule must break
    first = timetable[0]
    for other in timetable[1:]:
        other.date, other.start, other.end = first.date, first.start, first.end
        other.session_index = first.session_index
    at.session_state["tt_timetable"] = timetable
    at.session_state["tt_step"] = 7
    at.run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["tt_clashes"], "the injected timetable should have clashes"
    labels = " ".join(download_labels(at)).lower()
    assert "timetable.xlsx" not in labels
    assert "run_report.txt" in labels


def test_failed_run_offers_report_and_no_timetable_xlsx():
    from core.models import SolverResult
    at = sample_timetable_page()
    failed = SolverResult("search_limit", "plain", None,
                          [{"rule": "T4", "session": "", "room": "",
                            "detail": "Time ran out."}], 1.0, {})
    at.session_state["tt_result"] = failed
    at.session_state["tt_timetable"] = None
    at.session_state["tt_step"] = 6
    at.run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    labels = " ".join(download_labels(at)).lower()
    assert "run_report.txt" in labels
    assert "timetable.xlsx" not in labels


# ---------------------------------------------------------------------------
# Regression (F2): no stale scheduler hand-off after the scheduler's inputs change
# ---------------------------------------------------------------------------

def test_changed_scheduler_inputs_clear_the_handoff():
    """F2 (D7, U9): seating offers only the scheduler's CURRENT verified timetable."""
    at = new_app()
    find_button(at, "Load sample data").click().run()
    assert at.session_state["handoff_timetable"]
    at.switch_page(TT_PAGE)
    at.run()
    at.session_state["tt_step"] = 2
    at.run()
    wait = [w for w in at.number_input if w.value == at.session_state["tt_wait"]][0]
    wait.set_value(at.session_state["tt_wait"] + 90)
    form_submit(at, "Save times").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["handoff_timetable"] is None
    assert at.session_state["handoff_inputs"] is None

    at.switch_page(SE_PAGE)
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["se_timetable"] is None
    assert not at.session_state["se_valid"][1]
    for radio in at.radio:
        assert not any("scheduler" in str(option).lower() for option in radio.options)


def test_unverified_step7_clears_the_handoff():
    """F2: a timetable with clashes in step 7 is not handed to seating."""
    import dataclasses
    at = sample_timetable_page()
    assert at.session_state["handoff_timetable"] is at.session_state["tt_timetable"]
    timetable = [dataclasses.replace(e) for e in at.session_state["tt_timetable"]]
    first = timetable[0]
    for other in timetable[1:]:
        other.date, other.start, other.end = first.date, first.start, first.end
        other.session_index = first.session_index
    at.session_state["tt_timetable"] = timetable
    at.run(timeout=TIMEOUT)
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["tt_clashes"]
    assert at.session_state["handoff_timetable"] is None


def test_seating_step5_with_empty_timetable_does_not_crash():
    """F4 (U8): with no exams to seat, step 5 shows a hint instead of raising."""
    at = new_app()
    find_button(at, "Load sample data").click().run()
    at.switch_page(SE_PAGE)
    at.run()
    at.session_state["se_timetable"] = []
    at.session_state["se_source"] = "upload"
    at.session_state["se_step"] = 5
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    assert not at.session_state["se_valid"][5]


def test_changed_alpha_beta_reset_the_generated_timetable():
    """F5 (T6, D17, U9): a timetable optimised for old weights is not kept."""
    at = sample_timetable_page()
    at.session_state["tt_step"] = 2
    at.run()
    alpha = [w for w in at.number_input if w.label == "Penalty per exam day"][0]
    alpha.set_value(float(at.session_state["tt_alpha"]) + 2.0)
    form_submit(at, "Save times").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["tt_result"] is None
    assert not at.session_state["tt_valid"][6]
    assert at.session_state["handoff_timetable"] is None


def test_saving_unchanged_times_keeps_the_generated_timetable():
    """F5: pressing Save times without changing anything keeps the result."""
    at = sample_timetable_page()
    result = at.session_state["tt_result"]
    at.session_state["tt_step"] = 2
    at.run()
    form_submit(at, "Save times").click().run()
    assert not at.exception, [e.value for e in at.exception]
    assert at.session_state["tt_result"] is result
