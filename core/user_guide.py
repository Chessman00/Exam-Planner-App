"""All guide, help and glossary text of Smart Exam Planner (G8).

Every sentence the user reads that is not data lives here, so one file can be edited
to change the wording. No streamlit and no logic: only text.

Step lists: each step is a dict with
    title   - the exact step title from the spec (G3 / G4)
    short   - a 1-2 word label for the stepper
    explain - one sentence under the title
    meaning - the plain-language "What does this mean?" text
"""

APP_NAME = "Smart Exam Planner"
TAGLINE = "Plan clash-free exam timetables and seat every student, with every plan checked before you see it."

HOW_IT_WORKS = {
    "Timetable Scheduler": (
        "Tell the planner your exam dates, daily hours, waiting period, courses, students and "
        "campus rooms. It places every course in one session so that no student has too many "
        "exams in a day, and every session fits the seats. You can let one of three methods "
        "find a timetable, or upload your own and let the planner list every clash with the "
        "slots that would fix it."),
    "Seating Arrangement": (
        "Give the planner a finished timetable (straight from the scheduler or an upload), "
        "the campus and the students. It seats every student for every session in one run, "
        "with empty rows between occupied rows, names in A-Z order and accessible seats first. "
        "Nothing is released unless every session passes the independent checker."),
}

QUICK_START = [
    "1. Press Load sample data to try everything without any files, or open a tool and follow its seven steps.",
    "2. In each step fill the form and press its Submit button; a green message means you can press Next.",
    "3. On the last step review the result and download your Excel file and run report.",
]

# ---------------------------------------------------------------------------
# Glossary (G6). Rule codes are included so the badges on the result screens map to it.
# ---------------------------------------------------------------------------

GLOSSARY = {
    "Session": "A fixed time slot on one exam day. Session k starts at the day start plus k times "
               "(longest exam + waiting period). Exams with the same date and start time share a session.",
    "Waiting period": "The break in minutes between two sessions, used by invigilators to reset the rooms.",
    "Clash": "A place where a timetable breaks a rule. The planner shows the exam, the rule and every "
             "slot where the exam could go instead. You pick a slot or skip the exam.",
    "Flagged student": "A student who must sit on the ground floor of a building with a ramp and medical "
                       "assistance. Flags are used for seating but never printed in the Excel files.",
    "Empty-row gap": "The number of empty rows between two occupied rows of a room. The default is 1.",
    "Verified plan": "A plan that an independent checker re-calculated from the raw inputs and found "
                     "without a single rule violation. Only verified plans are shown or exported.",
    "T1": "T1 Inputs: dates, daily hours, course durations, waiting period, enrolments and rooms are all given.",
    "T2": "T2 Sessions: sessions fit inside the daily window and the last one ends by the daily end time.",
    "T3": "T3 One exam per course: every course has exactly one date and session for all its students.",
    "T4": "T4 Student load: a student sits at most 2 exams a day, with at least one full session between them.",
    "T5": "T5 Capacity: the students of a session fit the usable seats, and flagged students fit the "
          "accessible ground-floor seats.",
    "T6": "T6 Soft goal: use few exam days and avoid students having exams on the same or consecutive days. "
          "It never overrides T1-T5.",
    "T7": "T7 Clash handling: every broken rule is shown with all valid slots; nothing changes silently.",
    "S1": "S1 Input: seating uses the finished timetable and needs no timing inputs.",
    "S2": "S2 One seat each: every registered student gets exactly one usable seat; blocked seats are never used.",
    "S3": "S3 Row purity: a room hosts at most 2 courses per session and each occupied row holds one course.",
    "S4": "S4 Empty rows: occupied rows are separated by the empty-row gap.",
    "S5": "S5 Name order: students are seated A to Z within each room and course, front to back, left to right.",
    "S6": "S6 Accessibility: flagged students sit only in accessible ground-floor rooms.",
    "S7": "S7 All or nothing: every date and session is seated in one run and nothing is released unless all pass.",
}

RULE_CODES = ["T1", "T2", "T3", "T4", "T5", "T6", "T7", "S1", "S2", "S3", "S4", "S5", "S6", "S7"]

# ---------------------------------------------------------------------------
# Step texts (G3 and G4)
# ---------------------------------------------------------------------------

TIMETABLE_STEPS = [
    {"title": "Choose exam dates", "short": "Dates",
     "explain": "Pick the first and last day of the exam period.",
     "meaning": "These are the days on which exams may be held. Tick the weekend box only if exams "
                "may also take place on Saturdays and Sundays. More dates give the planner more room."},
    {"title": "Set the daily start and end time and the waiting period", "short": "Times",
     "explain": "Say when each exam day starts and ends and how long the break between sessions is.",
     "meaning": "The day is cut into sessions. The longest exam sets the session length; the waiting "
                "period is added between sessions. The two penalty settings let you balance fewer "
                "exam days against giving students more rest between exams."},
    {"title": "Add courses and their durations", "short": "Courses",
     "explain": "List every course code with the length of its exam in minutes.",
     "meaning": "Each course gets exactly one exam. The longest duration decides how long a session is. "
                "Edit the table directly or upload courses.csv. The preview shows the sessions of one day."},
    {"title": "Upload students and attendance", "short": "Students",
     "explain": "Upload the student list, one attendance file per course, and the campus files.",
     "meaning": "The planner needs to know who sits which exam and which rooms exist. The campus "
                "(buildings, rooms, blocked seats) is a second section on this step because the "
                "capacity check needs it. Use the template buttons to see the exact columns."},
    {"title": "Readiness check (capacity and possible clashes)", "short": "Readiness",
     "explain": "See whether your data can possibly work before any search starts.",
     "meaning": "Red items are sure problems: no timetable can exist until you fix them. Amber items "
                "are tight spots that may make the search slow. Green means you are ready to generate."},
    {"title": "Choose a method and generate", "short": "Generate",
     "explain": "Pick how to search, set a time limit and press Generate.",
     "meaning": "Plain backtracking is the simple baseline. MRV + forward checking is smarter and "
                "usually faster. The genetic algorithm evolves many timetables. You can also upload your "
                "own timetable to have it checked. The time limit stops a long search."},
    {"title": "Review, fix clashes (pick a suggested slot or skip the exam), and download the Excel file",
     "short": "Review",
     "explain": "Read what happened, fix any clash and download your files.",
     "meaning": "A clash means a rule is broken. Choose one of the suggested slots or skip the exam, then "
                "press Apply. Nothing changes unless you press Apply. The Excel file is offered only when "
                "no clash is left and the plan is verified."},
]

SEATING_STEPS = [
    {"title": "Load the timetable (from the scheduler or an upload)", "short": "Timetable",
     "explain": "Use the timetable you just made, or upload one.",
     "meaning": "Seating needs to know which course sits when. Exams with the same date and start time "
                "form one session. An upload can be the timetable.xlsx made by this app or a CSV with "
                "the columns date, start, end, course_code."},
    {"title": "Set up the campus (buildings, rooms, blocked seats)", "short": "Campus",
     "explain": "Upload buildings, rooms and blocked seats, or keep the ones already loaded.",
     "meaning": "Rooms are grids of rows and columns. Blocked seats (broken or reserved) are never used. "
                "A building with a ramp and medical assistance offers accessible ground-floor rooms."},
    {"title": "Upload students and attendance", "short": "Students",
     "explain": "Upload the student list and one attendance file per course.",
     "meaning": "Every registered student gets one seat per exam. The flag requires_accessible_ground_floor "
                "marks students who need an accessible ground-floor seat. Flags never appear in the Excel file."},
    {"title": "Settings (empty-row gap, method, time limit)", "short": "Settings",
     "explain": "Choose the empty-row gap, the method and the time limit.",
     "meaning": "The gap is the number of empty rows between occupied rows (default 1). The method decides "
                "how the planner searches. The time limit stops a long search."},
    {"title": "Readiness check", "short": "Readiness",
     "explain": "See whether the timetable and campus can work before searching.",
     "meaning": "Red items must be fixed first. Amber items are tight spots. Green means every session "
                "should fit the campus with your chosen gap."},
    {"title": "Generate seating for all days", "short": "Generate",
     "explain": "Press Generate seating to seat every student on every day in one run.",
     "meaning": "All sessions are solved together. If any session fails, nothing is released and the "
                "report names the session and the reason."},
    {"title": "Review, check the verification result, and download the Excel file", "short": "Review",
     "explain": "Check the verification result, browse the seating by day and download your files.",
     "meaning": "Verified means an independent checker found no rule broken in any session. Pick a day to "
                "preview it, then download seating.xlsx and the run report."},
]

# ---------------------------------------------------------------------------
# Widget help: tooltip (help) and one-line example for every input (G5, U7)
# ---------------------------------------------------------------------------

HELP = {
    "start_date": ("First day on which an exam may be held.", "Example: 2027-01-11"),
    "end_date": ("Last day on which an exam may be held. Must not be before the first day.", "Example: 2027-01-14"),
    "weekends": ("Tick to allow exams on Saturdays and Sundays.", "Example: unticked skips Sat and Sun"),
    "day_start": ("Time the first session of every day starts.", "Example: 09:00"),
    "day_end": ("Time by which the last exam of the day must end.", "Example: 18:00"),
    "wait": ("Minutes between two sessions for invigilators and room changes.", "Example: 30"),
    "alpha": ("Penalty for each exam day used. Higher values pack exams into fewer days.", "Example: 1.0"),
    "beta": ("Penalty for each student with two exams on the same day or consecutive days. "
             "Higher values spread exams out.", "Example: 1.0"),
    "courses_table": ("One row per course: its code and the exam length in minutes.", "Example: C001 and 120"),
    "courses_file": ("Optional. A courses.csv replaces the table above.", "Example: courses.csv"),
    "students_file": ("students.csv with roll_no, name and requires_accessible_ground_floor.", "Example: R0001, Asha Rao, false"),
    "attendance_files": ("Select all attendance files at once. Each must be named attendance_<course_code>.csv.", "Example: attendance_C001.csv"),
    "buildings_file": ("buildings.csv with building_id, name, floors, medical_assistance, ramp.", "Example: B1, Main Block, 3, true, true"),
    "rooms_file": ("rooms.csv with building_id, room_id, floor, rows, columns.", "Example: B1, R101, 0, 6, 8"),
    "blocked_file": ("blocked.csv with building_id, room_id, row, column. May contain only the header.", "Example: B1, R101, 2, 3"),
    "mode": ("Generate a new timetable, or check one you already have.", "Example: Check my own timetable"),
    "method": ("How the planner searches. MRV + forward checking is a good default.", "Example: MRV + forward checking"),
    "time_limit": ("The search stops after this many seconds.", "Example: 60"),
    "seed": ("Fixes the random choices of the genetic algorithm so a run can be repeated.", "Example: 42"),
    "timetable_file": ("A timetable.xlsx made by this app, or a CSV with date, start, end, course_code.", "Example: timetable_upload.csv"),
    "gap": ("Empty rows between two occupied rows of a room. Minimum 1.", "Example: 1"),
    "source": ("Use the scheduler's timetable or upload one.", "Example: Upload a timetable file"),
    "clash_choice": ("Pick a valid slot for this exam, or skip the exam.", "Example: 2027-01-12, session 2"),
}

EMPTY_STATE_HINT = ("Nothing is loaded yet. Fill in this step, or press Load sample data to try the "
                    "planner with a ready-made demo.")

LOOKS_GOOD = "Looks good."

# ---------------------------------------------------------------------------
# Outcomes and errors in plain words (OUTCOMES, G5, G7)
# ---------------------------------------------------------------------------

OUTCOME_HELP = {
    "verified": "A plan was found and an independent checker confirmed that no rule is broken.",
    "invalid_input": "Your files contain errors, so no search was run. Fix the errors in the table and upload again.",
    "proven_infeasible": "The planner searched every possibility and none works. Add dates, rooms or "
                         "sessions, or shorten the exams, then try again.",
    "search_limit": "No verified plan was found before the time limit. Try a longer time limit, "
                    "another method or more capacity. No plan is shown because none passed the check.",
}

NOT_VERIFIED_NOTE = "No plan is shown because only verified plans are released."

CLASH_HELP = ("A clash means the timetable breaks the rule shown on the badge. Choose one of the "
              "suggested slots or skip the exam, then press Apply. Nothing changes until you do.")

NO_VALID_SLOT = "No slot can hold this exam without breaking a rule. You can skip it."

SKIP_OPTION = "Skip this exam"

BADGE_HELP = ("Red badge: a hard rule is broken. Amber badge: a soft cost or tight spot. "
              "Blue badge: information. The code (T1-T7, S1-S7) is explained in the glossary.")

# ---------------------------------------------------------------------------
# Messages and card texts used by app.py and the pages (G8). Strings with %d / %s are
# filled in with the % operator by the caller.
# ---------------------------------------------------------------------------

HELP["seat_day"] = ("Choose the exam day whose seating you want to preview.", "Example: 2027-01-12")

SAMPLE_BUTTON_HELP = "Fills both tools with a ready demo."
SAMPLE_SPINNER = "Loading the demo…"
HOME_SAMPLE_TITLE = "Try it without any files"
HOME_SAMPLE_CAPTION = "Loads a demo of 60 students, 6 courses and 3 rooms into both tools."
HOME_SAMPLE_HELP = "Fills both tools with a ready demo so you can try every step."
HOME_SAMPLE_SPINNER = "Loading the demo and preparing a timetable for the seating tool…"
HOME_SAMPLE_DONE = "Sample data loaded into both tools."
HOME_SAMPLE_ALREADY = "Sample data is loaded in both tools."
HOME_TOOL_CARDS = {
    "timetable": ("&#128197;", "Timetable Scheduler",
                  "Place every course in one session, keep each student's load fair and fix clashes "
                  "before they happen."),
    "seating": ("&#129681;", "Seating Arrangement",
                "Seat every student for every session, with empty rows, A-Z order and accessible "
                "seats first."),
}

MSG = {
    # shared
    "fix_red": "Fix the red items before generating. Use Back to change the inputs.",
    "ready_timetable": "You can generate a timetable.",
    "ready_seating": "You can generate the seating.",
    "no_new_files": "No new files were uploaded, so the data already loaded is kept.",
    "no_new_campus": "No new files were uploaded, so the campus already loaded is kept.",
    "no_new_people": "No new files were uploaded, so the students already loaded are kept.",
    "file_missing": "The file is missing.",
    "upload_file_fix": "Upload %s.",
    # timetable page
    "tt_last_before_first": "The last day is before the first day. Pick a last day on or after the first day.",
    "tt_no_weekday": "No weekday lies between these days. Tick 'Include weekends' or widen the range.",
    "tt_dates_ok": "%d exam days chosen.",
    "tt_day_before_start": "The day ends before it starts. Choose an end time later than the start time.",
    "tt_times_ok": "Day from %s to %s, waiting period %d minutes.",
    "tt_day_too_short": "The day is too short for the longest exam. Go back and lengthen the day.",
    "tt_session_preview": "**Session preview**: longest exam %d minutes, waiting period %d minutes, %d sessions per day.",
    "tt_courses_ok": "%d courses saved.",
    "tt_students_ok": "%d students, %d courses, %d rooms loaded.",
    "tt_templates": "**Templates**: download an example of each file.",
    "tt_solving_note": "Verifying %d sessions is part of the run; only a verified plan is shown.",
    "tt_upload_first": "Upload your timetable file first, or choose 'Generate a new timetable'.",
    "tt_upload_clashes": "Your uploaded timetable has %d clash(es). Fix them below.",
    "tt_what_happened": "Method: %s. Time taken: %.1f seconds. Outcome: %s.",
    "tt_what_counts": "Clashes found: %d. Clashes fixed: %d. Exams skipped: %d.",
    "tt_not_verified_outcome": "not verified — %d clash(es) remain",
    "tt_not_verified_help": "The timetable still has clashes or has not passed the independent check. "
                            "Fix the clashes below; it becomes verified when none is left.",
    "tt_heading": "Timetable",
    "tt_heading_unverified": "Timetable — not verified (%d clash(es))",
    "tt_skipped": "Skipped exams (not scheduled, not seated): ",
    "tt_clashes_heading": "Clashes to fix",
    "tt_verifier_breaks": "The independent check found rule breaks, so no Excel file is offered.",
    "tt_all_good": "No clashes. The independent check found no rule broken (verified).",
    "tt_xlsx_later": "timetable.xlsx is offered once no clash is left and the plan is verified.",
    "tt_continue": "Continue to Seating Arrangement",
    "tt_check_method": "Check of your uploaded timetable",
    "tt_failed_card": "No timetable was produced, so only the run report is offered.",
    # seating page
    "se_upload_first": "Upload a timetable file first (timetable.xlsx from this app, or a CSV).",
    "se_timetable_ok": "%d exams in %d sessions found.",
    "se_campus_ok": "%d buildings and %d rooms loaded.",
    "se_students_ok": "%d students loaded.",
    "se_need_files": "Attendance files needed: ",
    "se_settings_ok": "Gap %d, %s, %d seconds.",
    "se_gap_note": "Empty-row gap: **%d** (change it in step 4).",
    "se_solving_note": "Verifying %d sessions is part of the run; nothing is released unless all pass.",
    "se_verified": "Verified: all %d sessions passed the independent check with no rule broken.",
    "se_what_happened": "%d students seated in %d sessions. Clashes found: 0. Clashes fixed: 0.",
    "se_by_day": "Seating by day",
    "se_seats_that_day": "%d seats on %s (%d in total).",
    "se_failed_card": "No seating was produced, so only the run report is offered.",
    "se_upload_overlap": "Your uploaded timetable breaks a rule the seating tool cannot fix. "
                         "Correct it in the Timetable Scheduler (Check my own timetable) and upload it again.",
}
