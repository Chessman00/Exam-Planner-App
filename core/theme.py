"""Look and feel of Smart Exam Planner (U1-U3, U5, U6): palette, CSS and shared components.

All custom CSS lives in CSS below. Pages call inject_css() once, render_sidebar() once and
then use the small components in this file, so both tools look and behave the same.
"""

import html

import pandas as pd
import streamlit as st

from core import user_guide
from core.validate_input import INVALID_INPUT_MESSAGE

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
