"""Amazon S3 implementation of the Storage interface (CLOUD mode).

Objects live under ``<prefix>/<run_id>/<safe_name>`` inside the configured S3
bucket. ``boto3`` is imported lazily so ``MODE=local`` runs with zero AWS
packages installed.
"""

from __future__ import annotations

from typing import Any, Optional

from cloud.interfaces import Storage
from cloud.storage import sanitize_name, sanitize_run_id


def _is_s3_not_found(exc: Exception) -> bool:
    """Return True when an exception represents an S3 NoSuchKey / 404 error."""
    if isinstance(exc, (FileNotFoundError, KeyError)):
        return True
    if type(exc).__name__ in ("NoSuchKey", "NoSuchBucket"):
        return True
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        error = response.get("Error") or {}
        if str(error.get("Code", "")) in ("NoSuchKey", "404", "NotFound"):
            return True
        meta = response.get("ResponseMetadata") or {}
        if meta.get("HTTPStatusCode") == 404:
            return True
    return False


class S3Storage(Storage):
    """Amazon S3 (or S3-compatible LocalStack/MinIO) Storage implementation."""

    def __init__(
        self,
        bucket: str,
        prefix: str = "outputs",
        region_name: str = "us-east-1",
        endpoint_url: Optional[str] = None,
        client: Optional[Any] = None,
    ) -> None:
        clean_bucket = str(bucket).strip()
        if not clean_bucket:
            raise ValueError("S3Storage requires a non-empty bucket name.")
        self.bucket = clean_bucket
        self.prefix = str(prefix or "").strip().strip("/")
        self.region_name = str(region_name or "us-east-1").strip() or "us-east-1"
        self.endpoint_url = str(endpoint_url).strip() if endpoint_url else None
        self._client = client

    def _get_client(self) -> Any:
        if self._client is None:
            try:
                import boto3
            except ImportError as exc:
                raise ImportError(
                    "boto3 is required for S3Storage in MODE=cloud. "
                    "Install AWS dependencies with: pip install -r requirements-aws.txt"
                ) from exc
            kwargs: dict[str, Any] = {"region_name": self.region_name}
            if self.endpoint_url:
                kwargs["endpoint_url"] = self.endpoint_url
            self._client = boto3.client("s3", **kwargs)
        return self._client

    def _run_prefix(self, run_id: str) -> str:
        safe_run = sanitize_run_id(run_id)
        if self.prefix:
            return f"{self.prefix}/{safe_run}/"
        return f"{safe_run}/"

    def _object_key(self, run_id: str, name: str) -> tuple[str, str]:
        safe_run = sanitize_run_id(run_id)
        safe_name = sanitize_name(name)
        if self.prefix:
            return f"{self.prefix}/{safe_run}/{safe_name}", safe_name
        return f"{safe_run}/{safe_name}", safe_name

    def save_file(self, run_id: str, name: str, data: bytes) -> str:
        """Atomically upload ``data`` to S3 under ``<prefix>/<run_id>/<safe_name>``."""
        key, safe_name = self._object_key(run_id, name)
        self._get_client().put_object(
            Bucket=self.bucket,
            Key=key,
            Body=bytes(data),
        )
        return safe_name

    def get_file(self, run_id: str, name: str) -> bytes:
        """Fetch raw bytes from S3 or raise FileNotFoundError if absent."""
        key, safe_name = self._object_key(run_id, name)
        try:
            resp = self._get_client().get_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            if _is_s3_not_found(exc):
                raise FileNotFoundError(
                    f"Output file not found in S3: {run_id}/{safe_name}"
                ) from exc
            raise
        body = resp["Body"]
        return body.read() if hasattr(body, "read") else bytes(body)

    def list_files(self, run_id: str) -> list[str]:
        """Return sorted file names stored under ``run_id``."""
        prefix = self._run_prefix(run_id)
        client = self._get_client()
        names: list[str] = []
        token: Optional[str] = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            resp = client.list_objects_v2(**kwargs)
            for item in resp.get("Contents") or []:
                key = str(item.get("Key", ""))
                if not key.startswith(prefix):
                    continue
                rel = key[len(prefix) :]
                if rel and "/" not in rel and not rel.startswith(".tmp_"):
                    names.append(rel)
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
            if not token:
                break
        return sorted(names)

    def delete_file(self, run_id: str, name: str) -> None:
        """Delete a single object from S3 (no-op if already absent)."""
        key, _ = self._object_key(run_id, name)
        try:
            self._get_client().delete_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            if _is_s3_not_found(exc):
                return
            raise

    def delete_run(self, run_id: str) -> None:
        """Remove all objects stored under ``<prefix>/<run_id>/``."""
        prefix = self._run_prefix(run_id)
        client = self._get_client()
        keys: list[str] = []
        token: Optional[str] = None
        while True:
            kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
            if token:
                kwargs["ContinuationToken"] = token
            resp = client.list_objects_v2(**kwargs)
            for item in resp.get("Contents") or []:
                key = str(item.get("Key", ""))
                if key:
                    keys.append(key)
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
            if not token:
                break

        if not keys:
            return

        # S3 DeleteObjects accepts at most 1,000 keys per request.
        for start in range(0, len(keys), 1000):
            batch = keys[start : start + 1000]
            if hasattr(client, "delete_objects"):
                client.delete_objects(
                    Bucket=self.bucket,
                    Delete={"Objects": [{"Key": k} for k in batch], "Quiet": True},
                )
            else:
                for key in batch:
                    client.delete_object(Bucket=self.bucket, Key=key)
