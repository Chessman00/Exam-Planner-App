# Smart Exam Planner — Security Stance (Local & Public Demo Mode)

This build runs in **LOCAL mode** (`MODE=local`) using SQLite, local filesystem storage, and a single background worker thread. It can run offline on a single laptop or inside Docker with optional per-browser session isolation (`PUBLIC_DEMO=true`).

## Threat Model & Controls

1. **Authentication & Public Demo Session Isolation**
   - No user accounts, passwords, or login tokens exist in local mode.
   - When `PUBLIC_DEMO=true` (default in `Dockerfile` and `docker-compose.yml`), `web/session_store.py` (`WebSessionStore`) binds each queued `run_id` to the caller's anonymous `X-Session-Id` header (validated by `^[A-Za-z0-9_-]{8,64}$`).
   - Run History listing (`/api/runs`), run restoration (`/api/runs/{run_id}/restore`), and resubmission (`/api/runs/{run_id}/resubmit`) filter strictly to runs owned by that browser session, preventing visitors from seeing or opening other visitors' uploaded runs.
   - Note: legacy runs without an owner row in `web_sessions` remain accessible via direct `owns_run()` check for CLI/local compatibility.

2. **Browser Hardening & Offline Assets**
   - `web/api.py` registers `_SecurityHeadersMiddleware`, setting `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, and `Referrer-Policy: same-origin` on every HTTP response.
   - All stylesheets, scripts, inline SVG illustrations, and `.woff2` fonts are served locally from `/static` and `/assets/fonts/` with zero external CDN requests and no external telemetry.

3. **Upload Size Limits**
   - `cloud/config.py` reads `MAX_UPLOAD_MB` (default `10` MB).
   - `web/api.py` enforces this byte cap via `_read_upload_bytes()` on every file upload endpoint and returns HTTP `413` if a file exceeds the limit.

4. **Input Validation, File-Type & Encoding Checks**
   - Upload endpoints accept CSV tables (plus `.csv`/`.xlsx` where timetable upload is supported).
   - Template downloads (`/api/templates/{name}`) restrict filenames through an explicit `ALLOWED_TEMPLATE_NAMES` allowlist.
   - `core/clean_input.py` and `core/validate_input.py` decode CSVs strictly as UTF-8 or UTF-8-BOM (`utf-8-sig`) and reject unsupported encodings or malformed schemas before any solver runs.
   - `web/api.py` validates request bounds (`gap` in `0..5`, `col_gap` in `1..5`, `alpha` whole `0..5`, `beta` in `0..3` step `0.5`) before invoking solvers or exports.

5. **Safe File Names & Path-Traversal Prevention**
   - `cloud/storage.py` (`LocalStorage`) validates every `run_id` and filename with strict allowlist patterns (`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`), rejects null bytes, path separators (`/` and `\`), and `..` segments, and verifies resolved paths remain inside `<RUNS_DIR>/outputs/<run_id>/`.
   - File writes use temporary files in the target directory + `flush()` + `os.fsync()` + `os.replace()` for atomic persistence.

6. **Formula-Injection Protection in Excel Exports**
   - `core/excel_export.py` forces every string cell via `_set_cell_value()` to use explicit string cell type (`data_type = "s"`) and sets text number format (`"@"`) whenever a value begins with `=`, `+`, `-`, or `@`, preventing Excel from evaluating user-supplied text as formulas.

7. **Verified-Only Release & Export Gating**
   - Export endpoints (`/api/timetable/export/{fmt}` and `/api/seating/export/{fmt}`) re-run clash/verification checks before generating files and return HTTP `400` if any violation exists.
   - Background workers write downloadable artifacts to `<RUNS_DIR>/outputs/<run_id>/` only when the independent verifier (`core/verifier.py`) returns zero violations.

8. **PII-Free Logs & Accessibility Data Handling**
   - `cloud/logging_setup.py` (`JobLogger`) enforces an explicit allowlist of non-PII keys (`tool`, `method`, `status`, `outcome`, `attempts`, `dead_letter`, `courses`, `students`, `rooms`, `violations`, `duration_ms`, `seed`, `worker_id`, `error_type`) when writing JSON lines to `<LOG_DIR>/jobs.log` — student names, roll numbers, attendance lists, and raw exception messages are never logged.
   - The Run History API returns metadata only (status, outcome, timestamps, counts), not raw student rosters.
   - Accessibility flags (`requires_accessible_ground_floor`) are used internally for seat reservation (S6) and omitted from all exported Excel sheets, CSVs, and PDFs.
