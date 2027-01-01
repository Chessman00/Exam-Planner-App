"""Lightweight browser-session scoping for public multi-visitor deployments.

Stores ``(run_id, session_id)`` mappings in a separate ``web_sessions`` table inside
the configured SQLite database (``MODE=local``) or PostgreSQL database (``MODE=cloud``)
so ``cloud/database.py`` and all existing contract tests remain completely untouched.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3
from typing import Any, Callable, Iterator, Optional

_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


def sanitize_session_id(raw: Optional[str]) -> Optional[str]:
    """Validate client-supplied session identifier or return None."""
    if not raw:
        return None
    cleaned = str(raw).strip()
    if _SESSION_RE.fullmatch(cleaned):
        return cleaned
    return None


def is_public_demo_mode() -> bool:
    """Return True when PUBLIC_DEMO=true/1/yes in environment."""
    raw = os.environ.get("PUBLIC_DEMO", "").strip().lower()
    return raw in ("1", "true", "yes", "on")


def _extract_col0(row: Any, key: str) -> Any:
    """Extract the first column from a tuple, sqlite3.Row, or dict row."""
    if isinstance(row, dict):
        return row[key]
    try:
        return row[0]
    except (KeyError, IndexError, TypeError):
        return row[key]


class WebSessionStore:
    """Maps queued ``run_id`` values to anonymous browser ``session_id`` tokens.

    Supports local SQLite (``db_path``) in ``MODE=local`` and PostgreSQL
    (``db_url`` with lazy ``import psycopg``, or an injected ``conn_factory``
    for testing) in ``MODE=cloud``.
    """

    def __init__(
        self,
        db_path: Path | str | None = None,
        *,
        db_url: Optional[str] = None,
        conn_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        self._db_url = (db_url or "").strip()
        self._conn_factory = conn_factory
        self._use_postgres = bool(self._db_url or self._conn_factory is not None)
        if self._use_postgres:
            self._is_memory = False
            self.db_path = self._db_url or ":postgres:"
        else:
            if db_path is None:
                raise ValueError("db_path is required when db_url/conn_factory is not provided.")
            self._is_memory = str(db_path) == ":memory:"
            self.db_path = ":memory:" if self._is_memory else str(Path(db_path).resolve())
            if not self._is_memory:
                Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self._init_table()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=5.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout = 5000;")
        return conn

    def _connect_pg(self) -> Any:
        if self._conn_factory is not None:
            return self._conn_factory()
        import psycopg  # Lazy import so MODE=local stays zero-AWS-dependency.

        return psycopg.connect(self._db_url)

    @contextmanager
    def _pg_cursor(self) -> Iterator[Any]:
        conn = self._connect_pg()
        try:
            cur = conn.cursor()
            try:
                yield cur
            finally:
                if hasattr(cur, "close"):
                    cur.close()
            if hasattr(conn, "commit"):
                conn.commit()
        except Exception:
            if hasattr(conn, "rollback"):
                conn.rollback()
            raise
        finally:
            if hasattr(conn, "close"):
                conn.close()

    def _init_table(self) -> None:
        if self._is_memory:
            return
        ddl_table = """
            CREATE TABLE IF NOT EXISTS web_sessions (
                run_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """
        ddl_idx = "CREATE INDEX IF NOT EXISTS idx_web_sessions_sid ON web_sessions (session_id)"
        if self._use_postgres:
            with self._pg_cursor() as cur:
                cur.execute(ddl_table)
                cur.execute(ddl_idx)
            return
        with self._connect() as conn:
            conn.execute(ddl_table)
            conn.execute(ddl_idx)

    def bind_run(self, run_id: str, session_id: Optional[str]) -> None:
        """Associate ``run_id`` with ``session_id`` when present."""
        sid = sanitize_session_id(session_id)
        if not sid or self._is_memory:
            return
        now = datetime.now(timezone.utc).isoformat()
        if self._use_postgres:
            with self._pg_cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO web_sessions (run_id, session_id, created_at)
                    VALUES (%s, %s, %s)
                    ON CONFLICT(run_id) DO UPDATE SET session_id = EXCLUDED.session_id
                    """,
                    (str(run_id), sid, now),
                )
            return
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO web_sessions (run_id, session_id, created_at)
                VALUES (?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET session_id = excluded.session_id
                """,
                (str(run_id), sid, now),
            )

    def list_session_run_ids(self, session_id: Optional[str]) -> set[str]:
        """Return all ``run_id`` values belonging to ``session_id``."""
        sid = sanitize_session_id(session_id)
        if not sid or self._is_memory:
            return set()
        if self._use_postgres:
            with self._pg_cursor() as cur:
                cur.execute(
                    "SELECT run_id FROM web_sessions WHERE session_id = %s",
                    (sid,),
                )
                rows = cur.fetchall()
            return {str(_extract_col0(r, "run_id")) for r in rows}
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT run_id FROM web_sessions WHERE session_id = ?",
                (sid,),
            ).fetchall()
        return {str(r["run_id"]) for r in rows}

    def owns_run(self, run_id: str, session_id: Optional[str]) -> bool:
        """Return True if ``run_id`` belongs to ``session_id`` or has no owner bound."""
        if self._is_memory:
            return True
        sid = sanitize_session_id(session_id)
        if self._use_postgres:
            with self._pg_cursor() as cur:
                cur.execute(
                    "SELECT session_id FROM web_sessions WHERE run_id = %s",
                    (str(run_id),),
                )
                row = cur.fetchone()
            if row is None:
                # Legacy CLI/Streamlit runs not created by a browser session
                return True
            return sid is not None and str(_extract_col0(row, "session_id")) == sid
        with self._connect() as conn:
            row = conn.execute(
                "SELECT session_id FROM web_sessions WHERE run_id = ?",
                (str(run_id),),
            ).fetchone()
        if row is None:
            # Legacy CLI/Streamlit runs not created by a browser session
            return True
        return sid is not None and str(row["session_id"]) == sid
