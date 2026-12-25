"""Abstract interfaces and shared job enums for the jobs layer.

Storage, Database, and JobQueue define the extension seam between this LOCAL
build and a future cloud deployment. Both implementations must pass the same
contract tests without touching core/ or pages/.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional

# Job lifecycle statuses.
STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
JOB_STATUSES = (STATUS_PENDING, STATUS_RUNNING, STATUS_DONE, STATUS_FAILED)

# Job outcome enum (both tools — SPEC: JOBS LAYER).
OUTCOME_SUCCESS = "success"
OUTCOME_INFEASIBLE = "infeasible"
OUTCOME_LIMIT_REACHED = "limit_reached"
OUTCOME_FAILED = "failed"
OUTCOME_INVALID_INPUT = "invalid_input"
JOB_OUTCOMES = (
    OUTCOME_SUCCESS,
    OUTCOME_INFEASIBLE,
    OUTCOME_LIMIT_REACHED,
    OUTCOME_FAILED,
    OUTCOME_INVALID_INPUT,
)

# Validated tools accepted by the jobs layer.
TOOL_TIMETABLE = "timetable"
TOOL_SEATING = "seating"
JOB_TOOLS = (TOOL_TIMETABLE, TOOL_SEATING)

# Mapping from core solver outcome strings to the jobs-layer outcome enum.
_SOLVER_OUTCOME_MAP = {
    "verified": OUTCOME_SUCCESS,
    "success": OUTCOME_SUCCESS,
    "proven_infeasible": OUTCOME_INFEASIBLE,
    "infeasible": OUTCOME_INFEASIBLE,
    "search_limit": OUTCOME_LIMIT_REACHED,
    "limit_reached": OUTCOME_LIMIT_REACHED,
    "invalid_input": OUTCOME_INVALID_INPUT,
    "failed": OUTCOME_FAILED,
}


def map_solver_outcome(solver_outcome: str) -> str:
    """Convert a ``core`` SolverResult.outcome value to the job outcome enum."""
    return _SOLVER_OUTCOME_MAP.get(str(solver_outcome), OUTCOME_FAILED)


def summarize_violations(violations: Optional[list[dict[str, Any]]]) -> dict[str, Any]:
    """Summarize violations as count + check IDs only (never student PII)."""
    items = list(violations or [])
    check_ids: list[str] = []
    for item in items:
        if isinstance(item, dict):
            code = str(item.get("check_id") or item.get("rule") or "unknown")
        else:
            code = "unknown"
        if code not in check_ids:
            check_ids.append(code)
    return {"count": len(items), "check_ids": check_ids}


class Storage(ABC):
    """Abstract artefact storage for per-run output files (``outputs/<run_id>/``)."""

    @abstractmethod
    def save_file(self, run_id: str, name: str, data: bytes) -> str:
        """Atomically save ``data`` under ``run_id`` with a sanitized file name."""

    @abstractmethod
    def get_file(self, run_id: str, name: str) -> bytes:
        """Return the raw bytes stored for ``(run_id, name)`` or raise FileNotFoundError."""

    @abstractmethod
    def list_files(self, run_id: str) -> list[str]:
        """Return sorted file names stored for ``run_id`` (empty list if none)."""

    @abstractmethod
    def delete_file(self, run_id: str, name: str) -> None:
        """Delete a single file if present (no error if already absent)."""

    @abstractmethod
    def delete_run(self, run_id: str) -> None:
        """Remove all stored output files for ``run_id`` (e.g. after a failed attempt)."""


class Database(ABC):
    """Abstract persistence for job rows, heartbeats, run history, and benchmarks."""

    @abstractmethod
    def create_job(self, job: dict[str, Any]) -> dict[str, Any]:
        """Insert a new pending job row and return the persisted job dictionary."""

    @abstractmethod
    def get_job(self, run_id: str) -> Optional[dict[str, Any]]:
        """Return the job dictionary (with derived ``queue_position``) or None."""

    @abstractmethod
    def claim_job(
        self,
        run_id: str,
        worker_id: str,
        stale_heartbeat_seconds: float,
        now: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Atomically claim a specific pending or stale-heartbeat running job."""

    @abstractmethod
    def claim_next_job(
        self,
        worker_id: str,
        stale_heartbeat_seconds: float,
        now: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        """Atomically claim the oldest pending or stale-heartbeat running job."""

    @abstractmethod
    def heartbeat(
        self,
        run_id: str,
        worker_id: str,
        now: Optional[str] = None,
    ) -> bool:
        """Refresh ``heartbeat_at`` if ``worker_id`` currently owns the running job."""

    @abstractmethod
    def update_progress(
        self,
        run_id: str,
        progress: float,
        generation: Optional[int] = None,
        worker_id: Optional[str] = None,
    ) -> None:
        """Update job progress (clamped to 0.0..1.0) and optional GA generation."""

    @abstractmethod
    def complete_job(
        self,
        run_id: str,
        outcome: str,
        duration_seconds: float,
        violations: Optional[list[dict[str, Any]]] = None,
        error: Optional[str] = None,
        finished_at: Optional[str] = None,
    ) -> dict[str, Any]:
        """Mark a job finished (status='done') with outcome, duration, and violations."""

    @abstractmethod
    def fail_job_attempt(
        self,
        run_id: str,
        error: str,
        max_attempts: int = 3,
        outcome: str = OUTCOME_FAILED,
        duration_seconds: float = 0.0,
        finished_at: Optional[str] = None,
    ) -> dict[str, Any]:
        """Record a failed attempt; dead-letter once ``attempts >= max_attempts``."""

    @abstractmethod
    def list_jobs(
        self,
        limit: int = 100,
        status: Optional[str] = None,
        tool: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Return recent job rows for Run History (newest first)."""

    @abstractmethod
    def has_active_job(self) -> bool:
        """Return True when any job is currently pending or running."""

    @abstractmethod
    def queue_position(self, run_id: str) -> Optional[int]:
        """Return 1-based queue position for a pending job, or None otherwise."""

    @abstractmethod
    def get_status_summary(self) -> dict[str, Any]:
        """Return aggregate queue and job statistics for the System Status page."""

    @abstractmethod
    def save_benchmark_result(self, record: dict[str, Any]) -> None:
        """Persist one benchmark measurement row (used by experiments/benchmark.py)."""

    @abstractmethod
    def list_benchmark_results(self, limit: int = 100) -> list[dict[str, Any]]:
        """Return stored benchmark records (newest first)."""


class JobQueue(ABC):
    """Abstract queue contract backed by the SQLite jobs table in LOCAL mode."""

    @abstractmethod
    def enqueue(self, run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Attach payload and place ``run_id`` into the queue as pending."""

    @abstractmethod
    def receive(
        self,
        worker_id: str,
        stale_heartbeat_seconds: float = 120.0,
    ) -> Optional[dict[str, Any]]:
        """Claim and return the next available job, or None if the queue is empty."""

    @abstractmethod
    def delete(self, run_id: str) -> None:
        """Remove a job from the active queue (clearing its payload/pending state)."""

    @abstractmethod
    def dead_letter(self, run_id: str, error: str) -> dict[str, Any]:
        """Mark a job dead-lettered and failed so it is never automatically requeued."""

    @abstractmethod
    def queue_length(self) -> int:
        """Return the number of pending jobs waiting to be picked up."""
