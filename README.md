# Smart Exam Planner

A web application built with a **Starlette/Uvicorn ASGI backend** and a **vanilla HTML/CSS/JS single-page frontend** for university exam scheduling and room seating. It runs **offline locally (`MODE=local`)** on SQLite with zero external dependencies, or **cloud-native on AWS (`MODE=cloud`)** using Amazon S3, PostgreSQL (RDS), Amazon SQS, and decoupled worker containers (`worker.py`). Both tools model their problem as a **Constraint Satisfaction Problem (CSP)** solved by three user-selectable algorithms (**Plain Backtracking**, **MRV + Forward Checking**, and **Genetic Algorithm**), verified by an **independent pure-stdlib verifier**, and executed via a **job queue and background worker pool**. Excel (`.xlsx`) and visual PDF reports are generated in the UI only for verified plans (timetable CSV is also available via the API).

---

## Run Locally

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python server.py
```

Or run Uvicorn directly:

```bash
uvicorn server:app --host 0.0.0.0 --port 8000
```

Open `http://127.0.0.1:8000` in your browser. Click **Try Interactive Sample Demo** or **Load sample data** to explore both tools immediately without uploading files.

### Environment Variables (Optional)

No `.env` file is required in local mode (`MODE=local`). Copy `.env.example` to `.env` if you want to override defaults (`MODE`, `HOST`, `PORT`, `PUBLIC_DEMO`, `TIMEZONE`, `DB_PATH`, `RUNS_DIR`, `LOG_DIR`, `LOG_TO_STDOUT`, `MAX_UPLOAD_MB`, `WORKER_ENABLED`, `WORKER_CONCURRENCY`, `JOB_TIMEOUT_SECONDS`, worker heartbeat/retry settings, and `CLOUD_*` / `AWS_*` settings for `MODE=cloud`).

### Run with Docker

```bash
docker compose up --build
```

The container serves the app on `http://127.0.0.1:8000` with persistent SQLite, runs, and logs stored in the `planner_data` volume, `PUBLIC_DEMO=true` for per-browser session isolation, `WORKER_CONCURRENCY=1`, `JOB_TIMEOUT_SECONDS=600`, and a built-in `/api/health` healthcheck.

### Cloud Mode (`MODE=cloud`) & AWS Deployment

To test the full decoupled AWS architecture locally (PostgreSQL + LocalStack S3/SQS + separate `web` and `worker` containers built with `INSTALL_AWS=true`):

```bash
docker compose -f docker-compose.aws.yml up --build
```

For production deployment on AWS — covering **Option A (Single EC2 + Docker, `MODE=local`)** and **Option B (ECR, RDS PostgreSQL, S3, SQS + DLQ, ECS Fargate / App Runner, ALB, CloudWatch Logs, IAM policy, `MODE=cloud`)** — see [`AWS_DEPLOY.md`](AWS_DEPLOY.md) and [`docker-compose.aws.yml`](docker-compose.aws.yml).

---

## Features & Tools

The SPA (`web/static/index.html`) provides six views routed via URL hash:

- **Home (`#home`)** — Overview, quick start, tool launcher cards, and one-click sample dataset loader.
- **Timetable Scheduler (`#timetable`)** — 7-step guided wizard:
  1. Exam dates (with weekday/weekend selection and timezone-aware past-date warnings)
  2. Daily start, end, and waiting period (with live session preview and Advanced `alpha`/`beta` preferences)
  3. Courses and durations (editable table with optional `section`/`teacher_name`, or `courses.csv` upload)
  4. Students, attendance, and campus CSV uploads (with explicit **Formatting fixes** confirmation before cleaning applies)
  5. Seating-gap/room-sharing settings and readiness check
  6. Queued **Generate** job (Auto, Plain, MRV + FC, or GA) or upload an existing timetable to inspect clashes
  7. Review verified calendar grid with venue badges, **Exam schedule** & **Room allocation** tabs, clash repair (pick valid slot or skip), **Send to Seating** handoff, and verified downloads (`timetable_schedule_YYYY-MM-DD.xlsx` and `timetable_YYYY-MM-DD.pdf`; API also supports `xlsx` and `csv`).
- **Seating Arrangement (`#seating`)** — 7-step guided wizard:
  1. Reuse the scheduler's verified timetable via **Send to Seating** or upload a timetable `.csv`/`.xlsx`
  2. Campus files (`buildings.csv`, `rooms.csv`, optional `blocked.csv`)
  3. Students and per-course `attendance_<course_code>.csv` files
  4. Settings (web UI defaults to **gap = 0** front-row seating and **column gap = 1** with up to 2 courses per room; solver functions default to `gap=1, col_gap=0`)
  5. Readiness check and method recommendation
  6. Queued **Generate all sessions** job (all-or-nothing independent verification across every session)
  7. Review interactive **Room seat map** with **Building / Floor / Room** filters, day-broken **Room schedule** and searchable **Student seats** tabs, and verified downloads (`room_schedule_YYYY-MM-DD.xlsx`, `seating_YYYY-MM-DD.xlsx`, and `seating_YYYY-MM-DD.pdf`).
- **Run History (`#history`)** — Metadata-only history table with tool/status filters, run restore links, and resubmit-as-new-run for failed/dead-lettered jobs. Scoped per anonymous browser session when `PUBLIC_DEMO=true`.
- **System Status (`#status`)** — Live queue length, worker health, job status counts, success rate, and average wait/solve durations.
- **User Guide (`#guide`)** — In-app manual rendered from `core/user_guide.py` (matches `USER_MANUAL.md`).

All UI assets and fonts are served offline from `/static` and locally bundled `.woff2` files in `assets/fonts/` with zero external CDN requests.

---

## Sample & University Datasets

| Location | Students | Courses | Buildings / Rooms | Blocked Seats | Purpose |
|---|---:|---:|---:|---:|---|
| `sample_data/` | 60 | 6 | 2 / 3 | 10 | Clean demo CSVs + `settings.json` loaded by **Load sample data** (4.1 KB) |
| `sample_data/messy/` | 60 | 6 | 2 / 3 | 10 | Intentionally messy formatting variant for testing `clean_all` confirmation (4.1 KB) |
| `datasets/university_1500/` | 1,500 | 18 | 3 / 22 | 72 | 3 programmes (`CS/SE/AI 101–302`), includes fully blocked row (142.8 KB) |
| `datasets/university_1800_cross_electives/` | 1,800 | 20 | 4 / 26 | 84 | Core courses + cross-programme electives `HUM101` and `MGT201` (171.1 KB) |
| `datasets/university_2000/` | 2,000 | 24 | 4 / 30 | 101 | 4 programmes (`CS/SE/AI/DS 101–302`), 4 buildings (190.3 KB) |

See [`datasets/README.md`](datasets/README.md) for upload steps, `settings.json` windows, verified reference timings, and academic benchmark comparisons.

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

## Benchmark & Load Test Results (Prior Recorded Runs)

> The tables below are **existing recorded results from prior runs** of `experiments/benchmark.py` and `experiments/load_test.py`, preserved for reference. Generated plots are written to `experiments/plots/` when those scripts are run (git-ignored).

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

### Concurrent Load Test (`10` concurrent jobs, `50` students)

| Metric | Value |
|---|---|
| Jobs submitted / succeeded | `10` / `10` |
| Total wall time | `5.846 s` |
| Throughput | `1.711 jobs/s` |
| Mean queue wait | `2.041 s` |
| Mean solve time | `0.521 s` |
| Mean total latency (p95) | `2.619 s` (`5.794 s`) |

---

## File Inventory

Every tracked file group in this repository:

### Top Level & Deployment
* `server.py` — ASGI entrypoint creating the Starlette app and running Uvicorn (`HOST`/`PORT`).
* `worker.py` — Standalone decoupled background worker entrypoint for ECS/EC2/Compose worker containers (`WORKER_CONCURRENCY`, graceful `SIGINT`/`SIGTERM` handling).
* `Dockerfile` — Python 3.11-slim container image (fast offline default for `MODE=local`, optional `--build-arg INSTALL_AWS=true` installing `requirements-aws.txt`), `/api/health` healthcheck, and `uvicorn` default CMD (overridable to `python worker.py`).
* `docker-compose.yml` — Single-service local deployment (`MODE=local`) binding port `8000` with `planner_data` volume, `PUBLIC_DEMO=true`, `WORKER_CONCURRENCY=1`, and `JOB_TIMEOUT_SECONDS=600`.
* `docker-compose.aws.yml` — Local AWS cloud-mode simulation stack (`MODE=cloud`): PostgreSQL 16, LocalStack (S3 + SQS), `aws-init`, decoupled `web`, and `worker` (`WORKER_CONCURRENCY=2`).
* `AWS_DEPLOY.md` — Production deployment guide for AWS (Single EC2 `MODE=local` and Cloud-Native ECS/App Runner + RDS + S3 + SQS + CloudWatch `MODE=cloud`).
* `.dockerignore` — Excludes caches, venvs, local DB/logs/runs, and dev artifacts from Docker builds.
* `.env.example` — Template documenting all `MODE=local`, `MODE=cloud` (`CLOUD_*`, `AWS_*`), worker concurrency/timeout, logging (`LOG_TO_STDOUT`), server, and `PUBLIC_DEMO` environment variables.
* `.gitignore` — Excludes caches, `.venv/`, `.env`, SQLite DB, runtime logs/outputs, and generated experiment outputs.
* `pytest.ini` — Pytest `pythonpath = .` and `tests/` discovery config.
* `requirements.txt` — Pinned local runtime/test dependencies (`starlette`, `uvicorn`, `python-multipart`, `pandas`, `openpyxl`, `matplotlib`, `pytest`).
* `requirements-aws.txt` — Optional AWS cloud-mode dependencies (`boto3`, `psycopg[binary]`) installed only when needed for `MODE=cloud`.
* `requirements-dev.txt` — Optional dev dependencies (`playwright`, `pytest-cov`).
* `README.md` — Project overview, run/Docker/AWS commands, features, datasets, prior benchmarks, file inventory, and rule-to-test map.
* `ARCHITECTURE.md` — Mermaid architecture diagram, layer separation overview, and `MODE=local` vs `MODE=cloud` backend architecture.
* `SECURITY.md` — Local, public-demo, and AWS cloud security posture (headers, upload limits, timeout enforcement, path/key safety, session isolation, formula escaping, PII-free logs).
* `USER_MANUAL.md` — Printable manual generated from `core/user_guide.py` by `experiments/generate_manual.py`.

### Web Backend & Frontend (`web/`)
* `web/__init__.py` — Package marker for the web API and session layer.
* `web/api.py` — Starlette HTTP/JSON API wrapping `cloud/jobs.py`, security headers middleware, upload limits, `time_limit_seconds` validation & `JOB_TIMEOUT_SECONDS` cap, `PUBLIC_DEMO` session ownership checks (including `GET /api/jobs/{run_id}`), `run_id`-backed stateful `/evaluate`, `/move`, and `/export/{fmt}` endpoints, `col_gap=0` support on restored/stored runs, and static asset mounts.
* `web/session_store.py` — `WebSessionStore` mapping `run_id` to anonymous browser `session_id` tokens (`PUBLIC_DEMO` isolation) inside SQLite (`MODE=local`) or PostgreSQL (`MODE=cloud`) `web_sessions`.
* `web/static/index.html` — Offline-capable SPA shell with sidebar navigation, mobile top bar, contextual status bar, modal dialog, and toast region.
* `web/static/css/styles.css` — Light/dark theme tokens, layout, responsive grids, sticky table scrolling, calendar grid, and room seat map styles.
* `web/static/js/api.js` — Fetch helpers, anonymous session ID header attachment (`X-Session-Id`), and shared client state store.
* `web/static/js/main.js` — App bootstrap, hash routing, theme toggle, sidebar toggle, polling, and global event wiring.
* `web/static/js/pages.js` — Home, Run History, System Status, and User Guide views.
* `web/static/js/timetable.js` — 7-step Timetable Scheduler wizard, formatting-fix modal, live polling, clash repair, room allocation tab, and exports.
* `web/static/js/seating.js` — 7-step Seating Arrangement wizard, handoff adoption, building/floor/room seat-map filters, day-broken tables, and exports.
* `web/static/js/ui.js` — Shared DOM helpers, KPI cards, stepper, dropzones, modal/toast controls, calendar grid, and seat map renderer.

### Core Domain, Solvers & Exports (`core/`)
* `core/__init__.py` — Package marker for pure domain/solver/export modules (no `cloud` or web framework imports).
* `core/models.py` — Dataclasses (`Building`, `Room`, `BlockedSeat`, `Course`, `Student`, `TimetableEntry`, `SeatAssignment`, `SolverResult`, `ExamInputs`) and dict converters.
* `core/clean_input.py` — Pure CSV formatting cleaners (whitespace, empty rows, exact duplicates, course uppercase, booleans, dates, times, blocked dedupe).
* `core/validate_input.py` — Strict schema/type/range/cross-file CSV and Excel timetable validators plus CSV header templates.
* `core/sessions.py` — T1 session grid arithmetic, S1 overlapping-window grouping, S4 row patterns, accessibility, and room sorting keys.
* `core/decoder.py` — Deterministic S3–S6 room-value domain generator and student seat allocator shared by all seating solvers.
* `core/scheduler_backtracking.py` — Plain backtracking (`solve_plain`), MRV + forward checking + branch-and-bound (`solve_mrv_fc`), and T5 soft cost (`timetable_cost`).
* `core/scheduler_ga.py` — Seeded timetable genetic algorithm (`solve_ga`) with lexicographic `(hard, soft)` ranking and progress callback.
* `core/seating_backtracking.py` — Plain backtracking (`solve_plain`) and MRV + forward checking (`solve_mrv_fc`) across all sessions in one run.
* `core/seating_ga.py` — Seeded seating genetic algorithm (`solve_ga`) optimizing `(hard_violations, rooms_used, unused_seats)`.
* `core/clash.py` — T6 clash detection/repair (`find_clashes`, `valid_slots_for`, `apply_choice`) and informational readiness checks (`timetable_readiness`, `seating_readiness`).
* `core/verifier.py` — Independent rule checker (`verify_timetable`, `verify_seating`) using **pure Python standard library only** (no `pandas` or other `core/` imports).
* `core/excel_export.py` — Verified workbook/CSV generators (`timetable_xlsx`, `timetable_schedule_xlsx`, `timetable_csv`, `seating_xlsx`, `seating_room_schedule_xlsx`, `seating_detailed_xlsx`, `run_report_txt`) with formula-injection protection.
* `core/pdf_export.py` — Multi-page visual vector PDF generators (`timetable_pdf`, `seating_pdf`) built with matplotlib `Agg`.
* `core/generator.py` — Seeded synthetic datasets (`generate_dataset`, `write_sample_data`, `load_sample_data`) for feasible/infeasible/invalid cases.
* `core/theme.py` — Light/dark color palettes, Okabe-Ito color-blind-safe course colors, inline SVG illustrations, and presentation helpers.
* `core/user_guide.py` — Centralized UI step instructions, glossary, outcome messages, and `render_user_manual_markdown()`.

### Jobs & Cloud Layer (`cloud/`)
* `cloud/__init__.py` — Package docstring for the jobs layer (`MODE=local` and `MODE=cloud`).
* `cloud/config.py` — Pure-stdlib `.env` + environment config loader (`AppConfig`, `load_config`) supporting `MODE=local|cloud`, `WORKER_CONCURRENCY`, `LOG_TO_STDOUT`, `JOB_TIMEOUT_SECONDS`, and `CLOUD_*`/`AWS_*` settings.
* `cloud/interfaces.py` — Abstract `Storage`, `Database`, `JobQueue` interfaces, outcome enums, and PII-free violation summarizer.
* `cloud/storage.py` — `LocalStorage` writing sanitized per-run outputs atomically via temp file + `os.fsync` + `os.replace`.
* `cloud/database.py` — `LocalDatabase` on SQLite WAL with atomic conditional claims, heartbeats, retries/dead-letter, queue position, and benchmark storage.
* `cloud/queue.py` — `LocalJobQueue` delegating `enqueue`/`receive`/`delete`/`dead_letter`/`queue_length` to SQLite `jobs`.
* `cloud/aws_storage.py` — `S3Storage` (`MODE=cloud`) persisting verified run outputs to Amazon S3 (`boto3` lazily imported, reuses strict `sanitize_run_id`/`sanitize_name`, supports `AWS_ENDPOINT_URL`).
* `cloud/aws_database.py` — `PostgresDatabase` (`MODE=cloud`) storing job lifecycle, heartbeats, and benchmarks in PostgreSQL (`psycopg` lazily imported, `FOR UPDATE SKIP LOCKED` atomic claims).
* `cloud/aws_queue.py` — `SQSJobQueue` (`MODE=cloud`) delivering lightweight `{run_id}` job notifications over Amazon SQS while keeping full payloads and claim state in PostgreSQL.
* `cloud/worker.py` — `LocalWorker` background worker(s) supporting configurable `WORKER_CONCURRENCY >= 1`, module-level start guard, periodic heartbeats, 1s progress throttling, and health strings.
* `cloud/logging_setup.py` — Thread-safe JSON-lines logger (`JobLogger`) writing PII-free lifecycle events to `<LOG_DIR>/jobs.log` and optionally stdout (`LOG_TO_STDOUT=true` for CloudWatch Logs).
* `cloud/jobs.py` — Thin adapter bridging `web/api.py` to `core/` (in-process quick calls, `solve_sample_timetable`) and the configured queue/worker (`MODE=local` or `MODE=cloud`), enforcing `JOB_TIMEOUT_SECONDS`.

### Assets, Datasets, Experiments, Sample Data & Tests
* `assets/fonts/` — Offline bundled open-source `.woff2` fonts served from `/assets/fonts/` (`SourceSans3-Regular.woff2` and any added local webfonts).
* `datasets/README.md` — Dataset guide, upload steps, reference timings, and academic benchmark notes.
* `datasets/university_1500/` — 1,500-student dataset (`buildings.csv`, `rooms.csv`, `blocked.csv`, `courses.csv`, `students.csv`, `settings.json`, 18 `attendance_*.csv`).
* `datasets/university_1800_cross_electives/` — 1,800-student dataset with cross-programme electives (`HUM101`, `MGT201`; 20 `attendance_*.csv`).
* `datasets/university_2000/` — 2,000-student dataset across 4 programmes (24 `attendance_*.csv`).
* `sample_data/` — 60-student clean demo dataset (`buildings.csv`, `rooms.csv`, `blocked.csv`, `courses.csv`, `students.csv`, `settings.json`, 6 `attendance_*.csv`).
* `sample_data/messy/` — Messy formatting variant of the 60-student demo dataset (same file set).
* `experiments/benchmark.py` — Queued multi-size/multi-method benchmark runner, CSV writer, and plot generator.
* `experiments/load_test.py` — 10-job concurrent submission throughput/latency test and plot generator.
* `experiments/generate_manual.py` — Script regenerating `USER_MANUAL.md` from `core/user_guide.py`.
* `tests/conftest.py` — Shared pytest fixtures.
* `tests/test_aws_backends.py` — AWS cloud backend contract tests (`S3Storage`, `PostgresDatabase`, `SQSJobQueue`), `MODE=cloud` config validation, `JOB_TIMEOUT_SECONDS` cap, `LOG_TO_STDOUT`, and multi-worker concurrency tests.
* `tests/test_clash.py` — T6 clash detection, repair, and readiness tests.
* `tests/test_clean_input.py` — CSV encoding and formatting cleaner tests.
* `tests/test_cloud_contracts.py` — Abstract `Storage` / `Database` / `JobQueue` contract tests.
* `tests/test_excel.py` — Excel/CSV/PDF exports, sorting, spacer rows, formula safety, and no-accessibility checks.
* `tests/test_ga.py` — Genetic algorithm determinism, settings, and quality tests.
* `tests/test_jobs_layer.py` — Config, atomic claim, stale heartbeat, dead-letter, logging, worker health, and `core/` purity tests.
* `tests/test_outcomes.py` — Outcome distinction (`verified`, `proven_infeasible`, `search_limit`) and all-or-nothing seating release tests.
* `tests/test_scheduler.py` — Timetable solver rules (T2–T5), soft cost, and rest-day preference tests.
* `tests/test_seating.py` — Seating solver rules (S1–S7), front-row preference, `gap=0`, `col_gap`, and overlapping sessions tests.
* `tests/test_sessions.py` — Session grid arithmetic, row patterns, blocked rows, and accessibility tests.
* `tests/test_timetable_phase2.py` — Whole-minute checks, VT1–VT5 IDs, MRV seating checks, determinism, recommendation, and randomized fuzz tests.
* `tests/test_validate_input.py` — Strict schema/type/range/cross-file CSV and Excel validation tests.
* `tests/test_verifier.py` — Independent verifier purity and rule violation tests (T2–T5, S2–S6).
* `tests/test_web_api.py` — End-to-end Starlette HTTP/API, static assets, cleaning confirmation, upload limits, exports, clash repair, and `PUBLIC_DEMO` isolation tests.

---

## Rules, Verifier Checks & Jobs-Layer Mapping

### Timetable & Seating Rules (`T1`–`T7`, `S1`–`S7`)

| Code | Requirement | Implementing Function(s) | Test(s) |
|---|---|---|---|
| **T1** | Session grid `start + k(L + w)` & whole-minute check | `core.sessions.sessions_per_day`, `session_times`, `parse_time` | `tests/test_sessions.py::test_five_sessions_for_120_minute_exams`, `tests/test_timetable_phase2.py::test_sessions_reject_non_whole_minute_times` |
| **T2** | One `(date, session)` per course on chosen dates | `core.scheduler_backtracking.solve_plain`, `solve_mrv_fc`, `core.scheduler_ga.solve_ga` | `tests/test_scheduler.py::test_one_entry_per_course_t3`, `test_start_is_a_session_start_t2` |
| **T3** | Max 2 exams/day per student with >=1 session gap | `core.scheduler_backtracking.valid_slots_for_course`, `core.clash.t4_problems` | `tests/test_scheduler.py::test_student_limits_t4`, `tests/test_clash.py::test_three_exams_in_a_day_is_t4`, `test_consecutive_sessions_is_t4` |
| **T4** | Session capacity, accessible seats & MRV seating check | `core.scheduler_backtracking.check_sessions_seatable`, `core.clash.t5_problems` | `tests/test_scheduler.py::test_session_capacity_t5`, `test_d24_solvers_never_overload_accessible_rooms`, `tests/test_timetable_phase2.py::test_t4_mrv_seating_blocks_unseatable_single_session` |
| **T5** | Soft objective `alpha * days + beta * close_students` | `core.scheduler_backtracking.timetable_cost`, `core.verifier.compute_timetable_soft_cost` | `tests/test_scheduler.py::test_mrv_fc_cost_not_worse_than_plain_t6`, `test_beta_each_student_once_even_with_three_exams`, `test_rest_day_preferences_solver_and_verifier_agree` |
| **T6** | Clash listing, valid slots, pick/skip & recheck | `core.clash.find_clashes`, `valid_slots_for`, `apply_choice` | `tests/test_clash.py::test_every_valid_slot_removes_the_clash_t7`, `tests/test_timetable_phase2.py::test_clash_pick_or_skip_and_recheck`, `tests/test_web_api.py::test_timetable_clash_upload_move_and_public_demo_isolation` |
| **T7** | Handoff "Send to Seating" into Seating wizard | `web/static/js/timetable.js` + `web/static/js/seating.js` (`store.handoffTimetable`) | `tests/test_web_api.py::test_end_to_end_timetable_and_seating_jobs_edits_and_exports` |
| **S1** | Union overlapping `[start, start+duration)` into sessions | `core.sessions.group_overlapping_sessions` | `tests/test_timetable_phase2.py::test_sample_data_scheduler_passes_seating_s1`, `tests/test_seating.py::test_overlapping_staggered_exams_s1_verified` |
| **S2** | Every enrolled student seated once; no blocked/shared seats | `core.decoder.decode_session`, `core.verifier.check_s2_*` | `tests/test_seating.py::test_conftest_data_verified_and_all_rules` |
| **S3** | `1..max_courses_per_room` courses/room, 1/row, rotating | `core.decoder.allocate_room_value`, `core.verifier.check_s3_courses_and_rows` | `tests/test_seating.py::test_two_courses_in_one_session_alternate`, `tests/test_verifier.py::test_s3_three_courses_in_one_room` |
| **S4** | Exactly `gap` empty rows (and optional `col_gap`); fully blocked rows skipped | `core.sessions.pattern_positions`, `row_patterns` | `tests/test_sessions.py::test_three_row_room_gap_one_allows_rows_one_and_three_only`, `tests/test_seating.py::test_gap_zero_starts_at_row1_skipping_fully_blocked_row2`, `tests/test_verifier.py::test_s4_col_gap_rejects_adjacent_columns` |
| **S5** | Room order `(building_id, floor, room_id)`; flagged first, A–Z | `core.sessions.room_order_key`, `core.decoder.split_students` | `tests/test_seating.py::test_name_order_case_insensitive_tie_by_roll` |
| **S6** | Flagged only on floor 0 with ramp & medical assistance | `core.sessions.is_accessible_room`, `core.decoder.allocate_room_value` | `tests/test_seating.py::test_flagged_students_in_accessible_rooms_only`, `tests/test_outcomes.py::test_flagged_exceed_accessible_seats_proven_infeasible` |
| **S7** | All sessions in one run; 1 failure blocks release & names session | `core.seating_backtracking._solve_with_mode`, `core.seating_ga.solve_ga` | `tests/test_seating.py::test_all_sessions_seated_in_one_run`, `tests/test_outcomes.py::test_one_failing_session_blocks_whole_release` |

### Independent Verifier Checks (`VT1`–`VT5`, `S2`–`S6`) & Exports

| Check / Rule | Function in `core/verifier.py` / `core/` | Test(s) |
|---|---|---|
| **VT1** | `check_t2_session_times`, `read_timetable_rows` | `tests/test_timetable_phase2.py::test_verifier_vt1_through_vt5_check_ids` |
| **VT2** | `check_t2_session_times`, `check_t3_one_exam_per_course` | `tests/test_verifier.py::test_t2_date_outside_exam_dates`, `test_t3_course_missing` |
| **VT3** | `check_t4_daily_limit`, `check_t4_session_gap` | `tests/test_verifier.py::test_t4_three_exams_in_one_day`, `test_t4_consecutive_sessions` |
| **VT4** | `check_t5_capacity`, `check_t5_flagged_courses` | `tests/test_verifier.py::test_t5_session_with_more_students_than_usable_seats`, `test_t5_flagged_courses_exceed_twice_accessible_rooms` |
| **VT5** | `compute_timetable_soft_cost`, `verify_timetable` | `tests/test_timetable_phase2.py::test_verifier_vt1_through_vt5_check_ids` |
| **S2 (V2–V4)** | `check_s2_coverage`, `check_s2_one_seat_per_session`, `check_s2_seats_exist_and_free`, `check_s2_names_match`, `check_s2_room_not_double_booked` | `tests/test_verifier.py::test_s2_missing_student`, `test_s2_seat_used_twice`, `test_s2_blocked_seat_used`, `test_s2_room_double_booked_by_overlapping_sessions` |
| **S3 (V5–V7)** | `check_s3_courses_and_rows` | `tests/test_verifier.py::test_s3_three_courses_in_one_room`, `test_s3_two_courses_in_one_row`, `test_s3_same_course_in_adjacent_occupied_rows_of_a_two_course_room` |
| **S4 (V8)** | `check_s4_row_gaps`, `check_s4_col_gaps` | `tests/test_verifier.py::test_s4_occupied_rows_one_and_two`, `test_s4_gap_setting_is_respected`, `test_s4_gap_zero_allows_skipping_only_fully_blocked_row` |
| **S5 (V9)** | `check_s5_order_and_fill` | `tests/test_verifier.py::test_s5_students_not_in_name_order`, `test_s5_hole_before_last_row` |
| **S6 (V10)** | `check_s6_accessibility` | `tests/test_verifier.py::test_s6_flagged_student_on_floor_one`, `test_s6_flagged_student_in_building_without_ramp` |
| **Cleaning & CSV** | `core.clean_input.clean_all`, `core.validate_input.validate_all` | `tests/test_clean_input.py`, `tests/test_validate_input.py` |
| **Excel, CSV & PDF** | `core.excel_export.*`, `core.pdf_export.timetable_pdf`, `seating_pdf` | `tests/test_excel.py`, `tests/test_timetable_phase2.py::test_timetable_xlsx_formula_injection_stored_as_string` |

### Jobs Layer (`cloud/`) & Web API (`web/`)

| Requirement | Implementation | Test(s) |
|---|---|---|
| Config & `.env` validation | `cloud.config.load_config` | `tests/test_jobs_layer.py::test_config_loads_defaults_dotenv_and_rejects_bad_mode` |
| Abstract `Storage` / `Database` / `JobQueue` contracts (Local & AWS) | `LocalStorage`/`S3Storage`, `LocalDatabase`/`PostgresDatabase`, `LocalJobQueue`/`SQSJobQueue` | `tests/test_cloud_contracts.py`, `tests/test_aws_backends.py` |
| `JOB_TIMEOUT_SECONDS` cap, `WORKER_CONCURRENCY` & `LOG_TO_STDOUT` | `cloud.jobs.clamp_time_limit`, `cloud.worker.start_worker_once`, `cloud.logging_setup.JobLogger`, `worker.py` | `tests/test_aws_backends.py`, `tests/test_web_api.py` |
| Atomic claim (no duplicate execution) | `LocalDatabase.claim_next_job`, `claim_job` | `tests/test_jobs_layer.py::test_duplicate_claim_runs_once_under_concurrency` |
| Stale heartbeat reclamation | `LocalDatabase.heartbeat`, `claim_next_job` | `tests/test_jobs_layer.py::test_stale_heartbeat_is_reclaimed_but_fresh_is_not` |
| 3 failures -> dead-letter & cleanup | `LocalDatabase.fail_job_attempt`, `LocalWorker`, `jobs.resubmit_job` | `tests/test_jobs_layer.py::test_three_failures_dead_letter_and_clear_outputs` |
| Stored seed determinism & unverified safety | `cloud.jobs.execute_job_payload` | `tests/test_jobs_layer.py::test_stored_seed_produces_identical_outputs`, `test_unverified_outcomes_write_no_download_files` |
| PII-free JSON job logging | `cloud.logging_setup.JobLogger` | `tests/test_jobs_layer.py::test_end_to_end_timetable_and_seating_jobs_with_clean_logs` |
| Single worker guard & health strings | `cloud.worker.start_worker_once`, `LocalWorker.health` | `tests/test_jobs_layer.py::test_single_worker_guard_and_health_strings` |
| `core/` independence (no `cloud`/UI imports) | `core/*` | `tests/test_jobs_layer.py::test_quick_calls_do_not_enqueue_and_core_stays_clean`, `tests/test_verifier.py::test_core_modules_do_not_import_streamlit` |
| Starlette API, static assets, cleaning, exports, `run_id`-backed endpoints & `PUBLIC_DEMO` isolation (incl. `GET /api/jobs/{run_id}`) | `server.py`, `web/api.py`, `web/session_store.py` | `tests/test_web_api.py::test_static_assets_and_bootstrap`, `test_messy_csv_cleaning_confirmation_and_upload_limit`, `test_end_to_end_timetable_and_seating_jobs_edits_and_exports`, `test_timetable_clash_upload_move_and_public_demo_isolation` |
