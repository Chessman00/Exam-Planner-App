"""Benchmark: compare the three methods of both tools on synthetic campuses (SPEC: ALGORITHMS, D21).

What it does, in plain words
----------------------------
For every size (students), every seed and every method it
  1. builds a feasible dataset with core.generator.generate_dataset(size, seed),
  2. runs the Timetable Scheduler (plain, MRV + FC, GA) on it,
  3. takes the timetable made by MRV + FC (the SAME timetable for all three seating
     methods, so the seating results can be compared fairly) and runs the Seating
     solvers (plain, MRV + FC, GA) on it. If that timetable is not verified, seating
     is skipped and one row with outcome "skipped_no_timetable" is recorded.
Every run has the same time limit. Results go to <out>/results.csv, a summary table is
printed, and one PNG per metric is saved in <out>/plots/.

No streamlit is used here (hard rule 2). Plots use matplotlib's "Agg" backend, which
draws to files only, so no window is needed.

Usage:
    python experiments/benchmark.py                      # D21: 50 100 250 500, 5 seeds, 30 s
    python experiments/benchmark.py --sizes 50 --seeds 1 # quick check
"""

import argparse
import csv
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # file output only: works without a screen
import matplotlib.pyplot as plt  # noqa: E402

# Allow "python experiments/benchmark.py" from the project root: put the root on sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import scheduler_backtracking as sched_bt  # noqa: E402
from core import scheduler_ga  # noqa: E402
from core import seating_backtracking as seat_bt  # noqa: E402
from core import seating_ga  # noqa: E402
from core.generator import dataset_to_inputs, generate_dataset  # noqa: E402

METHODS = ["plain", "mrv_fc", "ga"]
FIELDS = ["tool", "size", "seed", "method", "outcome", "success", "seconds",
          "exam_days", "two_in_a_day", "t6_cost", "seat_utilisation"]


def timetable_numbers(timetable, inputs):
    """Return (exam days used, students with two exams on one day) of a timetable.

    Exam days = number of different dates (T6 first part).
    Two-in-a-day students = students who have two exams on the same date (T4 allows
    it, T6 tries to avoid it), each student counted once.
    """
    days = {entry.date for entry in timetable}
    exams_by_student_and_day = defaultdict(int)
    for entry in timetable:
        for roll_no in inputs.attendance[entry.course_code]:
            exams_by_student_and_day[(roll_no, entry.date)] += 1
    students = {roll for (roll, _), count in exams_by_student_and_day.items() if count >= 2}
    return len(days), len(students)


def make_row(tool, size, seed, method, result, seconds, inputs=None, settings=None):
    """Build one results row (a dict with the FIELDS keys) from a SolverResult."""
    success = result is not None and result.outcome == "verified"
    row = {"tool": tool, "size": size, "seed": seed, "method": method,
           "outcome": result.outcome if result is not None else "skipped_no_timetable",
           "success": int(success), "seconds": round(seconds, 3),
           "exam_days": "", "two_in_a_day": "", "t6_cost": "", "seat_utilisation": ""}
    if success and tool == "scheduler":
        days, two = timetable_numbers(result.plan, inputs)
        row["exam_days"] = days
        row["two_in_a_day"] = two
        row["t6_cost"] = round(sched_bt.timetable_cost(result.plan, inputs, settings), 2)
    if success and tool == "seating":
        row["seat_utilisation"] = result.stats.get("seat_utilisation", "")
    return row


def run_one_dataset(size, seed, time_limit):
    """Run all six solver runs (3 scheduler + 3 seating) for one (size, seed). Returns rows."""
    inputs, settings = dataset_to_inputs(generate_dataset(size, seed))
    rows = []

    scheduler_runs = {
        "plain": lambda: sched_bt.solve_plain(inputs, settings, time_limit),
        "mrv_fc": lambda: sched_bt.solve_mrv_fc(inputs, settings, time_limit),
        "ga": lambda: scheduler_ga.solve_ga(inputs, settings, time_limit, seed=seed),
    }
    timetable = None  # the MRV + FC timetable that all seating methods will use
    for method in METHODS:
        start = time.perf_counter()
        result = scheduler_runs[method]()
        seconds = time.perf_counter() - start
        rows.append(make_row("scheduler", size, seed, method, result, seconds, inputs, settings))
        print("  scheduler %-6s %-16s %6.2fs" % (method, result.outcome, seconds), flush=True)
        if method == "mrv_fc" and result.outcome == "verified":
            timetable = result.plan

    if timetable is None:
        # No verified timetable to seat: record the skip so the CSV shows why.
        for method in METHODS:
            rows.append(make_row("seating", size, seed, method, None, 0.0))
        print("  seating   skipped (MRV + FC timetable not verified)", flush=True)
        return rows

    seating_runs = {
        "plain": lambda: seat_bt.solve_plain(inputs, timetable, 1, time_limit),
        "mrv_fc": lambda: seat_bt.solve_mrv_fc(inputs, timetable, 1, time_limit),
        "ga": lambda: seating_ga.solve_ga(inputs, timetable, 1, time_limit, seed=seed),
    }
    for method in METHODS:
        start = time.perf_counter()
        result = seating_runs[method]()
        seconds = time.perf_counter() - start
        rows.append(make_row("seating", size, seed, method, result, seconds))
        print("  seating   %-6s %-16s %6.2fs" % (method, result.outcome, seconds), flush=True)
    return rows


def mean(values):
    """Mean of a list of numbers; None if the list is empty."""
    return sum(values) / len(values) if values else None


def summarise(rows):
    """Group rows by (tool, size, method) and compute the summary numbers.

    Success rate counts every run of the group; the other means use verified runs only
    (a failed run has no plan to measure). Returns a list of dicts sorted for printing.
    """
    groups = defaultdict(list)
    for row in rows:
        groups[(row["tool"], row["size"], row["method"])].append(row)
    summary = []
    for (tool, size, method), group in groups.items():
        good = [r for r in group if r["success"] == 1]
        summary.append({
            "tool": tool, "size": size, "method": method, "runs": len(group),
            "success_rate": len(good) / len(group),
            "mean_seconds": mean([r["seconds"] for r in group]),
            "mean_exam_days": mean([r["exam_days"] for r in good if r["exam_days"] != ""]),
            "mean_two_in_a_day": mean([r["two_in_a_day"] for r in good if r["two_in_a_day"] != ""]),
            "mean_seat_utilisation": mean([r["seat_utilisation"] for r in good
                                           if r["seat_utilisation"] != ""]),
        })
    order = {m: i for i, m in enumerate(METHODS)}
    summary.sort(key=lambda s: (s["tool"], s["size"], order[s["method"]]))
    return summary


def fmt(value, digits=2):
    """Format a number for the table, or '-' when there is none."""
    return "-" if value is None else ("%." + str(digits) + "f") % value


def print_summary(summary):
    """Print the summary table to the screen."""
    header = "%-10s %5s %-7s %4s %8s %9s %9s %8s %8s" % (
        "tool", "size", "method", "runs", "success", "mean_sec", "exam_days", "2-in-day", "seat_use")
    print("\n" + header)
    print("-" * len(header))
    for s in summary:
        print("%-10s %5d %-7s %4d %7.0f%% %9s %9s %8s %8s" % (
            s["tool"], s["size"], s["method"], s["runs"], 100 * s["success_rate"],
            fmt(s["mean_seconds"]), fmt(s["mean_exam_days"], 1), fmt(s["mean_two_in_a_day"], 1),
            fmt(s["mean_seat_utilisation"], 3)))


def save_plot(summary, tool, key, ylabel, title, file_path, log_scale=False, percent=False):
    """Draw one line per method (x = students) for one metric and save it as a PNG."""
    fig, ax = plt.subplots(figsize=(6, 4))
    drew = False
    for method in METHODS:
        points = [(s["size"], s[key]) for s in summary
                  if s["tool"] == tool and s["method"] == method and s[key] is not None]
        if points:
            xs, ys = zip(*sorted(points))
            ys = [100 * y for y in ys] if percent else ys
            ax.plot(xs, ys, marker="o", label=method)
            drew = True
    if drew:
        ax.legend()
    if log_scale:
        ax.set_yscale("log")
    ax.set_xlabel("students")
    ax.set_ylabel(ylabel)
    ax.set_title("%s: %s" % (tool, title))
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(file_path, dpi=120)
    plt.close(fig)


def save_all_plots(summary, plot_folder):
    """Save the five plots of the spec (one PNG each, per tool where it makes sense)."""
    plot_folder.mkdir(parents=True, exist_ok=True)
    for tool in ["scheduler", "seating"]:
        save_plot(summary, tool, "success_rate", "success rate (%)", "success rate",
                  plot_folder / (tool + "_success_rate.png"), percent=True)
        save_plot(summary, tool, "mean_seconds", "mean seconds (log scale)", "mean time",
                  plot_folder / (tool + "_mean_time.png"), log_scale=True)
    save_plot(summary, "scheduler", "mean_exam_days", "exam days used", "exam days used",
              plot_folder / "scheduler_exam_days.png")
    save_plot(summary, "scheduler", "mean_two_in_a_day", "students", "students with two exams in a day",
              plot_folder / "scheduler_two_in_a_day.png")
    save_plot(summary, "seating", "mean_seat_utilisation", "seat utilisation", "seat utilisation",
              plot_folder / "seating_seat_utilisation.png")


def main():
    """Parse the command line, run everything, write the CSV, print the table, save plots."""
    parser = argparse.ArgumentParser(description="Benchmark the three methods of both tools.")
    parser.add_argument("--sizes", type=int, nargs="+", default=[50, 100, 250, 500],
                        help="numbers of students (default 50 100 250 500)")
    parser.add_argument("--seeds", type=int, default=5, help="seeds per size, 1..N (default 5)")
    parser.add_argument("--time-limit", type=float, default=30, help="seconds per run (default 30)")
    parser.add_argument("--out", default="experiments", help="output folder (default experiments)")
    args = parser.parse_args()

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for size in args.sizes:
        for seed in range(1, args.seeds + 1):
            print("size %d, seed %d" % (size, seed), flush=True)
            rows.extend(run_one_dataset(size, seed, args.time_limit))

    with open(out / "results.csv", "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)

    summary = summarise(rows)
    print_summary(summary)
    save_all_plots(summary, out / "plots")
    print("\nWrote %s and plots in %s" % (out / "results.csv", out / "plots"))


if __name__ == "__main__":
    main()
