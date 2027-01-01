"""All guide, help, and glossary text for Smart Exam Planner.

Pure constants and string builders only: NO ``streamlit``, NO ``cloud``, NO I/O.
``USER_MANUAL.md`` is generated directly from this module via
``render_user_manual_markdown()`` so the app and repo manual never drift.
"""

from __future__ import annotations

APP_NAME = "Smart Exam Planner"
TAGLINE = "Plan clash-free exam timetables and seat every student, with every plan checked before you see it."

HOW_IT_WORKS = {
    "Timetable Scheduler": (
        "Choose exam dates, daily hours, waiting period, courses, students, and campus rooms. "
        "The solver assigns every course to one session so no student sits too many exams in a day "
        "and every session fits the available seats. You can also upload an existing timetable to "
        "inspect clashes and pick valid slots."
    ),
    "Seating Arrangement": (
        "Start from the scheduler's verified timetable or upload one, add campus and student files, "
        "and seat every session in one run with empty-row gaps, A-Z student order, and reserved "
        "accessible ground-floor seating. Nothing is released unless every session verifies."
    ),
}

HOW_IT_WORKS_STEPS = [
    ("1. Add your exam files or try the demo", "Download ready-made spreadsheet templates or click Load sample data to explore right away."),
    ("2. Build & check automatically", "Press Generate and the planner picks the best method for your data and verifies every rule."),
    ("3. Edit by day & download", "Adjust any day directly in the tables if needed, then download verified Excel and visual PDF reports (timetable CSV is also available via the API)."),
]

QUICK_START = [
    "1. Click Load sample data to try both tools immediately, or follow the 7 guided steps with your own spreadsheet (CSV) files.",
    "2. Complete each step and click its main save button; a green confirmation unlocks Next.",
    "3. On step 7 review or edit the verified schedule and download your Excel and PDF files (timetable CSV is also available via the API).",
]

SEATING_EXCEL_SHEETS = (
    "seating.xlsx contains three kinds of sheet in order: "
    "(1) 'Room schedule' — one row per (session, room, course) showing rooms and rows used; "
    "(2) 'Student seats' — one row per (student, exam) sorted naturally by roll number with frozen header and filter (no accessibility data); "
    "(3) One sheet per used room — FRONT label, colour-coded seat grid with legend, blocked seats marked X, and a seat list."
)

# ---------------------------------------------------------------------------
# Glossary (includes cloud follow-up concepts clearly marked)
# ---------------------------------------------------------------------------

GLOSSARY = {
    "Session": "A fixed time slot on one exam day. Session k starts at day start + k × (longest exam + waiting period).",
    "Waiting period": "Minutes between two consecutive sessions for invigilators to clear and reset rooms.",
    "Clash": "A timetable rule break. The planner lists the exam, rule, and every valid slot; you pick a slot or skip it.",
    "Flagged student": "A student who needs floor 0 of a building with a ramp and medical assistance. Used internally, never exported.",
    "Empty-row gap": "Number of unoccupied rows between consecutive occupied rows in a room (0–5; web UI default 0 for row-alternating seating, 1 for column-alternating seating, solver default 1).",
    "Seating arrangement": "Choose whether multiple courses in one room alternate by rows (Row 1: A, Row 2: B) or by columns (Col 1: A, Col 2: B).",
    "Verified plan": "A plan rechecked from cleaned inputs by an independent verifier with zero violations.",
    "Queue": "Waiting list of Generate jobs stored locally in SQLite so the worker processes them in order without freezing the UI.",
    "Worker": "Single local background thread that claims queued jobs, heartbeats while solving, verifies results, and saves outputs.",
    "Autoscaling": "Conceptual (cloud follow-up): automatically adjusting the number of workers based on queue length.",
    "Presigned URL": "Conceptual (cloud follow-up): a temporary signed link allowing secure download of one run's files from object storage.",
    "Local mode": "Offline laptop mode (MODE=local) using SQLite, local filesystem storage, and one background worker thread.",
    "T1": "T1 Sessions: session times are floor((end - start + w) / (L + w)) and every exam ends by daily end.",
    "T2": "T2 One slot per course: every course has exactly one (date, session) from the chosen exam dates.",
    "T3": "T3 Student load: at most 2 exams per day per student, with at least one full session gap between them.",
    "T4": "T4 Capacity: session enrolment fits usable seats and flagged students fit eligible accessible ground-floor seats.",
    "T5": "T5 Soft goal: minimize alpha × exam days + beta × affected students (same-day or consecutive days). Never overrides T1–T4.",
    "T6": "T6 Clash handling: show the broken rule and all valid slots; never change exams silently.",
    "T7": "T7 Send to Seating: a verified timetable can be sent straight to Seating Arrangement with data preloaded.",
    "S1": "S1 Overlapping windows: exams on the same date whose [start, end) windows overlap form one session.",
    "S2": "S2 One seat each: every registered student gets one usable unblocked seat per exam; no seat shared.",
    "S3": "S3 Room courses & rotation: 1..max_courses_per_room per room, one course per row (or per column when alternating by columns), alternating cleanly.",
    "S4": "S4 Row/column gap: exact spacing along the alternating axis (skipping fully blocked lines) and minimum spacing on the opposite axis.",
    "S5": "S5 Name order: flagged first, then A–Z by name (ties by roll_no), filling row-by-row or column-by-column.",
    "S6": "S6 Accessibility: flagged students sit only on floor 0 of buildings with ramp AND medical assistance.",
    "S7": "S7 All or nothing: all sessions are solved together; nothing is released unless every session verifies.",
}

RULE_CODES = ["T1", "T2", "T3", "T4", "T5", "T6", "T7", "S1", "S2", "S3", "S4", "S5", "S6", "S7"]

# ---------------------------------------------------------------------------
# 7-step guides for both tools
# ---------------------------------------------------------------------------

TIMETABLE_STEPS = [
    {
        "title": "Exam dates",
        "short": "Dates",
        "explain": "Choose one or more distinct exam dates for the schedule.",
        "meaning": "Exams can only be placed on your chosen dates. Past dates are allowed with a warning relative to the configured timezone.",
    },
    {
        "title": "Daily start, end and waiting period",
        "short": "Times",
        "explain": "Set when exams start and end each day, plus the break between sessions.",
        "meaning": "The longest exam sets the session length, and the waiting period (0–120 minutes) leaves time between sessions for room changeover. Optional scheduling preferences are available under Advanced.",
    },
    {
        "title": "Courses and durations",
        "short": "Courses",
        "explain": "List every course code, optional section and teacher, and its exam duration in minutes.",
        "meaning": "Edit the table or upload courses.csv. Each course_code stays unique per row. The longest course duration determines how many sessions fit inside each day.",
    },
    {
        "title": "Students, attendance and campus",
        "short": "Data",
        "explain": "Upload students, attendance files, buildings, rooms, and optional blocked seats.",
        "meaning": "Formatting issues are shown in a Formatting fixes card and never applied until you click Apply fixes.",
    },
    {
        "title": "Settings and readiness check",
        "short": "Readiness",
        "explain": "Configure seating gap and room sharing, then review capacity and clash checks.",
        "meaning": "Capacity shortfalls appear as informational warnings; only invalid input stops you from proceeding to Generate.",
    },
    {
        "title": "Generate",
        "short": "Generate",
        "explain": "Click Generate and let the planner automatically choose the best method for your schedule.",
        "meaning": "You can also upload your own timetable to check for clashes, or open Advanced options to adjust the solver or time limit.",
    },
    {
        "title": "Review, fix clashes and download",
        "short": "Review",
        "explain": "Inspect the calendar grid with venue badges, Exam schedule and Room allocation tabs, fix any clashes, and download verified files.",
        "meaning": "Only verified timetables unlock Timetable Schedule Excel (with Section, Teacher, Building, Floor, Room(s)), Timetable Visual PDF (with Section and venue), and Send to Seating.",
    },
]

SEATING_STEPS = [
    {
        "title": "Timetable",
        "short": "Timetable",
        "explain": "Reuse the scheduler's verified timetable or upload a timetable CSV/XLSX.",
        "meaning": "Data sent from Timetable Scheduler appears completed automatically. Overlapping exams on the same date share a session.",
    },
    {
        "title": "Campus",
        "short": "Campus",
        "explain": "Upload buildings, rooms, and optional blocked seats (or reuse loaded data).",
        "meaning": "Floor 0 buildings with both ramp and medical assistance provide eligible accessible seats.",
    },
    {
        "title": "Students and attendance",
        "short": "Students",
        "explain": "Upload students.csv and one attendance_<course>.csv per course.",
        "meaning": "Roll numbers are read as text and sorted naturally (A2 < A10). Formatting fixes require your approval before use.",
    },
    {
        "title": "Settings",
        "short": "Settings",
        "explain": "Choose how many empty rows stay between students and how many courses may share one room.",
        "meaning": "Leaving 1 empty row helps prevent copying and gives invigilators space to walk. Solver and timing options are tucked under Advanced.",
    },
    {
        "title": "Readiness check",
        "short": "Readiness",
        "explain": "Inspect sessions, total capacity, accessible seats, and potential clashes.",
        "meaning": "Red errors mean invalid input. Amber warnings highlight tight capacity before generating.",
    },
    {
        "title": "Generate all sessions",
        "short": "Generate",
        "explain": "Submit one queued job to solve and verify every session together.",
        "meaning": "Nothing is released unless every session passes independent verification (V1–V11).",
    },
    {
        "title": "Review verification and download",
        "short": "Review",
        "explain": "Browse room seat maps and day-broken Room schedule / editable Student seats tables, then download verified files.",
        "meaning": "Only verified runs offer room_schedule_YYYY-MM-DD.xlsx, seating_YYYY-MM-DD.xlsx, and seating_YYYY-MM-DD.pdf. Failed or unverified runs show the reason and no download.",
    },
]

# ---------------------------------------------------------------------------
# Widget help tuples: (tooltip, example)
# ---------------------------------------------------------------------------

HELP = {
    "start_date": ("First day on which an exam may be held.", "Example: 2027-01-11"),
    "end_date": ("Last day on which an exam may be held.", "Example: 2027-01-14"),
    "weekends": ("Tick to include Saturdays and Sundays in the date list.", "Example: unticked skips weekends"),
    "day_start": ("Time the first session starts each day.", "Example: 09:00"),
    "day_end": ("Time by which every exam must finish.", "Example: 17:00"),
    "wait": ("Break in minutes between consecutive sessions (0–120).", "Example: 15"),
    "alpha": (
        "Higher levels try harder to finish all exams in fewer days (0–5 whole levels). Set to 0 if exam week length does not matter.",
        "Range: 0 to 5 levels · Default: 1 (higher = fewer exam days)",
    ),
    "beta": (
        "Controls rest days between a student's exams (0–3 days in 0.5-day increments). Higher values spread exams further apart.",
        "Range: 0 to 3 days (step 0.5) · Default: 1.0",
    ),
    "courses_table": ("One unique course_code per row with optional section, teacher_name, and duration (1–600 min).", "Example: C001, BSCS-A, Dr. Nadia Khan, 120"),
    "courses_file": ("Optional courses.csv upload replacing the table.", "Example: courses.csv"),
    "students_file": ("students.csv: roll_no, name, requires_accessible_ground_floor.", "Example: A01, Asha Rao, false"),
    "attendance_files": ("One CSV per course named attendance_<course_code>.csv.", "Example: attendance_CS101.csv"),
    "buildings_file": ("buildings.csv: building_id, name, floors, medical_assistance, ramp.", "Example: B1, Main, 3, true, true"),
    "rooms_file": ("rooms.csv: building_id, room_id, floor, rows, columns.", "Example: B1, R101, 0, 6, 8"),
    "blocked_file": ("Optional blocked.csv: building_id, room_id, row, column.", "Example: B1, R101, 2, 3"),
    "mode": ("Generate a new timetable or check an uploaded timetable.", "Example: Check my own timetable"),
    "method": ("Explicitly pick one of the three CSP methods.", "Example: MRV + forward checking"),
    "time_limit": ("Maximum solver runtime in seconds (5–600).", "Example: 60"),
    "seed": ("Random seed for reproducible GA runs.", "Example: 42"),
    "timetable_file": ("timetable.csv (course_code, date, start_time) or timetable.xlsx.", "Example: timetable.csv"),
    "gap": ("Empty rows between consecutive occupied rows (0–5; web UI default 0 for alternate-by-rows, 1 for alternate-by-columns, solver default 1).", "Example: 0 or 1"),
    "seating_layout": ("How multiple courses share a room: alternate by rows (R1: A, R2: B) or alternate by columns (C1: A, C2: B).", "Default: Alternate by rows"),
    "max_courses_per_room": ("Maximum courses sharing one room in a session (1–4).", "Example: 2"),
    "source": ("Reuse the scheduler's timetable or upload one.", "Example: Use timetable from Timetable Scheduler"),
    "clash_choice": ("Pick a valid slot or skip this exam.", "Example: 2027-01-12, session 2"),
    "seat_day": ("Choose the session/day to preview on the seat map.", "Example: 2027-01-12"),
}

EMPTY_STATE_HINT = "Nothing is loaded yet. Upload files for this step or press Load sample data to explore the demo."
LOOKS_GOOD = "Looks good."

OUTCOME_HELP = {
    "verified": "A plan was found and independently verified with zero violations.",
    "success": "A plan was found and independently verified with zero violations.",
    "invalid_input": "No plan can be generated. Fix the CSV errors below and upload the corrected files.",
    "proven_infeasible": "The search exhausted all possibilities and proved no valid plan exists. Add dates, rooms, or relax settings.",
    "infeasible": "The search exhausted all possibilities and proved no valid plan exists. Add dates, rooms, or relax settings.",
    "search_limit": "The time limit expired before a verified plan was found. Try a longer limit or another method.",
    "limit_reached": "The time limit expired before a verified plan was found. Try a longer limit or another method.",
    "failed": "The job failed unexpectedly. Check System Status or Run History and resubmit as a new run.",
}

NOT_VERIFIED_NOTE = "No download is shown because only verified plans are released."
CLASH_HELP = "Pick a valid slot or skip the exam, then press Apply. Every rule (T1–T5) is rechecked immediately."
NO_VALID_SLOT = "No valid slot fits this exam with the other exams fixed. You can skip it."
SKIP_OPTION = "Skip this exam"
BADGE_HELP = "Error badge: hard rule break. Warning badge: soft cost or tight spot. Info badge: informational note."

SAMPLE_BUTTON_HELP = "Loads the demo dataset into both tools."
SAMPLE_SPINNER = "Loading sample data…"
HOME_SAMPLE_TITLE = "Try it with sample data"
HOME_SAMPLE_CAPTION = "Loads a ready-made campus, courses, students, and attendance into both tools."
HOME_SAMPLE_HELP = "Fills both tools with sample data so you can step through immediately."
HOME_SAMPLE_SPINNER = "Loading sample data into both tools…"
HOME_SAMPLE_DONE = "Sample data loaded into both tools."
HOME_SAMPLE_ALREADY = "Sample data is already loaded."
HOME_TOOL_CARDS = {
    "timetable": (
        "",
        "Timetable Scheduler",
        "Pick exam dates, courses, and rooms to build a clash-free timetable and adjust days interactively.",
    ),
    "seating": (
        "",
        "Seating Arrangement",
        "Assign every student a numbered seat with empty-row spacing, visual room maps, and ground-floor access.",
    ),
}

MSG = {
    "fix_red": "Invalid inputs must be fixed before generating.",
    "ready_timetable": "Ready to queue a Timetable Scheduler job.",
    "ready_seating": "Ready to queue a Seating Arrangement job.",
    "no_new_files": "No new files uploaded; keeping current data.",
    "no_new_campus": "No new campus files uploaded; keeping current campus.",
    "no_new_people": "No new student files uploaded; keeping current students and attendance.",
    "file_missing": "The file is missing.",
    "upload_file_fix": "Upload %s.",
    "tt_last_before_first": "Last date cannot be before first date.",
    "tt_no_weekday": "No weekday falls in this range. Include weekends or widen the range.",
    "tt_dates_ok": "%d exam date(s) selected.",
    "tt_day_before_start": "Daily end time must be after daily start time.",
    "tt_times_ok": "Day window %s–%s, waiting period %d min.",
    "tt_day_too_short": "Daily window is too short for the longest exam.",
    "tt_session_preview": "**Session preview**: longest exam %d min, waiting period %d min, %d session(s)/day.",
    "tt_courses_ok": "%d course(s) saved.",
    "tt_students_ok": "%d students, %d courses, %d rooms loaded.",
    "tt_templates": "**Templates**: download exact CSV headers for each upload.",
    "tt_upload_first": "Upload a timetable file first, or choose 'Generate a new timetable'.",
    "tt_upload_clashes": "Uploaded timetable has %d clash(es). Fix them below.",
    "tt_what_happened": "Method: %s · Time: %.2f s · Outcome: %s · Worker: %s.",
    "tt_what_counts": "Clashes found: %d · Clashes fixed: %d · Exams skipped: %d.",
    "tt_not_verified_outcome": "not verified (%d clash(es) remain)",
    "tt_not_verified_help": "Fix all clashes below so the plan passes verification and unlocks downloads.",
    "tt_heading": "Verified timetable",
    "tt_heading_unverified": "Timetable — not verified (%d clash(es))",
    "tt_skipped": "Skipped exams (not included in downloads): ",
    "tt_clashes_heading": "Clashes to fix",
    "tt_verifier_breaks": "Independent verification found violations; downloads are disabled.",
    "tt_all_good": "Verified: zero violations found.",
    "tt_xlsx_later": "Downloads appear only after the timetable verifies with zero clashes.",
    "tt_continue": "Send to Seating",
    "tt_check_method": "Check of uploaded timetable",
    "tt_failed_card": "Run did not verify. No downloads are offered; details are saved in Run History.",
    "se_upload_first": "Upload a timetable file first.",
    "se_timetable_ok": "%d exam(s) across %d session(s) loaded.",
    "se_campus_ok": "%d building(s) and %d room(s) loaded.",
    "se_students_ok": "%d student(s) loaded.",
    "se_need_files": "Attendance files expected: ",
    "se_settings_ok": "Gap %d · Max courses/room %d · %s · %d s.",
    "se_verified": "Verified: all %d session(s) passed independent checks.",
    "se_what_happened": "%d student(s) seated across %d session(s) · Clashes found: 0 · Clashes fixed: 0.",
    "se_by_day": "Room seat map & schedules",
    "se_failed_card": "Run did not verify. No download is offered; details are saved in Run History.",
    "se_upload_overlap": "Uploaded timetable has overlapping student exams or rule violations.",
}


def render_user_manual_markdown() -> str:
    """Build USER_MANUAL.md content deterministically from this module."""
    lines: list[str] = [
        f"# {APP_NAME} — User Manual",
        "",
        TAGLINE,
        "",
        "## Quick start",
        "",
        *QUICK_START,
        "",
        "## How it works",
        "",
    ]
    for tool_name, desc in HOW_IT_WORKS.items():
        lines.extend([f"### {tool_name}", "", desc, ""])

    lines.extend(["## Output Excel sheets (`seating.xlsx`)", "", SEATING_EXCEL_SHEETS, ""])

    for heading, steps in (
        ("Timetable Scheduler — 7 steps", TIMETABLE_STEPS),
        ("Seating Arrangement — 7 steps", SEATING_STEPS),
    ):
        lines.extend([f"## {heading}", ""])
        for idx, info in enumerate(steps, start=1):
            lines.extend([f"{idx}. **{info['title']}** — {info['explain']}", f"   {info['meaning']}"])
        lines.append("")

    lines.extend(["## Outcomes", ""])
    for key in ("success", "invalid_input", "infeasible", "limit_reached", "failed"):
        lines.append(f"- **{key.replace('_', ' ').title()}**: {OUTCOME_HELP[key]}")
    lines.append("")

    lines.extend(["## Glossary", ""])
    for term, desc in GLOSSARY.items():
        lines.append(f"- **{term}**: {desc}")
    lines.append("")
    return "\n".join(lines)
