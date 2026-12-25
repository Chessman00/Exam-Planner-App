# Smart Exam Planner — Security Stance (Local Mode)

This build runs exclusively in **LOCAL mode** (`MODE=local`) on a single laptop with no internet access and no external cloud services.

## Threat Model & Controls

1. **Authentication (No Login in Local Mode)**
   - No user accounts, passwords, or authentication tokens exist in local mode because the application runs locally for a single operator.
   - A future cloud deployment will add authentication and tenant isolation in the cloud layer without altering `core/`.

2. **Upload Size Limit (10 MB CSV Cap)**
   - `.streamlit/config.toml` explicitly sets `maxUploadSize = 10` (MB per uploaded file).
   - `.env.example` documents `MAX_UPLOAD_MB=10`, enforced by `cloud/config.py`.

3. **File-Type & Encoding Checks**
   - Upload widgets restrict input tables to `.csv` (plus `.xlsx` / `.csv` where timetable re-upload is accepted).
   - `core/clean_input.py` and `core/validate_input.py` decode CSVs strictly as UTF-8 or UTF-8-BOM (`utf-8-sig`) and reject unsupported encodings or malformed schemas before any solver runs.

4. **Safe File Names & Path-Traversal Prevention**
   - `cloud/storage.py` (`LocalStorage`) validates every `run_id` and filename with strict allowlist patterns (`^[A-Za-z0-9][A-Za-z0-9_.-]*$`), rejects path separators (`/` and `\`) and `..` segments, and verifies resolved paths remain inside `<RUNS_DIR>/outputs/<run_id>/`.
   - File writes use temporary files + `os.fsync` + `os.replace` for atomic persistence.

5. **Formula-Injection Protection in Excel Exports**
   - `core/excel_export.py` forces any text cell starting with `=`, `+`, `-`, or `@` to be stored explicitly with string cell type (`data_type="s"`) so Excel never evaluates user-supplied text as a formula.

6. **XSRF Protection & Telemetry Disabled**
   - `.streamlit/config.toml` explicitly enables `enableXsrfProtection = true` and disables external telemetry (`gatherUsageStats = false`).
   - All UI fonts and SVG assets are bundled locally (`assets/fonts/SourceSans3-Regular.woff2`, inline SVGs in `core/theme.py`) with zero external CDN requests.

7. **PII-Free Logs & Metadata-Only Run History**
   - `cloud/logging_setup.py` logs only a strict allowlist of non-PII fields (`timestamp`, `event`, `run_id`, `tool`, `method`, `status`, `outcome`, `attempt`, counts, and `duration_ms`) to `<LOG_DIR>/jobs.log` — student names and roll numbers are never written to job logs.
   - `pages/3_Run_History.py` displays run metadata only (status, outcome, timestamps, counts); downloadable artifacts (`timetable_*.xlsx`, `timetable_*.csv`, `seating_*.xlsx`) are accessible only via the run's own `?run=<run_id>` page link, and only when the independent verifier passed with zero violations.
   - Accessibility flags (`requires_accessible_ground_floor`) are used internally for seat reservation (S6) and omitted from all exported Excel sheets and CSVs.
