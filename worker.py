"""Standalone background worker entrypoint for ECS / EC2 / Docker containers.

Runs the Smart Exam Planner worker loop decoupled from the web server so web
containers can set ``WORKER_ENABLED=false`` while dedicated worker containers
scale solver throughput independently via ``WORKER_CONCURRENCY``.

Usage:
    python worker.py
"""

from __future__ import annotations

import dataclasses
import json
import signal
import sys
import threading
from datetime import datetime, timezone
from typing import Any, Optional

from cloud.config import AppConfig, load_config
from cloud.jobs import ensure_services, reset_services_for_tests
from cloud.worker import get_worker_health, stop_global_worker


def _emit(event: str, **fields: Any) -> None:
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event": event,
        **fields,
    }
    sys.stdout.write(json.dumps(record, sort_keys=True) + "\n")
    sys.stdout.flush()


def run_worker_process(
    config: Optional[AppConfig] = None,
    stop_event: Optional[threading.Event] = None,
    install_signals: bool = True,
) -> int:
    """Initialize services with workers started and block until SIGINT/SIGTERM."""
    cfg = config if config is not None else load_config()
    if not cfg.worker_enabled:
        cfg = dataclasses.replace(cfg, worker_enabled=True)

    shutdown = stop_event if stop_event is not None else threading.Event()

    def _handle_signal(signum: int, _frame: Any) -> None:
        _emit("worker_signal_received", signal=int(signum))
        shutdown.set()

    prev_sigint = None
    prev_sigterm = None
    if install_signals and threading.current_thread() is threading.main_thread():
        prev_sigint = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, _handle_signal)
        if hasattr(signal, "SIGTERM"):
            prev_sigterm = signal.getsignal(signal.SIGTERM)
            signal.signal(signal.SIGTERM, _handle_signal)

    services: Optional[dict[str, Any]] = None
    exit_code = 0
    try:
        services = ensure_services(config=cfg, start_worker=True)
        health = get_worker_health()
        _emit(
            "worker_started",
            mode=cfg.mode,
            worker_concurrency=cfg.worker_concurrency,
            healthy=bool(health.get("healthy")),
            worker_id=health.get("worker_id"),
        )
        while not shutdown.is_set():
            if not get_worker_health().get("healthy"):
                _emit("worker_unhealthy_exit", mode=cfg.mode)
                exit_code = 1
                break
            shutdown.wait(1.0)
    finally:
        stop_global_worker(timeout=10.0)
        if services is not None:
            db = services.get("database")
            if db is not None and hasattr(db, "close"):
                try:
                    db.close()
                except Exception:
                    pass
        reset_services_for_tests()
        if install_signals and threading.current_thread() is threading.main_thread():
            if prev_sigint is not None:
                signal.signal(signal.SIGINT, prev_sigint)
            if prev_sigterm is not None and hasattr(signal, "SIGTERM"):
                signal.signal(signal.SIGTERM, prev_sigterm)
        _emit("worker_stopped", mode=cfg.mode, exit_code=exit_code)

    return exit_code


def main() -> int:
    """CLI entrypoint for standalone worker containers."""
    return run_worker_process()


if __name__ == "__main__":
    sys.exit(main())
