"""Smart Exam Planner: home page (G1, U1).

st.session_state keys used or written on this page
--------------------------------------------------
sample_loaded      bool, True after "Load sample data" was pressed.
handoff_timetable  list[TimetableEntry] | None, the scheduler's clash-free timetable for Seating.
handoff_inputs     ExamInputs | None, the inputs that timetable was made from.
tt_* and se_*      all keys of both tool pages are preloaded by load_sample_into_state()
                   (see pages/1_Timetable_Scheduler.py and pages/2_Seating_Arrangement.py).
"""

import streamlit as st

from core import user_guide
from core.theme import inject_css, render_header, render_sidebar
from core.ui_helpers import load_sample_into_state

st.set_page_config(page_title="Smart Exam Planner", page_icon=":material/event_available:",
                   layout="wide")
inject_css()
render_sidebar("Home")

render_header(user_guide.APP_NAME, user_guide.TAGLINE)

left, right = st.columns(2)
with left:
    with st.container(border=True):
        st.markdown('<div class="tool-card timetable"><div class="icon">&#128197;</div>'
                    "<h3>Timetable Scheduler</h3>"
                    "<p>Place every course in one session, keep each student's load fair and "
                    "fix clashes before they happen.</p></div>", unsafe_allow_html=True)
        st.page_link("pages/1_Timetable_Scheduler.py", label="Timetable Scheduler",
                     icon=":material/arrow_forward:", width="stretch")
with right:
    with st.container(border=True):
        st.markdown('<div class="tool-card seating"><div class="icon">&#129681;</div>'
                    "<h3>Seating Arrangement</h3>"
                    "<p>Seat every student for every session, with empty rows, A-Z order and "
                    "accessible seats first.</p></div>", unsafe_allow_html=True)
        st.page_link("pages/2_Seating_Arrangement.py", label="Seating Arrangement",
                     icon=":material/arrow_forward:", width="stretch")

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
    st.markdown("**Try it without any files**")
    st.caption("Loads a demo of 60 students, 6 courses and 3 rooms into both tools.")
    if st.button("Load sample data", type="primary",
                 help="Fills both tools with a ready demo so you can try every step."):
        with st.spinner("Loading the demo and preparing a timetable for the seating tool…"):
            load_sample_into_state()
        st.success("Sample data loaded into both tools.")
        link_left, link_right = st.columns(2)
        link_left.page_link("pages/1_Timetable_Scheduler.py", label="Open Timetable Scheduler")
        link_right.page_link("pages/2_Seating_Arrangement.py", label="Open Seating Arrangement")
    elif st.session_state.get("sample_loaded"):
        st.success("Sample data is loaded in both tools.")
        link_left, link_right = st.columns(2)
        link_left.page_link("pages/1_Timetable_Scheduler.py", label="Open Timetable Scheduler")
        link_right.page_link("pages/2_Seating_Arrangement.py", label="Open Seating Arrangement")
