# Smart Exam Planner — Architecture

## System Architecture

```mermaid
flowchart LR
    User["User Browser\n(HTML/CSS/JS SPA)"] -->|"HTTP/JSON + X-Session-Id\n(/, /static/*, /assets/*, /api/*)"| Server["server.py + web/api.py\n(Starlette / Uvicorn ASGI)"]
    Server -->|"Per-browser session scoping\n(PUBLIC_DEMO)"| Sessions["web/session_store.py\nWebSessionStore (web_sessions)"]
    Server -->|"In-process quick calls\n(clean, validate, readiness, clashes, exports)"| Jobs["cloud/jobs.py\n(Thin Adapter)"]
    Server -->|"Queued Generate jobs\n(submit, poll, restore, resubmit)"| Jobs
    Jobs --> Core["core/\n(CSPs, decoder, verifier, Excel, PDF)"]
    Jobs --> Queue["cloud/queue.py\nLocalJobQueue"]
    Jobs --> DB["cloud/database.py\nLocalDatabase (SQLite WAL)"]
    Jobs --> Storage["cloud/storage.py\nLocalStorage (runs/outputs/)"]
    Worker["cloud/worker.py\nLocalWorker (single daemon thread)"] -->|"claim_next_job +\nheartbeat / progress"| Queue
    Worker -->|"execute_job_payload"| Jobs
    Worker -->|"write verified files\natomically"| Storage
    Worker -->|"JSON event logs\n(no PII)"| Logs["cloud/logging_setup.py\nlogs/jobs.log"]
```

## Layer Separation

The application separates presentation, HTTP orchestration, job persistence, and constraint-solving logic into four cleanly bounded layers:

1. **Frontend SPA (`web/static/`)** — Offline-capable vanilla HTML/CSS/JS single-page application (`index.html`, `css/styles.css`, `js/{api,main,pages,timetable,seating,ui}.js`). Assets and `.woff2` fonts are served locally from `/static` and `/assets/fonts/` with zero external CDN requests.
2. **HTTP API & Session Layer (`server.py`, `web/api.py`, `web/session_store.py`)** — Starlette ASGI application served by Uvicorn. Attaches browser security headers (`_SecurityHeadersMiddleware`), enforces upload size caps (`MAX_UPLOAD_MB`), validates request parameters (including `gap`, `col_gap`, `alpha`, and `beta`), manages anonymous `X-Session-Id` scoping for `PUBLIC_DEMO=true` in a separate `web_sessions` SQLite table, and delegates all domain logic strictly to `cloud/jobs.py`.
3. **Jobs Layer (`cloud/`)** — `cloud/jobs.py` routes fast interactive calls (input cleaning, CSV validation, readiness checks, clash repair, and verified Excel/CSV/PDF exports) directly to `core/` in-process, while placing long-running `Generate` requests onto the SQLite WAL job queue. A single background daemon thread (`LocalWorker`) atomically claims pending jobs, sends periodic heartbeats, enforces solver deadlines, runs the independent verifier on every candidate plan, and atomically writes downloadable outputs only when verification succeeds with zero violations.
4. **Domain, Solvers & Independent Verifier (`core/`)** — Pure Python modules with zero `cloud` or web-framework dependencies. `core/verifier.py` imports only stdlib + `pandas` (nothing from the rest of `core/`), ensuring generated plans are checked independently before release. Exports live in `core/excel_export.py` and `core/pdf_export.py`.

## Extension Seam (Local -> Cloud)

All persistence and background execution depend on three abstract interfaces defined in `cloud/interfaces.py`, allowing a future cloud deployment to swap backends by configuration (`MODE`) without changing `core/` or `web/static/`:

1. **`Storage`** (`LocalStorage` -> object storage such as S3/GCS with presigned URLs): saves, retrieves, lists, and deletes per-run output artifacts under `<RUNS_DIR>/outputs/<run_id>/`.
2. **`Database`** (`LocalDatabase` -> managed PostgreSQL): stores job lifecycle rows, atomic claim locks, heartbeats, progress, run history metadata, and benchmark measurements.
3. **`JobQueue`** (`LocalJobQueue` -> managed queue such as SQS/Pub/Sub): enqueues Generate jobs, delivers them to workers, deletes completed items, and dead-letters jobs after `MAX_ATTEMPTS` failures.
