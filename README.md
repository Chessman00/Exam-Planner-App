# Smart Exam Planner

A local Streamlit app with two tools for university exams. Both are constraint satisfaction
problems (CSPs):

* **Timetable Scheduler** - gives every course one exam slot (date + session).
* **Seating Arrangement** - gives every student one seat in every exam.

Each tool can be solved three ways: **plain backtracking**, **backtracking with MRV and
forward checking**, and a **genetic algorithm (GA)**. An independent **verifier** checks every
plan, and a plan is shown or exported only if the verifier finds no violation. It runs
offline on a laptop (CPU only, Python 3.11+; developed on 3.13).

## Install

```
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run the app, the tests, the benchmark

```
streamlit run app.py                                   # the app
pytest -q                                              # all tests
python experiments/benchmark.py                        # full benchmark (can take well over an hour)
python experiments/benchmark.py --sizes 50 --seeds 1   # quick benchmark (a few seconds)
```

Benchmark options: `--sizes 50 100 250 500`, `--seeds 5`, `--time-limit 30`, `--out experiments`.
It writes `experiments/results.csv`, prints a summary table and saves PNG plots to
`experiments/plots/`.

## Sample data and "Load sample data"

`sample_data/` holds a small ready demo: 60 students, 6 courses, 3 rooms, 4 exam days
(09:00-18:00, 30 minute wait). The **Load sample data** button on the home page fills both
tools with it, so you can try everything without any files. The folder is created by
`core/generator.py` (`write_sample_data`) and can be regenerated.

## Input files (CSV, all read as text)

| File | Columns |
|---|---|
| `buildings.csv` | building_id, name, floors, medical_assistance, ramp (true/false) |
| `rooms.csv` | building_id, room_id, floor, rows, columns |
| `blocked.csv` | building_id, room_id, row, column |
| `courses.csv` | course_code, duration_minutes |
| `students.csv` | roll_no, name, requires_accessible_ground_floor (true/false) |
| `attendance_<course_code>.csv` | roll_no (one file per course; the name is case-sensitive) |

Rows and columns are numbered from 1; row 1 is the front. Dates are `YYYY-MM-DD`, times
`HH:MM`. The app offers a template download for every file. A timetable can also be uploaded
as a CSV with columns `date,start,end,course_code`, or as the `timetable.xlsx` this app made.
If any CSV has an error, the app shows "No seating plan can be generated. Fix the CSV errors
below and upload the corrected files." with the file, row, column and a suggested fix, and runs
no solver.

## The three outcomes

1. **invalid_input** - the files have errors; no search is run.
2. **proven_infeasible** - the search was exhausted (or a sound check showed it is impossible):
   no valid plan exists for these inputs.
3. **search_limit** - no verified plan was found in the time limit. This is NOT a proof that
   none exists. (A fourth value, `verified`, means a plan was found and the verifier accepted it.)

The GA can never return "proven_infeasible", because it does not try every plan.

## The rules (short)

Timetable: **T1** inputs; **T2** sessions: with longest exam L and wait w, session k starts at
start + k(L+w); **T3** one exam per course; **T4** at most 2 exams per student per day with a
full session between them; **T5** each session fits the campus seats; **T6** soft goal:
minimise alpha x exam days + beta x students with exams on the same or consecutive days;
**T7** clashes: show the exam, the rule and every valid slot; the user picks one or skips.

Seating: **S1** exams with the same date and start time form a session; **S2** one usable seat
per student, no blocked seats; **S3** at most 2 courses per room, one course per occupied row,
alternating A-B-A-B; **S4** one empty row between occupied rows (gap setting, default 1);
**S5** name order A-Z (case-insensitive), ties by roll number, front to back, left to right;
**S6** flagged students only in ground-floor rooms of a building with a ramp and medical
assistance; **S7** all sessions in one run, nothing released unless every session verifies.

## Decisions D1-D24 in plain words

* **D1** A session is (date, session number). Two exams of one student on a day must be at least 2 session numbers apart.
* **D2** "Consecutive days" means calendar-adjacent exam dates; each affected student is counted once.
* **D3** The scheduler's seat check is only a necessary condition; the seating verifier is the final judge.
* **D4** Occupied rows are start_row, start_row + (gap+1), ... A fully blocked row may be an empty row, never an occupied one.
* **D5** A course may be split over several rooms. Flagged students are placed first; others fill rooms in fixed room order, by name.
* **D6** Scheduler step 4 also takes the campus files (a labelled second section), because T5 needs them.
* **D7** Seating step 1 takes the scheduler's result, an uploaded `timetable.xlsx`, or a CSV `date,start,end,course_code`.
* **D8** Excel day sheets are named `YYYY-MM-DD`.
* **D9** An exam ends at session start + its own duration (sessions are still L + w apart).
* **D10** No section data exists; one attendance file covers all sections of a course.
* **D11** Two courses in one room strictly alternate, so their row counts differ by at most 1.
* **D12** Rows/columns are 1-based, row 1 is the front, column 1 is the left. Room order is (building_id, room_id) as text, case-insensitive.
* **D13** S6 decides which room a flagged student goes to; inside a room the course block is in name order.
* **D14** Clashes show up in an uploaded timetable, after the user moves an exam by hand ("pinned"), and in the seating upload. A solver result that failed verification is never shown as a draft.
* **D15** A skipped exam is removed, listed as "Skipped" in the Summary and run report, and not seated.
* **D16** Plain backtracking stops at its first valid timetable. MRV + FC keeps improving the T6 cost until the search is exhausted or the time limit is hit (refined by the 5-second patience rule below).
* **D17** T6 defaults: alpha = 1, beta = 1 (editable in timetable step 2).
* **D18** The scheduler's capacity check uses gap 1; seating readiness reports any session that no longer fits a larger gap.
* **D19** For an uploaded timetable, seating checks only: each course once, no overlapping exams for a student, no student with 3+ exams a day. Overlapping sessions on one date are rejected.
* **D20** Flags are `true`/`false` (any case); dates `YYYY-MM-DD`; times `HH:MM`; room floor 0 <= floor < building floors; an empty or missing attendance file is an error; duplicate roll_no in a file is an error. Amended: duplicate rows in `blocked.csv` are errors; a student with no courses is allowed silently.
* **D21** Benchmark: 50/100/250/500 students, 5 seeds each, 30 s per run. Seat utilisation = seated students / non-blocked seats in the rooms actually used.
* **D22** Name order uses `str.casefold()`. The "Students" column in the timetable Excel is the enrolment count.
* **D23** Each solver converts its plan to plain dictionaries before calling the verifier, so the verifier never needs `core.models`.
* **D24** In one session the number of courses that have at least one flagged student must be at most 2 x the number of accessible rooms (a room hosts at most 2 courses). This is a necessary condition for S6, added to the T5 check in the solvers, clash/readiness checks and the verifier.

## Benchmark results

Full run: `python experiments/benchmark.py` (sizes 50, 100, 250, 500 students; 5 seeds each;
30 s limit per run), on a cloud CPU. Raw rows are in `experiments/results.csv`, plots in
`experiments/plots/`. Success = a plan that passed the independent verifier. Means use verified runs.

| Tool | Students | Method | Success | Mean time (s) | Exam days | Students with 2 exams on one day | Seat use |
|---|---|---|---|---|---|---|---|
| Scheduler | 50 | Plain | 100% | 0.00 | 3.0 | 50.0 | – |
| Scheduler | 50 | MRV + FC | 100% | 0.24 | 3.0 | 50.0 | – |
| Scheduler | 50 | GA | 100% | 1.04 | 3.0 | 50.0 | – |
| Scheduler | 100 | Plain | 100% | 0.00 | 3.0 | 100.0 | – |
| Scheduler | 100 | MRV + FC | 100% | 5.00 | 3.0 | 100.0 | – |
| Scheduler | 100 | GA | 100% | 1.68 | 3.0 | 100.0 | – |
| Scheduler | 250 | Plain | 100% | 0.00 | 4.0 | 242.6 | – |
| Scheduler | 250 | MRV + FC | 100% | 5.01 | 4.0 | 241.6 | – |
| Scheduler | 250 | GA | 100% | 5.23 | 4.0 | 219.8 | – |
| Scheduler | 500 | Plain | 100% | 0.00 | 4.0 | 482.4 | – |
| Scheduler | 500 | MRV + FC | 100% | 5.01 | 4.0 | 484.2 | – |
| Scheduler | 500 | GA | 100% | 7.70 | 5.0 | 340.4 | – |
| Seating | 50 | Plain | 100% | 0.00 | – | – | 0.433 |
| Seating | 50 | MRV + FC | 100% | 0.00 | – | – | 0.416 |
| Seating | 50 | GA | 100% | 0.01 | – | – | 0.438 |
| Seating | 100 | Plain | 100% | 0.00 | – | – | 0.415 |
| Seating | 100 | MRV + FC | 100% | 0.01 | – | – | 0.448 |
| Seating | 100 | GA | 100% | 0.01 | – | – | 0.480 |
| Seating | 250 | Plain | 100% | 0.01 | – | – | 0.410 |
| Seating | 250 | MRV + FC | 100% | 0.06 | – | – | 0.455 |
| Seating | 250 | GA | 100% | 0.04 | – | – | 0.465 |
| Seating | 500 | Plain | 100% | 0.58 | – | – | 0.411 |
| Seating | 500 | MRV + FC | 100% | 0.82 | – | – | 0.460 |
| Seating | 500 | GA | 100% | 0.07 | – | – | 0.452 |

How to read it:
- MRV + FC takes about 5 s from 100 students up because of the patience rule (D16): it finds a
  first timetable in milliseconds, then keeps trying to lower the T6 cost for 5 s.
- The "2 exams on one day" column counts students with two exams on the SAME date (the
  spec's benchmark metric). T6's beta part also counts adjacent days, which this column
  does not show.
- The generated data packs each programme's exams into few days, so almost every student has
  two exams on one day. Only the GA, which trades one extra exam day (alpha) for fewer
  students with close exams (beta), lowers that count at 250 and 500 students.
- Seat use is about 40-50% because the empty-row rule (S4) leaves every other row empty.
- An earlier run found a real bug: a timetable could pass T5 but have more courses with
  flagged students in one session than the accessible rooms can hold. Decision D24 fixed it,
  and this table is from the run after the fix (re-run after the seating pair-order fix, F1).

## How each algorithm works

**Plain backtracking.** Take the variables in a fixed order and try the values in a fixed
order. If a choice breaks a rule, undo it (backtrack) and try the next value. A rule is only
tested when all the things it involves have been chosen; there is no look-ahead. The scheduler
version stops at its first valid timetable (a true baseline); the seating version stops at its
first solution per session.

**MRV + forward checking + branch-and-bound.** *MRV* (minimum remaining values) picks the
variable with the fewest values still possible, so the most constrained choice is made first
and dead ends appear early. *Forward checking* removes values that a choice makes impossible
for the other variables and stops the branch as soon as one variable has no value left. In the
scheduler this continues as *branch-and-bound*: after the first timetable it keeps searching for
a lower T6 cost, pruning branches already as costly as the best one. Because the search tree is
huge, the **5 second patience rule** stops it once no better timetable has been found for 5
seconds (`stats["stopped_by"]` is "exhausted", "patience" or "time_limit"). If a solution exists
when the time runs out, the outcome is still `verified`. Seating uses MRV (the room with the
fewest useful plans) plus forward checking, one session at a time.

**Genetic algorithm.** Keep a population of complete candidate plans and improve them over
generations. Settings (fixed by the spec): population 100, tournament size 3, crossover 0.90,
mutation 0.20, 2 elites, at most 500 generations, fixed random seed (default 42). Each
generation: pick parents by tournament, mix them (uniform crossover), mutate, repair a few
obvious mistakes, keep the 2 best unchanged (elitism). Fitness is compared lexicographically:
fewer hard-rule violations always wins; the T6 soft cost only breaks ties. Scheduler gene =
the (date, session) of one course; seating gene = the room-pattern choice of one room, with
each session solved as its own small GA under one shared deadline. The scheduler GA stops
early when it has no hard violation and the cost has not improved for 30 generations.

**The independent verifier** (`core/verifier.py`) imports only the standard library and pandas,
never anything from `core/`, and recomputes session times, capacities, accessible rooms and
every rule from the raw inputs. It returns a list of violations; an empty list means verified.
When a solver and the verifier disagree, the verifier wins.

## What every file is for

### Top level
* `app.py` - the home page: title, the two tool cards, "How it works", quick start and the Load sample data button.
* `requirements.txt` - the packages to install (streamlit, pandas, openpyxl, matplotlib, pytest).
* `pytest.ini` - tells pytest to look in the project root for imports.
* `README.md` - this file.
* `.gitignore` - files git should ignore (caches, benchmark output).

### Pages (`pages/`)
* `1_Timetable_Scheduler.py` - the seven-step Timetable Scheduler wizard: dates, daily times and wait, courses, upload students/attendance/campus, readiness check, method + generate, review/fix clashes/download.
* `2_Seating_Arrangement.py` - the seven-step Seating wizard: load timetable, campus, students/attendance, settings (gap, method, time limit), readiness check, generate for all days, review and download.
* `3_User_Guide.py` - a printable page repeating both tools' steps, the quick start and the glossary.

### Core modules (`core/`)
* `__init__.py` - marks `core` as a package.
* `models.py` - plain data classes (Building, Room, Course, Student, Session, TimetableEntry, SeatAssignment, SolverResult ...) plus helpers that turn them into plain dicts for the verifier. No logic.
* `validate_input.py` - reads every CSV as text, checks headers, duplicates, unknown roll numbers, bad flags, blocked seats outside rooms, missing attendance; returns errors with file, row, column, message and fix.
* `sessions.py` - T2 session maths and the room row helpers (usable seats, row patterns, gap rule, accessible rooms, campus capacity).
* `generator.py` - seeded synthetic data (feasible / infeasible / invalid) and the sample data writer/loader.
* `scheduler_backtracking.py` - timetable solvers `solve_plain` and `solve_mrv_fc`, the T6 cost, and helpers the GA and clash module reuse.
* `scheduler_ga.py` - the timetable genetic algorithm.
* `seating_backtracking.py` - seating solvers `solve_plain` and `solve_mrv_fc` (all sessions in one run), plus placement helpers.
* `seating_ga.py` - the seating genetic algorithm.
* `clash.py` - T7 clash finding and fixing (every valid slot for a broken exam, move or skip) and the readiness checks of both tools.
* `verifier.py` - the independent checker for timetables (T2-T5) and seatings (S2-S6).
* `excel_export.py` - builds `timetable.xlsx`, `seating.xlsx` (Summary sheet first, one sheet per day, bold course headings, frozen header, no accessibility flags) and `run_report.txt`.
* `theme.py` - colours, CSS, sidebar, stepper and other shared UI components, plus the session-state helpers (reset functions, Load sample data, uploaded-timetable completion, display tables). Streamlit is used only in `app.py`, `pages/` and `core/theme.py`.
* `user_guide.py` - all guide, help, glossary and step text in one place so wording is easy to edit.

### Tests (`tests/`)
* `conftest.py` - small hand-built campus and fixtures whose answers can be checked by eye.
* `test_sessions.py`, `test_validate_input.py`, `test_verifier.py` - foundations and the verifier.
* `test_scheduler.py`, `test_seating.py`, `test_ga.py` - the three solvers of each tool.
* `test_clash.py` - clash handling (T7) and readiness checks.
* `test_outcomes.py` - the three outcomes.
* `test_excel.py` - the Excel and report output.
* `test_ui.py` - theme, stepper, downloads card, and the pages end to end (Streamlit's test runner).

### Experiments and data
* `experiments/benchmark.py` - runs all three methods of both tools on generated datasets of several sizes and seeds; writes `results.csv`, a summary table and the plots in `experiments/plots/`. Seating uses the MRV + FC timetable for all three methods so they are comparable.
* `sample_data/` - the demo CSV files and `settings.json` (dates, daily times, wait, alpha, beta).
* `.streamlit/config.toml` - hides Streamlit's default page list (we draw our own sidebar), sets the colour theme and switches off usage statistics (no internet at run time).

### Project-management files
* `CLAUDE.md` - the short project rules loaded into every Claude Code session (audience, hard engineering rules, decisions D1-D8).
* `PROGRESS.md` - the running log: phase plan, decisions D1-D24, function signatures, notes handed from one phase to the next.
* `PHASE_PROMPTS.md` - the prompt for each build phase and how the agent team is used.
* `docs/SPEC.md` - the full requirements.
* `.claude/agents/` - the definitions of the helper agents: `core-builder` (data layer, benchmark, README), `test-engineer` (tests), `solver-engineer` (solvers, GA, clashes), `verifier-auditor` (verifier and final audit), `ui-builder` (Streamlit pages), `viva-coach` (read-only viva quizzing).
