"""Tests for AWS cloud backends (S3, PostgreSQL, SQS), hardening, logging, and multi-worker concurrency.

All tests run 100% offline using clean in-memory fakes for boto3 and psycopg —
zero AWS credentials, network access, or optional AWS packages are required.
"""

from __future__ import annotations

import io
import json
import math
import re
import sqlite3
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

import pytest

import worker as worker_entrypoint
from cloud import jobs
from cloud.aws_database import PostgresDatabase
from cloud.aws_queue import SQSJobQueue
from cloud.aws_storage import S3Storage
from cloud.config import AppConfig, load_config
from cloud.database import LocalDatabase
from cloud.interfaces import (
    OUTCOME_SUCCESS,
    STATUS_DONE,
    STATUS_PENDING,
    STATUS_RUNNING,
)
from cloud.logging_setup import JobLogger
from cloud.queue import LocalJobQueue
from cloud.storage import LocalStorage
from cloud.worker import (
    get_global_workers,
    get_worker_health,
    start_worker_once,
    stop_global_worker,
)
from core.generator import dataset_to_inputs, generate_dataset
from tests.test_cloud_contracts import (
    assert_database_contract,
    assert_queue_contract,
    assert_storage_contract,
)


# ---------------------------------------------------------------------------
# Clean in-memory fakes for boto3 S3, boto3 SQS, and psycopg PostgreSQL
# ---------------------------------------------------------------------------


class _FakeS3ClientError(Exception):
    def __init__(self, code: str, status_code: int = 404) -> None:
        super().__init__(f"S3 error: {code}")
        self.response = {
            "Error": {"Code": code, "Message": code},
            "ResponseMetadata": {"HTTPStatusCode": status_code},
        }


class FakeS3Client:
    """In-memory boto3 S3 client fake supporting pagination and batch deletes."""

    def __init__(self, max_keys_per_page: int = 1000) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.max_keys_per_page = int(max_keys_per_page)
        self._lock = threading.Lock()

    def put_object(self, Bucket: str, Key: str, Body: bytes) -> dict[str, Any]:
        with self._lock:
            self.objects[(Bucket, Key)] = bytes(Body)
        return {"ETag": "fake-etag"}

    def get_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        with self._lock:
            if (Bucket, Key) not in self.objects:
                raise _FakeS3ClientError("NoSuchKey", 404)
            data = self.objects[(Bucket, Key)]
        return {"Body": io.BytesIO(data)}

    def list_objects_v2(
        self,
        Bucket: str,
        Prefix: str = "",
        ContinuationToken: Optional[str] = None,
    ) -> dict[str, Any]:
        with self._lock:
            matching = sorted(
                k for (b, k) in self.objects.keys() if b == Bucket and k.startswith(Prefix)
            )
        start = int(ContinuationToken) if ContinuationToken else 0
        page = matching[start : start + self.max_keys_per_page]
        next_idx = start + len(page)
        truncated = next_idx < len(matching)
        resp: dict[str, Any] = {
            "Contents": [{"Key": k} for k in page],
            "IsTruncated": truncated,
        }
        if truncated:
            resp["NextContinuationToken"] = str(next_idx)
        return resp

    def delete_object(self, Bucket: str, Key: str) -> dict[str, Any]:
        with self._lock:
            self.objects.pop((Bucket, Key), None)
        return {}

    def delete_objects(self, Bucket: str, Delete: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for item in Delete.get("Objects") or []:
                self.objects.pop((Bucket, item["Key"]), None)
        return {"Deleted": Delete.get("Objects") or []}


class FakeSQSClient:
    """In-memory boto3 SQS client fake tracking published bodies and deletes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._queue: list[dict[str, str]] = []
        self._inflight: dict[str, dict[str, str]] = {}
        self.sent_messages: list[dict[str, str]] = []
        self.deleted_handles: list[str] = []

    def send_message(self, QueueUrl: str, MessageBody: str) -> dict[str, Any]:
        msg = {
            "MessageId": uuid.uuid4().hex,
            "Body": str(MessageBody),
            "QueueUrl": QueueUrl,
        }
        with self._lock:
            self._queue.append(msg)
            self.sent_messages.append(dict(msg))
        return {"MessageId": msg["MessageId"]}

    def receive_message(
        self,
        QueueUrl: str,
        MaxNumberOfMessages: int = 1,
        WaitTimeSeconds: int = 0,
        VisibilityTimeout: Optional[int] = None,
    ) -> dict[str, Any]:
        with self._lock:
            if not self._queue:
                return {"Messages": []}
            msg = self._queue.pop(0)
            handle = f"rh-{uuid.uuid4().hex[:10]}"
            self._inflight[handle] = msg
            return {
                "Messages": [
                    {
                        "MessageId": msg["MessageId"],
                        "ReceiptHandle": handle,
                        "Body": msg["Body"],
                    }
                ]
            }

    def delete_message(self, QueueUrl: str, ReceiptHandle: str) -> dict[str, Any]:
        with self._lock:
            self._inflight.pop(ReceiptHandle, None)
            self.deleted_handles.append(ReceiptHandle)
        return {}


def _translate_pg_to_sqlite(sql: str) -> str:
    """Translate PostgresDatabase SQL queries to SQLite-compatible SQL for offline unit tests."""
    s = sql
    s = re.sub(r"\bBIGSERIAL\s+PRIMARY\s+KEY\b", "INTEGER PRIMARY KEY AUTOINCREMENT", s, flags=re.I)
    s = re.sub(r"\bDOUBLE\s+PRECISION\b", "REAL", s, flags=re.I)
    s = re.sub(r"\bBOOLEAN\s+NOT\s+NULL\s+DEFAULT\s+FALSE\b", "INTEGER NOT NULL DEFAULT 0", s, flags=re.I)
    s = re.sub(r"\bFOR\s+UPDATE\s+SKIP\s+LOCKED\b", "", s, flags=re.I)
    s = re.sub(r"\bFOR\s+UPDATE\b", "", s, flags=re.I)
    s = re.sub(r"\bRETURNING\s+jobs\.\*", "RETURNING *", s, flags=re.I)
    s = s.replace("%s", "?")
    return s


class _FakePgCursor:
    def __init__(self, conn: "FakePgConnection") -> None:
        self._conn = conn
        self._cur: Optional[sqlite3.Cursor] = None
        self.rowcount: int = 0
        self.description: Any = None

    def __enter__(self) -> "_FakePgCursor":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._cur is not None:
            self._cur.close()

    def execute(self, sql: str, params: Any = None) -> "_FakePgCursor":
        self._conn.recorded_sql.append(sql)
        translated = _translate_pg_to_sqlite(sql)
        bound = tuple(
            int(p) if isinstance(p, bool) else p for p in (params or ())
        )
        with self._conn.shared_lock:
            self._cur = self._conn.sqlite_conn.execute(translated, bound)
            self.rowcount = self._cur.rowcount
            self.description = self._cur.description
            # Materialize results while holding the shared lock so concurrent threads stay serialized.
            self._rows = self._cur.fetchall() if self.description else []
            self._idx = 0
        return self

    def fetchone(self) -> Any:
        if self._idx >= len(self._rows):
            return None
        row = self._rows[self._idx]
        self._idx += 1
        return row

    def fetchall(self) -> list[Any]:
        remaining = self._rows[self._idx :]
        self._idx = len(self._rows)
        return remaining


class FakePgConnection:
    """Thread-safe psycopg-compatible fake connection backed by in-memory SQLite."""

    def __init__(
        self,
        sqlite_conn: sqlite3.Connection,
        shared_lock: threading.Lock,
        recorded_sql: list[str],
    ) -> None:
        self.sqlite_conn = sqlite_conn
        self.shared_lock = shared_lock
        self.recorded_sql = recorded_sql
        self.autocommit = False
        self.closed = False

    def cursor(self) -> _FakePgCursor:
        return _FakePgCursor(self)

    def commit(self) -> None:
        with self.shared_lock:
            self.sqlite_conn.commit()

    def rollback(self) -> None:
        with self.shared_lock:
            self.sqlite_conn.rollback()

    def close(self) -> None:
        self.closed = True


def _make_fake_pg_factory() -> tuple[Any, list[str], sqlite3.Connection]:
    sqlite_conn = sqlite3.connect(":memory:", check_same_thread=False)
    shared_lock = threading.Lock()
    recorded_sql: list[str] = []

    def factory() -> FakePgConnection:
        return FakePgConnection(sqlite_conn, shared_lock, recorded_sql)

    return factory, recorded_sql, sqlite_conn


# ---------------------------------------------------------------------------
# S3Storage tests
# ---------------------------------------------------------------------------


def test_s3_storage_satisfies_contract_and_pagination():
    fake_s3 = FakeS3Client(max_keys_per_page=2)
    storage = S3Storage(
        bucket="exam-planner-bucket",
        prefix="outputs",
        region_name="us-east-1",
        endpoint_url="http://localhost:4566",
        client=fake_s3,
    )
    assert_storage_contract(storage)

    # Verify pagination works across >2 files under one run_id
    for idx in range(5):
        storage.save_file("run-paginated", f"file_{idx}.csv", f"v{idx}".encode())
    assert storage.list_files("run-paginated") == [f"file_{i}.csv" for i in range(5)]

    # Verify prefix isolation
    assert all(
        key.startswith("outputs/run-paginated/")
        for (_bucket, key) in fake_s3.objects.keys()
    )

    storage.delete_run("run-paginated")
    assert storage.list_files("run-paginated") == []

    # Empty bucket rejected
    with pytest.raises(ValueError, match="bucket"):
        S3Storage(bucket="   ", client=fake_s3)


def test_s3_storage_empty_prefix():
    fake_s3 = FakeS3Client()
    storage = S3Storage(bucket="my-bucket", prefix="", client=fake_s3)
    storage.save_file("run-1", "out.csv", b"hello")
    assert ("my-bucket", "run-1/out.csv") in fake_s3.objects
    assert storage.get_file("run-1", "out.csv") == b"hello"


# ---------------------------------------------------------------------------
# PostgresDatabase tests
# ---------------------------------------------------------------------------


def test_postgres_database_satisfies_contract_and_uses_skip_locked():
    factory, recorded_sql, sqlite_conn = _make_fake_pg_factory()
    db = PostgresDatabase(conn_factory=factory)
    try:
        assert_database_contract(db)

        # Verify claim_next_job uses PostgreSQL FOR UPDATE SKIP LOCKED
        db.create_job(
            {
                "run_id": "pg-next-1",
                "tool": "timetable",
                "method": "mrv_fc",
                "settings": {},
                "seed": 1,
            }
        )
        claimed = db.claim_next_job("pg-worker-1", stale_heartbeat_seconds=120.0)
        assert claimed is not None
        assert claimed["run_id"] == "pg-next-1"
        assert any("FOR UPDATE SKIP LOCKED" in sql for sql in recorded_sql)
    finally:
        db.close()
        sqlite_conn.close()


def test_postgres_database_concurrent_claim_only_one_winner():
    factory, _recorded_sql, sqlite_conn = _make_fake_pg_factory()
    db = PostgresDatabase(conn_factory=factory)
    try:
        db.create_job(
            {
                "run_id": "pg-race-1",
                "tool": "timetable",
                "method": "plain",
                "settings": {},
                "seed": 42,
            }
        )
        barrier = threading.Barrier(6)

        def try_claim(idx: int):
            barrier.wait()
            return db.claim_job("pg-race-1", f"worker-{idx}", stale_heartbeat_seconds=120.0)

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(try_claim, range(6)))

        winners = [r for r in results if r is not None]
        assert len(winners) == 1
        assert winners[0]["status"] == STATUS_RUNNING
    finally:
        db.close()
        sqlite_conn.close()


def test_postgres_database_requires_url_or_factory():
    with pytest.raises(ValueError, match="db_url"):
        PostgresDatabase(db_url="")


# ---------------------------------------------------------------------------
# SQSJobQueue tests
# ---------------------------------------------------------------------------


def test_sqs_queue_satisfies_contract_with_postgres_and_local_db(tmp_path):
    # Against PostgresDatabase
    factory, _sql, sqlite_conn = _make_fake_pg_factory()
    pg_db = PostgresDatabase(conn_factory=factory)
    fake_sqs_pg = FakeSQSClient()
    try:
        q_pg = SQSJobQueue(
            database=pg_db,
            queue_url="https://sqs.us-east-1.amazonaws.com/123456789012/exam-jobs",
            client=fake_sqs_pg,
        )
        assert_queue_contract(q_pg)
        assert len(fake_sqs_pg.sent_messages) == 2
        # Every SQS message body contains ONLY {"run_id": ...}
        for sent in fake_sqs_pg.sent_messages:
            parsed = json.loads(sent["Body"])
            assert list(parsed.keys()) == ["run_id"]
    finally:
        pg_db.close()
        sqlite_conn.close()

    # Against LocalDatabase
    local_db = LocalDatabase(tmp_path / "sqs_local.db")
    fake_sqs_local = FakeSQSClient()
    try:
        q_local = SQSJobQueue(
            database=local_db,
            queue_url="http://localhost:4566/000000000000/exam-jobs",
            client=fake_sqs_local,
        )
        assert_queue_contract(q_local)
    finally:
        local_db.close()


def test_sqs_queue_large_payload_stays_in_db_and_handles_duplicates_and_retries(tmp_path):
    db = LocalDatabase(tmp_path / "large.db")
    fake_sqs = FakeSQSClient()
    queue = SQSJobQueue(
        database=db,
        queue_url="https://sqs.us-east-1.amazonaws.com/123/exam-jobs",
        client=fake_sqs,
    )
    try:
        # Simulate a >300 KB payload (exceeds SQS 256 KB message size limit)
        large_payload = {
            "tool": "timetable",
            "method": "mrv_fc",
            "seed": 42,
            "inputs": {
                "students": [
                    {"roll_no": f"2026-{i:05d}", "name": f"Student Name {i}" * 4}
                    for i in range(4000)
                ]
            },
        }
        assert len(json.dumps(large_payload).encode("utf-8")) > 262_144

        queue.enqueue("big-run-1", large_payload)
        assert len(fake_sqs.sent_messages) == 1
        sqs_body = fake_sqs.sent_messages[0]["Body"]
        assert len(sqs_body.encode("utf-8")) < 128
        assert json.loads(sqs_body) == {"run_id": "big-run-1"}

        # Duplicate SQS delivery for the same run_id must NOT double-claim
        fake_sqs.send_message(queue.queue_url, json.dumps({"run_id": "big-run-1"}))

        first = queue.receive("worker-1")
        assert first is not None
        assert first["run_id"] == "big-run-1"
        assert len(first["payload"]["inputs"]["students"]) == 4000

        # Second receive sees duplicate SQS message -> cannot claim already-running job
        second = queue.receive("worker-2")
        assert second is None

        # Failed attempt resets job to pending in DB -> DB fallback claims retry even with empty SQS
        db.fail_job_attempt("big-run-1", error="transient error", max_attempts=3)
        retried = queue.receive("worker-2")
        assert retried is not None
        assert retried["run_id"] == "big-run-1"
        assert retried["worker_id"] == "worker-2"
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Config validation (MODE=cloud, env vars)
# ---------------------------------------------------------------------------


def test_config_cloud_mode_validation_and_new_fields(tmp_path):
    missing_env = tmp_path / "missing.env"

    # Missing all required cloud vars
    with pytest.raises(ValueError, match="CLOUD_STORAGE_BUCKET"):
        load_config(env={"MODE": "cloud"}, env_file=missing_env)

    # Missing CLOUD_QUEUE_URL only
    with pytest.raises(ValueError, match="CLOUD_QUEUE_URL"):
        load_config(
            env={
                "MODE": "cloud",
                "CLOUD_STORAGE_BUCKET": "my-bucket",
                "CLOUD_DB_URL": "postgresql://u:p@host:5432/db",
            },
            env_file=missing_env,
        )

    # Complete valid MODE=cloud config
    cfg = load_config(
        env={
            "MODE": "cloud",
            "CLOUD_STORAGE_BUCKET": "exam-bucket",
            "CLOUD_STORAGE_PREFIX": "/custom-outputs/",
            "CLOUD_DB_URL": "postgresql://u:p@rds.internal:5432/exam",
            "CLOUD_QUEUE_URL": "https://sqs.us-east-1.amazonaws.com/123/jobs",
            "AWS_REGION": "ap-south-1",
            "AWS_ENDPOINT_URL": "http://localstack:4566",
            "WORKER_CONCURRENCY": "4",
            "LOG_TO_STDOUT": "true",
            "JOB_TIMEOUT_SECONDS": "120",
        },
        env_file=missing_env,
    )
    assert cfg.mode == "cloud"
    assert cfg.cloud_storage_bucket == "exam-bucket"
    assert cfg.cloud_storage_prefix == "custom-outputs"
    assert cfg.cloud_db_url == "postgresql://u:p@rds.internal:5432/exam"
    assert cfg.cloud_queue_url == "https://sqs.us-east-1.amazonaws.com/123/jobs"
    assert cfg.aws_region == "ap-south-1"
    assert cfg.aws_endpoint_url == "http://localstack:4566"
    assert cfg.worker_concurrency == 4
    assert cfg.log_to_stdout is True
    assert cfg.job_timeout_seconds == 120.0

    # Invalid WORKER_CONCURRENCY rejected
    with pytest.raises(ValueError, match="WORKER_CONCURRENCY"):
        load_config(env={"MODE": "local", "WORKER_CONCURRENCY": "0"}, env_file=missing_env)

    # Invalid MODE still rejected
    with pytest.raises(ValueError, match="Unsupported MODE"):
        load_config(env={"MODE": "gcp"}, env_file=missing_env)

    # Non-finite JOB_TIMEOUT_SECONDS rejected
    with pytest.raises(ValueError, match="JOB_TIMEOUT_SECONDS"):
        load_config(env={"MODE": "local", "JOB_TIMEOUT_SECONDS": "nan"}, env_file=missing_env)


# ---------------------------------------------------------------------------
# Hardening: JOB_TIMEOUT_SECONDS capping & solve_sample_timetable
# ---------------------------------------------------------------------------


def test_clamp_time_limit_and_job_timeout_enforcement(tmp_path, monkeypatch):
    cfg = load_config(
        env={
            "MODE": "local",
            "DB_PATH": str(tmp_path / "timeout.db"),
            "RUNS_DIR": str(tmp_path / "runs"),
            "LOG_DIR": str(tmp_path / "logs"),
            "WORKER_ENABLED": "false",
            "JOB_TIMEOUT_SECONDS": "15",
        },
        env_file=tmp_path / "missing.env",
    )

    assert jobs.clamp_time_limit(5.0, cfg) == 5.0
    assert jobs.clamp_time_limit(999.0, cfg) == 15.0
    for bad in (0, -1, float("nan"), float("inf"), float("-inf"), "abc", True):
        with pytest.raises(ValueError):
            jobs.clamp_time_limit(bad, cfg)  # type: ignore[arg-type]

    svc = jobs.ensure_services(config=cfg, start_worker=False)
    try:
        ds = generate_dataset(20, seed=7, kind="feasible")
        inputs, settings = jobs.dataset_to_inputs(ds)

        # submit_timetable_job caps time_limit_seconds to cfg.job_timeout_seconds
        tt_run = jobs.submit_timetable_job(
            inputs, settings, method="mrv_fc", time_limit_seconds=999.0, services=svc
        )
        tt_row = svc["database"].get_job(tt_run, include_payload=True)
        assert tt_row["payload"]["time_limit_seconds"] == 15.0

        # solve_sample_timetable returns a valid TimetableEntry list
        sample_plan = jobs.solve_sample_timetable(inputs, settings, time_limit_seconds=5.0)
        assert len(sample_plan) == len(inputs.courses)

        # submit_seating_job caps time_limit_seconds to cfg.job_timeout_seconds
        st_run = jobs.submit_seating_job(
            inputs,
            sample_plan,
            method="mrv_fc",
            time_limit_seconds=500.0,
            services=svc,
        )
        st_row = svc["database"].get_job(st_run, include_payload=True)
        assert st_row["payload"]["time_limit_seconds"] == 15.0
        assert st_row["settings"]["time_limit_seconds"] == 15.0

        # execute_job_payload also enforces max_time_limit_seconds cap
        observed: list[float] = []
        orig_solve = jobs.core_tt_bt.solve_mrv_fc

        def spy_solve(inp, stg, time_limit_seconds=60.0):
            observed.append(float(time_limit_seconds))
            return orig_solve(inp, stg, time_limit_seconds=time_limit_seconds)

        monkeypatch.setattr(jobs.core_tt_bt, "solve_mrv_fc", spy_solve)
        tt_row["payload"]["time_limit_seconds"] = 9999.0
        jobs.execute_job_payload(
            tt_row, svc["storage"], max_time_limit_seconds=7.5
        )
        assert observed == [7.5]
    finally:
        jobs.reset_services_for_tests()


# ---------------------------------------------------------------------------
# LOG_TO_STDOUT tests
# ---------------------------------------------------------------------------


def test_job_logger_stdout_mode_is_pii_free(tmp_path, capsys):
    # Default log_to_stdout=False emits nothing to stdout
    quiet_logger = JobLogger(tmp_path / "logs_quiet", log_to_stdout=False)
    quiet_logger.log_event("submitted", "run-q", tool="timetable", student_name="Alice")
    captured = capsys.readouterr()
    assert captured.out == ""

    # log_to_stdout=True emits exact same PII-free JSON line to stdout and file
    stdout_logger = JobLogger(tmp_path / "logs_stdout", log_to_stdout=True)
    stdout_logger.log_event(
        "finished",
        "run-cw-1",
        counts={"courses": 10, "students": 200, "rooms": 8},
        tool="timetable",
        outcome="success",
        duration_ms=420,
        student_name="Alice Secret",
        roll_no="2026-9999",
    )
    captured = capsys.readouterr()
    file_text = stdout_logger.log_path.read_text(encoding="utf-8")
    assert captured.out == file_text
    assert "Alice" not in captured.out
    assert "2026-9999" not in captured.out
    parsed = json.loads(captured.out.strip())
    assert parsed["event"] == "finished"
    assert parsed["run_id"] == "run-cw-1"
    assert parsed["students"] == 200
    assert parsed["duration_ms"] == 420


# ---------------------------------------------------------------------------
# Multi-worker concurrency tests
# ---------------------------------------------------------------------------


def test_multi_worker_concurrency_runs_jobs_in_parallel_and_reports_health(tmp_path):
    cfg = load_config(
        env={
            "MODE": "local",
            "DB_PATH": str(tmp_path / "multi.db"),
            "RUNS_DIR": str(tmp_path / "runs"),
            "LOG_DIR": str(tmp_path / "logs"),
            "WORKER_ENABLED": "true",
            "WORKER_CONCURRENCY": "3",
        },
        env_file=tmp_path / "missing.env",
    )
    db = LocalDatabase(cfg.db_path)
    stor = LocalStorage(cfg.runs_dir)
    q = LocalJobQueue(db)
    logger = JobLogger(cfg.log_dir)

    both_active = threading.Barrier(2, timeout=3.0)
    entered: list[str] = []
    entered_lock = threading.Lock()
    parallel_confirmed = threading.Event()

    def concurrent_exec(job, _s, _cb):
        with entered_lock:
            entered.append(job["run_id"])
        # Two workers must reach the barrier simultaneously to prove true parallelism.
        both_active.wait()
        parallel_confirmed.set()
        return {"outcome": OUTCOME_SUCCESS, "duration_seconds": 0.05, "violations": []}

    try:
        stop_global_worker()
        w1 = start_worker_once(cfg, db, stor, q, logger, concurrent_exec, poll_interval_seconds=0.05)
        w2 = start_worker_once(cfg, db, stor, q, logger, concurrent_exec, poll_interval_seconds=0.05)
        assert w1 is not None and w1 is w2

        workers = get_global_workers()
        assert len(workers) == 3
        assert len({w.worker_id for w in workers}) == 3

        health = get_worker_health()
        assert health["healthy"] is True
        assert health["workers_alive"] == 3
        assert health["worker_concurrency"] == 3
        assert health["worker_id"] == w1.worker_id
        assert "3/3 workers idle" in health["status"]

        for run_id in ("par-1", "par-2"):
            db.create_job(
                {"run_id": run_id, "tool": "timetable", "method": "plain", "settings": {}, "seed": 1}
            )
            q.enqueue(run_id, {"tool": "timetable", "inputs": {}})

        assert parallel_confirmed.wait(timeout=4.0), "Expected 2 jobs to execute in parallel"

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            r1 = db.get_job("par-1")
            r2 = db.get_job("par-2")
            if r1 and r2 and r1["status"] == STATUS_DONE and r2["status"] == STATUS_DONE:
                break
            time.sleep(0.05)

        assert db.get_job("par-1")["status"] == STATUS_DONE
        assert db.get_job("par-2")["status"] == STATUS_DONE
        assert db.get_job("par-1")["worker_id"] != db.get_job("par-2")["worker_id"]
    finally:
        stop_global_worker()
        after_stop = get_worker_health()
        assert after_stop["healthy"] is False
        assert after_stop["status"] == "unhealthy - restart the app"
        db.close()


# ---------------------------------------------------------------------------
# MODE=cloud service wiring & standalone worker.py lifecycle
# ---------------------------------------------------------------------------


def test_ensure_services_wires_cloud_backends_and_local_stays_aws_free(tmp_path, monkeypatch):
    # MODE=cloud wiring using fakes injected via monkeypatch
    fake_s3 = FakeS3Client()
    fake_sqs = FakeSQSClient()
    factory, _sql, sqlite_conn = _make_fake_pg_factory()

    import cloud.aws_database as aws_db_mod
    import cloud.aws_queue as aws_q_mod
    import cloud.aws_storage as aws_s_mod

    orig_s3_init = aws_s_mod.S3Storage.__init__
    orig_pg_init = aws_db_mod.PostgresDatabase.__init__
    orig_sqs_init = aws_q_mod.SQSJobQueue.__init__

    monkeypatch.setattr(
        aws_s_mod.S3Storage,
        "__init__",
        lambda self, bucket, prefix="outputs", region_name="us-east-1", endpoint_url=None, client=None: orig_s3_init(
            self, bucket, prefix=prefix, region_name=region_name, endpoint_url=endpoint_url, client=client or fake_s3
        ),
    )
    monkeypatch.setattr(
        aws_db_mod.PostgresDatabase,
        "__init__",
        lambda self, db_url="", conn_factory=None, init_schema=True: orig_pg_init(
            self, db_url=db_url, conn_factory=conn_factory or factory, init_schema=init_schema
        ),
    )
    monkeypatch.setattr(
        aws_q_mod.SQSJobQueue,
        "__init__",
        lambda self, database, queue_url, region_name="us-east-1", endpoint_url=None, wait_time_seconds=1, visibility_timeout=None, client=None: orig_sqs_init(
            self, database, queue_url, region_name=region_name, endpoint_url=endpoint_url, wait_time_seconds=wait_time_seconds, visibility_timeout=visibility_timeout, client=client or fake_sqs
        ),
    )

    cfg = load_config(
        env={
            "MODE": "cloud",
            "LOG_DIR": str(tmp_path / "cloud_logs"),
            "LOG_TO_STDOUT": "true",
            "WORKER_ENABLED": "false",
            "CLOUD_STORAGE_BUCKET": "prod-bucket",
            "CLOUD_STORAGE_PREFIX": "exam-outputs",
            "CLOUD_DB_URL": "postgresql://exam:pass@rds:5432/exam",
            "CLOUD_QUEUE_URL": "https://sqs.us-east-1.amazonaws.com/123/exam",
            "AWS_REGION": "us-east-1",
            "AWS_ENDPOINT_URL": "http://localstack:4566",
        },
        env_file=tmp_path / "missing.env",
    )

    try:
        svc = jobs.ensure_services(config=cfg, start_worker=False)
        assert isinstance(svc["storage"], S3Storage)
        assert isinstance(svc["database"], PostgresDatabase)
        assert isinstance(svc["queue"], SQSJobQueue)
        assert svc["logger"].log_to_stdout is True
        assert jobs.get_system_status(services=svc)["mode"] == "CLOUD"
    finally:
        jobs.reset_services_for_tests()
        sqlite_conn.close()

    # Verify boto3 and psycopg were never imported even after testing all AWS adapters
    assert "boto3" not in sys.modules
    assert "psycopg" not in sys.modules


def test_standalone_worker_entrypoint_starts_and_stops_cleanly(tmp_path):
    cfg = load_config(
        env={
            "MODE": "local",
            "DB_PATH": str(tmp_path / "standalone.db"),
            "RUNS_DIR": str(tmp_path / "runs"),
            "LOG_DIR": str(tmp_path / "logs"),
            "WORKER_ENABLED": "false",  # worker.py forces worker_enabled=True
            "WORKER_CONCURRENCY": "2",
        },
        env_file=tmp_path / "missing.env",
    )
    stop_event = threading.Event()
    result_box: list[int] = []

    def _run() -> None:
        result_box.append(
            worker_entrypoint.run_worker_process(
                config=cfg, stop_event=stop_event, install_signals=False
            )
        )

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        health = get_worker_health()
        if health.get("healthy") and health.get("workers_alive") == 2:
            break
        time.sleep(0.05)

    health = get_worker_health()
    assert health["healthy"] is True
    assert health["workers_alive"] == 2
    assert health["worker_concurrency"] == 2

    stop_event.set()
    thread.join(timeout=5.0)
    assert not thread.is_alive()
    assert result_box == [0]
    assert get_worker_health()["healthy"] is False


def test_get_system_status_reports_external_worker_healthy_in_cloud_mode(tmp_path):
    from cloud.jobs import get_system_status
    from cloud.config import AppConfig

    cfg = AppConfig(
        mode="cloud",
        worker_enabled=False,
        cloud_storage_bucket="bkt",
        cloud_db_url="postgresql://u:p@localhost:5432/db",
        cloud_queue_url="https://sqs.us-east-1.amazonaws.com/123456789012/q",
    )
    factory, _sql, sqlite_conn = _make_fake_pg_factory()
    db = PostgresDatabase(conn_factory=factory)
    try:
        status = get_system_status(
            services={"config": cfg, "database": db, "worker": None, "workers": []}
        )
        assert status["mode"] == "CLOUD"
        assert status["worker_health"]["healthy"] is True
        assert status["worker_health"]["status"] == "healthy (external worker)"
        assert status["worker_health"]["worker_id"] == "external"
    finally:
        db.close()
        sqlite_conn.close()


def test_postgres_metadata_queries_skip_payload_column():
    factory, recorded_sql, sqlite_conn = _make_fake_pg_factory()
    db = PostgresDatabase(conn_factory=factory)
    try:
        db.create_job(
            {
                "run_id": "pg-meta-1",
                "tool": "seating",
                "method": "mrv_fc",
                "settings": {},
                "seed": 1,
                "payload": {"huge": "x" * 1024},
            }
        )
        recorded_sql.clear()
        job = db.get_job("pg-meta-1", include_payload=False)
        assert job is not None and "payload" not in job
        db.list_jobs(limit=10)
        db.queue_position("pg-meta-1")
        db.get_status_summary()
        assert not any("SELECT * FROM jobs" in sql for sql in recorded_sql), recorded_sql
    finally:
        db.close()
        sqlite_conn.close()
