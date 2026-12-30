# Smart Exam Planner — User Manual

Plan clash-free exam timetables and seat every student, with every plan checked before you see it.

## Quick start

1. Click Load sample data to try both tools immediately, or follow the 7 guided steps with your own spreadsheet (CSV) files.
2. Complete each step and click its main save button; a green confirmation unlocks Next.
3. On step 7 review or edit the verified schedule and download your Excel and PDF files (timetable CSV is also available via the API).

## How it works

### Timetable Scheduler

Choose exam dates, daily hours, waiting period, courses, students, and campus rooms. The solver assigns every course to one session so no student sits too many exams in a day and every session fits the available seats. You can also upload an existing timetable to inspect clashes and pick valid slots.

### Seating Arrangement

Start from the scheduler's verified timetable or upload one, add campus and student files, and seat every session in one run with empty-row gaps, A-Z student order, and reserved accessible ground-floor seating. Nothing is released unless every session verifies.

## Output Excel sheets (`seating.xlsx`)

seating.xlsx contains three kinds of sheet in order: (1) 'Room schedule' — one row per (session, room, course) showing rooms and rows used; (2) 'Student seats' — one row per (student, exam) sorted naturally by roll number with frozen header and filter (no accessibility data); (3) One sheet per used room — FRONT label, colour-coded seat grid with legend, blocked seats marked X, and a seat list.

## Timetable Scheduler — 7 steps

1. **Exam dates** — Choose one or more distinct exam dates for the schedule.
   Exams can only be placed on your chosen dates. Past dates are allowed with a warning relative to the configured timezone.
2. **Daily start, end and waiting period** — Set when exams start and end each day, plus the break between sessions.
   The longest exam sets the session length, and the waiting period (0–120 minutes) leaves time between sessions for room changeover. Optional scheduling preferences are available under Advanced.
3. **Courses and durations** — List every course code, optional section and teacher, and its exam duration in minutes.
   Edit the table or upload courses.csv. Each course_code stays unique per row. The longest course duration determines how many sessions fit inside each day.
4. **Students, attendance and campus** — Upload students, attendance files, buildings, rooms, and optional blocked seats.
   Formatting issues are shown in a Formatting fixes card and never applied until you click Apply fixes.
5. **Settings and readiness check** — Configure seating gap and room sharing, then review capacity and clash checks.
   Capacity shortfalls appear as informational warnings; only invalid input stops you from proceeding to Generate.
6. **Generate** — Click Generate and let the planner automatically choose the best method for your schedule.
   You can also upload your own timetable to check for clashes, or open Advanced options to adjust the solver or time limit.
7. **Review, fix clashes and download** — Inspect the calendar grid with venue badges, Exam schedule and Room allocation tabs, fix any clashes, and download verified files.
   Only verified timetables unlock Timetable Schedule Excel (with Section, Teacher, Building, Floor, Room(s)), Timetable Visual PDF (with Section and venue), and Send to Seating.

## Seating Arrangement — 7 steps

1. **Timetable** — Reuse the scheduler's verified timetable or upload a timetable CSV/XLSX.
   Data sent from Timetable Scheduler appears completed automatically. Overlapping exams on the same date share a session.
2. **Campus** — Upload buildings, rooms, and optional blocked seats (or reuse loaded data).
   Floor 0 buildings with both ramp and medical assistance provide eligible accessible seats.
3. **Students and attendance** — Upload students.csv and one attendance_<course>.csv per course.
   Roll numbers are read as text and sorted naturally (A2 < A10). Formatting fixes require your approval before use.
4. **Settings** — Choose how many empty rows stay between students and how many courses may share one room.
   Leaving 1 empty row helps prevent copying and gives invigilators space to walk. Solver and timing options are tucked under Advanced.
5. **Readiness check** — Inspect sessions, total capacity, accessible seats, and potential clashes.
   Red errors mean invalid input. Amber warnings highlight tight capacity before generating.
6. **Generate all sessions** — Submit one queued job to solve and verify every session together.
   Nothing is released unless every session passes independent verification (V1–V11).
7. **Review verification and download** — Browse room seat maps and day-broken Room schedule / editable Student seats tables, then download verified files.
   Only verified runs offer room_schedule_YYYY-MM-DD.xlsx, seating_YYYY-MM-DD.xlsx, and seating_YYYY-MM-DD.pdf. Failed or unverified runs show the reason and no download.

## Outcomes

- **Success**: A plan was found and independently verified with zero violations.
- **Invalid Input**: No plan can be generated. Fix the CSV errors below and upload the corrected files.
- **Infeasible**: The search exhausted all possibilities and proved no valid plan exists. Add dates, rooms, or relax settings.
- **Limit Reached**: The time limit expired before a verified plan was found. Try a longer limit or another method.
- **Failed**: The job failed unexpectedly. Check System Status or Run History and resubmit as a new run.

## Glossary

- **Session**: A fixed time slot on one exam day. Session k starts at day start + k × (longest exam + waiting period).
- **Waiting period**: Minutes between two consecutive sessions for invigilators to clear and reset rooms.
- **Clash**: A timetable rule break. The planner lists the exam, rule, and every valid slot; you pick a slot or skip it.
- **Flagged student**: A student who needs floor 0 of a building with a ramp and medical assistance. Used internally, never exported.
- **Empty-row gap**: Number of unoccupied rows between consecutive occupied rows in a room (0–5; web UI default 0 for front-row seating, solver default 1).
- **Verified plan**: A plan rechecked from cleaned inputs by an independent verifier with zero violations.
- **Queue**: Waiting list of Generate jobs stored locally in SQLite so the worker processes them in order without freezing the UI.
- **Worker**: Single local background thread that claims queued jobs, heartbeats while solving, verifies results, and saves outputs.
- **Autoscaling**: Conceptual (cloud follow-up): automatically adjusting the number of workers based on queue length.
- **Presigned URL**: Conceptual (cloud follow-up): a temporary signed link allowing secure download of one run's files from object storage.
- **Local mode**: Offline laptop mode (MODE=local) using SQLite, local filesystem storage, and one background worker thread.
- **T1**: T1 Sessions: session times are floor((end - start + w) / (L + w)) and every exam ends by daily end.
- **T2**: T2 One slot per course: every course has exactly one (date, session) from the chosen exam dates.
- **T3**: T3 Student load: at most 2 exams per day per student, with at least one full session gap between them.
- **T4**: T4 Capacity: session enrolment fits usable seats and flagged students fit eligible accessible ground-floor seats.
- **T5**: T5 Soft goal: minimize alpha × exam days + beta × affected students (same-day or consecutive days). Never overrides T1–T4.
- **T6**: T6 Clash handling: show the broken rule and all valid slots; never change exams silently.
- **T7**: T7 Send to Seating: a verified timetable can be sent straight to Seating Arrangement with data preloaded.
- **S1**: S1 Overlapping windows: exams on the same date whose [start, end) windows overlap form one session.
- **S2**: S2 One seat each: every registered student gets one usable unblocked seat per exam; no seat shared.
- **S3**: S3 Room courses & rotation: 1..max_courses_per_room per room, one course per row, rows cycle in tuple order.
- **S4**: S4 Row gap: exactly gap unoccupied rows sit between consecutive occupied rows, skipping fully blocked rows.
- **S5**: S5 Name order: flagged first, then A–Z by name (ties by roll_no), front-to-back, left-to-right.
- **S6**: S6 Accessibility: flagged students sit only on floor 0 of buildings with ramp AND medical assistance.
- **S7**: S7 All or nothing: all sessions are solved together; nothing is released unless every session verifies.
