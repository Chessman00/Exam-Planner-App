"""Configuration loader for the jobs layer (LOCAL and CLOUD modes).

Reads settings from environment variables and an optional ``.env`` file.
No third-party dotenv library is needed so LOCAL mode stays minimal and offline.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SUPPORTED_MODES = ("local", "cloud")


@dataclass(frozen=True)
class AppConfig:
    """Typed runtime settings shared across storage, database, queue, and worker."""

    mode: str = "local"
    timezone: str = "Asia/Karachi"
    db_path: Path = PROJECT_ROOT / "smart_exam_planner.db"
    runs_dir: Path = PROJECT_ROOT / "runs"
    log_dir: Path = PROJECT_ROOT / "logs"
    worker_enabled: bool = True
    worker_concurrency: int = 1
    worker_heartbeat_seconds: float = 30.0
    stale_heartbeat_seconds: float = 120.0
    job_timeout_seconds: float = 600.0
    max_attempts: int = 3
    max_upload_mb: int = 10
    log_to_stdout: bool = False
    cloud_storage_bucket: str = ""
    cloud_storage_prefix: str = "outputs"
    cloud_db_url: str = ""
    cloud_queue_url: str = ""
    aws_region: str = "us-east-1"
    aws_endpoint_url: str = ""


def _parse_dotenv(env_file: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE lines from a ``.env`` file if it exists."""
    values: dict[str, str] = {}
    if not env_file.is_file():
        return values
    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key:
            values[key] = val
    return values


def _parse_bool(text: str, default: bool) -> bool:
    """Convert common boolean environment strings to bool."""
    lowered = text.strip().lower()
    if lowered in ("1", "true", "yes", "y", "on"):
        return True
    if lowered in ("0", "false", "no", "n", "off"):
        return False
    return default


def _parse_float(text: Optional[str], default: float, name: str) -> float:
    """Parse a positive finite float setting from environment text."""
    if text is None or text.strip() == "":
        return default
    try:
        value = float(text.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid float value for {name}: {text!r}") from exc
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a finite number > 0, got {value}")
    return value


def _parse_int(text: Optional[str], default: int, name: str) -> int:
    """Parse a positive integer setting from environment text."""
    if text is None or text.strip() == "":
        return default
    try:
        value = int(text.strip())
    except ValueError as exc:
        raise ValueError(f"Invalid integer value for {name}: {text!r}") from exc
    if value <= 0:
        raise ValueError(f"{name} must be > 0, got {value}")
    return value


def _resolve_path(raw: Optional[str], default: Path) -> Path:
    """Resolve a path setting relative to the project root if not absolute."""
    if raw is None or raw.strip() == "":
        return default
    path = Path(raw.strip())
    if path.is_absolute():
        return path
    return (PROJECT_ROOT / path).resolve()


def load_config(
    env: Optional[Mapping[str, str]] = None,
    env_file: Optional[Path] = None,
) -> AppConfig:
    """Load AppConfig from environment variables (with optional ``.env`` fallback).

    Parameters:
        env: Optional mapping overriding ``os.environ`` (useful in tests).
        env_file: Optional path to a ``.env`` file (defaults to ``<root>/.env``).

    Returns:
        Frozen ``AppConfig`` instance validated for LOCAL mode.
    """
    file_path = env_file if env_file is not None else PROJECT_ROOT / ".env"
    dotenv_values = _parse_dotenv(file_path)
    source = os.environ if env is None else env

    def get_value(key: str, fallback_key: Optional[str] = None) -> Optional[str]:
        if key in source:
            return source[key]
        if fallback_key and fallback_key in source:
            return source[fallback_key]
        if key in dotenv_values:
            return dotenv_values[key]
        if fallback_key and fallback_key in dotenv_values:
            return dotenv_values[fallback_key]
        return None

    mode = (get_value("MODE") or "local").strip().lower()
    if mode not in SUPPORTED_MODES:
        raise ValueError(
            f"Unsupported MODE={mode!r}. This build supports only {SUPPORTED_MODES}."
        )

    timezone = (get_value("TIMEZONE") or "Asia/Karachi").strip() or "Asia/Karachi"
    db_path = _resolve_path(
        get_value("DB_PATH", fallback_key="LOCAL_DB_PATH"),
        PROJECT_ROOT / "smart_exam_planner.db",
    )
    runs_dir = _resolve_path(
        get_value("RUNS_DIR", fallback_key="LOCAL_RUNS_DIR"),
        PROJECT_ROOT / "runs",
    )
    log_dir = _resolve_path(
        get_value("LOG_DIR"),
        PROJECT_ROOT / "logs",
    )

    worker_raw = get_value("WORKER_ENABLED")
    worker_enabled = _parse_bool(worker_raw, True) if worker_raw is not None else True

    worker_concurrency = _parse_int(
        get_value("WORKER_CONCURRENCY"), 1, "WORKER_CONCURRENCY"
    )

    log_stdout_raw = get_value("LOG_TO_STDOUT")
    log_to_stdout = (
        _parse_bool(log_stdout_raw, False) if log_stdout_raw is not None else False
    )

    cloud_storage_bucket = (get_value("CLOUD_STORAGE_BUCKET") or "").strip()
    cloud_storage_prefix = (
        (get_value("CLOUD_STORAGE_PREFIX") or "outputs").strip().strip("/") or "outputs"
    )
    cloud_db_url = (get_value("CLOUD_DB_URL") or "").strip()
    cloud_queue_url = (get_value("CLOUD_QUEUE_URL") or "").strip()
    aws_region = (get_value("AWS_REGION") or "us-east-1").strip() or "us-east-1"
    aws_endpoint_url = (get_value("AWS_ENDPOINT_URL") or "").strip()

    if mode == "cloud":
        missing: list[str] = []
        if not cloud_storage_bucket:
            missing.append("CLOUD_STORAGE_BUCKET")
        if not cloud_db_url:
            missing.append("CLOUD_DB_URL")
        if not cloud_queue_url:
            missing.append("CLOUD_QUEUE_URL")
        if missing:
            raise ValueError(
                "MODE='cloud' requires non-empty environment variables: "
                + ", ".join(missing)
            )

    return AppConfig(
        mode=mode,
        timezone=timezone,
        db_path=db_path,
        runs_dir=runs_dir,
        log_dir=log_dir,
        worker_enabled=worker_enabled,
        worker_concurrency=worker_concurrency,
        worker_heartbeat_seconds=_parse_float(
            get_value("WORKER_HEARTBEAT_SECONDS"), 30.0, "WORKER_HEARTBEAT_SECONDS"
        ),
        stale_heartbeat_seconds=_parse_float(
            get_value("STALE_HEARTBEAT_SECONDS"), 120.0, "STALE_HEARTBEAT_SECONDS"
        ),
        job_timeout_seconds=_parse_float(
            get_value("JOB_TIMEOUT_SECONDS"), 600.0, "JOB_TIMEOUT_SECONDS"
        ),
        max_attempts=_parse_int(get_value("MAX_ATTEMPTS"), 3, "MAX_ATTEMPTS"),
        max_upload_mb=_parse_int(get_value("MAX_UPLOAD_MB"), 10, "MAX_UPLOAD_MB"),
        log_to_stdout=log_to_stdout,
        cloud_storage_bucket=cloud_storage_bucket,
        cloud_storage_prefix=cloud_storage_prefix,
        cloud_db_url=cloud_db_url,
        cloud_queue_url=cloud_queue_url,
        aws_region=aws_region,
        aws_endpoint_url=aws_endpoint_url,
    )
