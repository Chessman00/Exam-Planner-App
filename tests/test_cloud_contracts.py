"""Shared interface contract tests for Storage, Database, and JobQueue.

These helper functions verify the abstract contract that both LOCAL backends
and future CLOUD backends must satisfy without changing core/ or pages/.
"""

from __future__ import annotations

import pytest

from cloud.database import LocalDatabase
from cloud.interfaces import (
    Database,
    JobQueue,
    OUTCOME_FAILED,
    OUTCOME_SUCCESS,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    Storage,
)
from cloud.queue import LocalJobQueue
from cloud.storage import LocalStorage


def assert_storage_contract(storage: Storage) -> None:
    """Verify save, get, list, delete_file, delete_run, and safe-name rules."""
    assert storage.list_files("run-1") == []

    saved_name = storage.save_file("run-1", "report.csv", b"a,b\n1,2\n")
    assert saved_name == "report.csv"
    assert storage.get_file("run-1", "report.csv") == b"a,b\n1,2\n"

    # Overwrite atomically
    storage.save_file("run-1", "report.csv", b"a,b\n3,4\n")
    assert storage.get_file("run-1", "report.csv") == b"a,b\n3,4\n"

    storage.save_file("run-1", "plan.xlsx", b"PK\x03\x04dummy")
    assert storage.list_files("run-1") == ["plan.xlsx", "report.csv"]

    storage.delete_file("run-1", "report.csv")
    assert storage.list_files("run-1") == ["plan.xlsx"]
    # Deleting a missing file is a no-op
    storage.delete_file("run-1", "missing.csv")

    with pytest.raises(FileNotFoundError):
        storage.get_file("run-1", "report.csv")

    # Path traversal rejected
    for bad_name in ("../escape.txt", "sub/file.txt", r"sub\file.txt", "..", ""):
        with pytest.raises(ValueError):
            storage.save_file("run-1", bad_name, b"nope")

    storage.delete_run("run-1")
    assert storage.list_files("run-1") == []


def assert_database_contract(db: Database) -> None:
    """Verify CRUD, atomic claims, heartbeat, progress, retry/dead-letter, and benchmarks."""
    j1 = db.create_job(
        {
            "run_id": "run-a",
            "tool": "timetable",
            "method": "mrv_fc",
            "settings": {"gap": 1},
            "seed": 7,
            "created_at": "2026-12-20T10:00:00+00:00",
        }
    )
    j2 = db.create_job(
        {
            "run_id": "run-b",
            "tool": "seating",
            "method": "ga",
            "settings": {"gap": 2},
            "seed": 9,
            "created_at": "2026-12-20T10:00:05+00:00",
        }
    )
    assert j1["status"] == STATUS_PENDING
    assert j1["queue_position"] == 1
    assert j2["queue_position"] == 2
    assert db.has_active_job() is True

    # Atomic claim succeeds once; second worker gets None
    claimed = db.claim_job("run-a", "worker-1", 120.0, now="2026-12-20T10:01:00+00:00")
    assert claimed is not None
    assert claimed["status"] == STATUS_RUNNING
    assert db.claim_job("run-a", "worker-2", 120.0, now="2026-12-20T10:01:05+00:00") is None
    assert db.queue_position("run-b") == 1

    # Heartbeat accepted only by owning worker
    assert db.heartbeat("run-a", "worker-2", now="2026-12-20T10:02:00+00:00") is False
    assert db.heartbeat("run-a", "worker-1", now="2026-12-20T10:02:00+00:00") is True

    # Progress clamped to 0..1 and GA generation persisted
    db.update_progress("run-a", 1.5, generation=12, worker_id="worker-1")
    after_prog = db.get_job("run-a")
    assert after_prog is not None
    assert after_prog["progress"] == 1.0
    assert after_prog["generation"] == 12

    # Complete job
    done = db.complete_job(
        "run-a",
        outcome=OUTCOME_SUCCESS,
        duration_seconds=1.25,
        violations=[],
        finished_at="2026-12-20T10:02:02+00:00",
    )
    assert done["status"] == STATUS_DONE
    assert done["outcome"] == OUTCOME_SUCCESS
    assert done["violations"] == {"count": 0, "check_ids": []}

    # Three failed attempts -> dead-letter
    for expected_attempt in (1, 2):
        db.claim_job("run-b", "worker-1", 120.0, now="2026-12-20T10:03:00+00:00")
        retried = db.fail_job_attempt(
            "run-b", error=f"boom {expected_attempt}", max_attempts=3, outcome=OUTCOME_FAILED
        )
        assert retried["attempts"] == expected_attempt
        assert retried["status"] == STATUS_PENDING
        assert retried["dead_letter"] is False

    db.claim_job("run-b", "worker-1", 120.0, now="2026-12-20T10:04:00+00:00")
    dead = db.fail_job_attempt(
        "run-b", error="boom 3", max_attempts=3, outcome=OUTCOME_FAILED
    )
    assert dead["attempts"] == 3
    assert dead["status"] == STATUS_FAILED
    assert dead["dead_letter"] is True
    assert db.has_active_job() is False

    # Status summary and history
    summary = db.get_status_summary()
    assert summary["total_jobs"] == 2
    assert summary["dead_letter_count"] == 1
    assert summary["success_rate"] == pytest.approx(0.5)
    assert len(db.list_jobs(limit=10)) == 2

    # Benchmarks round-trip
    db.save_benchmark_result({"tool": "timetable", "method": "ga", "size_students": 50, "time": 0.4})
    benches = db.list_benchmark_results(limit=5)
    assert len(benches) == 1
    assert benches[0]["size_students"] == 50


def assert_queue_contract(queue: JobQueue) -> None:
    """Verify enqueue, FIFO receive, queue_length, delete, and dead_letter."""
    assert queue.queue_length() == 0
    assert queue.receive("w1") is None

    queue.enqueue("q-1", {"tool": "timetable", "method": "plain", "seed": 1})
    queue.enqueue("q-2", {"tool": "seating", "method": "mrv_fc", "seed": 2})
    assert queue.queue_length() == 2

    queue.delete("q-2")
    assert queue.queue_length() == 1

    received = queue.receive("w1")
    assert received is not None
    assert received["run_id"] == "q-1"
    assert received["payload"]["seed"] == 1
    assert queue.queue_length() == 0

    dl = queue.dead_letter("q-1", "fatal error")
    assert dl["dead_letter"] is True
    assert dl["status"] == STATUS_FAILED


def test_local_storage_satisfies_contract(tmp_path):
    assert_storage_contract(LocalStorage(tmp_path / "runs"))


def test_local_database_satisfies_contract(tmp_path):
    db = LocalDatabase(tmp_path / "jobs.db")
    try:
        assert_database_contract(db)
    finally:
        db.close()


def test_local_queue_satisfies_contract(tmp_path):
    db = LocalDatabase(tmp_path / "queue.db")
    try:
        assert_queue_contract(LocalJobQueue(db))
    finally:
        db.close()
