"""Run History page: job metadata table, filters, ?run= restore links, and resubmit.

Metadata only — no student names, roll numbers, or raw payloads are displayed here.
Output files are accessible only through the run's own tool page ``?run=<run_id>`` link.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from cloud import jobs
from ui_components import (
    empty_state_card,
    ensure_services,
    inject_css,
    render_sidebar,
    render_status_bar,
)


def init_state() -> None:
    """Initialize Run History page session_state keys once."""
    st.session_state.setdefault("rh_tool_filter", "All")
    st.session_state.setdefault("rh_status_filter", "All")


st.set_page_config(
    page_title="Smart Exam Planner — Run History",
    page_icon=":material/history:",
    layout="wide",
)
init_state()
svc = ensure_services()
inject_css()
render_sidebar("Run History")
render_status_bar()

st.title("Run History")
st.write("Metadata for every queued run. Files are accessible only via each run's own `?run=<run_id>` view.")

f1, f2 = st.columns(2)
tool_filter = f1.selectbox("Tool", ["All", "timetable", "seating"], key="rh_tool_filter")
status_filter = f2.selectbox(
    "Status", ["All", "pending", "running", "done", "failed"], key="rh_status_filter"
)

rows = jobs.list_run_history(
    limit=100,
    tool=None if tool_filter == "All" else tool_filter,
    status=None if status_filter == "All" else status_filter,
    services=svc,
)

if not rows:
    empty_state_card("No runs match these filters yet. Submit a job from Timetable Scheduler or Seating Arrangement.")
else:
    table_rows = []
    for r in rows:
        viol = r.get("violations") or {}
        dl_label = "DEAD-LETTER" if r.get("dead_letter") else "—"
        table_rows.append(
            {
                "Run ID": r["run_id"],
                "Tool": r["tool"],
                "Method": r["method"],
                "Status": r["status"],
                "Outcome": r.get("outcome") or "—",
                "Dead-letter": dl_label,
                "Attempts": int(r.get("attempts") or 0),
                "Duration (s)": (
                    round(float(r["duration_seconds"]), 2)
                    if r.get("duration_seconds") is not None
                    else None
                ),
                "Violations": int(viol.get("count", 0)) if isinstance(viol, dict) else 0,
                "Seed": int(r.get("seed", 42)),
                "Created": str(r.get("created_at", ""))[:19].replace("T", " "),
            }
        )
    st.dataframe(pd.DataFrame(table_rows), hide_index=True, width="stretch")

    st.subheader("Open or resubmit a run")
    run_ids = [r["run_id"] for r in rows]
    picked_id = st.selectbox("Select run ID", run_ids, key="rh_selected_run")
    picked = next(r for r in rows if r["run_id"] == picked_id)

    c1, c2 = st.columns(2)
    target_page = (
        "pages/1_Timetable_Scheduler.py"
        if picked["tool"] == "timetable"
        else "pages/2_Seating_Arrangement.py"
    )
    if c1.button("Open this run", type="primary", width="stretch"):
        st.query_params["run"] = picked_id
        st.switch_page(target_page)

    if picked.get("dead_letter") or picked.get("status") == "failed":
        if c2.button("Resubmit as new run", width="stretch"):
            try:
                new_id = jobs.resubmit_job(picked_id, services=svc)
                st.success(f"Resubmitted as new run `{new_id}`.")
                st.rerun()
            except Exception as exc:
                st.error(f"Could not resubmit run: {exc}")
    else:
        st.caption("Dead-lettered or failed runs can be resubmitted as a new run ID (no automatic requeue).")
