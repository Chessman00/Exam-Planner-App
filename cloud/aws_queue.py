"""Amazon SQS implementation of the JobQueue interface (CLOUD mode).

Sends compact ``{"run_id": "<id>"}`` notifications to SQS while keeping full
job payloads and atomic claim / heartbeat / dead-letter state in ``Database``.
This guarantees SQS's 256 KB message size limit is never exceeded even on large
2,000+ student datasets, and duplicate SQS deliveries never double-execute a job.
"""

from __future__ import annotations

import json
from typing import Any, Optional

from cloud.interfaces import Database, JobQueue, STATUS_PENDING


class SQSJobQueue(JobQueue):
    """Amazon SQS JobQueue backed by ``Database`` for payloads and atomic claims."""

    def __init__(
        self,
        database: Database,
        queue_url: str,
        region_name: str = "us-east-1",
        endpoint_url: Optional[str] = None,
        wait_time_seconds: int = 1,
        visibility_timeout: Optional[int] = None,
        client: Optional[Any] = None,
    ) -> None:
        clean_url = str(queue_url).strip()
        if not clean_url:
            raise ValueError("SQSJobQueue requires a non-empty queue_url.")
        self.database = database
        self.queue_url = clean_url
        self.region_name = str(region_name or "us-east-1").strip() or "us-east-1"
        self.endpoint_url = str(endpoint_url).strip() if endpoint_url else None
        self.wait_time_seconds = max(0, min(20, int(wait_time_seconds)))
        self.visibility_timeout = (
            int(visibility_timeout) if visibility_timeout is not None else None
        )
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                import boto3
            except ImportError as exc:
                raise ImportError(
                    "boto3 is required for SQSJobQueue in MODE=cloud. "
                    "Install AWS dependencies with: pip install -r requirements-aws.txt"
                ) from exc
            kwargs: dict[str, Any] = {"region_name": self.region_name}
            if self.endpoint_url:
                kwargs["endpoint_url"] = self.endpoint_url
            self._client = boto3.client("sqs", **kwargs)
        return self._client

    def enqueue(self, run_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Persist payload in ``Database`` and publish a lightweight ``{run_id}`` SQS message."""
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
            record = self.database.create_job(job_row)
        else:
            self.database.set_payload(run_id, payload)  # type: ignore[attr-defined]
            refreshed = self.database.get_job(run_id)
            assert refreshed is not None
            record = refreshed

        self._get_client().send_message(
            QueueUrl=self.queue_url,
            MessageBody=json.dumps({"run_id": str(run_id)}),
        )
        return record

    def _delete_sqs_message(self, receipt_handle: Optional[str]) -> None:
        if not receipt_handle:
            return
        self._get_client().delete_message(
            QueueUrl=self.queue_url,
            ReceiptHandle=receipt_handle,
        )

    def receive(
        self,
        worker_id: str,
        stale_heartbeat_seconds: float = 120.0,
    ) -> Optional[dict[str, Any]]:
        """Poll SQS and atomically claim the referenced job in ``Database``.

        Stale/deleted/duplicate SQS notifications are discarded cleanly. If SQS
        has no claimable message (for example after an in-DB retry or worker
        crash stale-heartbeat reclaim), falls back to ``database.claim_next_job``.
        """
        client = self._get_client()
        recv_kwargs: dict[str, Any] = {
            "QueueUrl": self.queue_url,
            "MaxNumberOfMessages": 1,
            "WaitTimeSeconds": self.wait_time_seconds,
        }
        if self.visibility_timeout is not None:
            recv_kwargs["VisibilityTimeout"] = self.visibility_timeout

        for _ in range(10):
            resp = client.receive_message(**recv_kwargs)
            messages = resp.get("Messages") or []
            if not messages:
                break

            msg = messages[0]
            receipt_handle = msg.get("ReceiptHandle")
            raw_body = msg.get("Body", "")
            run_id: Optional[str] = None
            try:
                parsed = json.loads(raw_body)
                if isinstance(parsed, dict) and parsed.get("run_id"):
                    run_id = str(parsed["run_id"])
            except (TypeError, ValueError):
                run_id = None

            if not run_id:
                self._delete_sqs_message(receipt_handle)
                continue

            claimed = self.database.claim_job(
                run_id=run_id,
                worker_id=worker_id,
                stale_heartbeat_seconds=stale_heartbeat_seconds,
            )
            # Delete the SQS notification once processed (claimed, duplicate, or deleted).
            self._delete_sqs_message(receipt_handle)
            if claimed is not None:
                return claimed

        return self.database.claim_next_job(
            worker_id=worker_id,
            stale_heartbeat_seconds=stale_heartbeat_seconds,
        )

    def delete(self, run_id: str) -> None:
        """Remove a pending job from ``Database``, or clear payload for finished jobs."""
        existing = self.database.get_job(run_id)
        if existing is None:
            return
        if existing["status"] == STATUS_PENDING:
            self.database.delete_job_row(run_id)  # type: ignore[attr-defined]
        else:
            self.database.set_payload(run_id, None)  # type: ignore[attr-defined]

    def dead_letter(self, run_id: str, error: str) -> dict[str, Any]:
        """Mark a job dead-lettered and failed in ``Database``."""
        return self.database.mark_dead_letter(run_id, error)  # type: ignore[attr-defined]

    def queue_length(self) -> int:
        """Return exact count of pending jobs waiting in ``Database``."""
        return int(self.database.get_status_summary()["queue_length"])
