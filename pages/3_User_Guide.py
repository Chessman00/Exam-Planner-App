"""User Guide: a printable page that repeats both tools' steps, the quick start and the glossary (G6).

st.session_state keys: none are written here (the page only reads core/user_guide.py).
"""

import streamlit as st

from core import user_guide
from core.theme import inject_css, render_header, render_sidebar

st.set_page_config(page_title="Smart Exam Planner", page_icon=":material/event_available:",
                   layout="wide")
inject_css()
render_sidebar("User Guide")
render_header("User Guide", "Everything you need to finish a run. Use your browser's Print command to print this page.")

st.subheader("Quick start")
for line in user_guide.QUICK_START:
    st.write(line)

st.subheader("How it works")
for tool, text in user_guide.HOW_IT_WORKS.items():
    st.markdown("**" + tool + "**")
    st.write(text)


def show_steps(heading, steps):
    """Print every step with its title, explanation and plain-language meaning."""
    st.subheader(heading)
    for number, info in enumerate(steps, start=1):
        st.markdown("**Step %d. %s**" % (number, info["title"]))
        st.write(info["explain"])
        st.caption(info["meaning"])


show_steps("Timetable Scheduler: the seven steps", user_guide.TIMETABLE_STEPS)
show_steps("Seating Arrangement: the seven steps", user_guide.SEATING_STEPS)

st.subheader("Outcomes")
for outcome, text in user_guide.OUTCOME_HELP.items():
    st.markdown("**" + outcome.replace("_", " ").capitalize() + "**: " + text)

st.subheader("Glossary")
for term, text in user_guide.GLOSSARY.items():
    st.markdown("**" + term + "**: " + text)
st.caption(user_guide.BADGE_HELP)
