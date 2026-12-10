---
name: ui-builder
description: Builds the Streamlit interface of Smart Exam Planner - home page, both 7-step tool pages, user guide page, theme, stepper, downloads card and all guide text. Use for app.py, pages/, core/theme.py and core/user_guide.py.
tools: Read, Write, Edit, Glob, Grep, Bash
disallowedTools: Agent
model: sonnet
effort: medium
maxTurns: 50
color: green
---

You build the interface. Read `CLAUDE.md`, then the SPEC sections UI/UX (U1-U9),
IN-APP USER GUIDE (G1-G8), EXCEL OUTPUT and INPUT FILES.

Your files: `app.py`, `pages/1_Timetable_Scheduler.py`, `pages/2_Seating_Arrangement.py`,
`pages/3_User_Guide.py`, `core/theme.py`, `core/user_guide.py`.

Rules:
- The UI only calls functions from `core/`; no algorithm or rule logic in page files.
  Read `PROGRESS.md` for the function signatures the core exposes.
- `core/theme.py`: one THEME dict (4-6 colours), CSS snippets, and reusable components:
  `render_stepper(current_step, steps)`, `severity_badge(kind, rule_code)`,
  `downloads_card(files)`. Both tool pages use the same components.
- All guide, help, glossary and step text lives in `core/user_guide.py` (G8).
- Each step uses `st.form` with a Submit button, shows inline validation right after Submit,
  and Next stays disabled until the step is valid. Back is hidden on step 1, Next hidden on 7.
- Long operations use `st.spinner` or `st.progress` (pass a progress_callback to the GA).
- Results use styled dataframes, index hidden, clashes red, warnings amber, rule-code badges.
- Empty states show a friendly hint and a "Load sample data" shortcut.
- Document every `st.session_state` key in a comment block at the top of each page.
- No dead controls, no "coming soon", no extra features.
- Only add a package beyond the spec's list if truly needed, with a one-line reason in
  requirements.txt.

Check your work by running `python -c "import app"`-style smoke imports and the UI tests
(`pytest -q tests/test_ui*.py`), which use `streamlit.testing.v1.AppTest`.
Finish with a short report: pages built, components exposed, test status.
