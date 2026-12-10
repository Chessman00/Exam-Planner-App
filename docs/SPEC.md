ROLE
You are a senior Python engineer and UI/UX-minded developer helping a university student build a complete project that the student must later explain in a viva. Write simple, readable, well-commented code with clear names. No unexplained tricks. The interface must look and feel like a professional commercial product, not a default demo.

PROJECT
Build "Smart Exam Planner", a local Streamlit app. The home page has two buttons: "Timetable Scheduler" and "Seating Arrangement". Both tools are constraint satisfaction problems (CSP) and each is solved by three methods: (1) plain backtracking, (2) backtracking with MRV and forward checking, (3) a genetic algorithm (GA). The user picks the method in the app, and a benchmark script compares all three.

TECH
Python 3.11 or newer, streamlit, pandas, openpyxl, matplotlib, pytest. It must run on a laptop with 16 GB RAM, CPU only. No database, no hosting, no internet at run time. If a visual improvement needs an extra lightweight package already common in the ecosystem (e.g. streamlit-extras for better buttons/cards), you may add it and list it in requirements.txt with a one-line justification.

TIMETABLE RULES
T1. Inputs: exam dates, daily start and end time (for example 09:00 to 21:00), each course's duration in minutes, the invigilator waiting period in minutes, student enrolments, and the campus rooms.
T2. Let L be the longest exam duration and w the waiting period. Session k of a day starts at start + k*(L + w). Sessions per day = floor((end - start + w) / (L + w)). The last session must end by the daily end time.
T3. Every course has exactly ONE exam (date, session) for all its students and sections.
T4. A student sits at most 2 exams a day, and at least one full session must lie between them.
T5. The enrolment of a session must fit the usable seats of the campus under the seating row rules, and flagged students must fit the eligible ground-floor seats.
T6. Soft goal that never overrides T1-T5: minimise cost = alpha * (exam days used) + beta * (students with two exams on one day or on consecutive days). Alpha and beta are inputs.
T7. Clashes: if any rule is broken (including in an uploaded or pinned timetable), show the exam, the broken rule, and every valid (date, session) slot for that exam. The user either picks a slot or skips the exam. Never change an exam silently. Re-run all checks after each change.

SEATING RULES
S1. Seating takes the finished timetable (from the scheduler or an uploaded file). It asks for NO timing, gap or turnaround inputs. Exams with the same date and start time form a session.
S2. Every registered student gets exactly one usable seat per exam. Blocked seats are never used and no seat is shared.
S3. A room hosts at most 2 courses per session. Each occupied row holds exactly one course. With two courses, occupied rows alternate A-B-A-B.
S4. Exactly one empty row separates occupied rows (keep the gap as a setting with default 1). A fully blocked row may count as an empty row but never as an occupied row.
S5. Within each room and course, seat students in name order A to Z (case-insensitive), ties by roll number, filling front to back and left to right, skipping blocked seats.
S6. Students flagged requires_accessible_ground_floor sit only on the ground floor (floor 0) of a building that has both a ramp and medical assistance. Reserve these seats first.
S7. Seat ALL dates and sessions in one run. Release nothing unless every session passes the verifier. One failing session blocks the whole release, and the report names the session and the reason.

OUTCOMES
Report three different outcomes: invalid input (no search is run), proven infeasible (search exhausted), and search limit reached (no verified plan found in time). Never present a plan that failed verification.

INPUT FILES (CSV, with downloadable templates in the app)
buildings.csv: building_id, name, floors, medical_assistance, ramp
rooms.csv: building_id, room_id, floor, rows, columns
blocked.csv: building_id, room_id, row, column
courses.csv: course_code, duration_minutes
students.csv: roll_no, name, requires_accessible_ground_floor (true/false)
attendance_<course>.csv: roll_no
Read roll_no as text. Validate headers, duplicates, unknown roll numbers, missing attendance, bad flags and blocked seats outside the room. On invalid input show: "No seating plan can be generated. Fix the CSV errors below and upload the corrected files." with the file, row and column, and do not run any solver.

ALGORITHMS
Backtracking: a fixed-order baseline. Improved version: MRV (fewest feasible values first, scarcest capacity on ties) plus forward checking. Every run has a time limit.
GA: population 100, tournament size 3, crossover 0.90, mutation 0.20, 2 elites, at most 500 generations, fixed random seed. Scheduler gene = (date, session) for each course. Seating gene = room-pattern choice for each room. Rank by hard violations first, then soft cost. Return only verified results.

VERIFIER (a separate module that shares no code with the solvers)
Re-read the original inputs and recompute everything: session times and daily window, one time per course, student limits and gaps, capacity, accessibility, coverage, row purity, alternation, empty rows, blocked seats and name order. Return a list of violations.

EXCEL OUTPUT
timetable.xlsx and seating.xlsx. The first sheet is "Summary". Then ONE SHEET PER DAY, named by date. Inside each day sheet, group rows by class (course) with a bold heading for each class. Timetable columns: Session, Start, End, Course, Students. Seating columns: Session, Room, Row, Seat, Roll No, Name. Do not publish accessibility flags. Freeze header rows, set column widths, keep it simple and easy to read. Additionally produce a run_report.txt per run (method, outcome, duration, clash count, verification result) and offer it as a third download.

UI/UX — PROFESSIONAL STANDARD (mandatory, in addition to the guide rules G1-G8 below)
U1. Theme and identity: st.set_page_config with page title "Smart Exam Planner" and an icon. A consistent 4-6 color palette defined once (e.g. in a THEME dict in core/user_guide.py or a small core/theme.py) and used for all custom styling via st.markdown with unsafe_allow_html. A clean header on the home page with the app name, a one-line tagline, and the two tool entry points as large, visually distinct cards or buttons — not a bare list of buttons.
U2. Navigation: a slim, always-visible sidebar listing Home / Timetable Scheduler / Seating Arrangement / User Guide, with the current page visually highlighted. Keep the Help sidebar content (glossary) in a collapsible section below the navigation so it never competes with it.
U3. Step tracker: replace plain text step indicators with a visual stepper — numbered steps across the top with completed steps showing a green check, the current step highlighted, and upcoming steps greyed. Implement it once as a reusable component function used by both tools.
U4. Progress and feedback: any operation longer than ~1 second (generation, verification, benchmark) shows an explicit progress indicator (st.spinner with a plain-language message, or st.progress for GA generations) plus a live one-line status ("Solving with MRV + forward checking…", "Verifying 12 sessions…"). Never leave the user staring at a frozen screen.
U5. Results presentation: render generated timetables and seating plans as styled dataframes (st.column_config, hide index, highlight clashes in red and warnings in amber). Each clash gets a colored severity badge (hard violation / soft cost / info) with the rule code (e.g. "T4") shown, so errors map directly to the glossary.
U6. Downloads card: on the final step of each tool, show a single bordered "Download your files" card listing timetable.xlsx, seating.xlsx or run_report.txt, and the CSV templates, each with its own clearly labeled st.download_button showing the file name and size. Users must never need to hunt through expanders for outputs.
U7. Inputs: use st.form with a clear Submit action per step so partial edits don't trigger re-runs. Every input widget has a concise help tooltip plus a one-line example. Show inline validation feedback (green "Looks good" vs red issue with the fix) immediately after each step's Submit, not only at generation time.
U8. Responsiveness and polish: verify the main flow at ~400 px width without broken layout. Consistent spacing (use st.divider sparingly and deliberately). Zero dead controls — every button, expander and link on every page must work; no placeholders, no "coming soon". Empty states (no data loaded yet) show a friendly hint and a shortcut to "Load sample data" instead of a blank table or an error.
U9. Session state hygiene: use st.session_state deliberately and document the keys in a comment block at the top of each page file. The Back button on step 1 and Next on the last step are hidden, not disabled.

IN-APP USER GUIDE (for both tools, so any user can finish a run without technical knowledge)
G1. Home page: a short "How it works" panel for the two tools, a 3-line quick start, and a "Load sample data" button that loads a ready demo so a new user can try everything without any files.
G2. Each tool page shows a step tracker at the top ("Step 2 of 7") with the same steps in the same order every time. Each step has a one-sentence explanation, a "What does this mean?" expander in plain language, and Back and Next buttons. Next stays disabled until the step is valid.
G3. Timetable Scheduler steps: 1 Choose exam dates. 2 Set the daily start and end time and the waiting period. 3 Add courses and their durations. 4 Upload students and attendance. 5 Readiness check (capacity and possible clashes). 6 Choose a method and generate. 7 Review, fix clashes (pick a suggested slot or skip the exam), and download the Excel file.
G4. Seating Arrangement steps: 1 Load the timetable (from the scheduler or an upload). 2 Set up the campus (buildings, rooms, blocked seats). 3 Upload students and attendance. 4 Settings (empty-row gap, method, time limit). 5 Readiness check. 6 Generate seating for all days. 7 Review, check the verification result, and download the Excel file.
G5. Every input has help text and an example, and every CSV has a template download button. Error messages use plain language and give the file, row, column and a suggested fix.
G6. A Help sidebar on every page with a glossary (session, waiting period, clash, flagged student, empty-row gap, verified plan). A separate User Guide page (pages/3_User_Guide.py) repeats the steps for printing or reading.
G7. After each run, show a short "What happened" summary in plain words: the method used, the time taken, the outcome, and how many clashes were found and fixed.
G8. Keep all guide and help text in one file (core/user_guide.py) so it is easy to edit.

FOLDER STRUCTURE
app.py (home page)
pages/1_Timetable_Scheduler.py
pages/2_Seating_Arrangement.py
pages/3_User_Guide.py
core/theme.py (palette + reusable CSS snippets + stepper component)
core/models.py, core/validate_input.py, core/sessions.py
core/scheduler_backtracking.py, core/scheduler_ga.py
core/seating_backtracking.py, core/seating_ga.py
core/clash.py, core/verifier.py, core/generator.py (seeded synthetic data), core/excel_export.py, core/user_guide.py (all guide text)
experiments/benchmark.py (50, 100, 250 and 500 students; success rate, time, exam days used, students with two exams in a day, seat utilisation; save plots)
tests/ (pytest), sample_data/, README.md

TESTS
Write pytest tests for every rule T1-T7 and S1-S7. Include these cases:
- Window 09:00-21:00, 120-minute exams, 30-minute wait gives 5 sessions: 09:00, 11:30, 14:00, 16:30, 19:00.
- 180-minute exams with the same window and wait give 3 sessions: 09:00, 12:30, 16:00.
- Three exams for one student in a day is rejected.
- Two sections of one course at different times is rejected.
- A student with exams in consecutive sessions is rejected.
- A session with more students than usable seats is rejected.
- A 3-row room with a gap of 1 allows occupied rows 1 and 3 only.
- The home page and both tool pages show the user guide, Next stays disabled until a step is valid, and the Load sample data button runs both tools end to end.
- UI tests: the palette/ theme module loads without error, the stepper component renders the correct current step for steps 1-7, and the downloads card on the final step exposes one st.download_button per expected file.

WORK STYLE
Plan first, then build the WHOLE project in one pass. Run the tests, fix every failure, and only then reply. At the end print: how to install, how to run the app, how to run the tests, how to run the benchmark, and a short plain-English explanation of each file for a student preparing for a viva. Do not add features that are not listed above.
