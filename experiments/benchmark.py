"""Benchmark: compare the three methods of both tools through the local queue.

What it measures (SPEC: experiments/benchmark.py)
-------------------------------------------------
For each student count (50, 100, 250, 500; courses scale ~1 per 10 students; rooms
scale to fit via core.generator.generate_dataset), each seed, and each method
(plain, mrv_fc, ga):
  1. Submits a queued Timetable Scheduler job via cloud/jobs.py on an isolated
     local database/storage/worker and measures queue wait vs solve time.
  2. Uses the verified MRV + FC timetable for that dataset across all three
     Seating Arrangement methods so seating metrics compare fairly.
  3. Records outcome, queue wait, solve time, exam days used, students with 2 exams
     on one day, distinct rooms used, and seat utilisation (D21) into results.csv
     and the isolated SQLite benchmark_results table.
  4. Saves PNG plots in <out>/plots/ using matplotlib's headless Agg backend.

Usage:
    python experiments/benchmark.py                      # 50 100 250 500, 5 seeds, 30 s
    python experiments/benchmark.py --sizes 50 --seeds 1 # quick check
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import tempfile
import time
from collections import defaultdict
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
from core.models import TimetableEntry  # noqa: E402

METHODS = ["plain", "mrv_fc", "ga"]
FIELDS = [
    "tool",
    "size",
    "seed",
    "method",
    "outcome",
    "success",
    "seconds",
    "queue_wait_seconds",
    "solve_seconds",
    "exam_days",
    "two_in_a_day",
    "t5_cost",
    "rooms_used",
    "seat_utilisation",
]


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def timetable_numbers(timetable: list[TimetableEntry], inputs) -> tuple[int, int]:
    """Return (exam days used, students with >=2 exams on a single date)."""
    days = {entry.date for entry in timetable}
    exams_by_student_day: dict[tuple[str, object], int] = defaultdict(int)
    for entry in timetable:
        for roll_no in inputs.attendance[entry.course_code]:
            exams_by_student_day[(roll_no, entry.date)] += 1
    two_in_day = {roll for (roll, _), count in exams_by_student_day.items() if count >= 2}
    return len(days), len(two_in_day)


def seating_numbers(plan_dicts: list[dict], inputs) -> tuple[int, float]:
    """Return (distinct rooms used, D21 seat utilisation over used (session, room) pairs)."""
    distinct_rooms = {(item["building_id"], item["room_id"]) for item in plan_dicts}
    room_lookup = {(r.building_id, r.room_id): r for r in inputs.rooms}
    blocked_counts: dict[tuple[str, str], int] = defaultdict(int)
    for seat in inputs.blocked:
        blocked_counts[(seat.building_id, seat.room_id)] += 1

    used_session_rooms = {
        (item["date"], item["start"], item["building_id"], item["room_id"])
        for item in plan_dicts
    }
    usable_pool = 0
    for _, _, b_id, r_id in used_session_rooms:
        room = room_lookup.get((b_id, r_id))
        if room is not None:
            usable_pool += max(0, room.rows * room.columns - blocked_counts[(b_id, r_id)])
    utilisation = (len(plan_dicts) / usable_pool) if usable_pool > 0 else 0.0
    return len(distinct_rooms), round(utilisation, 4)


def _wait_for_job(run_id: str, services: dict, timeout: float) -> dict:
    deadline = time.monotonic() + max(10.0, timeout + 20.0)
    while time.monotonic() < deadline:
        job = jobs.get_job(run_id, services=services)
        if job and job["status"] in (STATUS_DONE, STATUS_FAILED):
            return job
        time.sleep(0.05)
    raise TimeoutError(f"Benchmark job {run_id} did not finish within {timeout + 20.0:.1f}s")


def _queue_wait_and_solve(job: dict) -> tuple[float, float]:
    created = _parse_iso(job.get("created_at"))
    started = _parse_iso(job.get("started_at"))
    finished = _parse_iso(job.get("finished_at"))
    queue_wait = max(0.0, (started - created).total_seconds()) if (created and started) else 0.0
    solve_sec = float(job.get("duration_seconds") or 0.0)
    if solve_sec == 0.0 and started and finished:
        solve_sec = max(0.0, (finished - started).total_seconds())
    return queue_wait, solve_sec


def _load_plan_snapshot(run_id: str, services: dict) -> dict | None:
    try:
        raw = services["storage"].get_file(run_id, "plan.json")
        return json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        return None


def make_row(
    tool: str,
    size: int,
    seed: int,
    method: str,
    outcome: str,
    queue_wait: float,
    solve_seconds: float,
    snapshot: dict | None = None,
    inputs=None,
    settings=None,
) -> dict:
    """Build one CSV/summary row from a completed queued job (or skipped placeholder)."""
    success = outcome == OUTCOME_SUCCESS and snapshot is not None
    total_seconds = queue_wait + solve_seconds
    row = {
        "tool": tool,
        "size": size,
        "seed": seed,
        "method": method,
        "outcome": outcome,
        "success": int(success),
        "seconds": round(total_seconds, 3),
        "queue_wait_seconds": round(queue_wait, 4),
        "solve_seconds": round(solve_seconds, 4),
        "exam_days": "",
        "two_in_a_day": "",
        "t5_cost": "",
        "rooms_used": "",
        "seat_utilisation": "",
    }
    if success and tool == "scheduler":
        timetable = jobs.deserialize_timetable(snapshot["plan"])
        days, two = timetable_numbers(timetable, inputs)
        row["exam_days"] = days
        row["two_in_a_day"] = two
        row["t5_cost"] = round(sched_bt.timetable_cost(timetable, inputs, settings), 2)
    if success and tool == "seating":
        rooms_used, util = seating_numbers(snapshot["plan"], inputs)
        row["rooms_used"] = rooms_used
        row["seat_utilisation"] = util
    return row


def run_one_dataset(size: int, seed: int, time_limit: float, services: dict) -> list[dict]:
    """Run 3 scheduler + 3 seating queued jobs for one (size, seed)."""
    inputs, settings = dataset_to_inputs(generate_dataset(size, seed))
    rows: list[dict] = []
    timetable: list[TimetableEntry] | None = None

    for method in METHODS:
        run_id = jobs.submit_timetable_job(
            inputs,
            settings,
            method=method,
            time_limit_seconds=time_limit,
            seed=seed,
            services=services,
        )
        job = _wait_for_job(run_id, services, time_limit)
        q_wait, solve_s = _queue_wait_and_solve(job)
        snap = _load_plan_snapshot(run_id, services) if job["outcome"] == OUTCOME_SUCCESS else None
        row = make_row(
            "scheduler", size, seed, method, job["outcome"], q_wait, solve_s, snap, inputs, settings
        )
        rows.append(row)
        services["database"].save_benchmark_result(
            {"tool": "scheduler", "size_students": size, **row}
        )
        print(
            f"  scheduler {method:<6} {job['outcome']:<14} wait={q_wait:.3f}s solve={solve_s:.3f}s",
            flush=True,
        )
        if method == "mrv_fc" and snap is not None:
            timetable = jobs.deserialize_timetable(snap["plan"])

    if timetable is None:
        for method in METHODS:
            rows.append(make_row("seating", size, seed, method, "skipped_no_timetable", 0.0, 0.0))
        print("  seating   skipped (MRV + FC timetable not verified)", flush=True)
        return rows

    for method in METHODS:
        run_id = jobs.submit_seating_job(
            inputs,
            timetable,
            gap=1,
            max_courses_per_room=2,
            method=method,
            time_limit_seconds=time_limit,
            seed=seed,
            services=services,
        )
        job = _wait_for_job(run_id, services, time_limit)
        q_wait, solve_s = _queue_wait_and_solve(job)
        snap = _load_plan_snapshot(run_id, services) if job["outcome"] == OUTCOME_SUCCESS else None
        row = make_row(
            "seating", size, seed, method, job["outcome"], q_wait, solve_s, snap, inputs, settings
        )
        rows.append(row)
        services["database"].save_benchmark_result(
            {"tool": "seating", "size_students": size, **row}
        )
        print(
            f"  seating   {method:<6} {job['outcome']:<14} wait={q_wait:.3f}s solve={solve_s:.3f}s",
            flush=True,
        )
    return rows


def mean(values: list[float]) -> float | None:
    return (sum(values) / len(values)) if values else None


def summarise(rows: list[dict]) -> list[dict]:
    """Group rows by (tool, size, method) and compute averages."""
    groups: dict[tuple[str, int, str], list[dict]] = defaultdict(list)
    for row in rows:
        groups[(row["tool"], int(row["size"]), row["method"])].append(row)
    summary = []
    for (tool, size, method), group in groups.items():
        good = [r for r in group if r["success"] == 1]
        summary.append(
            {
                "tool": tool,
                "size": size,
                "method": method,
                "runs": len(group),
                "success_rate": len(good) / len(group),
                "mean_seconds": mean([float(r["seconds"]) for r in group]),
                "mean_queue_wait": mean([float(r["queue_wait_seconds"]) for r in group]),
                "mean_solve_seconds": mean([float(r["solve_seconds"]) for r in group]),
                "mean_exam_days": mean([float(r["exam_days"]) for r in good if r["exam_days"] != ""]),
                "mean_two_in_a_day": mean(
                    [float(r["two_in_a_day"]) for r in good if r["two_in_a_day"] != ""]
                ),
                "mean_rooms_used": mean([float(r["rooms_used"]) for r in good if r["rooms_used"] != ""]),
                "mean_seat_utilisation": mean(
                    [float(r["seat_utilisation"]) for r in good if r["seat_utilisation"] != ""]
                ),
            }
        )
    order = {m: i for i, m in enumerate(METHODS)}
    summary.sort(key=lambda s: (s["tool"], s["size"], order[s["method"]]))
    return summary


def fmt(value: float | None, digits: int = 2) -> str:
    return "-" if value is None else f"{value:.{digits}f}"


def print_summary(summary: list[dict]) -> None:
    """Print the benchmark summary table."""
    header = (
        f"{'tool':<10} {'size':>5} {'method':<7} {'runs':>4} {'success':>8} "
        f"{'wait_s':>7} {'solve_s':>8} {'days':>6} {'2-in-day':>8} {'rooms':>6} {'seat_use':>8}"
    )
    print("\n" + header)
    print("-" * len(header))
    for s in summary:
        print(
            f"{s['tool']:<10} {s['size']:>5d} {s['method']:<7} {s['runs']:>4d} "
            f"{100 * s['success_rate']:>7.0f}% {fmt(s['mean_queue_wait'], 3):>7} "
            f"{fmt(s['mean_solve_seconds'], 3):>8} {fmt(s['mean_exam_days'], 1):>6} "
            f"{fmt(s['mean_two_in_a_day'], 1):>8} {fmt(s['mean_rooms_used'], 1):>6} "
            f"{fmt(s['mean_seat_utilisation'], 3):>8}"
        )


def save_plot(
    summary: list[dict],
    tool: str,
    key: str,
    ylabel: str,
    title: str,
    file_path: Path,
    log_scale: bool = False,
    percent: bool = False,
) -> None:
    """Save one line chart per method across student sizes."""
    fig, ax = plt.subplots(figsize=(6.5, 4.2))
    drew = False
    for method in METHODS:
        points = [
            (s["size"], s[key])
            for s in summary
            if s["tool"] == tool and s["method"] == method and s[key] is not None
        ]
        if points:
            xs, ys = zip(*sorted(points))
            ys_plot = [100 * y for y in ys] if percent else list(ys)
            ax.plot(xs, ys_plot, marker="o", label=method)
            drew = True
    if drew:
        ax.legend()
    if log_scale and drew:
        ax.set_yscale("log")
    ax.set_xlabel("Students")
    ax.set_ylabel(ylabel)
    ax.set_title(f"{tool.title()}: {title}")
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(file_path, dpi=120)
    plt.close(fig)


def save_queue_wait_vs_solve_plot(summary: list[dict], file_path: Path) -> None:
    """Plot mean queue wait vs solve time grouped by (tool, size)."""
    labels: list[str] = []
    waits: list[float] = []
    solves: list[float] = []
    by_group: dict[tuple[str, int], list[dict]] = defaultdict(list)
    for row in summary:
        by_group[(row["tool"], row["size"])].append(row)
    for (tool, size), items in sorted(by_group.items()):
        labels.append(f"{tool[:5]}\n{size}")
        waits.append(mean([i["mean_queue_wait"] or 0.0 for i in items]) or 0.0)
        solves.append(mean([i["mean_solve_seconds"] or 0.0 for i in items]) or 0.0)

    fig, ax = plt.subplots(figsize=(8, 4.5))
    xs = list(range(len(labels)))
    ax.bar(xs, waits, label="Queue wait (s)", color="#94A3B8")
    ax.bar(xs, solves, bottom=waits, label="Solve time (s)", color="#4F46E5")
    ax.set_xticks(xs)
    ax.set_xticklabels(labels)
    ax.set_ylabel("Seconds")
    ax.set_title("Queue Wait vs Solve Time by Tool and Size")
    ax.legend()
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(file_path, dpi=120)
    plt.close(fig)


def save_all_plots(summary: list[dict], plot_folder: Path) -> None:
    """Save all benchmark PNG charts."""
    plot_folder.mkdir(parents=True, exist_ok=True)
    for tool in ["scheduler", "seating"]:
        save_plot(
            summary,
            tool,
            "success_rate",
            "Success rate (%)",
            "Success Rate",
            plot_folder / f"{tool}_success_rate.png",
            percent=True,
        )
        save_plot(
            summary,
            tool,
            "mean_solve_seconds",
            "Mean solve seconds (log scale)",
            "Mean Solve Time",
            plot_folder / f"{tool}_mean_time.png",
            log_scale=True,
        )
    save_plot(
        summary,
        "scheduler",
        "mean_exam_days",
        "Exam days used",
        "Exam Days Used",
        plot_folder / "scheduler_exam_days.png",
    )
    save_plot(
        summary,
        "scheduler",
        "mean_two_in_a_day",
        "Students",
        "Students with Two Exams in a Day",
        plot_folder / "scheduler_two_in_a_day.png",
    )
    save_plot(
        summary,
        "seating",
        "mean_rooms_used",
        "Distinct rooms used",
        "Rooms Used",
        plot_folder / "seating_rooms_used.png",
    )
    save_plot(
        summary,
        "seating",
        "mean_seat_utilisation",
        "Seat utilisation",
        "Seat Utilisation",
        plot_folder / "seating_seat_utilisation.png",
    )
    save_queue_wait_vs_solve_plot(summary, plot_folder / "queue_wait_vs_solve_time.png")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark all three methods of both tools.")
    parser.add_argument(
        "--sizes",
        type=int,
        nargs="+",
        default=[50, 100, 250, 500],
        help="numbers of students (default: 50 100 250 500)",
    )
    parser.add_argument("--seeds", type=int, default=5, help="seeds per size, 1..N (default: 5)")
    parser.add_argument("--time-limit", type=float, default=30, help="seconds per run (default: 30)")
    parser.add_argument("--out", default="experiments", help="output folder (default: experiments)")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows: list[dict] = []

    with tempfile.TemporaryDirectory(prefix="sep_bench_", ignore_cleanup_errors=True) as tmp_dir:
        tmp = Path(tmp_dir)
        stop_global_worker()
        jobs.reset_services_for_tests()
        cfg = load_config(
            env={
                "MODE": "local",
                "TIMEZONE": "Asia/Karachi",
                "DB_PATH": str(tmp / "bench.db"),
                "RUNS_DIR": str(tmp / "runs"),
                "LOG_DIR": str(tmp / "logs"),
                "WORKER_ENABLED": "true",
                "WORKER_HEARTBEAT_SECONDS": "5.0",
                "STALE_HEARTBEAT_SECONDS": "120",
                "JOB_TIMEOUT_SECONDS": str(max(60, int(args.time_limit) + 30)),
                "MAX_ATTEMPTS": "3",
            },
            env_file=tmp / "missing.env",
        )
        services = jobs.ensure_local_services(config=cfg, start_worker=True)
        try:
            for size in args.sizes:
                for seed in range(1, args.seeds + 1):
                    print(f"size {size}, seed {seed}", flush=True)
                    rows.extend(run_one_dataset(size, seed, args.time_limit, services))
        finally:
            stop_global_worker()
            jobs.reset_services_for_tests()

    csv_path = out / "results.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    summary = summarise(rows)
    print_summary(summary)
    save_all_plots(summary, out / "plots")
    print(f"\nWrote {csv_path} and plots in {out / 'plots'}")


if __name__ == "__main__":
    main()
