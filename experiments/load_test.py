"""Load test: submit 10 concurrent jobs through the local queue and plot latency.

Measures queue throughput and per-job latency (queue wait + solve time) under
concurrent submissions to the single local worker + SQLite WAL queue.

Usage:
    python experiments/load_test.py
    python experiments/load_test.py --jobs 10 --size 50 --time-limit 10
"""

from __future__ import annotations

import argparse
import csv
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cloud import jobs  # noqa: E402
from cloud.config import load_config  # noqa: E402
from cloud.interfaces import OUTCOME_SUCCESS, STATUS_DONE, STATUS_FAILED  # noqa: E402
from cloud.worker import stop_global_worker  # noqa: E402
from core import scheduler_backtracking as sched_bt  # noqa: E402
from core.generator import dataset_to_inputs, generate_dataset  # noqa: E402

FIELDS = [
    "job_index",
    "run_id",
    "tool",
    "method",
    "outcome",
    "queue_wait_seconds",
    "solve_seconds",
    "total_latency_seconds",
]


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((pct / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def save_latency_plot(rows: list[dict], summary: dict, file_path: Path) -> None:
    """Save stacked bar chart of queue wait + solve time per concurrent job."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    labels = [f"#{r['job_index']}\n{r['tool'][:4]}/{r['method']}" for r in rows]
    waits = [float(r["queue_wait_seconds"]) for r in rows]
    solves = [float(r["solve_seconds"]) for r in rows]

    fig, ax = plt.subplots(figsize=(9.5, 4.8))
    xs = list(range(len(rows)))
    ax.bar(xs, waits, label="Queue wait (s)", color="#94A3B8")
    ax.bar(xs, solves, bottom=waits, label="Solve time (s)", color="#4F46E5")
    ax.set_xticks(xs)
    ax.set_xticklabels(labels, fontsize=8)
    ax.set_ylabel("Seconds")
    ax.set_title(
        f"Load Test ({len(rows)} Concurrent Jobs) — "
        f"Throughput: {summary['throughput_jobs_per_sec']:.2f} jobs/s | "
        f"Mean Latency: {summary['mean_latency_s']:.2f}s"
    )
    ax.legend()
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(file_path, dpi=120)
    plt.close(fig)


def run_load_test(
    n_jobs: int = 10,
    size: int = 50,
    seed: int = 42,
    time_limit: float = 10.0,
    out_dir: Path | str = "experiments",
) -> tuple[list[dict], dict]:
    """Submit ``n_jobs`` concurrently, wait for completion, save CSV and plot."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    inputs, settings = dataset_to_inputs(generate_dataset(size, seed))
    base_tt = sched_bt.solve_mrv_fc(inputs, settings, time_limit_seconds=min(10.0, time_limit))
    if base_tt.plan is None:
        raise RuntimeError("Base timetable for load test did not verify.")

    specs = []
    methods = ["plain", "mrv_fc", "ga"]
    for idx in range(n_jobs):
        tool = "timetable" if idx % 2 == 0 else "seating"
        method = methods[idx % len(methods)]
        specs.append((idx + 1, tool, method))

    rows: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="sep_load_", ignore_cleanup_errors=True) as tmp_dir:
        tmp = Path(tmp_dir)
        stop_global_worker()
        jobs.reset_services_for_tests()
        cfg = load_config(
            env={
                "MODE": "local",
                "TIMEZONE": "Asia/Karachi",
                "DB_PATH": str(tmp / "load.db"),
                "RUNS_DIR": str(tmp / "runs"),
                "LOG_DIR": str(tmp / "logs"),
                "WORKER_ENABLED": "true",
                "WORKER_HEARTBEAT_SECONDS": "5.0",
                "STALE_HEARTBEAT_SECONDS": "120",
                "JOB_TIMEOUT_SECONDS": "120",
                "MAX_ATTEMPTS": "3",
            },
            env_file=tmp / "missing.env",
        )
        services = jobs.ensure_local_services(config=cfg, start_worker=True)
        try:
            barrier = threading.Barrier(n_jobs)
            t0 = time.perf_counter()

            def _submit(spec: tuple[int, str, str]) -> tuple[int, str, str, str]:
                j_idx, tool, method = spec
                barrier.wait(timeout=10.0)
                if tool == "timetable":
                    run_id = jobs.submit_timetable_job(
                        inputs,
                        settings,
                        method=method,
                        time_limit_seconds=time_limit,
                        seed=seed + j_idx,
                        services=services,
                    )
                else:
                    run_id = jobs.submit_seating_job(
                        inputs,
                        base_tt.plan,
                        gap=1,
                        max_courses_per_room=2,
                        method=method,
                        time_limit_seconds=time_limit,
                        seed=seed + j_idx,
                        services=services,
                    )
                return j_idx, run_id, tool, method

            with ThreadPoolExecutor(max_workers=n_jobs) as pool:
                submitted = list(pool.map(_submit, specs))

            pending = {run_id: (j_idx, tool, method) for j_idx, run_id, tool, method in submitted}
            deadline = time.monotonic() + max(60.0, n_jobs * time_limit)
            completed: dict[str, dict] = {}
            while pending and time.monotonic() < deadline:
                for run_id in list(pending):
                    job = jobs.get_job(run_id, services=services)
                    if job and job["status"] in (STATUS_DONE, STATUS_FAILED):
                        completed[run_id] = job
                        pending.pop(run_id)
                if pending:
                    time.sleep(0.05)

            total_wall = time.perf_counter() - t0
            if pending:
                raise TimeoutError(f"Load test timed out waiting for {len(pending)} job(s)")

            for j_idx, run_id, tool, method in sorted(submitted, key=lambda x: x[0]):
                job = completed[run_id]
                created = _parse_iso(job.get("created_at"))
                started = _parse_iso(job.get("started_at"))
                finished = _parse_iso(job.get("finished_at"))
                q_wait = (
                    max(0.0, (started - created).total_seconds())
                    if (created and started)
                    else 0.0
                )
                solve_s = float(job.get("duration_seconds") or 0.0)
                total_lat = (
                    max(0.0, (finished - created).total_seconds())
                    if (created and finished)
                    else (q_wait + solve_s)
                )
                rows.append(
                    {
                        "job_index": j_idx,
                        "run_id": run_id,
                        "tool": tool,
                        "method": method,
                        "outcome": job["outcome"],
                        "queue_wait_seconds": round(q_wait, 4),
                        "solve_seconds": round(solve_s, 4),
                        "total_latency_seconds": round(total_lat, 4),
                    }
                )
        finally:
            stop_global_worker()
            jobs.reset_services_for_tests()

    latencies = [float(r["total_latency_seconds"]) for r in rows]
    waits = [float(r["queue_wait_seconds"]) for r in rows]
    solves = [float(r["solve_seconds"]) for r in rows]
    successes = sum(1 for r in rows if r["outcome"] == OUTCOME_SUCCESS)
    summary = {
        "jobs": len(rows),
        "successes": successes,
        "total_wall_seconds": round(total_wall, 3),
        "throughput_jobs_per_sec": round(len(rows) / total_wall, 3) if total_wall > 0 else 0.0,
        "mean_queue_wait_s": round(sum(waits) / len(waits), 3) if waits else 0.0,
        "mean_solve_s": round(sum(solves) / len(solves), 3) if solves else 0.0,
        "mean_latency_s": round(sum(latencies) / len(latencies), 3) if latencies else 0.0,
        "p95_latency_s": round(_percentile(latencies, 95.0), 3),
    }

    csv_path = out / "load_test_results.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    plot_path = out / "plots" / "load_test_latency.png"
    save_latency_plot(rows, summary, plot_path)
    return rows, summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Submit concurrent jobs to test local queue load.")
    parser.add_argument("--jobs", type=int, default=10, help="concurrent jobs to submit (default: 10)")
    parser.add_argument("--size", type=int, default=50, help="synthetic student count (default: 50)")
    parser.add_argument("--seed", type=int, default=42, help="base random seed (default: 42)")
    parser.add_argument("--time-limit", type=float, default=10.0, help="seconds per job (default: 10)")
    parser.add_argument("--out", default="experiments", help="output folder (default: experiments)")
    args = parser.parse_args()

    rows, summary = run_load_test(
        n_jobs=args.jobs,
        size=args.size,
        seed=args.seed,
        time_limit=args.time_limit,
        out_dir=args.out,
    )
    print("\nLoad test jobs:")
    for r in rows:
        print(
            f"  #{r['job_index']:>2} {r['tool']:<9} {r['method']:<6} {r['outcome']:<10} "
            f"wait={r['queue_wait_seconds']:.3f}s solve={r['solve_seconds']:.3f}s "
            f"total={r['total_latency_seconds']:.3f}s"
        )
    print("\nSummary:")
    for k, v in summary.items():
        print(f"  {k}: {v}")


if __name__ == "__main__":
    main()
