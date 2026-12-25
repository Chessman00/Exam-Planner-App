"""Tests for Phase 3 LOCAL jobs layer (config, worker, lifecycle, privacy, determinism)."""

from __future__ import annotations

import ast
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from cloud import jobs
from cloud.config import load_config
from cloud.database import LocalDatabase
from cloud.interfaces import (
    OUTCOME_FAILED,
    OUTCOME_INFEASIBLE,
    OUTCOME_LIMIT_REACHED,
    OUTCOME_SUCCESS,
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
)
from cloud.logging_setup import JobLogger
from cloud.queue import LocalJobQueue
from cloud.storage import LocalStorage
from cloud.worker import LocalWorker, get_worker_health, start_worker_once, stop_global_worker
from core.generator import dataset_to_inputs, generate_dataset
from core.scheduler_backtracking import solve_mrv_fc as tt_solve_mrv_fc


def _make_services(tmp_path: Path, worker_enabled: bool = False, max_attempts: int = 3):
    cfg = load_config(
        env={
            "MODE": "local",
            "TIMEZONE": "Asia/Karachi",
            "DB_PATH": str(tmp_path / "planner.db"),
            "RUNS_DIR": str(tmp_path / "runs"),
            "LOG_DIR": str(tmp_path / "logs"),
            "WORKER_ENABLED": "true" if worker_enabled else "false",
            "WORKER_HEARTBEAT_SECONDS": "0.1",
            "STALE_HEARTBEAT_SECONDS": "120",
            "JOB_TIMEOUT_SECONDS": "60",
            "MAX_ATTEMPTS": str(max_attempts),
        },
        env_file=tmp_path / "no_env_file",
    )
    return jobs.ensure_local_services(config=cfg, start_worker=worker_enabled)


def test_config_loads_defaults_dotenv_and_rejects_bad_mode(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "MODE=local\nTIMEZONE=UTC\nDB_PATH=custom.db\nMAX_ATTEMPTS=4\n",
        encoding="utf-8",
    )
    cfg = load_config(env={}, env_file=env_file)
    assert cfg.mode == "local"
    assert cfg.timezone == "UTC"
    assert cfg.db_path.name == "custom.db"
    assert cfg.max_attempts == 4
    assert cfg.worker_heartbeat_seconds == 30.0
    assert cfg.stale_heartbeat_seconds == 120.0
    assert cfg.job_timeout_seconds == 600.0

    # Legacy LOCAL_DB_PATH / LOCAL_RUNS_DIR fallback works
    cfg_legacy = load_config(
        env={"LOCAL_DB_PATH": str(tmp_path / "old.db"), "LOCAL_RUNS_DIR": str(tmp_path / "old_runs")},
        env_file=tmp_path / "missing.env",
    )
    assert cfg_legacy.db_path == (tmp_path / "old.db").resolve()
    assert cfg_legacy.runs_dir == (tmp_path / "old_runs").resolve()

    with pytest.raises(ValueError, match="Unsupported MODE"):
        load_config(env={"MODE": "mars"}, env_file=tmp_path / "missing.env")


def test_duplicate_claim_runs_once_under_concurrency(tmp_path):
    db = LocalDatabase(tmp_path / "race.db")
    try:
        db.create_job(
            {
                "run_id": "race-1",
                "tool": "timetable",
                "method": "plain",
                "settings": {},
                "seed": 42,
            }
        )
        barrier = threading.Barrier(8)

        def try_claim(idx: int):
            barrier.wait()
            return db.claim_job("race-1", f"worker-{idx}", stale_heartbeat_seconds=120.0)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(try_claim, range(8)))

        winners = [r for r in results if r is not None]
        assert len(winners) == 1
        assert winners[0]["status"] == STATUS_RUNNING
    finally:
        db.close()


def test_stale_heartbeat_is_reclaimed_but_fresh_is_not(tmp_path):
    db = LocalDatabase(tmp_path / "hb.db")
    try:
        db.create_job(
            {
                "run_id": "hb-1",
                "tool": "timetable",
                "method": "mrv_fc",
                "settings": {},
                "seed": 42,
                "created_at": "2026-12-20T12:00:00+00:00",
            }
        )
        first = db.claim_job("hb-1", "w1", 120.0, now="2026-12-20T12:00:10+00:00")
        assert first is not None

        # Within 120s window: NOT preempted
        assert db.claim_job("hb-1", "w2", 120.0, now="2026-12-20T12:02:00+00:00") is None

        # Heartbeat keeps it owned
        assert db.heartbeat("hb-1", "w1", now="2026-12-20T12:02:00+00:00") is True
        assert db.claim_job("hb-1", "w2", 120.0, now="2026-12-20T12:03:50+00:00") is None

        # Past 120s stale window: reclaimed by w2
        reclaimed = db.claim_job("hb-1", "w2", 120.0, now="2026-12-20T12:04:05+00:00")
        assert reclaimed is not None
        assert reclaimed["worker_id"] == "w2"
    finally:
        db.close()


def test_three_failures_dead_letter_and_clear_outputs(tmp_path):
    svc = _make_services(tmp_path, worker_enabled=False, max_attempts=3)
    try:
        db: LocalDatabase = svc["database"]
        storage: LocalStorage = svc["storage"]
        queue: LocalJobQueue = svc["queue"]
        logger: JobLogger = svc["logger"]

        run_id = "fail-3-times"
        db.create_job(
            {
                "run_id": run_id,
                "tool": "timetable",
                "method": "mrv_fc",
                "settings": {"gap": 1},
                "seed": 42,
            }
        )
        queue.enqueue(
            run_id,
            {
                "tool": "timetable",
                "method": "mrv_fc",
                "seed": 42,
                "inputs": {"courses": [], "students": [], "rooms": []},
            },
        )

        def flaky_executor(job, stor, cb):
            stor.save_file(job["run_id"], "partial.xlsx", b"corrupt")
            raise RuntimeError("solver crashed for Alice 2024-001")

        worker = LocalWorker(svc["config"], db, storage, queue, logger, flaky_executor)

        for attempt in (1, 2):
            assert worker.run_once() is True
            row = db.get_job(run_id)
            assert row is not None
            assert row["attempts"] == attempt
            assert row["status"] == STATUS_PENDING
            assert row["dead_letter"] is False
            assert storage.list_files(run_id) == []

        assert worker.run_once() is True
        dead = db.get_job(run_id)
        assert dead is not None
        assert dead["attempts"] == 3
        assert dead["status"] == STATUS_FAILED
        assert dead["dead_letter"] is True
        assert dead["outcome"] == OUTCOME_FAILED
        assert storage.list_files(run_id) == []

        # No automatic requeue after dead-letter
        assert worker.run_once() is False

        # Resubmit creates a brand-new run_id
        new_run_id = jobs.resubmit_job(run_id, services=svc)
        assert new_run_id != run_id
        new_job = jobs.get_job(new_run_id, services=svc)
        assert new_job is not None
        assert new_job["status"] == STATUS_PENDING
        assert new_job["seed"] == 42

        # Logs contain ZERO student names or roll numbers
        log_text = logger.log_path.read_text(encoding="utf-8")
        assert "Alice" not in log_text
        assert "2024-001" not in log_text
        for line in log_text.strip().splitlines():
            parsed = json.loads(line)
            assert "event" in parsed and "run_id" in parsed
    finally:
        jobs.reset_services_for_tests()


def test_end_to_end_timetable_and_seating_jobs_with_clean_logs(tmp_path):
    svc = _make_services(tmp_path, worker_enabled=False)
    try:
        ds = generate_dataset(24, seed=11, kind="feasible")
        inputs, settings = dataset_to_inputs(ds)

        def real_exec(job, stor, cb):
            return jobs.execute_job_payload(job, stor, progress_callback=cb)

        worker = LocalWorker(
            svc["config"], svc["database"], svc["storage"], svc["queue"], svc["logger"], real_exec
        )

        # Timetable job
        tt_run = jobs.submit_timetable_job(
            inputs, settings, method="mrv_fc", time_limit_seconds=5.0, seed=11, services=svc
        )
        assert worker.run_once() is True
        tt_job = jobs.get_job(tt_run, services=svc)
        assert tt_job is not None
        assert tt_job["status"] == STATUS_DONE
        assert tt_job["outcome"] == OUTCOME_SUCCESS
        tt_files = jobs.get_run_files(tt_run, services=svc)
        assert any(f.endswith(".xlsx") for f in tt_files)
        assert any(f.endswith(".csv") for f in tt_files)

        # Seating job
        tt_res = tt_solve_mrv_fc(inputs, settings, time_limit_seconds=5.0)
        assert tt_res.outcome == "verified"
        st_run = jobs.submit_seating_job(
            inputs,
            tt_res.plan,
            method="mrv_fc",
            gap=settings.gap,
            max_courses_per_room=settings.max_courses_per_room,
            time_limit_seconds=5.0,
            seed=11,
            services=svc,
        )
        assert worker.run_once() is True
        st_job = jobs.get_job(st_run, services=svc)
        assert st_job is not None
        assert st_job["status"] == STATUS_DONE
        assert st_job["outcome"] == OUTCOME_SUCCESS
        st_files = jobs.get_run_files(st_run, services=svc)
        assert len(st_files) == 1 and st_files[0].endswith(".xlsx")

        # Privacy check: zero student names or roll numbers in jobs.log
        log_text = svc["logger"].log_path.read_text(encoding="utf-8")
        for student in inputs.students:
            assert student.name not in log_text
            assert student.roll_no not in log_text

        status = jobs.get_system_status(services=svc)
        assert status["mode"] == "LOCAL"
        assert status["total_jobs"] == 2
        assert status["queue_length"] == 0
        assert status["success_rate"] == pytest.approx(1.0)
    finally:
        jobs.reset_services_for_tests()


def test_stored_seed_produces_identical_outputs(tmp_path):
    svc = _make_services(tmp_path, worker_enabled=False)
    try:
        ds = generate_dataset(20, seed=21, kind="feasible")
        inputs, settings = dataset_to_inputs(ds)

        def real_exec(job, stor, cb):
            return jobs.execute_job_payload(job, stor, progress_callback=cb)

        worker = LocalWorker(
            svc["config"], svc["database"], svc["storage"], svc["queue"], svc["logger"], real_exec
        )

        r1 = jobs.submit_timetable_job(
            inputs, settings, method="ga", time_limit_seconds=5.0, seed=123, services=svc
        )
        r2 = jobs.submit_timetable_job(
            inputs, settings, method="ga", time_limit_seconds=5.0, seed=123, services=svc
        )
        assert worker.run_once() is True
        assert worker.run_once() is True

        j1 = jobs.get_job(r1, services=svc)
        j2 = jobs.get_job(r2, services=svc)
        assert j1["outcome"] == j2["outcome"] == OUTCOME_SUCCESS

        csv_name = [f for f in jobs.get_run_files(r1, services=svc) if f.endswith(".csv")][0]
        assert jobs.get_run_file(r1, csv_name, services=svc) == jobs.get_run_file(
            r2, csv_name, services=svc
        )
    finally:
        jobs.reset_services_for_tests()


def test_unverified_outcomes_write_no_download_files(tmp_path):
    svc = _make_services(tmp_path, worker_enabled=False)
    try:
        def infeas_exec(job, stor, cb):
            stor.save_file(job["run_id"], "should_be_removed.xlsx", b"bad")
            return {
                "outcome": OUTCOME_INFEASIBLE,
                "duration_seconds": 0.1,
                "violations": [{"check_id": "VT4", "message": "not enough seats"}],
                "error": "not enough seats",
            }

        def limit_exec(job, stor, cb):
            return {
                "outcome": OUTCOME_LIMIT_REACHED,
                "duration_seconds": 1.0,
                "violations": [{"check_id": "time limit", "message": "timed out"}],
                "error": "timed out",
            }

        svc["database"].create_job(
            {"run_id": "inf-1", "tool": "timetable", "method": "mrv_fc", "settings": {}, "seed": 1}
        )
        svc["queue"].enqueue("inf-1", {"tool": "timetable", "inputs": {}})
        w1 = LocalWorker(
            svc["config"], svc["database"], svc["storage"], svc["queue"], svc["logger"], infeas_exec
        )
        assert w1.run_once() is True
        assert jobs.get_job("inf-1", services=svc)["outcome"] == OUTCOME_INFEASIBLE
        assert jobs.get_run_files("inf-1", services=svc) == []

        svc["database"].create_job(
            {"run_id": "lim-1", "tool": "seating", "method": "ga", "settings": {}, "seed": 2}
        )
        svc["queue"].enqueue("lim-1", {"tool": "seating", "inputs": {}})
        w2 = LocalWorker(
            svc["config"], svc["database"], svc["storage"], svc["queue"], svc["logger"], limit_exec
        )
        assert w2.run_once() is True
        assert jobs.get_job("lim-1", services=svc)["outcome"] == OUTCOME_LIMIT_REACHED
        assert jobs.get_run_files("lim-1", services=svc) == []
    finally:
        jobs.reset_services_for_tests()


def test_single_worker_guard_and_health_strings(tmp_path):
    cfg = load_config(
        env={
            "MODE": "local",
            "DB_PATH": str(tmp_path / "w.db"),
            "RUNS_DIR": str(tmp_path / "runs"),
            "LOG_DIR": str(tmp_path / "logs"),
            "WORKER_ENABLED": "true",
        },
        env_file=tmp_path / "missing.env",
    )
    db = LocalDatabase(cfg.db_path)
    stor = LocalStorage(cfg.runs_dir)
    q = LocalJobQueue(db)
    logger = JobLogger(cfg.log_dir)
    started_event = threading.Event()
    release_event = threading.Event()

    def slow_exec(job, _s, _cb):
        started_event.set()
        release_event.wait(timeout=3.0)
        return {"outcome": OUTCOME_SUCCESS, "duration_seconds": 0.05, "violations": []}

    try:
        stop_global_worker()
        w1 = start_worker_once(cfg, db, stor, q, logger, slow_exec, poll_interval_seconds=0.05)
        w2 = start_worker_once(cfg, db, stor, q, logger, slow_exec, poll_interval_seconds=0.05)
        assert w1 is not None and w1 is w2
        assert get_worker_health()["status"] == "healthy (idle)"

        db.create_job(
            {"run_id": "live-1", "tool": "timetable", "method": "plain", "settings": {}, "seed": 1}
        )
        q.enqueue("live-1", {"tool": "timetable", "inputs": {}})
        assert started_event.wait(timeout=2.0)
        assert get_worker_health()["status"] == "healthy (running live-1)"

        release_event.set()
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            row = db.get_job("live-1")
            if row and row["status"] == STATUS_DONE:
                break
            time.sleep(0.05)
        assert db.get_job("live-1")["status"] == STATUS_DONE
    finally:
        release_event.set()
        stop_global_worker()
        assert get_worker_health()["status"] == "unhealthy - restart the app"
        db.close()


def test_quick_calls_do_not_enqueue_and_core_stays_clean(tmp_path):
    svc = _make_services(tmp_path, worker_enabled=False)
    try:
        ds = generate_dataset(20, seed=5, kind="feasible")
        inputs, settings = dataset_to_inputs(ds)
        readiness = jobs.check_timetable_readiness(inputs, settings, services=svc)
        assert isinstance(readiness, list)
        assert jobs.has_active_job(services=svc) is False
        assert jobs.get_csv_templates()
    finally:
        jobs.reset_services_for_tests()

    # Architectural rule: core/ never imports cloud or streamlit
    core_dir = Path(__file__).resolve().parent.parent / "core"
    for py_file in core_dir.glob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            else:
                names = []
            assert "cloud" not in names, f"{py_file.name} imports cloud"
            assert "streamlit" not in names, f"{py_file.name} imports streamlit"
