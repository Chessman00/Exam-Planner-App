"""Local filesystem implementation of the Storage interface.

Files live under ``<runs_dir>/outputs/<run_id>/<safe_name>``.
Every write is atomic (temp file in the same directory + ``os.replace``).
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path

from cloud.interfaces import Storage

_SAFE_SEGMENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


def sanitize_name(name: str) -> str:
    """Validate and return a safe single-segment filename (no path traversal)."""
    raw = str(name)
    if not raw or "\x00" in raw:
        raise ValueError(f"Invalid filename: {name!r}")
    if "/" in raw or "\\" in raw:
        raise ValueError(f"Filename must not contain path separators: {name!r}")
    if raw in (".", "..") or ".." in raw:
        raise ValueError(f"Invalid filename segment: {name!r}")
    if not _SAFE_SEGMENT_RE.match(raw):
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", raw).strip("._")
        if not cleaned or not _SAFE_SEGMENT_RE.match(cleaned):
            raise ValueError(f"Filename cannot be sanitized safely: {name!r}")
        return cleaned
    return raw


def sanitize_run_id(run_id: str) -> str:
    """Validate and return a safe run_id directory name."""
    safe = sanitize_name(run_id)
    if ".." in safe:
        raise ValueError(f"Invalid run_id: {run_id!r}")
    return safe


class LocalStorage(Storage):
    """Filesystem Storage implementation rooted at ``runs_dir/outputs``."""

    def __init__(self, runs_dir: Path) -> None:
        self.runs_dir = Path(runs_dir).resolve()
        self.outputs_dir = self.runs_dir / "outputs"
        self.outputs_dir.mkdir(parents=True, exist_ok=True)

    def _run_dir(self, run_id: str) -> Path:
        safe_run = sanitize_run_id(run_id)
        candidate = (self.outputs_dir / safe_run).resolve()
        candidate.relative_to(self.outputs_dir)
        return candidate

    def _file_path(self, run_id: str, name: str) -> Path:
        run_dir = self._run_dir(run_id)
        safe_file = sanitize_name(name)
        candidate = (run_dir / safe_file).resolve()
        candidate.relative_to(run_dir)
        return candidate

    def save_file(self, run_id: str, name: str, data: bytes) -> str:
        """Atomically save ``data`` to ``outputs/<run_id>/<safe_name>``."""
        target = self._file_path(run_id, name)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb", dir=target.parent, delete=False, prefix=".tmp_"
            ) as tmp_file:
                tmp_path = tmp_file.name
                tmp_file.write(data)
                tmp_file.flush()
                os.fsync(tmp_file.fileno())
            os.replace(tmp_path, target)
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise
        return target.name

    def get_file(self, run_id: str, name: str) -> bytes:
        """Read bytes for ``(run_id, name)`` or raise FileNotFoundError."""
        target = self._file_path(run_id, name)
        if not target.is_file():
            raise FileNotFoundError(f"Output file not found: {run_id}/{target.name}")
        return target.read_bytes()

    def list_files(self, run_id: str) -> list[str]:
        """Return sorted list of stored filenames for ``run_id``."""
        run_dir = self._run_dir(run_id)
        if not run_dir.is_dir():
            return []
        return sorted(
            entry.name
            for entry in run_dir.iterdir()
            if entry.is_file() and not entry.name.startswith(".tmp_")
        )

    def delete_file(self, run_id: str, name: str) -> None:
        """Delete one stored file if it exists."""
        target = self._file_path(run_id, name)
        if target.exists():
            target.unlink()

    def delete_run(self, run_id: str) -> None:
        """Remove ``outputs/<run_id>/`` and all files inside it."""
        run_dir = self._run_dir(run_id)
        if run_dir.exists():
            shutil.rmtree(run_dir)
