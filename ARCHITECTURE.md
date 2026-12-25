# Smart Exam Planner — Architecture

## Local System Architecture

```mermaid
flowchart LR
    User["User Browser\n(Streamlit UI)"] --> Pages["app.py & pages/1..5\n+ ui_components.py"]
    Pages -->|"In-process quick calls\n(clean, validate, readiness, clashes)"| Jobs["cloud/jobs.py\n(Thin Adapter)"]
    Pages -->|"Queued Generate jobs\n(submit, poll, ?run= restore)"| Jobs
    Jobs --> Core["core/\n(CSPs, decoder, verifier, Excel)"]
    Jobs --> Queue["cloud/queue.py\nLocalJobQueue"]
    Jobs --> DB["cloud/database.py\nLocalDatabase (SQLite WAL)"]
    Jobs --> Storage["cloud/storage.py\nLocalStorage (runs/outputs/)"]
    Worker["cloud/worker.py\nLocalWorker (single daemon thread)"] -->|"claim_next_job +\nheartbeat / progress"| Queue
    Worker -->|"execute_job_payload"| Jobs
    Worker -->|"write verified files\natomically"| Storage
    Worker -->|"JSON event logs\n(no PII)"| Logs["cloud/logging_setup.py\nlogs/jobs.log"]
```

## Viva Explanation

The application separates presentation, job orchestration, and constraint-solving logic into three cleanly bounded layers so neither UI rendering nor persistence can interfere with correctness. All Streamlit pages (`app.py` and `pages/1..5`) interact with the rest of the system exclusively through `cloud/jobs.py`, which routes fast interactive tasks (input cleaning, CSV validation, readiness checks, and clash repairs) directly to `core/` in-process while placing long-running `Generate` requests onto a SQLite-backed job queue. A single background daemon thread (`LocalWorker`) atomically claims pending jobs, sends periodic heartbeats, enforces solver deadlines, runs the independent verifier (`core/verifier.py`) on every candidate plan, and atomically writes downloadable Excel and CSV files only when verification returns zero violations.

## Extension Seam (Local -> Cloud)

All persistence and background execution depend on three abstract interfaces defined in `cloud/interfaces.py`, allowing a future cloud deployment to swap backends by configuration (`MODE`) without changing `core/` or `pages/`:

1. **`Storage`** (`LocalStorage` -> object storage such as S3/GCS with presigned URLs): saves, retrieves, lists, and deletes per-run output artifacts under `outputs/<run_id>/`.
2. **`Database`** (`LocalDatabase` -> managed PostgreSQL): stores job lifecycle rows, atomic claim locks, heartbeats, progress, run history metadata, and benchmark measurements.
3. **`JobQueue`** (`LocalJobQueue` -> managed queue such as SQS/Pub/Sub): enqueues Generate jobs, delivers them to workers, deletes completed items, and dead-letters jobs after `MAX_ATTEMPTS` failures.
