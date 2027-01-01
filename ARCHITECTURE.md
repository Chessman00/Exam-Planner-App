# Smart Exam Planner — Architecture

## System Architecture

```mermaid
flowchart LR
    User["User Browser\n(HTML/CSS/JS SPA)"] -->|"HTTP/JSON + X-Session-Id\n(/, /static/*, /assets/*, /api/*)"| Server["server.py + web/api.py\n(Starlette / Uvicorn ASGI)"]
    Server -->|"Per-browser session scoping\n(PUBLIC_DEMO)"| Sessions["web/session_store.py\nWebSessionStore\n(SQLite or PostgreSQL)"]
    Server -->|"In-process quick calls &\nrun_id-backed evaluate/move/export"| Jobs["cloud/jobs.py\n(Thin Adapter)"]
    Server -->|"Queued Generate jobs\n(submit, poll, restore, resubmit)"| Jobs
    Jobs --> Core["core/\n(CSPs, decoder, pure-stdlib verifier,\nExcel, PDF)"]
    Jobs --> Queue["JobQueue\nLocalJobQueue (SQLite)\nor SQSJobQueue (AWS SQS)"]
    Jobs --> DB["Database\nLocalDatabase (SQLite WAL)\nor PostgresDatabase (RDS/PG)"]
    Jobs --> Storage["Storage\nLocalStorage (runs/outputs/)\nor S3Storage (AWS S3)"]
    Worker["Worker Process / Threads\ncloud/worker.py (WORKER_CONCURRENCY)\nor standalone worker.py"] -->|"claim_next_job +\nheartbeat / progress"| Queue
    Worker -->|"execute_job_payload"| Jobs
    Worker -->|"write verified files\natomically"| Storage
    Worker -->|"PII-free JSON logs\n(file and/or stdout)"| Logs["cloud/logging_setup.py\nlogs/jobs.log | CloudWatch"]
```

## Layer Separation

The application separates presentation, HTTP orchestration, job persistence/cloud adapters, and constraint-solving logic into four cleanly bounded layers:

1. **Frontend SPA (`web/static/`)** — Offline-capable vanilla HTML/CSS/JS single-page application (`index.html`, `css/styles.css`, `js/{api,main,pages,timetable,seating,ui}.js`). Assets and `.woff2` fonts are served locally from `/static` and `/assets/fonts/` with zero external CDN requests. When an active `run_id` exists, `timetable.js` and `seating.js` send lightweight `run_id`-backed requests to `/evaluate`, `/move`, and `/export/{fmt}` instead of re-uploading large student/attendance JSON payloads.
2. **HTTP API & Session Layer (`server.py`, `web/api.py`, `web/session_store.py`)** — Starlette ASGI application served by Uvicorn. Attaches browser security headers (`_SecurityHeadersMiddleware`), enforces upload size caps (`MAX_UPLOAD_MB`), validates request parameters (including `gap`, `col_gap` with `col_gap=0` preserved on restored/stored runs, `alpha`, `beta`, and finite positive `time_limit_seconds` capped at `JOB_TIMEOUT_SECONDS`), enforces anonymous `X-Session-Id` ownership for `PUBLIC_DEMO=true` across `/api/runs`, `GET /api/jobs/{run_id}`, restore, resubmit, and `run_id`-backed endpoints via `WebSessionStore` (SQLite in `MODE=local`, PostgreSQL in `MODE=cloud`), and delegates all domain logic strictly to `cloud/jobs.py`.
3. **Jobs & Cloud Layer (`cloud/`, `worker.py`)** — `cloud/jobs.py` routes fast interactive calls (input cleaning, CSV validation, readiness checks, clash repair, sample timetable solve, and verified Excel/CSV/PDF exports) directly to `core/` in-process, while placing long-running `Generate` requests onto the configured `JobQueue`. Workers (`cloud/worker.py`, configurable via `WORKER_CONCURRENCY >= 1`, or decoupled via standalone `worker.py`) atomically claim pending jobs, send periodic heartbeats, enforce `JOB_TIMEOUT_SECONDS`, run the independent verifier on every candidate plan, write downloadable outputs only when verification succeeds with zero violations, and emit PII-free JSON lifecycle events (`logs/jobs.log` and optionally stdout via `LOG_TO_STDOUT=true` for CloudWatch Logs).
4. **Domain, Solvers & Independent Verifier (`core/`)** — Pure Python modules with zero `cloud/` or web-framework dependencies. `core/verifier.py` uses **pure Python standard library only** (no `pandas` and nothing from the rest of `core/`), ensuring generated plans are checked independently before release. Exports live in `core/excel_export.py` and `core/pdf_export.py`.

## Storage, Database & Queue Backends (`MODE=local` vs `MODE=cloud`)

All persistence and background execution depend on three abstract interfaces defined in `cloud/interfaces.py`, allowing deployment mode to switch via `MODE` without changing `core/` or `web/static/`. Cloud SDKs (`boto3`, `psycopg`) are listed in optional `requirements-aws.txt` and lazily imported so `MODE=local` remains 100% offline-minimal with zero AWS packages installed.

| Interface (`cloud/interfaces.py`) | `MODE=local` (Default) | `MODE=cloud` (AWS) |
|---|---|---|
| **`Storage`** | `LocalStorage` (`cloud/storage.py`) — atomic writes under `<RUNS_DIR>/outputs/<run_id>/` | `S3Storage` (`cloud/aws_storage.py`) — Amazon S3 bucket (`CLOUD_STORAGE_BUCKET`, `CLOUD_STORAGE_PREFIX`, optional `AWS_ENDPOINT_URL`) |
| **`Database`** | `LocalDatabase` (`cloud/database.py`) — SQLite WAL (`DB_PATH`) | `PostgresDatabase` (`cloud/aws_database.py`) — PostgreSQL (`CLOUD_DB_URL`) using `FOR UPDATE SKIP LOCKED` atomic claims |
| **`JobQueue`** | `LocalJobQueue` (`cloud/queue.py`) — SQLite-backed queue | `SQSJobQueue` (`cloud/aws_queue.py`) — Amazon SQS (`CLOUD_QUEUE_URL`) sending lightweight `{run_id}` messages while payloads and state stay in PostgreSQL |
| **`WebSessionStore`** | SQLite `web_sessions` table (`DB_PATH`) | PostgreSQL `web_sessions` table (`CLOUD_DB_URL`) |
| **Worker Execution** | In-process daemon thread(s) (`WORKER_ENABLED=true`, `WORKER_CONCURRENCY`) | Decoupled worker container running `python worker.py` (`WORKER_ENABLED=false` on web, `WORKER_CONCURRENCY >= 1` on worker) |

See [`AWS_DEPLOY.md`](AWS_DEPLOY.md) for EC2 (`MODE=local`) and ECS/RDS/S3/SQS (`MODE=cloud`) deployment instructions, and [`docker-compose.aws.yml`](docker-compose.aws.yml) for local AWS simulation with PostgreSQL + LocalStack.
