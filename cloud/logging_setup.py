"""Structured JSON logging for job lifecycle events with zero student PII.

Each event is written as one JSON line to ``<LOG_DIR>/jobs.log``.
Only an explicit allowlist of keys (run_id, event, status, outcome, counts,
and timing) can ever be serialized — student names, roll numbers, attendance
lists, and arbitrary exception messages are never written to the log file.
"""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, TextIO

ALLOWED_EVENTS = frozenset(
    {"submitted", "claimed", "started", "finished", "failed", "retried"}
)

# Strict allowlist: guarantees names and roll numbers cannot leak into jobs.log.
ALLOWED_META_KEYS = frozenset(
    {
        "tool",
        "method",
        "status",
        "outcome",
        "attempts",
        "dead_letter",
        "courses",
        "students",
        "rooms",
        "violations",
        "duration_ms",
        "seed",
        "worker_id",
        "error_type",
    }
)


def _utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _safe_scalar(value: Any) -> Any:
    """Allow only JSON-safe scalar metadata values (int, float, bool, short str, None)."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        return value[:120]
    return None


class JobLogger:
    """Thread-safe JSON-lines logger for ``<LOG_DIR>/jobs.log`` (and optional stdout)."""

    def __init__(
        self,
        log_dir: Path,
        log_to_stdout: bool = False,
        stream: Optional[TextIO] = None,
    ) -> None:
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.log_dir / "jobs.log"
        self.log_to_stdout = bool(log_to_stdout)
        self._stream = stream
        self._lock = threading.Lock()

    def log_event(
        self,
        event: str,
        run_id: str,
        counts: Optional[dict[str, Any]] = None,
        **meta: Any,
    ) -> dict[str, Any]:
        """Append one PII-free JSON log line and return the written record."""
        clean_event = str(event).strip().lower()
        if clean_event not in ALLOWED_EVENTS:
            raise ValueError(f"Unknown job log event {event!r}; expected one of {sorted(ALLOWED_EVENTS)}")

        record: dict[str, Any] = {
            "timestamp": _utc_now_iso(),
            "event": clean_event,
            "run_id": str(run_id),
        }

        combined: dict[str, Any] = {}
        if counts:
            combined.update(counts)
        combined.update(meta)

        for key, value in combined.items():
            if key in ALLOWED_META_KEYS:
                record[key] = _safe_scalar(value)

        line = json.dumps(record, sort_keys=True) + "\n"
        with self._lock:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as handle:
                handle.write(line)
                handle.flush()
            if self.log_to_stdout:
                out = self._stream if self._stream is not None else sys.stdout
                out.write(line)
                out.flush()
        return record
