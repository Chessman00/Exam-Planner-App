"""SQLite implementation of the Database interface (LOCAL mode).

Uses WAL mode, a 5-second busy timeout, one connection per thread, and short
explicit transactions. Conditional UPDATE statements inside ``BEGIN IMMEDIATE``
guarantee two workers can never claim the same job simultaneously.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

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

# Metadata-only column list so polls/status/history never fetch large JSON payload blobs.
_JOB_META_COLUMNS = (
    "seq, run_id, tool, status, method, settings, seed, created_at, started_at, "
    "finished_at, heartbeat_at, attempts, dead_letter, progress, generation, "
    "outcome, duration_seconds, violations, error, worker_id"
)


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted with fixed microsecond precision."""
    return datetime.now(timezone.utc).strftime(UTC_FORMAT)


def normalize_timestamp(value: Optional[str]) -> str:
    """Normalize an ISO-8601 timestamp string to fixed UTC format for safe SQL ordering."""
    if value is None:
        return utc_now_iso()
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime(UTC_FORMAT)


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


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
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
    dead_letter INTEGER NOT NULL DEFAULT 0,
    progress REAL NOT NULL DEFAULT 0.0,
    generation INTEGER,
    outcome TEXT,
    duration_seconds REAL,
    violations TEXT NOT NULL DEFAULT '{"count": 0, "check_ids": []}',
    error TEXT,
    worker_id TEXT,
    payload TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status_created
    ON jobs (status, created_at, seq);

CREATE TABLE IF NOT EXISTS benchmark_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    tool TEXT NOT NULL,
    method TEXT NOT NULL,
    size_students INTEGER NOT NULL,
    payload TEXT NOT NULL
);
"""


class LocalDatabase(Database):
    """Thread-safe SQLite Database implementation for LOCAL mode."""

    def __init__(self, db_path: Path | str) -> None:
        self._is_memory = str(db_path) == ":memory:"
        self.db_path = ":memory:" if self._is_memory else str(Path(db_path).resolve())
        if not self._is_memory:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        self._local = threading.local()
        self._conns_lock = threading.Lock()
        self._conns: list[sqlite3.Connection] = []
        self._mem_conn: Optional[sqlite3.Connection] = None
        self._mem_lock = threading.Lock()

        self._init_schema()

    def _new_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            self.db_path,
            timeout=5.0,
            isolation_level=None,  # explicit BEGIN/COMMIT for short transactions
            check_same_thread=not self._is_memory,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000;")
        if not self._is_memory:
            conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _get_conn(self) -> sqlite3.Connection:
        if self._is_memory:
            if self._mem_conn is None:
                self._mem_conn = self._new_connection()
                self._conns.append(self._mem_conn)
            return self._mem_conn

        conn: Optional[sqlite3.Connection] = getattr(self._local, "conn", None)
        if conn is None:
            conn = self._new_connection()
            self._local.conn = conn
            with self._conns_lock:
                self._conns.append(conn)
        return conn

    def _init_schema(self) -> None:
        conn = self._get_conn()
        conn.executescript(_SCHEMA_SQL)

    def close(self) -> None:
        """Close all SQLite connections created by this instance."""
        with self._conns_lock:
            for conn in self._conns:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass
            self._conns.clear()
        self._mem_conn = None
        self._local = threading.local()

    def _execute_write(self, callback: Any) -> Any:
        """Run a short ``BEGIN IMMEDIATE`` write transaction and return callback output."""
        if self._is_memory:
            with self._mem_lock:
                return self._run_tx(self._get_conn(), callback)
        return self._run_tx(self._get_conn(), callback)

    @staticmethod
    def _run_tx(conn: sqlite3.Connection, callback: Any) -> Any:
        conn.execute("BEGIN IMMEDIATE")
        try:
            result = callback(conn)
            conn.execute("COMMIT")
            return result
        except Exception:
            conn.execute("ROLLBACK")
            raise

    @staticmethod
    def _row_to_dict(
        row: sqlite3.Row,
        queue_position: Optional[int] = None,
        include_payload: bool = False,
    ) -> dict[str, Any]:
        settings = json.loads(row["settings"]) if row["settings"] else {}
        violations = (
            json.loads(row["violations"])
            if row["violations"]
            else {"count": 0, "check_ids": []}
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
            data["payload"] = json.loads(row["payload"]) if row["payload"] else None
        return data

    @staticmethod
    def _compute_queue_position(
        conn: sqlite3.Connection, row: sqlite3.Row
    ) -> Optional[int]:
        if row["status"] != STATUS_PENDING:
            return None
        count_row = conn.execute(
            """
            SELECT COUNT(*) AS ahead
            FROM jobs
            WHERE status = ?
              AND (created_at < ? OR (created_at = ? AND seq < ?))
            """,
            (STATUS_PENDING, row["created_at"], row["created_at"], row["seq"]),
        ).fetchone()
        return int(count_row["ahead"]) + 1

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

        def _tx(conn: sqlite3.Connection) -> dict[str, Any]:
            conn.execute(
                """
                INSERT INTO jobs (
                    run_id, tool, status, method, settings, seed,
                    created_at, attempts, dead_letter, progress, violations, payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 0.0, ?, ?)
                """,
                (
                    run_id,
                    tool,
                    status,
                    method,
                    settings_json,
                    seed,
                    created_at,
                    json.dumps({"count": 0, "check_ids": []}),
                    payload_json,
                ),
            )
            row = conn.execute(
                "SELECT * FROM jobs WHERE run_id = ?", (run_id,)
            ).fetchone()
            return self._row_to_dict(row, self._compute_queue_position(conn, row))

        return self._execute_write(_tx)

    def get_job(
        self, run_id: str, include_payload: bool = False
    ) -> Optional[dict[str, Any]]:
        """Fetch one job row by ``run_id`` with its derived queue_position."""
        cols = "*" if include_payload else _JOB_META_COLUMNS
        conn = self._get_conn()
        row = conn.execute(
            f"SELECT {cols} FROM jobs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if row is None:
            return None
        return self._row_to_dict(
            row,
            self._compute_queue_position(conn, row),
            include_payload=include_payload,
        )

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

        def _tx(conn: sqlite3.Connection) -> Optional[dict[str, Any]]:
            cursor = conn.execute(
                """
                UPDATE jobs
                SET status = ?,
                    worker_id = ?,
                    started_at = COALESCE(started_at, ?),
                    heartbeat_at = ?
                WHERE run_id = ?
                  AND (
                      status = ?
                      OR (
                          status = ?
                          AND heartbeat_at IS NOT NULL
                          AND heartbeat_at < ?
                      )
                  )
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
            if cursor.rowcount != 1:
                return None
            row = conn.execute(
                "SELECT * FROM jobs WHERE run_id = ?", (run_id,)
            ).fetchone()
            return self._row_to_dict(row, None, include_payload=True)

        return self._execute_write(_tx)

    def claim_next_job(
        self,
        worker_id: str,
        stale_heartbeat_seconds: float,
        now: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Atomically claim the oldest pending or stale-heartbeat running job."""
        now_iso = normalize_timestamp(now)
        stale_cutoff = _subtract_seconds(now_iso, stale_heartbeat_seconds)

        def _tx(conn: sqlite3.Connection) -> Optional[dict[str, Any]]:
            candidate = conn.execute(
                """
                SELECT run_id
                FROM jobs
                WHERE status = ?
                   OR (
                       status = ?
                       AND heartbeat_at IS NOT NULL
                       AND heartbeat_at < ?
                   )
                ORDER BY created_at ASC, seq ASC
                LIMIT 1
                """,
                (STATUS_PENDING, STATUS_RUNNING, stale_cutoff),
            ).fetchone()
            if candidate is None:
                return None
            target_id = candidate["run_id"]
            cursor = conn.execute(
                """
                UPDATE jobs
                SET status = ?,
                    worker_id = ?,
                    started_at = COALESCE(started_at, ?),
                    heartbeat_at = ?
                WHERE run_id = ?
                  AND (
                      status = ?
                      OR (
                          status = ?
                          AND heartbeat_at IS NOT NULL
                          AND heartbeat_at < ?
                      )
                  )
                """,
                (
                    STATUS_RUNNING,
                    worker_id,
                    now_iso,
                    now_iso,
                    target_id,
                    STATUS_PENDING,
                    STATUS_RUNNING,
                    stale_cutoff,
                ),
            )
            if cursor.rowcount != 1:
                return None
            row = conn.execute(
                "SELECT * FROM jobs WHERE run_id = ?", (target_id,)
            ).fetchone()
            return self._row_to_dict(row, None, include_payload=True)

        return self._execute_write(_tx)

    def heartbeat(
        self,
        run_id: str,
        worker_id: str,
        now: Optional[str] = None,
    ) -> bool:
        """Refresh heartbeat timestamp if ``worker_id`` still owns this running job."""
        now_iso = normalize_timestamp(now)

        def _tx(conn: sqlite3.Connection) -> bool:
            cursor = conn.execute(
                """
                UPDATE jobs
                SET heartbeat_at = ?
                WHERE run_id = ? AND status = ? AND worker_id = ?
                """,
                (now_iso, run_id, STATUS_RUNNING, worker_id),
            )
            return cursor.rowcount == 1

        return self._execute_write(_tx)

    def update_progress(
        self,
        run_id: str,
        progress: float,
        generation: Optional[int] = None,
        worker_id: Optional[str] = None,
    ) -> None:
        """Update job progress (clamped to 0..1) and optional GA generation."""
        clamped = max(0.0, min(1.0, float(progress)))

        def _tx(conn: sqlite3.Connection) -> None:
            if worker_id is not None:
                conn.execute(
                    """
                    UPDATE jobs
                    SET progress = ?, generation = COALESCE(?, generation)
                    WHERE run_id = ? AND status = ? AND worker_id = ?
                    """,
                    (clamped, generation, run_id, STATUS_RUNNING, worker_id),
                )
            else:
                conn.execute(
                    """
                    UPDATE jobs
                    SET progress = ?, generation = COALESCE(?, generation)
                    WHERE run_id = ?
                    """,
                    (clamped, generation, run_id),
                )

        self._execute_write(_tx)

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
        if isinstance(violations, dict) and "count" in violations and "check_ids" in violations:
            viol_summary = violations
        else:
            viol_summary = summarize_violations(violations)

        def _tx(conn: sqlite3.Connection) -> dict[str, Any]:
            cursor = conn.execute(
                """
                UPDATE jobs
                SET status = ?,
                    outcome = ?,
                    duration_seconds = ?,
                    violations = ?,
                    error = ?,
                    progress = 1.0,
                    finished_at = ?,
                    heartbeat_at = ?
                WHERE run_id = ?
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
            if cursor.rowcount != 1:
                raise KeyError(f"Job not found: {run_id}")
            row = conn.execute(
                "SELECT * FROM jobs WHERE run_id = ?", (run_id,)
            ).fetchone()
            return self._row_to_dict(row, None)

        return self._execute_write(_tx)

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

        def _tx(conn: sqlite3.Connection) -> dict[str, Any]:
            current = conn.execute(
                "SELECT * FROM jobs WHERE run_id = ?", (run_id,)
            ).fetchone()
            if current is None:
                raise KeyError(f"Job not found: {run_id}")

            attempts = int(current["attempts"]) + 1
            if attempts >= int(max_attempts):
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?,
                        attempts = ?,
                        dead_letter = 1,
                        outcome = ?,
                        duration_seconds = ?,
                        error = ?,
                        finished_at = ?,
                        heartbeat_at = ?,
                        worker_id = NULL
                    WHERE run_id = ?
                    """,
                    (
                        STATUS_FAILED,
                        attempts,
                        str(outcome),
                        float(duration_seconds),
                        str(error),
                        now_iso,
                        now_iso,
                        run_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?,
                        attempts = ?,
                        dead_letter = 0,
                        error = ?,
                        heartbeat_at = NULL,
                        worker_id = NULL
                    WHERE run_id = ?
                    """,
                    (STATUS_PENDING, attempts, str(error), run_id),
                )

            row = conn.execute(
                "SELECT * FROM jobs WHERE run_id = ?", (run_id,)
            ).fetchone()
            return self._row_to_dict(row, self._compute_queue_position(conn, row))

        return self._execute_write(_tx)

    def set_payload(self, run_id: str, payload: Optional[dict[str, Any]]) -> None:
        """Store or clear the JSON job payload on an existing job row."""
        payload_json = json.dumps(payload) if payload is not None else None

        def _tx(conn: sqlite3.Connection) -> None:
            cursor = conn.execute(
                "UPDATE jobs SET payload = ? WHERE run_id = ?",
                (payload_json, run_id),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"Job not found: {run_id}")

        self._execute_write(_tx)

    def delete_job_row(self, run_id: str) -> None:
        """Delete a job row completely (used by queue.delete for pending jobs)."""

        def _tx(conn: sqlite3.Connection) -> None:
            conn.execute("DELETE FROM jobs WHERE run_id = ?", (run_id,))

        self._execute_write(_tx)

    def mark_dead_letter(
        self, run_id: str, error: str, finished_at: Optional[str] = None
    ) -> dict[str, Any]:
        """Force a job into dead-letter failed state with no automatic requeue."""
        now_iso = normalize_timestamp(finished_at)

        def _tx(conn: sqlite3.Connection) -> dict[str, Any]:
            cursor = conn.execute(
                """
                UPDATE jobs
                SET status = ?,
                    dead_letter = 1,
                    outcome = ?,
                    error = ?,
                    finished_at = ?,
                    heartbeat_at = ?,
                    worker_id = NULL,
                    payload = NULL
                WHERE run_id = ?
                """,
                (
                    STATUS_FAILED,
                    OUTCOME_FAILED,
                    str(error),
                    now_iso,
                    now_iso,
                    run_id,
                ),
            )
            if cursor.rowcount != 1:
                raise KeyError(f"Job not found: {run_id}")
            row = conn.execute(
                "SELECT * FROM jobs WHERE run_id = ?", (run_id,)
            ).fetchone()
            return self._row_to_dict(row, None)

        return self._execute_write(_tx)

    def list_jobs(
        self,
        limit: int = 100,
        status: Optional[str] = None,
        tool: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return recent job rows ordered newest first."""
        conn = self._get_conn()
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if tool is not None:
            clauses.append("tool = ?")
            params.append(tool)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(int(limit))
        rows = conn.execute(
            f"SELECT {_JOB_META_COLUMNS} FROM jobs {where_sql} ORDER BY created_at DESC, seq DESC LIMIT ?",
            params,
        ).fetchall()
        return [
            self._row_to_dict(row, self._compute_queue_position(conn, row))
            for row in rows
        ]

    def has_active_job(self) -> bool:
        """Return True if any job is currently pending or running."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT 1 FROM jobs WHERE status IN (?, ?) LIMIT 1",
            (STATUS_PENDING, STATUS_RUNNING),
        ).fetchone()
        return row is not None

    def queue_position(self, run_id: str) -> Optional[int]:
        """Return 1-based queue position for a pending job, else None."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT seq, status, created_at FROM jobs WHERE run_id = ?", (run_id,)
        ).fetchone()
        if row is None:
            return None
        return self._compute_queue_position(conn, row)

    def get_status_summary(self) -> dict[str, Any]:
        """Compute System Status metrics from the jobs table."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT status, dead_letter, outcome, created_at, started_at, duration_seconds FROM jobs"
        ).fetchall()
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

    def save_benchmark_result(self, record: dict[str, Any]) -> None:
        """Persist one benchmark result row."""
        created_at = normalize_timestamp(record.get("created_at"))
        tool = str(record.get("tool", ""))
        method = str(record.get("method", ""))
        size_students = int(record.get("size_students", 0))
        payload_json = json.dumps(record, sort_keys=True)

        def _tx(conn: sqlite3.Connection) -> None:
            conn.execute(
                """
                INSERT INTO benchmark_results (created_at, tool, method, size_students, payload)
                VALUES (?, ?, ?, ?, ?)
                """,
                (created_at, tool, method, size_students, payload_json),
            )

        self._execute_write(_tx)

    def list_benchmark_results(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return saved benchmark rows ordered newest first."""
        conn = self._get_conn()
        rows = conn.execute(
            "SELECT * FROM benchmark_results ORDER BY id DESC LIMIT ?",
            (int(limit),),
        ).fetchall()
        results: list[dict[str, Any]] = []
        for row in rows:
            data = json.loads(row["payload"])
            data.setdefault("created_at", row["created_at"])
            results.append(data)
        return results
