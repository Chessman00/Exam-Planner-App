# Smart Exam Planner — Claude Code phase prompts

## Setup (once)
1. Copy everything in this kit into an empty project folder: `CLAUDE.md`, `PHASE_PROMPTS.md`,
   `docs/SPEC.md` and the `.claude/agents/` folder (it is hidden; make sure it is copied).
2. Create a venv and run `pip install streamlit pandas openpyxl matplotlib pytest`.
3. Run `git init` and commit after every phase, so a bad phase can be undone.
4. Start Claude Code in the folder on Sonnet: `claude --model sonnet`.
   The main session is the **lead**. It plans, delegates and checks. It does not write the
   hard code itself.
5. Type `/agents` to confirm the six agents are listed.

## The team
| Agent | Model | Does |
|---|---|---|
| lead (main session) | Sonnet | Plans each phase, delegates, reviews reports, updates PROGRESS.md |
| core-builder | Sonnet | Models, validation, sessions, generator, Excel, benchmark, README |
| test-engineer | Sonnet | Writes tests from the spec, runs them, reports failures briefly |
| solver-engineer | **Opus, high** | Backtracking, MRV + FC, both GAs, clash handling |
| verifier-auditor | **Opus, high** | Independent verifier, final rule audit |
| ui-builder | Sonnet | Streamlit pages, theme, stepper, guide text |
| viva-coach | Sonnet | Read-only; quizzes the student on finished files |

Only two agents use Opus, and only for the parts where mistakes are expensive.
If Opus is not available on your plan, change `model: opus` to `model: sonnet` in those two
files and keep `effort: high`.

## Usage rules (to save Pro limits)
- One phase per session. Run `/clear` after each phase; `PROGRESS.md` carries the handoff.
- Never paste the whole spec. Agents read only the SPEC sections they need.
- Phases run one at a time. Do not ask for parallel agents; it multiplies usage.
- If a phase hits your usage limit, wait for the reset and resume with:
  "Read PROGRESS.md and continue the current phase from where it stopped."

---

## Phase 0 — Plan and confirm decisions (lead only, no code)
```
You are the lead for this project. Read CLAUDE.md and docs/SPEC.md once.
Do not write any code and do not call any subagent in this phase.

1. List any contradictions or gaps in docs/SPEC.md that CLAUDE.md's decisions D1-D8 do
   not already settle. For each, propose a default.
2. Write PROGRESS.md containing: the phase plan below, the final list of decisions,
   the public function signatures each core module will expose (names, parameters,
   return types, one line each), and the data each page keeps in st.session_state.
3. Then stop and show me the open questions so I can answer them.

Phase plan: 1 foundation + verifier, 2 timetable solvers + clash, 3 seating solvers,
4 genetic algorithms, 5 Excel + UI, 6 benchmark + README, 7 independent audit + fixes.
```
Answer its questions, then commit. `/clear`.

## Phase 1 — Foundation, tests and verifier
```
You are the lead. Read CLAUDE.md and PROGRESS.md. This phase: foundation and verifier.
Run the subagents one after another, not in parallel.

1. Use the test-engineer subagent to write tests/test_sessions.py,
   tests/test_validate_input.py and tests/test_verifier.py from the SPEC, including the
   verifier-independence test and the 3-row-room test.
2. Use the core-builder subagent to write core/models.py, core/sessions.py,
   core/validate_input.py, core/generator.py and sample_data/.
3. Use the verifier-auditor subagent (mode 1) to write core/verifier.py independently.
4. Use the test-engineer subagent to run pytest -q and report failures.
5. Send each failure to the agent that owns the failing file. Repeat until green.
6. Update PROGRESS.md (files, signatures, test status) and give me a 5-line summary.
```
Commit. `/clear`.

## Phase 2 — Timetable solvers and clash handling
```
You are the lead. Read CLAUDE.md and PROGRESS.md. This phase: timetable backtracking
(plain and MRV + forward checking) and clash handling (T1-T7). No GA yet.

1. test-engineer: write tests/test_scheduler.py, tests/test_clash.py and the
   timetable parts of tests/test_outcomes.py.
2. solver-engineer: write core/scheduler_backtracking.py and core/clash.py.
3. test-engineer: run the suite and report.
4. Route failures to solver-engineer until green. Never let anyone weaken a test.
5. Update PROGRESS.md and summarise in 5 lines.
```
Commit. `/clear`.

## Phase 3 — Seating solvers
```
You are the lead. Read CLAUDE.md and PROGRESS.md. This phase: seating backtracking
(plain and MRV + forward checking) for all dates and sessions in one run (S1-S7).

1. test-engineer: write tests/test_seating.py and the seating parts of
   tests/test_outcomes.py (including: one failing session blocks the whole release
   and the report names that session).
2. solver-engineer: write core/seating_backtracking.py.
3. test-engineer: run the suite and report. Route failures to solver-engineer until green.
4. Update PROGRESS.md and summarise in 5 lines.
```
Commit. `/clear`.

## Phase 4 — Genetic algorithms
```
You are the lead. Read CLAUDE.md and PROGRESS.md. This phase: core/scheduler_ga.py and
core/seating_ga.py with the exact GA settings from the SPEC and a progress_callback.

1. test-engineer: add GA tests: fixed seed gives identical results; the GA returns only
   verified plans; the GA never returns proven_infeasible; it respects the time limit.
2. solver-engineer: write both GA modules.
3. test-engineer: run the full suite and report. Route failures until green.
4. Update PROGRESS.md and summarise in 5 lines.
```
Commit. `/clear`.

## Phase 5 — Excel export and the Streamlit UI
```
You are the lead. Read CLAUDE.md and PROGRESS.md. This phase: Excel output, run report
and the full interface (U1-U9, G1-G8).

1. test-engineer: write tests/test_excel.py and tests/test_ui.py (AppTest).
2. core-builder: write core/excel_export.py (timetable.xlsx, seating.xlsx, run_report.txt).
3. ui-builder: write core/theme.py, core/user_guide.py, app.py and all three pages.
4. test-engineer: run the full suite and report. Route failures until green.
5. Tell me exactly how to open the app and which flow to click through by hand, including
   a check at ~400 px browser width.
6. Update PROGRESS.md and summarise in 5 lines.
```
Click through the app yourself before committing. `/clear`.

## Phase 6 — Benchmark and README
```
You are the lead. Read CLAUDE.md and PROGRESS.md.
Use core-builder to write experiments/benchmark.py (50, 100, 250, 500 students; all
three methods for both tools; success rate, time, exam days used, students with two exams
in a day, seat utilisation; saves plots to experiments/plots/) and README.md with install,
run, test and benchmark commands and a plain-English explanation of every file.
Run the benchmark once at the smallest size to prove it works. Report the result table.
```
Commit. `/clear`.

## Phase 7 — Independent audit and final fixes
```
You are the lead. Read CLAUDE.md and PROGRESS.md.
1. Use the verifier-auditor subagent in mode 2 to audit the whole project against
   docs/SPEC.md and return the pass/fail table with evidence.
2. For each failure, send it to the owning agent to fix. Re-run pytest -q after each fix.
3. Finish with: the final audit table, test counts, and any requirement still not met.
```
Commit.

---

## Reusable prompts

**Repair loop (any time tests fail):**
```
Use test-engineer to run pytest -q. For each failing test, decide which file is at fault
using the SPEC as the judge, and send it to the agent that owns that file. Do not edit
tests unless test-engineer shows a test contradicts the SPEC, and tell me if that happens.
```

**Viva practice (after each phase, before moving on):**
```
Use the viva-coach subagent on core/<file>.py.
```
Answer the questions out loud without looking at the code, then check the model answers.
If you can't explain something, ask the lead to simplify that code before going on.
