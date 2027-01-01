"""PostgreSQL (Amazon RDS) implementation of the Database interface (CLOUD mode).

Uses lazy ``import psycopg`` so ``MODE=local`` runs offline with zero AWS or
PostgreSQL packages installed. Concurrent workers claim jobs atomically via
conditional ``UPDATE ... RETURNING *`` and ``FOR UPDATE SKIP LOCKED``.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from cloud.database import normalize_timestamp
from cloud.interfaces import (
    Database,
    OUTCOME_FAILED,
    OUTCOME_SUCCESS,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    summarize_violations,
)

UTC_FORMAT = "%Y-%m-%dT%H:%M:%S.%f+00:00"

# Metadata-only column list so polls/status/history never fetch large JSON payload blobs over RDS.
_JOB_META_COLUMNS = (
    "seq, run_id, tool, status, method, settings, seed, created_at, started_at, "
    "finished_at, heartbeat_at, attempts, dead_letter, progress, generation, "
    "outcome, duration_seconds, violations, error, worker_id"
)

_PG_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS jobs (
        seq BIGSERIAL PRIMARY KEY,
        run_id TEXT UNIQUE NOT NULL,
        tool TEXT NOT NULL,
        status TEXT NOT NULL,
        method TEXT NOT NULL,
        settings TEXT NOT NULL DEFAULT '{}',
        seed INTEGER NOT NULL DEFAULT 42,
        created_at TEXT NOT NULL,
        started_at TEXT,
        finished_at TEXT,
        heartbeat_at TEXT,
        attempts INTEGER NOT NULL DEFAULT 0,
        dead_letter BOOLEAN NOT NULL DEFAULT FALSE,
        progress DOUBLE PRECISION NOT NULL DEFAULT 0.0,
        generation INTEGER,
        outcome TEXT,
        duration_seconds DOUBLE PRECISION,
        violations TEXT NOT NULL DEFAULT '{"count": 0, "check_ids": []}',
        error TEXT,
        worker_id TEXT,
        payload TEXT
    )
    """,
    """
    CREATE INDEX IF NOT EXISTS idx_jobs_status_created
        ON jobs (status, created_at, seq)
    """,
    """
    CREATE TABLE IF NOT EXISTS benchmark_results (
        id BIGSERIAL PRIMARY KEY,
        created_at TEXT NOT NULL,
        tool TEXT NOT NULL,
        method TEXT NOT NULL,
        size_students INTEGER NOT NULL,
        payload TEXT NOT NULL
    )
    """,
)


def _subtract_seconds(iso_timestamp: str, seconds: float) -> str:
    dt = datetime.fromisoformat(normalize_timestamp(iso_timestamp))
    return (dt - timedelta(seconds=float(seconds))).strftime(UTC_FORMAT)


def _parse_iso(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _row_to_mapping(cursor: Any, row: Any) -> Optional[dict[str, Any]]:
    if row is None:
        return None
    if isinstance(row, Mapping):
        return dict(row)
    if hasattr(row, "keys"):
        return {k: row[k] for k in row.keys()}
    desc = getattr(cursor, "description", None) or ()
    cols = [col[0] for col in desc]
    return dict(zip(cols, row))


def _fetchone_dict(cursor: Any) -> Optional[dict[str, Any]]:
    return _row_to_mapping(cursor, cursor.fetchone())


def _fetchall_dicts(cursor: Any) -> list[dict[str, Any]]:
    rows = cursor.fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        mapped = _row_to_mapping(cursor, row)
        if mapped is not None:
            result.append(mapped)
    return result


class PostgresDatabase(Database):
    """Thread-safe PostgreSQL Database implementation for CLOUD mode."""

    def __init__(
        self,
        db_url: str = "",
        conn_factory: Optional[Callable[[], Any]] = None,
        init_schema: bool = True,
    ) -> None:
        clean_url = str(db_url or "").strip()
        if not clean_url and conn_factory is None:
            raise ValueError(
                "PostgresDatabase requires a non-empty db_url (or conn_factory)."
            )
        self.db_url = clean_url
        self._conn_factory = conn_factory
        self._local = threading.local()
        self._conns_lock = threading.Lock()
        self._conns: list[Any] = []

        if init_schema:
            self._init_schema()

    def _open_conn(self) -> Any:
        if self._conn_factory is not None:
            conn = self._conn_factory()
        else:
            try:
                import psycopg
            except ImportError as exc:
                raise ImportError(
                    "psycopg is required for PostgresDatabase in MODE=cloud. "
                    "Install AWS dependencies with: pip install -r requirements-aws.txt"
                ) from exc
            conn = psycopg.connect(self.db_url)
        with self._conns_lock:
            if conn not in self._conns:
                self._conns.append(conn)
        return conn

    def _get_conn(self) -> Any:
        conn = getattr(self._local, "conn", None)
        if conn is None or getattr(conn, "closed", False):
            conn = self._open_conn()
            self._local.conn = conn
        return conn

    def _run_tx(self, callback: Callable[[Any], Any]) -> Any:
        conn = self._get_conn()
        try:
            result = callback(conn)
            if not getattr(conn, "autocommit", False):
                conn.commit()
            return result
        except Exception:
            if not getattr(conn, "autocommit", False):
                try:
                    conn.rollback()
                except Exception:
                    pass
            raise

    def _init_schema(self) -> None:
        def _tx(conn: Any) -> None:
            with conn.cursor() as cur:
                for stmt in _PG_SCHEMA_STATEMENTS:
                    cur.execute(stmt)

        self._run_tx(_tx)

    def close(self) -> None:
        """Close all PostgreSQL connections created by this instance."""
        with self._conns_lock:
            for conn in self._conns:
                try:
                    conn.close()
                except Exception:
                    pass
            self._conns.clear()
        self._local = threading.local()

    @staticmethod
    def _row_to_dict(
        row: Mapping[str, Any],
        queue_position: Optional[int] = None,
        include_payload: bool = False,
    ) -> dict[str, Any]:
        raw_settings = row.get("settings")
        settings = (
            json.loads(raw_settings)
            if isinstance(raw_settings, str) and raw_settings
            else (dict(raw_settings) if isinstance(raw_settings, Mapping) else {})
        )
        raw_violations = row.get("violations")
        violations = (
            json.loads(raw_violations)
            if isinstance(raw_violations, str) and raw_violations
            else (
                dict(raw_violations)
                if isinstance(raw_violations, Mapping)
                else {"count": 0, "check_ids": []}
            )
        )
        data: dict[str, Any] = {
            "run_id": row["run_id"],
            "tool": row["tool"],
            "status": row["status"],
            "method": row["method"],
            "settings": settings,
            "seed": int(row["seed"]),
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
            "heartbeat_at": row["heartbeat_at"],
            "attempts": int(row["attempts"]),
            "dead_letter": bool(row["dead_letter"]),
            "progress": float(row["progress"]),
            "generation": row["generation"],
            "outcome": row["outcome"],
            "duration_seconds": row["duration_seconds"],
            "violations": violations,
            "error": row["error"],
            "worker_id": row["worker_id"],
            "queue_position": queue_position,
        }
        if include_payload:
            raw_payload = row.get("payload")
            if isinstance(raw_payload, str) and raw_payload:
                data["payload"] = json.loads(raw_payload)
            elif isinstance(raw_payload, Mapping):
                data["payload"] = dict(raw_payload)
            else:
                data["payload"] = None
        return data

    @staticmethod
    def _compute_queue_position(
        cur: Any, row: Mapping[str, Any]
    ) -> Optional[int]:
        if row["status"] != STATUS_PENDING:
            return None
        cur.execute(
            """
            SELECT COUNT(*) AS ahead
            FROM jobs
            WHERE status = %s
              AND (created_at < %s OR (created_at = %s AND seq < %s))
            """,
            (STATUS_PENDING, row["created_at"], row["created_at"], row["seq"]),
        )
        count_row = _fetchone_dict(cur)
        ahead = int(count_row["ahead"]) if count_row is not None else 0
        return ahead + 1

    def create_job(self, job: dict[str, Any]) -> dict[str, Any]:
        """Insert a new pending job row and return it with derived queue_position."""
        run_id = str(job["run_id"])
        tool = str(job["tool"])
        method = str(job["method"])
        settings_json = json.dumps(job.get("settings") or {}, sort_keys=True)
        seed = int(job.get("seed", 42))
        created_at = normalize_timestamp(job.get("created_at"))
        payload_val = job.get("payload")
        payload_json = json.dumps(payload_val) if payload_val is not None else None
        status = str(job.get("status") or STATUS_PENDING)

        def _tx(conn: Any) -> dict[str, Any]:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO jobs (
                        run_id, tool, status, method, settings, seed,
                        created_at, attempts, dead_letter, progress, violations, payload
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, 0, %s, 0.0, %s, %s)
                    RETURNING *
                    """,
                    (
                        run_id,
                        tool,
                        status,
                        method,
                        settings_json,
                        seed,
                        created_at,
                        False,
                        json.dumps({"count": 0, "check_ids": []}),
                        payload_json,
                    ),
                )
                row = _fetchone_dict(cur)
                assert row is not None
                qpos = self._compute_queue_position(cur, row)
                return self._row_to_dict(row, qpos)

        return self._run_tx(_tx)

    def get_job(
        self, run_id: str, include_payload: bool = False
    ) -> Optional[dict[str, Any]]:
        """Fetch one job row by ``run_id`` with its derived queue_position."""
        cols = "*" if include_payload else _JOB_META_COLUMNS

        def _tx(conn: Any) -> Optional[dict[str, Any]]:
            with conn.cursor() as cur:
                cur.execute(f"SELECT {cols} FROM jobs WHERE run_id = %s", (run_id,))
                row = _fetchone_dict(cur)
                if row is None:
                    return None
                qpos = self._compute_queue_position(cur, row)
                return self._row_to_dict(row, qpos, include_payload=include_payload)

        return self._run_tx(_tx)

    def claim_job(
        self,
        run_id: str,
        worker_id: str,
        stale_heartbeat_seconds: float,
        now: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Atomically claim ``run_id`` if pending or running with a stale heartbeat."""
        now_iso = normalize_timestamp(now)
        stale_cutoff = _subtract_seconds(now_iso, stale_heartbeat_seconds)

        def _tx(conn: Any) -> Optional[dict[str, Any]]:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE jobs
                    SET status = %s,
                        worker_id = %s,
                        started_at = COALESCE(started_at, %s),
                        heartbeat_at = %s
                    WHERE run_id = %s
                      AND (
                          status = %s
                          OR (
                              status = %s
                              AND heartbeat_at IS NOT NULL
                              AND heartbeat_at < %s
                          )
                      )
                    RETURNING *
                    """,
                    (
                        STATUS_RUNNING,
                        worker_id,
                        now_iso,
                        now_iso,
                        run_id,
                        STATUS_PENDING,
                        STATUS_RUNNING,
                        stale_cutoff,
                    ),
                )
                row = _fetchone_dict(cur)
                if row is None:
                    return None
                return self._row_to_dict(row, None, include_payload=True)

        return self._run_tx(_tx)

    def claim_next_job(
        self,
        worker_id: str,
        stale_heartbeat_seconds: float,
        now: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Atomically claim the oldest pending or stale-heartbeat running job."""
        now_iso = normalize_timestamp(now)
        stale_cutoff = _subtract_seconds(now_iso, stale_heartbeat_seconds)

        def _tx(conn: Any) -> Optional[dict[str, Any]]:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    WITH next_job AS (
                        SELECT run_id
                        FROM jobs
                        WHERE status = %s
                           OR (
                               status = %s
                               AND heartbeat_at IS NOT NULL
                               AND heartbeat_at < %s
                           )
                        ORDER BY created_at ASC, seq ASC
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE jobs
                    SET status = %s,
                        worker_id = %s,
                        started_at = COALESCE(jobs.started_at, %s),
                        heartbeat_at = %s
                    FROM next_job
                    WHERE jobs.run_id = next_job.run_id
                    RETURNING jobs.*
                    """,
                    (
                        STATUS_PENDING,
                        STATUS_RUNNING,
                        stale_cutoff,
                        STATUS_RUNNING,
                        worker_id,
                        now_iso,
                        now_iso,
                    ),
                )
                row = _fetchone_dict(cur)
                if row is None:
                    return None
                return self._row_to_dict(row, None, include_payload=True)

        return self._run_tx(_tx)

    def heartbeat(
        self,
        run_id: str,
        worker_id: str,
        now: Optional[str] = None,
    ) -> bool:
        """Refresh heartbeat timestamp if ``worker_id`` still owns this running job."""
        now_iso = normalize_timestamp(now)

        def _tx(conn: Any) -> bool:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE jobs
                    SET heartbeat_at = %s
                    WHERE run_id = %s AND status = %s AND worker_id = %s
                    """,
                    (now_iso, run_id, STATUS_RUNNING, worker_id),
                )
                return cur.rowcount == 1

        return self._run_tx(_tx)

    def update_progress(
        self,
        run_id: str,
        progress: float,
        generation: Optional[int] = None,
        worker_id: Optional[str] = None,
    ) -> None:
        """Update job progress (clamped to 0..1) and optional GA generation."""
        clamped = max(0.0, min(1.0, float(progress)))

        def _tx(conn: Any) -> None:
            with conn.cursor() as cur:
                if worker_id is not None:
                    cur.execute(
                        """
                        UPDATE jobs
                        SET progress = %s, generation = COALESCE(%s, generation)
                        WHERE run_id = %s AND status = %s AND worker_id = %s
                        """,
                        (clamped, generation, run_id, STATUS_RUNNING, worker_id),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE jobs
                        SET progress = %s, generation = COALESCE(%s, generation)
                        WHERE run_id = %s
                        """,
                        (clamped, generation, run_id),
                    )

        self._run_tx(_tx)

    def complete_job(
        self,
        run_id: str,
        outcome: str,
        duration_seconds: float,
        violations: Optional[list[dict[str, Any]]] = None,
        error: Optional[str] = None,
        finished_at: Optional[str] = None,
    ) -> dict[str, Any]:
        """Mark a job done with outcome, timing, and summarized violations."""
        done_iso = normalize_timestamp(finished_at)
        if (
            isinstance(violations, dict)
            and "count" in violations
            and "check_ids" in violations
        ):
            viol_summary = violations
        else:
            viol_summary = summarize_violations(violations)

        def _tx(conn: Any) -> dict[str, Any]:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE jobs
                    SET status = %s,
                        outcome = %s,
                        duration_seconds = %s,
                        violations = %s,
                        error = %s,
                        progress = 1.0,
                        finished_at = %s,
                        heartbeat_at = %s
                    WHERE run_id = %s
                    RETURNING *
                    """,
                    (
                        STATUS_DONE,
                        str(outcome),
                        float(duration_seconds),
                        json.dumps(viol_summary),
                        error,
                        done_iso,
                        done_iso,
                        run_id,
                    ),
                )
                row = _fetchone_dict(cur)
                if row is None:
                    raise KeyError(f"Job not found: {run_id}")
                return self._row_to_dict(row, None)

        return self._run_tx(_tx)

    def fail_job_attempt(
        self,
        run_id: str,
        error: str,
        max_attempts: int = 3,
        outcome: str = OUTCOME_FAILED,
        duration_seconds: float = 0.0,
        finished_at: Optional[str] = None,
    ) -> dict[str, Any]:
        """Increment attempts; requeue if below ``max_attempts``, else dead-letter."""
        now_iso = normalize_timestamp(finished_at)

        def _tx(conn: Any) -> dict[str, Any]:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM jobs WHERE run_id = %s FOR UPDATE",
                    (run_id,),
                )
                current = _fetchone_dict(cur)
                if current is None:
                    raise KeyError(f"Job not found: {run_id}")

                attempts = int(current["attempts"]) + 1
                if attempts >= int(max_attempts):
                    cur.execute(
                        """
                        UPDATE jobs
                        SET status = %s,
                            attempts = %s,
                            dead_letter = %s,
                            outcome = %s,
                            duration_seconds = %s,
                            error = %s,
                            finished_at = %s,
                            heartbeat_at = %s,
                            worker_id = NULL
                        WHERE run_id = %s
                        RETURNING *
                        """,
                        (
                            STATUS_FAILED,
                            attempts,
                            True,
                            str(outcome),
                            float(duration_seconds),
                            str(error),
                            now_iso,
                            now_iso,
                            run_id,
                        ),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE jobs
                        SET status = %s,
                            attempts = %s,
                            dead_letter = %s,
                            error = %s,
                            heartbeat_at = NULL,
                            worker_id = NULL
                        WHERE run_id = %s
                        RETURNING *
                        """,
                        (STATUS_PENDING, attempts, False, str(error), run_id),
                    )
                row = _fetchone_dict(cur)
                assert row is not None
                qpos = self._compute_queue_position(cur, row)
                return self._row_to_dict(row, qpos)

        return self._run_tx(_tx)

    def set_payload(self, run_id: str, payload: Optional[dict[str, Any]]) -> None:
        """Store or clear the JSON job payload on an existing job row."""
        payload_json = json.dumps(payload) if payload is not None else None

        def _tx(conn: Any) -> None:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE jobs SET payload = %s WHERE run_id = %s",
                    (payload_json, run_id),
                )
                if cur.rowcount != 1:
                    raise KeyError(f"Job not found: {run_id}")

        self._run_tx(_tx)

    def delete_job_row(self, run_id: str) -> None:
        """Delete a job row completely (used by queue.delete for pending jobs)."""

        def _tx(conn: Any) -> None:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM jobs WHERE run_id = %s", (run_id,))

        self._run_tx(_tx)

    def mark_dead_letter(
        self, run_id: str, error: str, finished_at: Optional[str] = None
    ) -> dict[str, Any]:
        """Force a job into dead-letter failed state with no automatic requeue."""
        now_iso = normalize_timestamp(finished_at)

        def _tx(conn: Any) -> dict[str, Any]:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE jobs
                    SET status = %s,
                        dead_letter = %s,
                        outcome = %s,
                        error = %s,
                        finished_at = %s,
                        heartbeat_at = %s,
                        worker_id = NULL,
                        payload = NULL
                    WHERE run_id = %s
                    RETURNING *
                    """,
                    (
                        STATUS_FAILED,
                        True,
                        OUTCOME_FAILED,
                        str(error),
                        now_iso,
                        now_iso,
                        run_id,
                    ),
                )
                row = _fetchone_dict(cur)
                if row is None:
                    raise KeyError(f"Job not found: {run_id}")
                return self._row_to_dict(row, None)

        return self._run_tx(_tx)

    def list_jobs(
        self,
        limit: int = 100,
        status: Optional[str] = None,
        tool: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return recent job rows ordered newest first."""

        def _tx(conn: Any) -> list[dict[str, Any]]:
            clauses: list[str] = []
            params: list[Any] = []
            if status is not None:
                clauses.append("status = %s")
                params.append(status)
            if tool is not None:
                clauses.append("tool = %s")
                params.append(tool)
            where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            params.append(int(limit))
            with conn.cursor() as cur:
                cur.execute(
                    f"SELECT {_JOB_META_COLUMNS} FROM jobs {where_sql} ORDER BY created_at DESC, seq DESC LIMIT %s",
                    tuple(params),
                )
                rows = _fetchall_dicts(cur)
                return [
                    self._row_to_dict(row, self._compute_queue_position(cur, row))
                    for row in rows
                ]

        return self._run_tx(_tx)

    def has_active_job(self) -> bool:
        """Return True if any job is currently pending or running."""

        def _tx(conn: Any) -> bool:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT 1 FROM jobs WHERE status IN (%s, %s) LIMIT 1",
                    (STATUS_PENDING, STATUS_RUNNING),
                )
                return cur.fetchone() is not None

        return self._run_tx(_tx)

    def queue_position(self, run_id: str) -> Optional[int]:
        """Return 1-based queue position for a pending job, else None."""

        def _tx(conn: Any) -> Optional[int]:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT seq, status, created_at FROM jobs WHERE run_id = %s",
                    (run_id,),
                )
                row = _fetchone_dict(cur)
                if row is None:
                    return None
                return self._compute_queue_position(cur, row)

        return self._run_tx(_tx)

    def get_status_summary(self) -> dict[str, Any]:
        """Compute System Status metrics from the jobs table."""

        def _tx(conn: Any) -> dict[str, Any]:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT status, dead_letter, outcome, created_at, started_at, duration_seconds FROM jobs"
                )
                rows = _fetchall_dicts(cur)
            counts = {
                STATUS_PENDING: 0,
                STATUS_RUNNING: 0,
                STATUS_DONE: 0,
                STATUS_FAILED: 0,
            }
            finished_count = 0
            success_count = 0
            dead_letter_count = 0
            queue_waits: list[float] = []
            solve_times: list[float] = []

            for row in rows:
                st = row["status"]
                counts[st] = counts.get(st, 0) + 1
                if row["dead_letter"]:
                    dead_letter_count += 1
                if st in (STATUS_DONE, STATUS_FAILED):
                    finished_count += 1
                    if row["outcome"] == OUTCOME_SUCCESS:
                        success_count += 1
                if row["created_at"] and row["started_at"]:
                    c_dt = _parse_iso(row["created_at"])
                    s_dt = _parse_iso(row["started_at"])
                    if c_dt and s_dt:
                        queue_waits.append(max(0.0, (s_dt - c_dt).total_seconds()))
                if row["duration_seconds"] is not None:
                    solve_times.append(float(row["duration_seconds"]))

            success_rate = (success_count / finished_count) if finished_count else 0.0
            avg_wait = (sum(queue_waits) / len(queue_waits)) if queue_waits else 0.0
            avg_solve = (sum(solve_times) / len(solve_times)) if solve_times else 0.0

            return {
                "queue_length": counts[STATUS_PENDING],
                "counts_by_status": counts,
                "total_jobs": len(rows),
                "dead_letter_count": dead_letter_count,
                "success_rate": success_rate,
                "avg_queue_wait_seconds": avg_wait,
                "avg_solve_seconds": avg_solve,
            }

        return self._run_tx(_tx)

    def save_benchmark_result(self, record: dict[str, Any]) -> None:
        """Persist one benchmark result row."""
        created_at = normalize_timestamp(record.get("created_at"))
        tool = str(record.get("tool", ""))
        method = str(record.get("method", ""))
        size_students = int(record.get("size_students", 0))
        payload_json = json.dumps(record, sort_keys=True)

        def _tx(conn: Any) -> None:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO benchmark_results (created_at, tool, method, size_students, payload)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (created_at, tool, method, size_students, payload_json),
                )

        self._run_tx(_tx)

    def list_benchmark_results(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return saved benchmark rows ordered newest first."""

        def _tx(conn: Any) -> list[dict[str, Any]]:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT * FROM benchmark_results ORDER BY id DESC LIMIT %s",
                    (int(limit),),
                )
                rows = _fetchall_dicts(cur)
            results: list[dict[str, Any]] = []
            for row in rows:
                raw = row["payload"]
                data = json.loads(raw) if isinstance(raw, str) else dict(raw)
                data.setdefault("created_at", row["created_at"])
                results.append(data)
            return results

        return self._run_tx(_tx)
