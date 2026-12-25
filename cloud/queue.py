"""SQLite-backed JobQueue implementation for LOCAL mode.

The ``jobs`` table in LocalDatabase acts as the queue so there is one source
of truth with atomic claims, derived queue positions, and no external broker.
"""

from __future__ import annotations

from typing import Any, Optional

from cloud.database import LocalDatabase
from cloud.interfaces import JobQueue, STATUS_PENDING


class LocalJobQueue(JobQueue):
    """JobQueue backed directly by ``LocalDatabase``."""

    def __init__(self, database: LocalDatabase) -> None:
        self.database = database

    def enqueue(self, run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Store payload on an existing pending job or create one if absent."""
        existing = self.database.get_job(run_id)
        if existing is None:
            job_row = {
                "run_id": run_id,
                "tool": payload.get("tool", "timetable"),
                "method": payload.get("method", "mrv_fc"),
                "settings": payload.get("settings") or {},
                "seed": payload.get("seed", 42),
                "status": STATUS_PENDING,
                "payload": payload,
            }
            return self.database.create_job(job_row)
        self.database.set_payload(run_id, payload)
        refreshed = self.database.get_job(run_id)
        assert refreshed is not None
        return refreshed

    def receive(
        self,
        worker_id: str,
        stale_heartbeat_seconds: float = 120.0,
    ) -> Optional[dict[str, Any]]:
        """Atomically claim and return the next pending or stale running job."""
        return self.database.claim_next_job(
            worker_id=worker_id,
            stale_heartbeat_seconds=stale_heartbeat_seconds,
        )

    def delete(self, run_id: str) -> None:
        """Remove a pending job from the queue, or clear payload for finished jobs."""
        existing = self.database.get_job(run_id)
        if existing is None:
            return
        if existing["status"] == STATUS_PENDING:
            self.database.delete_job_row(run_id)
        else:
            self.database.set_payload(run_id, None)

    def dead_letter(self, run_id: str, error: str) -> dict[str, Any]:
        """Mark a job dead-lettered and failed with no automatic requeue."""
        return self.database.mark_dead_letter(run_id, error)

    def queue_length(self) -> int:
        """Return count of jobs currently in ``pending`` status."""
        return int(self.database.get_status_summary()["queue_length"])
