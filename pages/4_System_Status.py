"""System Status page: mode, worker health, queue length, counts, success rate, timings."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cloud import jobs
from core import theme
from ui_components import (
    ensure_services,
    inject_css,
    render_sidebar,
    render_status_bar,
)


def init_state() -> None:
    """Initialize System Status page session_state keys once."""
    st.session_state.setdefault("sys_auto_refresh", False)


st.set_page_config(
    page_title="Smart Exam Planner — System Status",
    page_icon=":material/monitoring:",
    layout="wide",
)
init_state()
svc = ensure_services()
inject_css()
render_sidebar("System Status")
st.title("System Status")
st.write("Live health of the local background worker and job queue.")


def _render_metrics() -> None:
    status = render_status_bar()
    health = status["worker_health"]
    counts = status["counts_by_status"]

    kpis = [
        ("Mode", status["mode"]),
        ("Worker health", health["status"]),
        ("Queue length", str(status["queue_length"])),
        ("Total jobs", str(status["total_jobs"])),
        ("Success rate", f"{status['success_rate'] * 100:.1f}%"),
        ("Avg queue wait", f"{status['avg_queue_wait_seconds']:.2f} s"),
        ("Avg solve time", f"{status['avg_solve_seconds']:.2f} s"),
        ("Dead-lettered", str(status["dead_letter_count"])),
    ]
    st.markdown(theme.build_kpi_cards_html(kpis), unsafe_allow_html=True)

    st.subheader("Jobs by status")
    status_df = pd.DataFrame(
        [{"Status": k, "Count": int(v)} for k, v in counts.items()]
    )
    st.dataframe(status_df, hide_index=True, width="stretch")


_render_metrics()
if st.button("Refresh status"):
    st.rerun()
