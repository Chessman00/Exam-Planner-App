"""Smart Exam Planner: Home page.

st.session_state keys initialized or written on this page
---------------------------------------------------------
sample_loaded      bool, True after sample data is loaded into both tools.
handoff_timetable  list[TimetableEntry] | None, verified timetable shared with Seating.
handoff_inputs     ExamInputs | None, validated inputs matching handoff_timetable.
tt_* and se_*      populated by ui_components.load_sample_into_state().
"""

from __future__ import annotations

import html

import streamlit as st

from core import user_guide
from ui_components import (
    confirm_load_sample_dialog,
    ensure_services,
    inject_css,
    load_sample_into_state,
    render_header,
    render_sidebar,
    render_status_bar,
)


def init_state() -> None:
    """Initialize home-page session_state keys once."""
    st.session_state.setdefault("sample_loaded", False)
    st.session_state.setdefault("handoff_timetable", None)
    st.session_state.setdefault("handoff_inputs", None)


st.set_page_config(
    page_title="Smart Exam Planner",
    page_icon=":material/event_available:",
    layout="wide",
)
init_state()
ensure_services()
inject_css()
render_sidebar("Home")
render_status_bar()
render_header(user_guide.APP_NAME, user_guide.TAGLINE)

# Two large tool cards with hover lift
left, right = st.columns(2)
for column, key, page in (
    (left, "timetable", "pages/1_Timetable_Scheduler.py"),
    (right, "seating", "pages/2_Seating_Arrangement.py"),
):
    icon, title, text = user_guide.HOME_TOOL_CARDS[key]
    with column:
        st.markdown(
            f'<div class="sep-tool-card">'
            f'<div style="font-size:2rem;" aria-hidden="true">{icon}</div>'
            f'<h3>{html.escape(title)}</h3>'
            f'<p>{html.escape(text)}</p>'
            f'</div>',
            unsafe_allow_html=True,
        )
        st.page_link(page, label=title, icon=":material/arrow_forward:", width="stretch")

# 3-step "How it works" strip
st.subheader("How it works")
strip_items = "".join(
    f'<div class="sep-how-item">'
    f'<div class="sep-how-num">{idx}</div>'
    f'<div><strong>{html.escape(title)}</strong></div>'
    f'<div style="color:var(--sep-muted);font-size:0.9rem;margin-top:4px;">{html.escape(desc)}</div>'
    f'</div>'
    for idx, (title, desc) in enumerate(user_guide.HOW_IT_WORKS_STEPS, start=1)
)
st.markdown(f'<div class="sep-how-strip">{strip_items}</div>', unsafe_allow_html=True)

# 3-line Quick start
st.subheader("Quick start")
for line in user_guide.QUICK_START:
    st.write(line)

# Sample data card (confirmation dialog when data is already loaded)
with st.container(border=True):
    st.markdown(f"**{user_guide.HOME_SAMPLE_TITLE}**")
    st.caption(user_guide.HOME_SAMPLE_CAPTION)
    if st.button("Load sample data", type="primary", help=user_guide.HOME_SAMPLE_HELP):
        if st.session_state.get("sample_loaded") or st.session_state.get("tt_inputs") is not None:
            confirm_load_sample_dialog(load_sample_into_state)
        else:
            with st.spinner(user_guide.HOME_SAMPLE_SPINNER):
                load_sample_into_state()
            st.success(user_guide.HOME_SAMPLE_DONE)
            st.rerun()
    if st.session_state.get("sample_loaded"):
        st.success(user_guide.HOME_SAMPLE_ALREADY)
        l_col, r_col = st.columns(2)
        l_col.page_link("pages/1_Timetable_Scheduler.py", label="Open Timetable Scheduler")
        r_col.page_link("pages/2_Seating_Arrangement.py", label="Open Seating Arrangement")
