"""Smart Exam Planner: home page (G1, U1).

st.session_state keys used or written on this page
--------------------------------------------------
sample_loaded      bool, True after "Load sample data" was pressed.
handoff_timetable  list[TimetableEntry] | None, the scheduler's clash-free timetable for Seating.
handoff_inputs     ExamInputs | None, the inputs that timetable was made from.
Widget keys: the "Load sample data" button has no key (it is the only button on this page).
tt_* and se_*      all keys of both tool pages are preloaded by load_sample_into_state()
                   (see pages/1_Timetable_Scheduler.py and pages/2_Seating_Arrangement.py).
"""

import streamlit as st

from core import user_guide
from core.theme import inject_css, render_header, render_sidebar
from core.theme import load_sample_into_state

st.set_page_config(page_title="Smart Exam Planner", page_icon=":material/event_available:",
                   layout="wide")
inject_css()
render_sidebar("Home")

render_header(user_guide.APP_NAME, user_guide.TAGLINE)

left, right = st.columns(2)
for column, key, page in ((left, "timetable", "pages/1_Timetable_Scheduler.py"),
                          (right, "seating", "pages/2_Seating_Arrangement.py")):
    icon, title, text = user_guide.HOME_TOOL_CARDS[key]
    with column:
        with st.container(border=True):
            st.markdown('<div class="tool-card %s"><div class="icon">%s</div><h3>%s</h3><p>%s</p></div>'
                        % (key, icon, title, text), unsafe_allow_html=True)
            st.page_link(page, label=title, icon=":material/arrow_forward:", width="stretch")

st.subheader("How it works")
how_left, how_right = st.columns(2)
tool_names = list(user_guide.HOW_IT_WORKS)
how_left.markdown("**" + tool_names[0] + "**")
how_left.write(user_guide.HOW_IT_WORKS[tool_names[0]])
how_right.markdown("**" + tool_names[1] + "**")
how_right.write(user_guide.HOW_IT_WORKS[tool_names[1]])

st.subheader("Quick start")
for line in user_guide.QUICK_START:
    st.write(line)

with st.container(border=True):
    st.markdown("**" + user_guide.HOME_SAMPLE_TITLE + "**")
    st.caption(user_guide.HOME_SAMPLE_CAPTION)
    if st.button("Load sample data", type="primary",
                 help=user_guide.HOME_SAMPLE_HELP):
        with st.spinner(user_guide.HOME_SAMPLE_SPINNER):
            load_sample_into_state()
        st.success(user_guide.HOME_SAMPLE_DONE)
        link_left, link_right = st.columns(2)
        link_left.page_link("pages/1_Timetable_Scheduler.py", label="Open Timetable Scheduler")
        link_right.page_link("pages/2_Seating_Arrangement.py", label="Open Seating Arrangement")
    elif st.session_state.get("sample_loaded"):
        st.success(user_guide.HOME_SAMPLE_ALREADY)
        link_left, link_right = st.columns(2)
        link_left.page_link("pages/1_Timetable_Scheduler.py", label="Open Timetable Scheduler")
        link_right.page_link("pages/2_Seating_Arrangement.py", label="Open Seating Arrangement")
