# Smart Exam Planner

A local, offline-capable Streamlit application for university exam scheduling and room seating. Both tools model their problem as a **Constraint Satisfaction Problem (CSP)** solved by three user-selectable algorithms (**Plain Backtracking**, **MRV + Forward Checking**, and **Genetic Algorithm**), checked by an **independent verifier**, and executed via a **local job queue and background worker**.

---

## Run Locally

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Open the local URL printed by Streamlit (default `http://localhost:8501`). Press **Load sample data** on the home page to try both tools immediately without uploading files.

---

## Tests, Benchmark, Load Test & Manual Commands

```bash
pytest -q                                                       # Full test suite
python experiments/benchmark.py                                 # Full benchmark (50/100/250/500 students, 5 seeds, 30s)
python experiments/benchmark.py --sizes 50 --seeds 1 --time-limit 10  # Quick benchmark check
python experiments/load_test.py                                 # 10 concurrent queued jobs (throughput & latency plot)
python experiments/generate_manual.py                           # Regenerate USER_MANUAL.md from core/user_guide.py
```

For optional dev tools (Playwright screenshot capture & coverage): `pip install -r requirements-dev.txt`.

---

## Benchmark & Load Test Results

### Multi-Size Benchmark (`50, 100, 250, 500` students, `1` seed, `10s` time limit, queued execution)

| Tool | Students | Method | Success | Queue Wait (s) | Solve Time (s) | Exam Days | 2-in-Day | Rooms Used | Seat Use |
|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| Scheduler | 50 | `plain` | 100% | 0.188 | 0.021 | 3.0 | 50.0 | – | – |
| Scheduler | 50 | `mrv_fc` | 100% | 0.175 | 0.523 | 3.0 | 50.0 | – | – |
| Scheduler | 50 | `ga` | 100% | 0.181 | 2.361 | 3.0 | 50.0 | – | – |
| Scheduler | 100 | `plain` | 100% | 0.132 | 0.020 | 3.0 | 100.0 | – | – |
| Scheduler | 100 | `mrv_fc` | 100% | 0.193 | 5.018 | 3.0 | 100.0 | – | – |
| Scheduler | 100 | `ga` | 100% | 0.198 | 4.093 | 3.0 | 100.0 | – | – |
| Scheduler | 250 | `plain` | 100% | 0.103 | 0.087 | 4.0 | 243.0 | – | – |
| Scheduler | 250 | `mrv_fc` | 100% | 0.162 | 5.092 | 4.0 | 236.0 | – | – |
| Scheduler | 250 | `ga` | 0% (`limit_reached`) | 0.156 | 10.476 | – | – | – | – |
| Scheduler | 500 | `plain` | 100% | 0.049 | 0.988 | 4.0 | 489.0 | – | – |
| Scheduler | 500 | `mrv_fc` | 100% | 0.167 | 6.024 | 4.0 | 485.0 | – | – |
| Scheduler | 500 | `ga` | 0% (`limit_reached`) | 0.161 | 10.084 | – | – | – | – |
| Seating | 50 | `plain` | 100% | 0.180 | 0.004 | – | – | 2.0 | 0.449 |
| Seating | 50 | `mrv_fc` | 100% | 0.192 | 0.004 | – | – | 2.0 | 0.449 |
| Seating | 50 | `ga` | 100% | 0.160 | 0.228 | – | – | 3.0 | 0.465 |
| Seating | 100 | `plain` | 100% | 0.195 | 0.010 | – | – | 4.0 | 0.404 |
| Seating | 100 | `mrv_fc` | 100% | 0.197 | 0.010 | – | – | 5.0 | 0.330 |
| Seating | 100 | `ga` | 100% | 0.164 | 0.454 | – | – | 5.0 | 0.544 |
| Seating | 250 | `plain` | 0% (`limit_reached`) | 0.146 | 10.000 | – | – | – | – |
| Seating | 250 | `mrv_fc` | 100% | 0.160 | 0.069 | – | – | 9.0 | 0.438 |
| Seating | 250 | `ga` | 100% | 0.149 | 1.111 | – | – | 9.0 | 0.497 |
| Seating | 500 | `plain` | 0% (`limit_reached`) | 0.168 | 10.000 | – | – | – | – |
| Seating | 500 | `mrv_fc` | 100% | 0.167 | 1.012 | – | – | 21.0 | 0.444 |
| Seating | 500 | `ga` | 100% | 0.143 | 4.186 | – | – | 18.0 | 0.506 |

Plots are saved in `experiments/plots/` (`scheduler_success_rate.png`, `scheduler_mean_time.png`, `scheduler_exam_days.png`, `scheduler_two_in_a_day.png`, `seating_success_rate.png`, `seating_mean_time.png`, `seating_rooms_used.png`, `seating_seat_utilisation.png`, `queue_wait_vs_solve_time.png`).

### Concurrent Load Test (`10` concurrent jobs, `50` students)

| Metric | Value |
|---|---|
| Jobs submitted / succeeded | `10` / `10` |
| Total wall time | `5.846 s` |
| Throughput | `1.711 jobs/s` |
| Mean queue wait | `2.041 s` |
| Mean solve time | `0.521 s` |
| Mean total latency (p95) | `2.619 s` (`5.794 s`) |

Plot saved to `experiments/plots/load_test_latency.png`.

---

## File Inventory

### Top Level
* `app.py` — Home page with inline-SVG hero, tool cards, 3-step guide, quick start, and Load sample data dialog.
* `ui_components.py` — Shared Streamlit UI components bridging `app.py` / `pages/` to `cloud/jobs.py` (bundled font-face, sidebar, status bar, stepper, dialogs, DataFrame tables).
* `requirements.txt` — Pinned Python runtime dependencies (`streamlit`, `pandas`, `openpyxl`, `matplotlib`, `pytest`).
* `requirements-dev.txt` — Optional development dependencies (`playwright`, `pytest-cov`).
* `pytest.ini` — Pytest root path and `tests/` test discovery config.
* `.env.example` — Template documenting all `LOCAL` mode environment variables.
* `.gitignore` — Excludes caches, `.venv/`, `.env`, SQLite DB, runtime logs/outputs, and generated experiment outputs.
* `.streamlit/config.toml` — Indigo theme tokens, `showSidebarNavigation = false`, `maxUploadSize = 10`, `enableXsrfProtection = true`, `gatherUsageStats = false`.
* `README.md` — Project overview, setup/run commands, benchmark/load results, file inventory, rule-to-test map, and viva cheat sheet.
* `ARCHITECTURE.md` — Mermaid architecture diagram, viva overview, and `Storage`/`Database`/`JobQueue` extension seam.
* `SECURITY.md` — Local-mode security posture (uploads, path safety, XSRF, formula injection, PII-free logs).
* `USER_MANUAL.md` — Printable manual generated directly from `core/user_guide.py` by `experiments/generate_manual.py`.
* `SPEC.md` / `EXAM_PLANNER_APP_PROMPT.md` — Authoritative project specification.
* `PROGRESS.md` — Phase-by-phase build log, bug fixes, and test counts.
* `CHANGELOG.md` / `CLAUDE.md` / `PHASE_PROMPTS.md` — Baseline history and development workflow notes.

### Pages (`pages/`)
* `pages/1_Timetable_Scheduler.py` — 7-step queued Timetable Scheduler wizard, readiness warnings, live polling, clash fixing, `?run=` restore, and verified downloads.
* `pages/2_Seating_Arrangement.py` — 7-step queued Seating Arrangement wizard, handoff adoption, live polling, HTML/CSS room seat map, and verified download.
* `pages/3_Run_History.py` — Metadata-only Run History table with filters, `?run=` links, and resubmit-as-new-run for dead-lettered/failed jobs.
* `pages/4_System_Status.py` — Live queue length, worker health, job status counts, success rate, and average wait/solve durations.
* `pages/5_User_Guide.py` — Printable in-app manual rendered from `core/user_guide.py`.

### Core (`core/`)
* `core/__init__.py` — Package marker for pure domain/solver/UI-constant modules.
* `core/models.py` — Dataclasses (`Building`, `Room`, `Course`, `Student`, `TimetableEntry`, `SeatAssignment`, `SolverResult`) and dict converters.
* `core/clean_input.py` — Pure CSV formatting cleaners (whitespace, empty rows, exact duplicates, course uppercase, booleans, dates, times, blocked dedupe).
* `core/validate_input.py` — Strict schema/type/range/cross-file CSV and Excel timetable validators plus CSV header templates.
* `core/sessions.py` — T1 session grid arithmetic, S1 overlapping-window grouping, S4 row patterns, accessibility, and room sorting keys.
* `core/decoder.py` — Deterministic S3–S6 room-value domain generator and student seat allocator shared by all seating solvers.
* `core/scheduler_backtracking.py` — Plain backtracking (`solve_plain`), MRV + forward checking + branch-and-bound (`solve_mrv_fc`), and T5 soft cost (`timetable_cost`).
* `core/scheduler_ga.py` — Seeded timetable genetic algorithm (`solve_ga`) with lexicographic `(hard, soft)` ranking and progress callback.
* `core/seating_backtracking.py` — Plain backtracking (`solve_plain`) and MRV + forward checking (`solve_mrv_fc`) across all sessions in one run.
* `core/seating_ga.py` — Seeded seating genetic algorithm (`solve_ga`) optimizing `(hard_violations, rooms_used, unused_seats)`.
* `core/clash.py` — T6 clash detection/repair (`find_clashes`, `valid_slots_for`, `apply_choice`) and informational readiness checks (`timetable_readiness`, `seating_readiness`).
* `core/verifier.py` — Independent rule checker (`verify_timetable`, `verify_seating`) using only stdlib + pandas.
* `core/excel_export.py` — Verified workbook/CSV generators (`timetable_xlsx`, `timetable_csv`, `seating_xlsx`) with formula-injection protection.
* `core/generator.py` — Seeded synthetic datasets (`generate_dataset`, `write_sample_data`, `load_sample_data`) for feasible/infeasible/invalid cases.
* `core/theme.py` — Pure CSS tokens (light/dark WCAG AA), Okabe-Ito course colors, inline SVGs, KPI cards, calendar grid, and seat map HTML builders.
* `core/user_guide.py` — Centralized UI step instructions, glossary, outcome messages, and `render_user_manual_markdown()`.

### Jobs Layer (`cloud/`)
* `cloud/__init__.py` — Package docstring for LOCAL jobs layer and cloud seam.
* `cloud/config.py` — Pure-stdlib `.env` + environment config loader (`AppConfig`, `load_config`).
* `cloud/interfaces.py` — Abstract `Storage`, `Database`, `JobQueue` interfaces, outcome enums, and PII-free violation summarizer.
* `cloud/storage.py` — `LocalStorage` writing sanitized per-run outputs atomically via temp file + `os.fsync` + `os.replace`.
* `cloud/database.py` — `LocalDatabase` on SQLite WAL with atomic conditional claims, heartbeats, retries/dead-letter, queue position, and benchmark storage.
* `cloud/queue.py` — `LocalJobQueue` delegating `enqueue`/`receive`/`delete`/`dead_letter`/`queue_length` to SQLite `jobs`.
* `cloud/worker.py` — `LocalWorker` single daemon thread with module-level start guard, periodic heartbeats, 1s progress throttling, and health strings.
* `cloud/logging_setup.py` — Thread-safe JSON-lines logger (`JobLogger`) writing PII-free lifecycle events to `logs/jobs.log`.
* `cloud/jobs.py` — Thin UI adapter exposing in-process quick calls and queued Generate job submission/status/restore APIs.

### Assets, Experiments, Data & Tests
* `assets/fonts/SourceSans3-Regular.woff2` — Offline bundled open-licence font inlined via `@font-face`.
* `docs/screenshots/` — Visual QA renders across `400/768/1366/1920px` in light and dark themes.
* `experiments/benchmark.py` — Queued multi-size/multi-method benchmark runner, CSV writer, and plot generator.
* `experiments/load_test.py` — 10-job concurrent submission throughput/latency test and plot generator.
* `experiments/generate_manual.py` — Script generating `USER_MANUAL.md` from `core/user_guide.py`.
* `sample_data/` (`clean/` & `messy/`) — 60-student demo CSVs and `settings.json` plus messy formatting variant.
* `tests/conftest.py` & `tests/test_*.py` — Pytest suites covering cleaning, validation, sessions, solvers, clashes, outcomes, verifier, Excel/CSV, contracts, jobs layer, and `AppTest` UI.

---

## Rules, Verifier Checks & Jobs-Layer Mapping

### Timetable & Seating Rules (`T1`–`T7`, `S1`–`S7`)

| Code | Requirement | Implementing Function(s) | Test(s) |
|---|---|---|---|
| **T1** | Session grid `start + k(L + w)` & whole-minute check | `core.sessions.sessions_per_day`, `session_times`, `parse_time` | `tests/test_sessions.py::test_five_sessions_for_120_minute_exams`, `tests/test_timetable_phase2.py::test_sessions_reject_non_whole_minute_times` |
| **T2** | One `(date, session)` per course on chosen dates | `core.scheduler_backtracking.solve_plain`, `solve_mrv_fc`, `core.scheduler_ga.solve_ga` | `tests/test_scheduler.py::test_one_entry_per_course_t3`, `test_start_is_a_session_start_t2` |
| **T3** | Max 2 exams/day per student with >=1 session gap | `core.scheduler_backtracking.valid_slots_for_course`, `core.clash.t4_problems` | `tests/test_scheduler.py::test_student_limits_t4`, `tests/test_clash.py::test_three_exams_in_a_day_is_t4`, `test_consecutive_sessions_is_t4` |
| **T4** | Session capacity, accessible seats & MRV seating check | `core.scheduler_backtracking.check_sessions_seatable`, `core.clash.t5_problems` | `tests/test_scheduler.py::test_session_capacity_t5`, `test_d24_solvers_never_overload_accessible_rooms`, `tests/test_timetable_phase2.py::test_t4_mrv_seating_blocks_unseatable_single_session` |
| **T5** | Soft objective `alpha * days + beta * close_students` | `core.scheduler_backtracking.timetable_cost`, `core.verifier.compute_timetable_soft_cost` | `tests/test_scheduler.py::test_mrv_fc_cost_not_worse_than_plain_t6`, `test_beta_each_student_once_even_with_three_exams` |
| **T6** | Clash listing, valid slots, pick/skip & recheck | `core.clash.find_clashes`, `valid_slots_for`, `apply_choice` | `tests/test_clash.py::test_every_valid_slot_removes_the_clash_t7`, `tests/test_timetable_phase2.py::test_clash_pick_or_skip_and_recheck` |
| **T7** | Handoff "Send to Seating" into Seating wizard | `pages/1_Timetable_Scheduler.py` (`handoff_timetable`, `handoff_inputs`) | `tests/test_ui.py::test_sample_data_end_to_end_queued_both_tools_and_run_restore` |
| **S1** | Union overlapping `[start, start+duration)` into sessions | `core.sessions.group_overlapping_sessions` | `tests/test_timetable_phase2.py::test_sample_data_scheduler_passes_seating_s1` |
| **S2** | Every enrolled student seated once; no blocked/shared seats | `core.decoder.decode_session`, `core.verifier.check_s2_*` | `tests/test_seating.py::test_conftest_data_verified_and_all_rules` |
| **S3** | `1..max_courses_per_room` courses/room, 1/row, rotating | `core.decoder.allocate_room_value`, `core.verifier.check_s3_courses_and_rows` | `tests/test_seating.py::test_two_courses_in_one_session_alternate`, `tests/test_verifier.py::test_s3_three_courses_in_one_room` |
| **S4** | Exactly `gap` empty rows; fully blocked rows never occupied | `core.sessions.pattern_positions`, `row_patterns` | `tests/test_sessions.py::test_three_row_room_gap_one_allows_rows_one_and_three_only`, `tests/test_seating.py::test_three_row_room_gap_one_uses_rows_1_and_3` |
| **S5** | Room order `(building_id, floor, room_id)`; flagged first, A-Z | `core.sessions.room_order_key`, `core.decoder.split_students` | `tests/test_seating.py::test_name_order_case_insensitive_tie_by_roll` |
| **S6** | Flagged only on floor 0 with ramp & medical assistance | `core.sessions.is_accessible_room`, `core.decoder.allocate_room_value` | `tests/test_seating.py::test_flagged_students_in_accessible_rooms_only`, `tests/test_outcomes.py::test_flagged_exceed_accessible_seats_proven_infeasible` |
| **S7** | All sessions in one run; 1 failure blocks release & names session | `core.seating_backtracking._solve_with_mode`, `core.seating_ga.solve_ga` | `tests/test_seating.py::test_all_sessions_seated_in_one_run`, `tests/test_outcomes.py::test_one_failing_session_blocks_whole_release` |

### Independent Verifier Checks (`VT1`–`VT5`, `S2`–`S6`) & Cleaning/Validation

| Check / Rule | Function in `core/verifier.py` / `core/` | Test(s) |
|---|---|---|
| **VT1** | `check_t2_session_times`, `read_timetable_rows` | `tests/test_timetable_phase2.py::test_verifier_vt1_through_vt5_check_ids` |
| **VT2** | `check_t2_session_times`, `check_t3_one_exam_per_course` | `tests/test_verifier.py::test_t2_date_outside_exam_dates`, `test_t3_course_missing` |
| **VT3** | `check_t4_daily_limit`, `check_t4_session_gap` | `tests/test_verifier.py::test_t4_three_exams_in_one_day`, `test_t4_consecutive_sessions` |
| **VT4** | `check_t5_capacity`, `check_t5_flagged_courses` | `tests/test_verifier.py::test_t5_session_with_more_students_than_usable_seats`, `test_t5_flagged_courses_exceed_twice_accessible_rooms` |
| **VT5** | `compute_timetable_soft_cost`, `verify_timetable` | `tests/test_timetable_phase2.py::test_verifier_vt1_through_vt5_check_ids` |
| **S2 (V2–V4)** | `check_s2_coverage`, `check_s2_one_seat_per_session`, `check_s2_seats_exist_and_free`, `check_s2_names_match`, `check_s2_room_not_double_booked` | `tests/test_verifier.py::test_s2_missing_student`, `test_s2_seat_used_twice`, `test_s2_blocked_seat_used`, `test_s2_room_double_booked_by_overlapping_sessions` |
| **S3 (V5–V7)** | `check_s3_courses_and_rows` | `tests/test_verifier.py::test_s3_three_courses_in_one_room`, `test_s3_two_courses_in_one_row`, `test_s3_same_course_in_adjacent_occupied_rows_of_a_two_course_room` |
| **S4 (V8)** | `check_s4_row_gaps` | `tests/test_verifier.py::test_s4_occupied_rows_one_and_two`, `test_s4_gap_setting_is_respected` |
| **S5 (V9)** | `check_s5_order_and_fill` | `tests/test_verifier.py::test_s5_students_not_in_name_order`, `test_s5_hole_before_last_row` |
| **S6 (V10)** | `check_s6_accessibility` | `tests/test_verifier.py::test_s6_flagged_student_on_floor_one`, `test_s6_flagged_student_in_building_without_ramp` |
| **Cleaning & CSV** | `core.clean_input.clean_all`, `core.validate_input.validate_all` | `tests/test_clean_input.py`, `tests/test_validate_input.py` |
| **Excel & CSV** | `core.excel_export.timetable_xlsx`, `timetable_csv`, `seating_xlsx` | `tests/test_excel.py`, `tests/test_timetable_phase2.py::test_timetable_xlsx_formula_injection_stored_as_string` |

### Jobs Layer (`cloud/`)

| Requirement | Implementation | Test(s) |
|---|---|---|
| Config & `.env` validation | `cloud.config.load_config` | `tests/test_jobs_layer.py::test_config_loads_defaults_dotenv_and_rejects_bad_mode` |
| Abstract `Storage` / `Database` / `JobQueue` contracts | `cloud.storage.LocalStorage`, `cloud.database.LocalDatabase`, `cloud.queue.LocalJobQueue` | `tests/test_cloud_contracts.py::test_local_storage_satisfies_contract`, `test_local_database_satisfies_contract`, `test_local_queue_satisfies_contract` |
| Atomic claim (no duplicate execution) | `LocalDatabase.claim_next_job`, `claim_job` | `tests/test_jobs_layer.py::test_duplicate_claim_runs_once_under_concurrency` |
| Stale heartbeat reclamation | `LocalDatabase.heartbeat`, `claim_next_job` | `tests/test_jobs_layer.py::test_stale_heartbeat_is_reclaimed_but_fresh_is_not` |
| 3 failures -> dead-letter & cleanup | `LocalDatabase.fail_job_attempt`, `LocalWorker`, `jobs.resubmit_job` | `tests/test_jobs_layer.py::test_three_failures_dead_letter_and_clear_outputs` |
| Stored seed determinism & unverified safety | `cloud.jobs.execute_job_payload` | `tests/test_jobs_layer.py::test_stored_seed_produces_identical_outputs`, `test_unverified_outcomes_write_no_download_files` |
| PII-free JSON job logging | `cloud.logging_setup.JobLogger` | `tests/test_jobs_layer.py::test_end_to_end_timetable_and_seating_jobs_with_clean_logs` |
| Single worker guard & health strings | `cloud.worker.start_worker_once`, `LocalWorker.health` | `tests/test_jobs_layer.py::test_single_worker_guard_and_health_strings` |
| UI quick calls vs queued Generate & `?run=` restore | `cloud.jobs`, `app.py`, `pages/1..5` | `tests/test_jobs_layer.py::test_quick_calls_do_not_enqueue_and_core_stays_clean`, `tests/test_ui.py::test_sample_data_end_to_end_queued_both_tools_and_run_restore` |

---

## Viva Cheat Sheet — AI & Architecture

1. **Why model both tools as Constraint Satisfaction Problems (CSPs)?**
   Both timetable scheduling (variables = courses, domains = `(date, session)` slots) and seating arrangement (variables = `(session, room)` pairs, domains = valid room course-tuple allocations) are finite discrete assignments governed by strict hard rules (`T1`–`T4`, `S1`–`S6`). Formulating them as CSPs cleanly separates declarative constraint checking from search strategy, making completeness, infeasibility proofs, and verification explicit.

2. **MRV + Forward Checking vs Plain Backtracking:**
   Plain backtracking visits variables in a fixed order and detects conflicts only after assigning variables, leading to exponential thrashing on tight instances (for example, `plain` times out on 250- and 500-student seating in our benchmark). **MRV (Minimum Remaining Values)** always picks the most constrained variable next (fewest legal slots or fewest feasible room patterns), failing fast on bottlenecks, while **Forward Checking** prunes conflicting values from unassigned neighbors immediately after each step. Combined with branch-and-bound on the T5 cost, MRV + FC finds optimal or near-optimal plans orders of magnitude faster.

3. **Why a Genetic Algorithm (GA), and why can it never return `proven_infeasible`?**
   Backtracking explores systematically, whereas a GA searches globally across a population of 100 complete candidate assignments using tournament selection (`k=3`), uniform crossover (`0.90`), mutation (`0.20`), and elitism (`2`). By comparing fitness lexicographically as `(hard_violations, soft_cost)`, the GA repairs hard constraints first and then trades off soft objectives (such as packing seating into fewer rooms: 18 vs 21 at 500 students). Because a GA is stochastic and incomplete—it samples rather than exhausting the search space—timing out only proves it found no solution within the budget (`limit_reached`), never that no solution exists (`proven_infeasible`).

4. **How does the independent verifier prove correctness?**
   `core/verifier.py` imports **only the Python standard library and pandas**—never `core/decoder.py`, `core/sessions.py`, or any solver. It recomputes session windows, capacities, accessibility, row gaps, alternating courses, and student name ordering directly from the raw inputs. A plan is accepted and exported **only if the verifier returns zero violations**; if a solver and the verifier ever disagree, the verifier always wins.

5. **Why use a job queue and background worker even in LOCAL mode?**
   Running a CSP solver inside a Streamlit rerun blocks the UI thread and breaks live status/progress feedback. Submitting `Generate` requests to a SQLite-backed `JobQueue` processed by a single daemon `LocalWorker` keeps the UI responsive via 1-second `st.fragment` polling, prevents overlapping CPU-heavy solves from thrashing the laptop, records full `Run History` with `?run=` restore, and establishes clean `Storage`/`Database`/`JobQueue` seams for future cloud deployment without rewriting `core/` or `pages/`.
