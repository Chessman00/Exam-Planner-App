"""Single-thread background worker for LOCAL mode.

Polls LocalJobQueue, claims jobs atomically, sends heartbeats while solving,
throttles progress updates to at most once per second, writes outputs atomically
only on verified success, and handles exceptions cleanly with retry / dead-letter.
"""

from __future__ import annotations

import threading
import time
import uuid
from typing import Any, Callable, Optional

from cloud.config import AppConfig
from cloud.interfaces import (
    Database,
    JobQueue,
    OUTCOME_FAILED,
    OUTCOME_SUCCESS,
    STATUS_FAILED,
    Storage,
    summarize_violations,
)
from cloud.logging_setup import JobLogger

# Function signature:
# executor(job_dict, storage, progress_callback) -> execution summary dict
JobExecutor = Callable[
    [dict[str, Any], Storage, Callable[[float, Optional[int]], None]],
    dict[str, Any],
]

_global_lock = threading.Lock()
_global_worker: Optional["LocalWorker"] = None


def _counts_from_payload(payload: Optional[dict[str, Any]]) -> dict[str, int]:
    """Extract non-PII counts (courses, students, rooms) from a serialized payload."""
    if not isinstance(payload, dict):
        return {"courses": 0, "students": 0, "rooms": 0}
    inputs = payload.get("inputs") or {}
    return {
        "courses": len(inputs.get("courses") or []),
        "students": len(inputs.get("students") or []),
        "rooms": len(inputs.get("rooms") or []),
    }


class LocalWorker:
    """Background daemon worker that processes one job at a time."""

    def __init__(
        self,
        config: AppConfig,
        database: Database,
        storage: Storage,
        queue: JobQueue,
        job_logger: JobLogger,
        executor: JobExecutor,
        poll_interval_seconds: float = 0.2,
        worker_id: Optional[str] = None,
    ) -> None:
        self.config = config
        self.database = database
        self.storage = storage
        self.queue = queue
        self.job_logger = job_logger
        self.executor = executor
        self.poll_interval_seconds = float(poll_interval_seconds)
        self.worker_id = worker_id or f"local-worker-{uuid.uuid4().hex[:8]}"

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._state_lock = threading.Lock()
        self._current_run_id: Optional[str] = None
        self._started = False

    def start(self) -> None:
        """Start the single background daemon thread if not already running."""
        with self._state_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._started = True
            self._thread = threading.Thread(
                target=self._run_loop,
                name=f"exam-planner-{self.worker_id}",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        """Signal the worker loop to exit cleanly and wait up to ``timeout`` seconds."""
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)

    def is_alive(self) -> bool:
        """Return True if the worker thread is currently alive."""
        return self._thread is not None and self._thread.is_alive()

    def health(self) -> dict[str, Any]:
        """Return structured worker health text (icon-friendly, never colour alone)."""
        with self._state_lock:
            current = self._current_run_id
        if self.is_alive():
            status_text = (
                f"healthy (running {current})" if current else "healthy (idle)"
            )
            return {
                "healthy": True,
                "status": status_text,
                "current_run_id": current,
                "worker_id": self.worker_id,
            }
        return {
            "healthy": False,
            "status": "unhealthy - restart the app",
            "current_run_id": None,
            "worker_id": self.worker_id,
        }

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            processed = False
            try:
                processed = self.run_once()
            except Exception:
                # Never let an unexpected DB/loop error kill the daemon thread silently.
                processed = False
            if not processed:
                self._stop_event.wait(self.poll_interval_seconds)

    def _heartbeat_loop(
        self, run_id: str, done_event: threading.Event
    ) -> None:
        interval = max(0.05, float(self.config.worker_heartbeat_seconds))
        while not done_event.wait(interval):
            try:
                self.database.heartbeat(run_id, self.worker_id)
            except Exception:
                pass

    def run_once(self) -> bool:
        """Claim and process at most one job. Returns True if a job was processed."""
        job = self.queue.receive(
            worker_id=self.worker_id,
            stale_heartbeat_seconds=self.config.stale_heartbeat_seconds,
        )
        if job is None:
            return False

        run_id = str(job["run_id"])
        counts = _counts_from_payload(job.get("payload"))
        base_meta = {
            "tool": job.get("tool"),
            "method": job.get("method"),
            "seed": job.get("seed"),
            "worker_id": self.worker_id,
        }
        self.job_logger.log_event("claimed", run_id, counts=counts, **base_meta)

        with self._state_lock:
            self._current_run_id = run_id

        hb_done = threading.Event()
        hb_thread = threading.Thread(
            target=self._heartbeat_loop,
            args=(run_id, hb_done),
            name=f"hb-{run_id[:12]}",
            daemon=True,
        )
        hb_thread.start()

        started_clock = time.monotonic()
        last_progress_sent = 0.0

        def progress_callback(progress: float, generation: Optional[int] = None) -> None:
            nonlocal last_progress_sent
            now = time.monotonic()
            if progress < 1.0 and (now - last_progress_sent) < 1.0:
                return
            last_progress_sent = now
            self.database.update_progress(
                run_id, progress, generation=generation, worker_id=self.worker_id
            )

        try:
            self.job_logger.log_event("started", run_id, counts=counts, **base_meta)
            result = self.executor(job, self.storage, progress_callback)
            duration = float(
                result.get("duration_seconds", time.monotonic() - started_clock)
            )
            outcome = str(result.get("outcome", OUTCOME_SUCCESS))
            violations = result.get("violations") or []
            error = result.get("error")

            if outcome != OUTCOME_SUCCESS:
                # Never leave partial download artefacts for unverified or failed outcomes.
                self.storage.delete_run(run_id)

            self.database.complete_job(
                run_id=run_id,
                outcome=outcome,
                duration_seconds=duration,
                violations=violations,
                error=error,
            )
            viol_summary = (
                violations
                if isinstance(violations, dict) and "count" in violations
                else summarize_violations(violations)
            )
            self.job_logger.log_event(
                "finished",
                run_id,
                counts={**counts, "violations": viol_summary["count"]},
                outcome=outcome,
                duration_ms=int(round(duration * 1000)),
                **base_meta,
            )
        except Exception as exc:
            duration = time.monotonic() - started_clock
            self.storage.delete_run(run_id)
            updated = self.database.fail_job_attempt(
                run_id=run_id,
                error=f"{type(exc).__name__}: {exc}",
                max_attempts=self.config.max_attempts,
                outcome=OUTCOME_FAILED,
                duration_seconds=duration,
            )
            event_name = (
                "failed" if updated["status"] == STATUS_FAILED else "retried"
            )
            self.job_logger.log_event(
                event_name,
                run_id,
                counts=counts,
                outcome=updated.get("outcome"),
                attempts=updated.get("attempts"),
                dead_letter=updated.get("dead_letter"),
                duration_ms=int(round(duration * 1000)),
                error_type=type(exc).__name__,
                **base_meta,
            )
        finally:
            hb_done.set()
            hb_thread.join(timeout=1.0)
            with self._state_lock:
                self._current_run_id = None

        return True


def start_worker_once(
    config: AppConfig,
    database: Database,
    storage: Storage,
    queue: JobQueue,
    job_logger: JobLogger,
    executor: JobExecutor,
    poll_interval_seconds: float = 0.2,
) -> Optional[LocalWorker]:
    """Start the module-level worker thread at most once per process."""
    global _global_worker
    if not config.worker_enabled:
        return None
    with _global_lock:
        if _global_worker is not None and _global_worker.is_alive():
            return _global_worker
        _global_worker = LocalWorker(
            config=config,
            database=database,
            storage=storage,
            queue=queue,
            job_logger=job_logger,
            executor=executor,
            poll_interval_seconds=poll_interval_seconds,
        )
        _global_worker.start()
        return _global_worker


def get_worker_health() -> dict[str, Any]:
    """Return current health status of the process-wide local worker."""
    with _global_lock:
        worker = _global_worker
    if worker is None:
        return {
            "healthy": False,
            "status": "unhealthy - restart the app",
            "current_run_id": None,
            "worker_id": None,
        }
    return worker.health()


def stop_global_worker(timeout: float = 5.0) -> None:
    """Stop and clear the process-wide worker (used primarily in tests)."""
    global _global_worker
    with _global_lock:
        worker = _global_worker
        _global_worker = None
    if worker is not None:
        worker.stop(timeout=timeout)
