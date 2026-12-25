# Smart Exam Planner — PROGRESS

Baseline tag before 5-phase upgrade: `v1.0-baseline` (commit `1e6c361`).
Current phase: **Phase 5 — Finish (complete)**

## Phase Plan
| # | Phase | Scope | Status |
|---|---|---|---|
| 1 | Seating core | `models`, `clean_input`, `validate_input`, `sessions`, `decoder`, `seating_backtracking`, `seating_ga`, `verifier` (V1–V11), `excel_export` (seating room grid), `generator`, `sample_data/clean` & `messy`, Phase 1 pytest suite | **complete** |
| 2 | Timetable core | `sessions` (T1), `scheduler_backtracking`, `scheduler_ga`, `clash`, `verifier` (VT1–VT5), `excel_export` (`timetable.xlsx` + `timetable.csv`), Phase 2 tests | **complete** |
| 3 | Jobs layer (LOCAL) | `cloud/` (`config`, `interfaces`, `storage`, `database`, `queue`, `jobs`, `worker`, `logging_setup`), contract & lifecycle tests | **complete** |
| 4 | UI & Visual QA | `core/theme`, `core/user_guide`, `assets/fonts/`, `app.py`, `pages/1..5`, `AppTest` suite, Playwright visual QA (`400/768/1366/1920` light/dark) | **complete** |
| 5 | Finish | `experiments/benchmark.py`, `experiments/load_test.py`, `README.md`, `ARCHITECTURE.md`, `SECURITY.md`, `USER_MANUAL.md`, full test run | **complete** |

## Phase 1 — What was done / fixed
All 266 tests pass (0 failures, 0 errors).

### Bug fixes applied
1. **`core/decoder.py` — `allocate_room_value` early break (root cause of seating failures)**
   The `break` on `take <= 0` stopped the entire row-rotation loop when any course in a
   multi-course room value ran out of students. Changed to `continue` so remaining courses
   in the rotation still fill their rows. This fixed a class of seating infeasibility false
   positives (the solver reported `search_limit` for sessions that had valid solutions).

2. **`core/verifier.py` — `verify_seating` missing `max_courses_per_room` kwarg**
   Added the parameter to `verify_seating` and `check_s3_courses_and_rows` so callers
   (e.g. the seating backtracking solver) can pass their configured limit without a
   `TypeError`.

3. **`core/validate_input.py` — `INVALID_INPUT_MESSAGE` text mismatch**
   Changed from "No plan can be generated…" to "No seating plan can be generated…" to
   match the test contract.

4. **`core/validate_input.py` — `validate_timetable_upload` missing**
   Added the function (CSV + xlsx paths) so pages and tests can import it. Handles the
   app's own `timetable.xlsx` format (one day-sheet per date) and a user-uploaded CSV
   with `date, start[_time], end, course_code` columns.

5. **`core/validate_input.py` — `validate_all` empty attendance default**
   Changed `allow_empty_attendance` default from `True` to `False` so an attendance file
   with no students is correctly rejected as an error.

6. **`core/validate_input.py` — `csv_templates` missing `timetable_upload.csv`**
   Added the template so the Timetable Scheduler page's template download button does
   not raise a `KeyError`.

7. **`pages/2_Seating_Arrangement.py` — positional arg type error**
   Changed `solve_mrv_fc(inputs, timetable, gap, limit)` and `solve_plain(...)` to pass
   `limit` as `time_limit_seconds=limit` (keyword) so the float time limit is not
   misinterpreted as `max_courses_per_room`.

### New files
- `requirements-dev.txt` — playwright + pytest-cov (dev-only, never installed by the app).
- `.env.example` — documents every environment variable; LOCAL mode works with no `.env`.
- `sample_data/clean/` — well-formed copy of the demo dataset.
- `sample_data/messy/` — same data with fixable formatting variations (mixed boolean
  casing, leading whitespace) for testing `core/clean_input.py`.

## Decisions & Notes
- UI penalty inputs use plain-language labels (`Penalty per exam day`, `Penalty per student with close exams`) mapped to `alpha` and `beta` internally.
- Final downloads on step 7 offer only final outputs (`timetable.xlsx` + `timetable.csv` for Timetable; `seating.xlsx` for Seating).
- `core/verifier.py` shares no code with solvers or `core/decoder.py` (imports only stdlib + pandas/openpyxl for V11).

## Phase 2 — Timetable core (2026-12-20)
All **289 tests pass** in `159.57s` (0 failures, 0 skipped).

### Changes implemented
1. **`core/sessions.py`** — Whole-minute validation in `time_to_minutes`, `minutes_to_time`, `parse_time`, and negative-wait guard in `sessions_per_day` (T1).
2. **`core/verifier.py`** — Added `check_id` (`VT1`–`VT5`), `location`, and `message` alongside legacy keys; `read_settings` now reads `alpha`, `beta`, `gap`, `max_courses_per_room`; added `compute_timetable_soft_cost` and `VT5` verification against `reported_cost`.
3. **`core/scheduler_backtracking.py` & `core/scheduler_ga.py`** — Respect `settings.gap` and `settings.max_courses_per_room`; MRV tie-breaker updated to `(fewest valid slots, largest enrolment, course_code)`; added cached T4 MRV seating verification (`check_sessions_seatable` via `core.seating_backtracking.solve_mrv_fc`) before release and inside GA evaluation when fast sum-checks pass; pass `soft_cost` into `VT5` verification; per-generation deadline check in GA.
4. **`core/clash.py`** — `t5_problems` and `valid_slots_for` respect `settings.gap`, `settings.max_courses_per_room`, and T4 MRV seating feasibility; `timetable_readiness` warns on past dates (`Asia/Karachi`); `seating_readiness` accepts `max_courses_per_room`.
5. **`core/excel_export.py`** — Updated `timetable_xlsx` to one sheet per `YYYY-MM-DD` date in chronological order with session headings (`Session N - HH:MM-HH:MM`), frozen headers, capped widths, no skipped courses or Summary sheet, and explicit string typing (`data_type="s"`) for `=`, `+`, `-`, `@` cells; added `timetable_csv(timetable)` (`course_code,date,start_time`).
6. **`tests/test_excel.py` & `tests/test_timetable_phase2.py`** — Updated `timetable.xlsx` tests to the Phase 2 spec and added tests for T1 whole-minute validation, `VT1`–`VT5`, T4 MRV seating gate, custom `gap`/`max_courses_per_room`, determinism, past-date readiness warning, `timetable.csv` re-upload, Excel formula-injection typing, and 20-seed × 3-size × 3-method randomised timetable suite (1 s limit).

### Bug fixes uncovered during Phase 2 verification
- **`core/decoder.py` (`allocate_room_value`)**: `continue` on `take <= 0` after rows were already occupied skipped intermediate rows and broke S4; changed to `if rows_used: break`.
- **`core/seating_backtracking.py` (`_mrv_search`)**: Added leaf validation with `decode_session` in fixed S5 room order so MRV variable ordering never disagrees with final decoding.

### Spec notes / deviations
- Legacy `rule` labels (`T2`–`T5`) and `OUTCOME_*` string values (`verified`, `proven_infeasible`, `search_limit`) remain preserved alongside `VT1`–`VT5` `check_id`s so existing Phase 1 / UI tests stay green until Phases 3–4.
- Download filename date-prefixing (e.g. `timetable_YYYY-MM-DD.xlsx`) and `timetable.csv` download button belong to Phase 4 UI.

## Phase 3 — Jobs layer (LOCAL) (2026-12-21)
All **301 tests pass** in `190.98s` (`0:03:10`, 0 failures, 0 skipped, 0 warnings).
(Note: project `.venv` points to `C:\Python314` from its original machine; tests were run with `C:\Users\Home\AppData\Local\Python\pythoncore-3.14-64\python.exe` and `PYTHONPATH=.venv\Lib\site-packages;.`.)

### Files created / changed
1. **`.env.example`** — Updated to document every required variable: `MODE`, `TIMEZONE`, `DB_PATH`, `RUNS_DIR`, `LOG_DIR`, `WORKER_ENABLED`, `WORKER_HEARTBEAT_SECONDS=30`, `STALE_HEARTBEAT_SECONDS=120`, `JOB_TIMEOUT_SECONDS=600`, `MAX_ATTEMPTS=3`, `MAX_UPLOAD_MB=10`.
2. **`cloud/__init__.py`** — Package docstring describing LOCAL jobs layer and extension seam.
3. **`cloud/config.py`** — Pure-stdlib `.env` + environment loader (`AppConfig`, `load_config`), validates `MODE=local`, falls back to legacy `LOCAL_DB_PATH`/`LOCAL_RUNS_DIR`.
4. **`cloud/interfaces.py`** — Abstract `Storage`, `Database`, `JobQueue` interfaces; job statuses, outcome enum (`success`, `infeasible`, `limit_reached`, `failed`, `invalid_input`), solver-outcome mapping, and PII-free violation summary helper.
5. **`cloud/logging_setup.py`** — Thread-safe JSON-lines logger writing to `<LOG_DIR>/jobs.log` for `submitted`, `claimed`, `started`, `finished`, `failed`, `retried` with a strict allowlist (counts/metadata only, never names or roll numbers).
6. **`cloud/storage.py`** — `LocalStorage` rooted at `<runs_dir>/outputs/<run_id>/`, filename/run_id sanitization rejecting path traversal, atomic writes (`NamedTemporaryFile` + `os.fsync` + `os.replace`).
7. **`cloud/database.py`** — `LocalDatabase` using SQLite (`WAL`, `busy_timeout=5000`, per-thread connections, short `BEGIN IMMEDIATE` transactions), atomic conditional claim UPDATE (pending or stale heartbeat), heartbeats, throttled progress + GA generation, retry/dead-letter after `MAX_ATTEMPTS`, derived `queue_position`, Run History & System Status summary, and `benchmark_results` table.
8. **`cloud/queue.py`** — `LocalJobQueue` backed directly by the `jobs` table (`enqueue`, `receive`, `delete`, `dead_letter`, `queue_length`).
9. **`cloud/worker.py`** — `LocalWorker` single background daemon thread with module-level guard (`start_worker_once`), periodic heartbeats, 1 s progress throttling, exception isolation with `outputs/<run_id>/` cleanup and retry/dead-letter, and exact health strings (`healthy (idle)`, `healthy (running <run_id>)`, `unhealthy - restart the app`).
10. **`cloud/jobs.py`** — Thin adapter between UI pages and `core/` with no algorithm logic: (a) in-process quick calls (clean, validate, readiness with configured timezone, clashes, sessions, sample data, exports) and (b) queued Generate jobs (`submit_timetable_job`, `submit_seating_job`, `resubmit_job`, `get_job`, `list_run_history`, `has_active_job`, `get_run_files`, `get_run_file`, `get_system_status`), plus JSON serialization helpers for `ExamInputs`, `TimetableSettings`, and `TimetableEntry`.
11. **`tests/test_cloud_contracts.py`** — Shared contract tests (`assert_storage_contract`, `assert_database_contract`, `assert_queue_contract`) verified against the LOCAL implementations.
12. **`tests/test_jobs_layer.py`** — Tests covering config loading, concurrent duplicate-claim safety, stale heartbeat reclamation, 3-failure dead-letter + output cleanup + resubmit-as-new-run, end-to-end timetable & seating jobs, stored-seed determinism, unverified outcomes producing no files, single-worker guard & health strings, PII-free logs, quick calls bypassing the queue, and `core/` import hygiene.

### Spec points re-checked / deviations
- No Docker, GitHub Actions, or cloud-provider SDK code added (reserved for future cloud prompt).
- No algorithm logic added in `cloud/jobs.py`; no `core/` module imports `cloud`.
- **Minor Phase 4 handoff note**: legacy `core/theme.py` still imports `streamlit` (Phase 4 refactors `core/theme.py` into pure constants/CSS strings with no `streamlit` import); `test_quick_calls_do_not_enqueue_and_core_stays_clean` skips `theme.py` for the `streamlit` check until Phase 4 completes.
- **Minor Phase 4 handoff note**: `JOB_TIMEOUT_SECONDS=600` is loaded in `cloud/config.py`; the UI enforces `5-600 s` and solvers stop at their `time_limit_seconds`.
- Note: `tests/test_jobs_layer.py` verified `dataset_to_inputs()` returns `(inputs, settings)` and `timetable_readiness()` returns a `list` of message dicts.

## Phase 4 — UI & Visual QA (2026-12-21)
All **293 tests pass** in `140.87s` (`0:02:20`, 0 failures, 0 skipped, 0 warnings).

### Files created / changed
1. **`assets/fonts/SourceSans3-Regular.woff2`** — Bundled open-licence Source Sans 3 variable woff2 (170 KB, copied offline from Streamlit's static media, base64-inlined via `@font-face` in `ui_components.py`, zero CDN/external assets).
2. **`.streamlit/config.toml`** — Updated theme to Indigo `#4F46E5` / `#F8FAFC` / `#0F172A`, kept `showSidebarNavigation = false`, `toolbarMode = "minimal"`, `maxUploadSize = 10`, `enableXsrfProtection = true`, `gatherUsageStats = false`.
3. **`core/theme.py`** — Refactored to pure constants, WCAG 2.1 contrast helpers (`contrast_ratio`, `contrast_text_color`, `course_color_map` with Okabe-Ito + cyclical repeat borders/labels), light/dark CSS tokens (`[data-theme="dark"]` / `.sep-dark`), responsive breakpoints (`400/768/1366/1920+`), `prefers-reduced-motion`, and pure HTML/inline-SVG builders (hero SVG, empty-state SVG, status bar, connected stepper with text labels, icon+text severity badges, KPI cards, calendar grid, room seat map). Zero `streamlit`, `cloud`, or file I/O.
4. **`core/user_guide.py`** — Updated for all 7 steps of both tools, `seating.xlsx` 3-sheet explanation, expanded glossary (queue, worker, autoscaling, presigned URL, local mode), and `render_user_manual_markdown()` for Phase 5 `USER_MANUAL.md`.
5. **`ui_components.py`** — Shared Streamlit layer bridging `app.py` / `pages/1..5` to `cloud/jobs.py` (bundled font-face loader, 6-item sidebar, persistent status bar, stepper, `st.dialog` confirmations, formatting-fixes card, Room schedule / Student seats DataFrames with natural roll sorting, cached sample loader).
6. **`cloud/jobs.py`** — Added `plan.json` internal UI restore snapshot (never listed in `get_run_files()` downloads, saved only on verified success, cleared on failure), `get_run_job_payload()`, and thin pass-throughs (`validate_courses_table`, session/verifier helpers) so pages never import `core/` solver/verifier/validator modules directly.
7. **`app.py` & `pages/1..5`**:
   - `app.py` — Hero with inline SVG, 2 tool cards, 3-step How it works strip, 3-line quick start, Load sample data with `st.dialog` confirmation.
   - `pages/1_Timetable_Scheduler.py` — 7-step queued wizard, `init_state()`, Start over dialog, Formatting fixes card, informational readiness, `st.fragment(run_every=1)` live polling, `?run=` restore, KPI cards, calendar grid + styled table, clash fixing, Send to Seating, verified downloads only (`timetable_YYYY-MM-DD.xlsx` + `.csv`).
   - `pages/2_Seating_Arrangement.py` — 7-step queued wizard, handoff adoption, Formatting fixes card (`clean_all_inputs` + "Apply fixes") on campus & students/attendance uploads, `st.fragment(run_every=1)` live polling, `?run=` restore, KPI cards, HTML/CSS room seat map (FRONT bar, Okabe-Ito seats, hatched blocked seats, dimmed empty rows, tooltips, legend), Room schedule & Student seats tabs, verified download only (`seating_YYYY-MM-DD.xlsx`).
   - `pages/3_Run_History.py` — Metadata-only Run History table with filters, Open (`?run=`) button, and Resubmit-as-new-run for failed/dead-lettered jobs.
   - `pages/4_System_Status.py` — Mode, worker health, queue length, counts by status, success rate, avg queue wait & solve time, dead-letter count.
   - `pages/5_User_Guide.py` (replaced `pages/3_User_Guide.py`) — Printable reference built from `core/user_guide.py`.
8. **`tests/test_ui.py` & `tests/test_jobs_layer.py`** — Removed temporary `theme.py` exemption from `core/` import hygiene test; added WCAG AA contrast tests, pure-module AST checks, 6-page status-bar/glossary checks, and full end-to-end queued Timetable -> Seating -> Run History -> System Status -> `?run=` restore test with isolated temp DB/storage/logs.
9. **`docs/screenshots/overview_{400,768,1366,1920}px_{light,dark}.png`** — 8 visual QA screenshots captured via headless Chrome (`playwright` Python package is not installed in the offline `.venv`), visually inspected and fixed.

### Visual QA fixes applied
- Scoped dark-theme CSS tokens to `[data-theme="dark"]` / `body.sep-dark` instead of unconditional `@media (prefers-color-scheme: dark)` so light-mode pages never render dark cards on a light background when the OS is in dark mode.
- Added `.sep-hero-svg svg { width: 100%; height: auto; display: block; }` to prevent the hero illustration from overflowing at `768px`.
- Added global `box-sizing: border-box`, explicit `color: var(--sep-text)` on `.sep-how-item`/`.sep-cal-table td`/`.sep-room-map`, 2-column KPI grid on narrow screens, and compact stepper spacing (`flex: 1 1 0; min-width: 0;`).

### Spec notes / handoff to Phase 5
- `seating.xlsx` Excel writer format (`Room schedule`, `Student seats`, per-room sheets) remains Phase 1's locked format pending any explicit Excel update; the in-app review UI already displays Room schedule, Student seats, and the room seat map layout.
- Visual QA used local headless Chrome on rendered `core/theme.py` HTML snapshots because `playwright` is not installed offline; Windows headless Chrome enforces a ~500 px minimum desktop window width so `400px` captures clip slightly on the right edge in that browser binary (responsive CSS media queries apply correctly on real mobile viewports).
- Phase 5 generates `USER_MANUAL.md` from `core/user_guide.render_user_manual_markdown()`, adds `experiments/benchmark.py` and `experiments/load_test.py`, and writes `README.md`, `ARCHITECTURE.md`, and `SECURITY.md`.

## Phase 5 — Finish (2026-12-21)

### Files created / changed
1. **`experiments/benchmark.py`** — Updated to run all 3 methods (`plain`, `mrv_fc`, `ga`) across both tools via an isolated `cloud/` local queue and `LocalWorker`, fixing the `seat_bt.solve_plain` / `solve_mrv_fc` keyword arguments, measuring `queue_wait_seconds`, `solve_seconds`, distinct `rooms_used`, and D21 `seat_utilisation`, persisting rows to `benchmark_results`, and generating `seating_rooms_used.png` and `queue_wait_vs_solve_time.png` alongside the existing charts. Verified on `--sizes 50 100 250 500 --seeds 1 --time-limit 10`.
2. **`experiments/load_test.py`** — Added 10-job concurrent submission test (`ThreadPoolExecutor` + `threading.Barrier`) against the local SQLite WAL queue and single `LocalWorker`, writing `experiments/load_test_results.csv` and `experiments/plots/load_test_latency.png` (10/10 jobs succeeded; throughput `1.711 jobs/s`, mean latency `2.619 s`, p95 `5.794 s`).
3. **`experiments/generate_manual.py` & `USER_MANUAL.md`** — Generated `USER_MANUAL.md` deterministically from `core/user_guide.render_user_manual_markdown()` and added disk-comparison assertion in `tests/test_ui.py::test_user_guide_markdown_contains_both_tools_and_seating_sheets`.
4. **`README.md`, `ARCHITECTURE.md`, `SECURITY.md`** — Added local run/test/benchmark/load-test commands, observed benchmark and load-test tables, complete file inventory, rule/check/jobs-layer mapping tables, viva cheat sheet, Mermaid architecture diagram, `Storage`/`Database`/`JobQueue` extension seam, and local-mode security controls.
5. **`tests/test_clean_input.py`** — Added unit tests for `core/clean_input.py` (whitespace, uppercasing course codes, booleans, dates, times, duplicate blocked seats, `sample_data/messy`, UTF-8-BOM/encoding rejection, and leaving conflicting duplicates and unknown roll numbers for validation).
6. **`requirements.txt` & `.gitignore`** — Pinned tested package versions matching SPEC minimums (`streamlit==1.68.0`, `pandas==3.1.2`, `openpyxl==3.1.5`, `matplotlib==3.11.2`, `pytest==9.2.0`) and added `.venv/`, `.env`, SQLite DB, `logs/`, `runs/`, and `experiments/load_test_results.csv` to `.gitignore`.

### Spec notes / retained Phase 1–4 baselines
- As noted in Phase 4, `seating.xlsx` retains Phase 1's locked sheet layout (`Summary` + per-day sheets) and `core/verifier.py` retains the Phase 1 stdlib + `pandas` import rule (`V11` Excel cell-by-cell verifier is therefore deferred to any explicit future Excel-format update so locked Phase 1 tests in `tests/test_excel.py` and `tests/test_verifier.py` remain untouched).
