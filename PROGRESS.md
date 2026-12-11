# Smart Exam Planner — PROGRESS

Current phase: **All phases complete (0–7).**
Phase 0 answers: the student accepted ALL proposed defaults (D9–D23). Work runs phase by phase with the kit's agent team, one agent at a time.

## Phase plan
| # | Phase | Owner agents | Status |
|---|---|---|---|
| 0 | Plan, decisions, signatures | lead | done (defaults accepted) |
| 1 | Foundation (models, sessions, validation, generator, sample data) + verifier | test-engineer, core-builder, verifier-auditor | done, 78 tests green |
| 2 | Timetable solvers (plain, MRV + FC) + clash handling (T1–T7) | test-engineer, solver-engineer | done, 136 tests green |
| 3 | Seating solvers (plain, MRV + FC), all sessions in one run (S1–S7) | test-engineer, solver-engineer | done, 166 tests green |
| 4 | Genetic algorithms (scheduler + seating) | test-engineer, solver-engineer | done, 188 tests green |
| 5 | Excel export + run report + Streamlit UI (U1–U9, G1–G8) | test-engineer, core-builder, ui-builder | done, 223 tests green + browser check |
| 6 | Benchmark + README | core-builder | done (full 50–500 run completed) |
| 7 | Independent audit + fixes | verifier-auditor, owners | done, 255 tests green |

## Decisions

### Settled by CLAUDE.md (D1–D8), unchanged
D1 session = (date, session_index); same-day exams of one student differ by ≥ 2 indices (T4).
D2 consecutive days = calendar-adjacent exam dates; each affected student counted once (T6).
D3 scheduler capacity check is a necessary condition only; seating verifier is final judge (T5).
D4 occupied rows = start_row, start_row + (gap+1), …; fully blocked row may be empty, never occupied; seating gene = (course or pair, start_row, occupied-row count) per room.
D5 a course may be split across rooms; flagged students placed first; fixed room order; name order A–Z per room/course block, ties by roll_no.
D6 timetable step 4 also takes campus files (labelled second section).
D7 seating step 1 takes session-state timetable, this app's timetable.xlsx, or CSV date,start,end,course_code.
D8 day sheets named YYYY-MM-DD.

### New decisions (proposed defaults — Q-numbers are the open questions)
- **D9 (Q1) Exam end time.** Each exam ends at session start + its own duration (not + L). Sessions are still L + w apart.
- **D10 (Q2) Sections.** No section data exists in the inputs. One attendance file per course covers all sections. "Two sections at different times" is tested as one course appearing twice with different slots in an uploaded timetable (T3).
- **D11 (Q3) Two courses in one room.** Strict A-B-A-B alternation, so the two courses' occupied-row counts differ by at most 1 (A may have one extra row). A course's last row may be partly filled; leftover seats stay empty. Excess students go to another room (D5).
- **D12 (Q4) Grid conventions.** Rows and columns are 1-based; row 1 is the front; column 1 is the left. Fixed room order = (building_id, room_id) sorted as text, case-insensitive. "Seat" in Excel = column number.
- **D13 (Q5) S6 within a room.** S6 decides *which room* a flagged student goes to (eligible ground-floor rooms are filled with flagged students first). Inside a room, the whole course block — flagged or not — is in S5 name order.
- **D14 (Q6) Clash handling scope (T7).** Clashes appear in: (a) a timetable the user uploads in scheduler step 6 ("Check my own timetable" as an alternative to Generate, CSV date,start,end,course_code), (b) after the user moves an exam in step 7 ("pinned" = an exam the user moved by hand; solvers never move it again), (c) the seating step 1 upload. A solver result that failed verification is never shown as a draft; only its outcome and reason are reported.
- **D15 (Q6) Skipping an exam.** A skipped exam is removed from the timetable, listed as "Skipped" on the Summary sheet and in run_report.txt, and not seated.
- **D16 (Q7) Plain vs MRV + FC stopping.** Plain backtracking stops at its first valid timetable (a true baseline). MRV + FC continues as branch-and-bound to lower the T6 cost until the space is exhausted or the time limit is hit; if it has a solution when time runs out, the outcome is still `verified`.
- **D17 (Q8) T6 defaults.** alpha = 1.0, beta = 1.0, editable in timetable step 2.
- **D18 (Q9) Scheduler gap.** The scheduler's T5 capacity check uses empty-row gap = 1 (the spec default). If the seating gap is later set higher, the seating readiness check (step 5) reports any session that no longer fits.
- **D19 (Q10) Uploaded timetable in seating.** Seating has no timing inputs (S1), so for an uploaded timetable it checks only: each course once (T3), no student in two overlapping exams, no student with 3+ exams a day (T4 count). The full T4 session-gap check needs the scheduler's settings and runs only in the scheduler. Two sessions on one date with overlapping times are rejected (rooms would be double-booked).
- **D20 (Q11) Input validation details.** Flags accept `true`/`false`, case-insensitive, nothing else. Dates `YYYY-MM-DD`, times `HH:MM` 24-hour. Room floor must be 0 ≤ floor < building floors. A course with no attendance file, or an empty one, is an error. An attendance file for an unknown course is an error. A duplicate roll_no inside one attendance file is an error. A student with no courses is allowed (warning only). Attendance file name must match `attendance_<course_code>.csv` exactly (case-sensitive).
- **D21 (Q12) Benchmark.** Sizes 50/100/250/500 students; 5 seeds per size; time limit 30 s per run (worst case ≈ 2 h, typical much less). Generator: courses ≈ students / 10 (min 5), each student takes 4–6 courses, rooms scaled to give ~1.5× the busiest-session demand. Seat utilisation = seated students / non-blocked seats in rooms actually used.
- D22 Name order uses `str.casefold()`. "Students" column in timetable Excel = enrolment count.
- **D24 (Phase 7, lead) Flagged courses per session.** A room hosts at most 2 courses (S3), so in one session the number of courses that have at least one flagged student must be <= 2 x the number of accessible rooms. This is a necessary condition for S6 and is added to the T5 check of D3 everywhere: scheduler solvers (plain, MRV+FC, GA), clash.find_clashes / timetable_readiness / seating_readiness, the seating pre-check and forward checking, and the verifier's T5. Found by the full benchmark: a 250-student timetable passed T5 but had 4 flagged courses in a session with 1 accessible room.
- **D20 amended (Phase 7, lead):** duplicate rows in blocked.csv are reported as errors; a student with no courses is allowed silently (no warnings channel).
- **Hard rule 2 (Phase 7, lead):** core/ui_helpers.py is folded into core/theme.py so that streamlit lives only in app.py, pages/ and core/theme.py.
- D23 Each solver converts its plan to plain dicts before calling the verifier, so the verifier never needs `core.models`.

## Public signatures (one line each)

### core/models.py (plain dataclasses, no logic)
- `Building(building_id: str, name: str, floors: int, medical_assistance: bool, ramp: bool)`
- `Room(building_id: str, room_id: str, floor: int, rows: int, columns: int)`
- `BlockedSeat(building_id: str, room_id: str, row: int, column: int)`
- `Course(course_code: str, duration_minutes: int)`
- `Student(roll_no: str, name: str, requires_accessible_ground_floor: bool)`
- `ExamInputs(buildings, rooms, blocked, courses, students, attendance: dict[str, list[str]])`
- `TimetableSettings(dates: list[date], day_start: time, day_end: time, wait_minutes: int, alpha: float = 1.0, beta: float = 1.0)`
- `Session(date: date, index: int, start: time, end: time)`
- `TimetableEntry(course_code: str, date: date, session_index: int, start: time, end: time, student_count: int, pinned: bool = False)`
- `SeatAssignment(date: date, start: time, course_code: str, building_id: str, room_id: str, row: int, column: int, roll_no: str, name: str)`
- `SolverResult(outcome: str, method: str, plan: list | None, violations: list[dict], duration_seconds: float, stats: dict)`
- `to_raw_inputs(inputs: ExamInputs, settings: TimetableSettings | None) -> dict` — plain dicts/DataFrames for the verifier.

### core/sessions.py (T2 maths + S3/S4 row helpers)
- `sessions_per_day(day_start: time, day_end: time, longest_minutes: int, wait_minutes: int) -> int` — T2.
- `session_times(day_start, day_end, longest_minutes, wait_minutes) -> list[tuple[time, time]]` — T2 start/end of each session (end = start + L).
- `all_sessions(settings: TimetableSettings, courses: list[Course]) -> list[Session]` — every (date, index).
- `exam_end(start: time, duration_minutes: int) -> time` — D9.
- `usable_seats_in_row(room: Room, blocked: set[tuple], row: int) -> int` — S2.
- `row_patterns(room: Room, blocked: set[tuple], gap: int = 1) -> list[tuple[int, int]]` — all valid (start_row, occupied_count) for S3/S4/D4.
- `best_usable_seats(room: Room, blocked: set[tuple], gap: int = 1) -> int` — D3 capacity of one room.

### core/validate_input.py
- `INVALID_INPUT_MESSAGE: str` — the exact spec message.
- `read_csv_as_text(file, file_name: str, required_columns: list[str]) -> tuple[DataFrame | None, list[dict]]` — dtype=str, header check.
- `validate_campus(buildings_file, rooms_file, blocked_file) -> tuple[dict | None, list[dict]]`
- `validate_courses(courses_file_or_df) -> tuple[list[Course] | None, list[dict]]`
- `validate_students_and_attendance(students_file, attendance_files: dict[str, file], course_codes: list[str]) -> tuple[dict | None, list[dict]]`
- `validate_all(files: dict) -> tuple[ExamInputs | None, list[dict]]`
- `validate_timetable_upload(file, file_name: str, course_codes: list[str]) -> tuple[list[TimetableEntry] | None, list[dict]]` — D7.
- Error dict: `{"file", "row", "column", "message", "fix"}`.

### core/verifier.py (stdlib + pandas only, imports nothing from core/)
- `verify_timetable(raw_inputs: dict, timetable: list[dict], skipped: list[str] = ()) -> list[dict]` — T2–T5 (a skipped course may be missing, D15).
- `verify_seating(raw_inputs: dict, timetable: list[dict], seating: list[dict], gap: int = 1) -> list[dict]` — S2–S6.
- Violation dict: `{"rule", "session", "room", "detail"}`. Empty list = verified.

### core/scheduler_backtracking.py
- `solve_plain(inputs: ExamInputs, settings: TimetableSettings, time_limit_seconds: float = 60) -> SolverResult`
- `solve_mrv_fc(inputs, settings, time_limit_seconds=60) -> SolverResult`
- `timetable_cost(timetable: list[TimetableEntry], inputs, settings) -> float` — T6.

### core/scheduler_ga.py
- `solve_ga(inputs, settings, time_limit_seconds=60, seed=42, progress_callback=None) -> SolverResult` — never returns `proven_infeasible`.

### core/seating_backtracking.py
- `solve_plain(inputs: ExamInputs, timetable: list[TimetableEntry], gap: int = 1, time_limit_seconds: float = 60) -> SolverResult`
- `solve_mrv_fc(inputs, timetable, gap=1, time_limit_seconds=60) -> SolverResult`
- Helpers reused by the GA: `group_sessions(timetable)`, `build_seating_context(inputs, gap)`, `new_session_state(...)`, `room_plans_for_session(room_info, state)`, `fill_counts(...)`, `apply_plan`/`undo_plan`, `session_problem` (sound pre-checks), `materialise_session(state, ctx)` (S5/S6 placement), `seating_stats`.

### core/seating_ga.py
- `solve_ga(inputs, timetable, gap=1, time_limit_seconds=60, seed=42, progress_callback=None) -> SolverResult`

### core/clash.py (T7)
- `find_clashes(inputs, settings, timetable: list[TimetableEntry], skipped=()) -> list[dict]` — `{"course_code", "rule", "detail", "valid_slots": list[tuple[date, int]]}`.
- `apply_choice(inputs, settings, timetable, skipped: list[str], course_code: str, choice: tuple[date, int] | str) -> tuple[list[TimetableEntry], list[str]]` — move (sets pinned=True) or `"skip"`; returns NEW timetable and skipped list, never mutates.
- `timetable_readiness(inputs, settings) -> list[dict]` — step 5 of the scheduler: `{"level": "error"|"warning"|"ok", "rule", "message"}`; errors block Next.
- `seating_readiness(inputs, timetable, gap=1) -> list[dict]` — step 5 of seating (D19 checks + per-session capacity with the chosen gap).

### core/generator.py
- `generate_dataset(n_students: int, seed: int = 42, kind: str = "feasible") -> dict[str, DataFrame]` — kind in feasible / infeasible / invalid.
- `write_sample_data(folder: str = "sample_data", seed: int = 42) -> None` — CSVs + `settings.json` (dates, day_start, day_end, wait_minutes, alpha, beta).
- `load_sample_data(folder: str = "sample_data") -> dict` — used by the "Load sample data" button.

### core/excel_export.py
- `timetable_xlsx(timetable: list[TimetableEntry], skipped: list[str]) -> bytes`
- `seating_xlsx(timetable, seating: list[SeatAssignment]) -> bytes`
- `run_report_txt(result: SolverResult, tool: str, clash_count: int, clashes_fixed: int) -> str`

### core/theme.py
- `THEME: dict` — 5 colours.
- `inject_css() -> None`, `render_sidebar(current_page: str) -> None`
- `render_stepper(current_step: int, steps: list[str]) -> None`
- `severity_badge(kind: str, rule_code: str) -> str` — HTML.
- `downloads_card(files: list[tuple[label, file_name, data, mime]]) -> None`

### core/user_guide.py
- `HOW_IT_WORKS`, `QUICK_START`, `GLOSSARY`, `TIMETABLE_STEPS`, `SEATING_STEPS` (each step: title, one-sentence explanation, "What does this mean?" text), `HELP` (widget tooltips + examples).

## st.session_state keys
Shared (app.py): `sample_loaded: bool`, `handoff_timetable: list[TimetableEntry] | None` (scheduler → seating), `handoff_inputs: ExamInputs | None`.
Amendment (F2 fix): `reset_timetable_results()` also clears `handoff_timetable`/`handoff_inputs`, and scheduler step 7 clears them while the timetable has clashes. A seating run that had adopted the hand-off drops it (back to step 1) when the hand-off disappears.

Timetable page (prefix `tt_`): `tt_step` (1–7), `tt_valid` (dict step → bool), `tt_dates`, `tt_day_start`, `tt_day_end`, `tt_wait`, `tt_alpha`, `tt_beta`, `tt_courses` (DataFrame), `tt_inputs` (ExamInputs), `tt_errors` (list[dict]), `tt_readiness` (dict), `tt_mode` ("generate" / "upload"), `tt_method`, `tt_time_limit`, `tt_result` (SolverResult), `tt_timetable` (current list[TimetableEntry]), `tt_clashes`, `tt_skipped`, `tt_fixed_count`.

Seating page (prefix `se_`): `se_step`, `se_valid`, `se_timetable`, `se_campus`, `se_inputs`, `se_errors`, `se_gap`, `se_method`, `se_time_limit`, `se_readiness`, `se_result`.

## Implementation notes from the lead (binding)
- Already written by the lead in Phase 1 and reviewed against this file: `core/models.py` (dataclasses, outcome constants, `to_raw_inputs`, `timetable_to_dicts`, `seating_to_dicts`) and `core/sessions.py` (T2 maths, room row helpers `pattern_positions`, `row_patterns`, `best_usable_seats`, `is_accessible_room`, `campus_capacity`, `room_order_key`). Other agents use these, they do not rewrite them without telling the lead.
- Plain dicts for the verifier: timetable rows `{course_code, date "YYYY-MM-DD", start "HH:MM", end "HH:MM"}`; seating rows `{date, start, course_code, building_id, room_id, row, column, roll_no, name}`; raw_inputs as produced by `to_raw_inputs` (settings is None for seating-only runs).
- Seating model (D4/D5/D11/D13): per session, each room gets a plan: empty, one course with a start row, or a pair of courses with a start row. Occupied positions come from `pattern_positions`. In a pair the rows alternate; the course with more rows leads; row counts differ by at most 1. Seat counts per (room, course) follow a greedy fill: as many of the course's remaining students as fit. Students are then materialised: per course, flagged students go first into accessible rooms hosting that course (room order), then everybody else fills the remaining places in fixed room order by name; inside each room the course block is sorted by (name.casefold(), roll_no) and placed front-to-back, left-to-right in that course's rows, skipping blocked seats. So inside a course's rows every row before the last is full (no holes).
- Amendment (F1 fix): "the course with more rows leads" is now only the value ORDER. Both lead orders of a pair are values (`pair_orders` in seating_backtracking, both orders as GA options); the first code passed to `fill_counts` leads. Otherwise proven_infeasible could be reported while a valid plan existed.
- Accessible room = floor 0 in a building with ramp AND medical_assistance (`sessions.is_accessible_room`).
- Scheduler T5 capacity per slot uses `campus_capacity(inputs, gap=1)` (D3, D18): enrolment <= total_seats, flagged <= accessible_seats, courses <= 2 x room_count.
- Seating input for seating-only runs: an ExamInputs whose `courses` come from the timetable (duration = end - start).
- Solvers never take a `pinned` argument; pins only mark user moves in the clash screen.

## Files touched
Phase 0: PROGRESS.md (new).
Phase 1 (in progress): core/models.py, core/sessions.py (lead), requirements.txt, .streamlit/config.toml, .gitignore. Kit files copied in: CLAUDE.md, PHASE_PROMPTS.md, docs/SPEC.md, .claude/agents/*.md.

## Test status
After Phase 1: `pytest -q` -> 78 passed (sessions 21, validate_input 24, verifier 33).
After Phase 2: 136 passed.
After Phase 3: 166 passed.

## Phase 1 notes (handoff)
- validate_input: `validate_all(files)` with files = {"buildings","rooms","blocked","courses","students": source, "attendance": {code: source}}; returns (ExamInputs, []) or (None, errors). Also validate_courses_table(df), validate_timetable_upload(source, file_name, course_codes=None) (CSV or this app's xlsx), csv_templates() -> {file_name: bytes}.
- generator: generate_dataset(n, seed, kind) -> dict of DataFrames + "settings"; dataset_to_inputs(dataset) -> (ExamInputs, TimetableSettings) (raises ValueError if invalid); write_sample_data(); load_sample_data() -> (ExamInputs, TimetableSettings); settings_from_dict(d). Feasible data groups courses into programmes (~6 courses), window 09:00-18:00, wait 30 -> 3 sessions/day.
- sample_data/: 60 students, 6 courses, 3 rooms (81 seats, 20 accessible), 4 days.
- verifier: verify_timetable(raw, timetable, skipped=()) also works with settings=None (skips T2; T4 only overlap + 2/day). verify_seating(raw, timetable, seating, gap). Unreadable rows -> T2/S2. Imports only stdlib.
- Known simplifications: duplicate blocked seats are de-duplicated silently; no "student with no courses" warning.

## Open questions
None. Q1–Q12 answered: accept all defaults. Deliverable: a zip of the whole project at the end (no GitHub).

## Phase 2 notes (handoff)
- scheduler_backtracking: build_context, place/unplace bookkeeping, slot_is_consistent (T4, T5), timetable_cost (T6), build_entries (D9), make_result (always verifies). A quick pre-search check returns proven_infeasible when the window fits no session or one course alone exceeds total/accessible seats (sound proof). stats: nodes, best_cost, exhausted, solutions_found, first_solution_seconds.
- clash: find_clashes(inputs, settings, timetable, skipped=()), apply_choice(inputs, settings, timetable, skipped, course_code, choice), timetable_readiness(inputs, settings), seating_readiness(inputs, timetable, gap=1). Cross-checked against verify_timetable on 600 random timetables.
- Lead fixed one test (test_scheduler.py T2 start test) that assumed all_sessions returned Session objects; test_sessions.py (and PROGRESS) define (date, index) tuples. The assertion itself is unchanged.
- Known issue -> Phase 3 fix (lead decision, refines D16): on generated data MRV+FC's branch-and-bound cannot prove optimality and runs to the time limit. Add a patience rule: stop improving once no better timetable has been found for 5 seconds (stats["stopped_by"] = "exhausted" | "patience" | "time_limit").

## Phase 3 notes (handoff)
- Seating solvers share `solve_all_sessions(method, ...)`: all sessions, one deadline, stop at first failing session; violations name the session "YYYY-MM-DD HH:MM" and say nothing was released (S7).
- S6 reserve in the greedy fill: in a non-accessible room a course may take only remaining − (its flagged students still without an accessible place). Plain checks the flagged rule once the last accessible room (in room order) has its plan.
- Duplicate-effect plans for one room are merged (lowest start row kept). "Proven infeasible" is over the room-plan space with the greedy fill.
- Scheduler MRV+FC now has PATIENCE_SECONDS = 5; stats["stopped_by"] in exhausted / patience / time_limit (plain: first_solution).
- Timings: 500 students MRV+FC seating ≈0.5 s; plain seating 2.6–31 s (may hit 30 s benchmark limit — expected baseline weakness).

## Phase 4 notes (handoff, solver-engineer)
- core/scheduler_ga.py `solve_ga(inputs, settings, time_limit_seconds=60, seed=42, progress_callback=None)`: gene = (date, session_index) per course (sorted course order). Fitness = (hard, T6 cost) lexicographic; hard = T4 per student-day (exams beyond 2 + pairs with index gap < 2) + T5 per slot (seats over, flagged over, courses > 2 x rooms). Tournament 3, uniform crossover 0.90, mutation 0.20 (one course to a random slot), 2 elites, repair = up to REPAIR_COURSES=3 broken courses moved to their least-violating slot (ties: lowest added T6 cost, then random). Early stop PATIENCE_GENERATIONS=30 once best has 0 hard and its cost stops improving. Reuses build_context/place/unplace/added_cost/build_entries/impossible_before_search from scheduler_backtracking. Pre-check failures -> search_limit (stopped_by "pre_check"). stats: generations, best_violations, best_cost, stopped_by in pre_check / time_limit / patience / max_generations.
- core/seating_ga.py `solve_ga(inputs, timetable, gap=1, time_limit_seconds=60, seed=42, progress_callback=None)`: one GA per session, one shared deadline and one rng (S7). Gene per room = index into options [empty, (single course | pair) x best STARTS_PER_ROOM=2 start rows]. Decode = fixed room order + greedy fill with S6 reserve (fill_counts/available_in_room/apply_plan); materialise_session places students. Fitness = (unseated + flagged without accessible place, rooms used). Repair = up to REPAIR_ROOMS=3 unused rooms get a single-course option for the course with most waiting students (accessible room: most flagged waiting). A session stops at 0 hard (no soft goal in the spec). MAX_GENERATIONS applies per session; the callback's generation counts within the current session (0 = first population), so it never exceeds 500; stats["generations"] is the run total, stats["session_generations"] the per-session list. A failing session -> search_limit naming "YYYY-MM-DD HH:MM", nothing released. stats also has rooms_used, seats_used, seat_utilisation, sessions, best_violations, best_cost (rooms used of the last session searched), stopped_by in all_sessions_seated / pre_check / time_limit / max_generations.
- Timings (generate_dataset(500, seed 42), 30 s limit): scheduler GA verified in ~7.6 s (34 generations, cost 505 vs MRV+FC 504); seating GA on the MRV+FC timetable verified in ~0.07 s (every session solved in its first population). With rooms removed until MRV+FC barely fits, the seating GA needs a few generations per session; with repair disabled it can fail, so the repair step matters on tight data.
- After Phase 4: `pytest -q` -> 188 passed (test_ga.py 22 tests, ~16 s).

## Phase 5 notes (handoff)
- core/excel_export.py: timetable_xlsx, seating_xlsx, run_report_txt, human_method_name, human_outcome.
- UI: app.py, pages/1_Timetable_Scheduler.py, pages/2_Seating_Arrangement.py, pages/3_User_Guide.py, core/theme.py (THEME, inject_css, render_sidebar, render_header, render_stepper, severity_badge, downloads_card, step_intro, show_errors, show_looks_good, show_readiness, show_help_example, nav_buttons, format_size), core/user_guide.py (all text), (its session-state helpers now live in core/theme.py).
- Template download buttons sit above each upload form (download_button is not allowed inside st.form).
- Lead browser check (headless Chrome via Playwright, 1280 px and 400 px): all four pages render without exceptions; step 4 CSV upload with a duplicate roll shows the INVALID_INPUT_MESSAGE + error table, valid files show "Looks good"; timetable GA run reaches step 7 verified with timetable.xlsx/run_report.txt/templates; seating MRV run reaches step 7 verified with seating.xlsx.
- .streamlit/config.toml sets gatherUsageStats=false (no internet at run time).

## Phase 7 notes (final)
- Audit (verifier-auditor, mode 2) found: validation crash on non-numeric floors; uploaded end time silently rewritten (T7) and a crash past midnight; stale/wrong outcome text in "What happened"; no run_report for failed runs; core/ui_helpers.py breaking hard rule 2; thin tests; Deploy button visible. Full benchmark found the D24 bug.
- Fixed by owners: solver-engineer (D24 in schedulers/clash/seating; T2 past-midnight guard), verifier-auditor (D24 in verify_timetable T5, flagged as a hard-rule-8 change), core-builder (validation, run report with Reason(s) and skipped exams, generator D24, requirements streamlit>=1.68, toolbarMode minimal), ui-builder (ui_helpers folded into theme.py, honest upload labelling, run_report on failed runs, verify_timetable on uploaded timetables in seating, U7/G8/U9), test-engineer (32 new tests).
- "not_verified" exists only as a run-report/UI label for an uploaded timetable that still has clashes; solvers still return only the 4 outcomes.
- Final: pytest -q -> 255 passed. Lead browser check (headless Chrome, 1280 and 400 px): no exceptions on any page, upload errors shown, both tools run end to end to verified downloads. Full benchmark after fixes: 100% success for every tool/size/method (table in README).
- Remaining known limits: plain seating has no look-ahead and can be slow on tight campuses; MRV+FC scheduler always uses its 5 s patience window on larger data.
