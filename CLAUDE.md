# Smart Exam Planner — project rules for Claude Code

This file is loaded into every session and every subagent, so it is kept short.
The full requirements live in `docs/SPEC.md`. Read only the sections you need.

## What we are building
A local Streamlit app with two CSP tools (Timetable Scheduler, Seating Arrangement),
each solved three ways: plain backtracking, MRV + forward checking, and a GA.
An independent verifier checks every plan before release. Full spec: `docs/SPEC.md`.

## Who it is for
A university student who must explain every line in a viva. Therefore:
- Simple, readable Python 3.11. Clear names. A docstring on every function saying
  what it does, its inputs and outputs, and which rule (T1-T7, S1-S7) it enforces.
- No clever one-liners, no metaprogramming, no unnecessary classes or abstraction layers.
- Comments explain WHY, not WHAT. Reference rule codes in comments, e.g. `# T4: ...`.
- Do NOT add features that are not in `docs/SPEC.md`.

## Hard engineering rules
1. `core/verifier.py` imports ONLY the standard library and pandas. It must never import
   anything from `core/` (no sessions, models, solvers, clash). It recomputes everything
   from the raw inputs. A test enforces this by parsing its imports.
2. Solvers, verifier, clash handling and Excel export never import streamlit.
   All UI lives in `app.py`, `pages/`, and `core/theme.py`.
3. Every solver returns a result object with `outcome` in
   {"verified", "invalid_input", "proven_infeasible", "search_limit"}.
   A plan is shown or exported ONLY if the verifier returned zero violations.
4. All randomness uses an explicit seeded `random.Random(seed)`; default seed 42.
5. Every solver run takes a `time_limit_seconds` (default 60).
6. `roll_no` is always read as text (`dtype=str`).
7. Never weaken, skip or delete a test to make it pass. If a test looks wrong,
   stop and report it to the lead with the reason.
8. When a solver and the verifier disagree, trust the verifier and fix the solver.
   Change the verifier only if it contradicts `docs/SPEC.md`, and say so explicitly.

## Interpretation decisions (defaults; the student may change these in Phase 0)
- D1 Sessions: a session is (date, session_index). Two exams of one student on the same
  day must have session indices that differ by at least 2 (T4).
- D2 Soft cost (T6): "consecutive days" means two calendar-adjacent exam dates.
  Each affected student is counted once.
- D3 Scheduler capacity check (T5): for each session, enrolment <= sum over rooms of the
  best usable-seat count under the row/gap rules, and flagged students <= usable seats in
  eligible ground-floor rooms, and number of courses <= 2 x number of rooms. This is a
  necessary condition only; the seating verifier is the final judge. Say this in comments.
- D4 Row pattern (S3, S4): occupied rows are start_row, start_row + (gap+1), ...
  A fully blocked row can sit in an empty position but never in an occupied position.
  A seating gene = (course or course pair, start_row, number of occupied rows) per room.
- D5 A course may be split across several rooms in one session. Flagged students are
  placed first (S6); remaining students fill rooms in a fixed room order, each room/course
  block in name order A-Z, case-insensitive, ties by roll_no (S5).
- D6 Timetable Scheduler step 4 also accepts the campus files (buildings, rooms, blocked),
  because T5 needs them. The step title stays "Upload students and attendance"; campus is
  a clearly labelled second section on that step.
- D7 Seating step 1 accepts the scheduler's result from session state, or an uploaded
  `timetable.xlsx` produced by this app, or a CSV with columns date, start, end, course_code.
- D8 Day sheets in Excel are named YYYY-MM-DD.

## Workflow
- Work in phases (see `PHASE_PROMPTS.md`). One phase per session; run `/clear` between phases.
- At the end of every phase, update `PROGRESS.md`: what was built, files touched,
  test status, open questions. The next phase starts by reading it instead of re-reading code.
- Run `pytest -q` (or the relevant test file) before declaring any phase done.
- Keep test output short when reporting: failing test names and the key error line only.

## Commands
- Install: `pip install -r requirements.txt`
- App: `streamlit run app.py`
- Tests: `pytest -q`
- Benchmark: `python experiments/benchmark.py`
