"""User Guide page: printable reference built directly from core/user_guide.py."""

from __future__ import annotations

import streamlit as st

from core import user_guide
from ui_components import (
    ensure_services,
    inject_css,
    render_sidebar,
    render_status_bar,
)


def init_state() -> None:
    """No mutable page state needed for User Guide."""
    return None


st.set_page_config(
    page_title="Smart Exam Planner — User Guide",
    page_icon=":material/menu_book:",
    layout="wide",
)
init_state()
ensure_services()
inject_css()
render_sidebar("User Guide")
render_status_bar()

st.title("User Guide")
st.write("Printable guide matching USER_MANUAL.md. Use your browser's Print command to print.")

st.subheader("Quick start")
for line in user_guide.QUICK_START:
    st.write(line)

st.subheader("How it works")
for tool, text in user_guide.HOW_IT_WORKS.items():
    st.markdown(f"**{tool}**")
    st.write(text)

st.subheader("Seating Excel workbook sheets")
st.info(user_guide.SEATING_EXCEL_SHEETS)


def _show_steps(heading: str, steps: list[dict[str, str]]) -> None:
    st.subheader(heading)
    for number, info in enumerate(steps, start=1):
        st.markdown(f"**Step {number}. {info['title']}**")
        st.write(info["explain"])
        st.caption(info["meaning"])


_show_steps("Timetable Scheduler — 7 steps", user_guide.TIMETABLE_STEPS)
_show_steps("Seating Arrangement — 7 steps", user_guide.SEATING_STEPS)

st.subheader("Outcomes")
for key in ("success", "invalid_input", "infeasible", "limit_reached", "failed"):
    st.markdown(f"**{key.replace('_', ' ').title()}**: {user_guide.OUTCOME_HELP[key]}")

st.subheader("Glossary")
for term, text in user_guide.GLOSSARY.items():
    st.markdown(f"**{term}**: {text}")
st.caption(user_guide.BADGE_HELP)
