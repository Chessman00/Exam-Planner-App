# Smart Exam Planner — Security Stance (Local, Public Demo & AWS Cloud)

Smart Exam Planner runs either in **LOCAL mode** (`MODE=local` — SQLite, local filesystem, in-process worker threads) or **CLOUD mode** (`MODE=cloud` — Amazon RDS PostgreSQL, S3, SQS, and decoupled `worker.py` containers). Both modes support per-browser session isolation (`PUBLIC_DEMO=true`) and enforce the same validation, path-safety, verified-release, and PII-free logging controls.

## Threat Model & Controls

1. **Authentication & Public Demo Session Isolation**
   - No user accounts, passwords, or login tokens exist in local/public-demo deployments.
   - When `PUBLIC_DEMO=true` (default in `Dockerfile`, `docker-compose.yml`, and `docker-compose.aws.yml`), `web/session_store.py` (`WebSessionStore`, backed by SQLite in `MODE=local` or PostgreSQL in `MODE=cloud`) binds each queued `run_id` to the caller's anonymous `X-Session-Id` header (validated by `^[A-Za-z0-9_-]{8,64}$`).
   - Run History listing (`/api/runs`), job polling (`GET /api/jobs/{run_id}`), run restoration (`/api/runs/{run_id}/restore`), resubmission (`/api/runs/{run_id}/resubmit`), and `run_id`-backed `/api/timetable/{evaluate,move,export/{fmt}}` and `/api/seating/{evaluate,export/{fmt}}` endpoints all enforce ownership against the caller's session and return HTTP `404` for unowned runs.
   - Note: legacy runs without an owner row in `web_sessions` remain accessible via `owns_run()` for CLI/local compatibility.

2. **Browser Hardening & Offline Assets**
   - `web/api.py` registers `_SecurityHeadersMiddleware`, setting `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, and `Referrer-Policy: same-origin` on every HTTP response.
   - All stylesheets, scripts, inline SVG illustrations, and `.woff2` fonts are served locally from `/static` and `/assets/fonts/` with zero external CDN requests and no external telemetry.

3. **Upload Size Limits**
   - `cloud/config.py` reads `MAX_UPLOAD_MB` (default `10` MB).
   - `web/api.py` enforces this byte cap via `_read_upload_bytes()` on every file upload endpoint and returns HTTP `413` if a file exceeds the limit.

4. **Input Validation, Timeout Enforcement & Encoding Checks**
   - Upload endpoints accept CSV tables (plus `.csv`/`.xlsx` where timetable upload is supported).
   - Template downloads (`/api/templates/{name}`) restrict filenames through an explicit `ALLOWED_TEMPLATE_NAMES` allowlist.
   - `core/clean_input.py` and `core/validate_input.py` decode CSVs strictly as UTF-8 or UTF-8-BOM (`utf-8-sig`) and reject unsupported encodings or malformed schemas before any solver runs.
   - `web/api.py` validates request bounds (`gap` in `0..5`, `col_gap` in `1..5` for new web submissions while allowing `col_gap=0` for restored/stored runs, `alpha` whole `0..5`, `beta` in `0..3` step `0.5`).
   - `time_limit_seconds` is validated as a finite positive number (rejecting `NaN`, `Inf`, non-numeric, or `<= 0` with HTTP `400`) and hard-capped at `JOB_TIMEOUT_SECONDS` (default `600` seconds) in both `web/api.py` and `cloud/jobs.py` to prevent unbounded CPU exhaustion.

5. **Safe File Names & Path/Key-Traversal Prevention**
   - `cloud/storage.py` (`LocalStorage`) and `cloud/aws_storage.py` (`S3Storage`) both validate every `run_id` and filename with strict allowlist patterns (`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`), rejecting null bytes, path separators (`/` and `\`), and `..` segments.
   - `LocalStorage` verifies resolved paths remain inside `<RUNS_DIR>/outputs/<run_id>/` and writes atomically via temporary file + `flush()` + `os.fsync()` + `os.replace()`.

6. **Formula-Injection Protection in Excel Exports**
   - `core/excel_export.py` forces every string cell via `_set_cell_value()` to use explicit string cell type (`data_type = "s"`) and sets text number format (`"@"`) whenever a value begins with `=`, `+`, `-`, or `@`, preventing Excel from evaluating user-supplied text as formulas.

7. **Verified-Only Release & Export Gating**
   - Export endpoints (`/api/timetable/export/{fmt}` and `/api/seating/export/{fmt}`) re-run clash/verification checks before generating files and return HTTP `400` if any violation exists.
   - Background workers write downloadable artifacts to local storage or S3 only when the independent pure-stdlib verifier (`core/verifier.py`) returns zero violations.

8. **PII-Free Logs & Accessibility Data Handling**
   - `cloud/logging_setup.py` (`JobLogger`) enforces an explicit allowlist of non-PII keys (`tool`, `method`, `status`, `outcome`, `attempts`, `dead_letter`, `courses`, `students`, `rooms`, `violations`, `duration_ms`, `seed`, `worker_id`, `error_type`) when writing JSON lines to `<LOG_DIR>/jobs.log` and/or stdout (`LOG_TO_STDOUT=true` for Docker / CloudWatch Logs) — student names, roll numbers, attendance lists, and raw exception messages are never logged.
   - The Run History API returns metadata only (status, outcome, timestamps, counts), not raw student rosters.
   - Accessibility flags (`requires_accessible_ground_floor`) are used internally for seat reservation (S6) and omitted from all exported Excel sheets, CSVs, and PDFs.

9. **AWS Cloud Deployment Controls (`MODE=cloud`)**
   - **Private Data Plane**: Store S3 artifacts in a private bucket with Block Public Access enabled and SSE-S3 (`AES256`) default encryption; run RDS PostgreSQL in private subnets with TLS (`sslmode=require`) and credentials injected from AWS Secrets Manager or SSM Parameter Store.
   - **No PII in SQS**: `SQSJobQueue` places only lightweight `{run_id}` references on the SQS queue while keeping job payloads inside PostgreSQL.
   - **Least-Privilege IAM**: Scope ECS/App Runner task roles strictly to the dedicated S3 bucket prefix and SQS queue/DLQ ARNs. See [`AWS_DEPLOY.md`](AWS_DEPLOY.md) for the minimal IAM policy JSON and reverse-proxy/ALB TLS configuration.
