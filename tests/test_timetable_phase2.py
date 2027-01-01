"""Phase 2 tests for Timetable core (SPEC: T1-T6, VT1-VT5, timetable Excel/CSV, randomised)."""

import csv
import io
import time as clock
from datetime import date, time

import pytest
from openpyxl import load_workbook

from conftest import D1, D2, D3, S0, S2, build_inputs, build_settings, make_entry
from core.clash import apply_choice, find_clashes, timetable_readiness
from core.excel_export import timetable_csv, timetable_xlsx
from core.generator import dataset_to_inputs, generate_dataset, load_sample_data
from core.models import (
    Building,
    Course,
    ExamInputs,
    Room,
    Student,
    TimetableEntry,
    TimetableSettings,
    timetable_to_dicts,
    to_raw_inputs,
)
from core.scheduler_backtracking import solve_mrv_fc, solve_plain, timetable_cost
from core.scheduler_ga import solve_ga
from core.seating_backtracking import solve_mrv_fc as seat_mrv_fc
from core.sessions import parse_time, time_to_minutes
from core.validate_input import validate_timetable_csv, validate_timetable_upload
from core.verifier import verify_timetable


# ---------------------------------------------------------------------------
# T1: whole-minute time rejection
# ---------------------------------------------------------------------------


def test_sessions_reject_non_whole_minute_times():
    with pytest.raises(ValueError):
        parse_time("09:30:15")
    with pytest.raises(ValueError):
        parse_time("09:30.5")
    with pytest.raises(ValueError):
        time_to_minutes(time(9, 30, 1))


# ---------------------------------------------------------------------------
# VT1-VT5 check IDs
# ---------------------------------------------------------------------------


def test_verifier_vt1_through_vt5_check_ids():
    inputs = build_inputs()
    settings = build_settings()
    raw = to_raw_inputs(inputs, settings)
    plan = solve_mrv_fc(inputs, settings, time_limit_seconds=10).plan
    cost = timetable_cost(plan, inputs, settings)
    base_dicts = timetable_to_dicts(plan)

    # Valid plan + exact reported cost -> zero violations
    assert verify_timetable(raw, base_dicts, reported_cost=cost) == []

    # VT1: bad start time off session grid
    vt1 = [dict(r) for r in base_dicts]
    vt1[0]["start"] = "09:15"
    vt1[0]["end"] = "11:15"
    assert "VT1" in {v["check_id"] for v in verify_timetable(raw, vt1)}

    # VT2: date outside chosen dates
    vt2 = [dict(r) for r in base_dicts]
    vt2[0]["date"] = "2026-02-01"
    assert "VT2" in {v["check_id"] for v in verify_timetable(raw, vt2)}

    # VT3: student with consecutive sessions
    vt3 = [dict(r) for r in base_dicts]
    for r in vt3:
        if r["course_code"] == "C1":
            r.update(date="2026-01-12", start="09:00", end="11:00")
        elif r["course_code"] == "C2":
            r.update(date="2026-01-12", start="11:30", end="13:30")
    assert "VT3" in {v["check_id"] for v in verify_timetable(raw, vt3)}

    # VT4: session exceeds campus seats
    vt4_inputs = build_inputs()
    vt4_inputs.rooms = [Room("B2", "R001", 0, 3, 3)]
    vt4_inputs.blocked = []
    vt4_raw = to_raw_inputs(vt4_inputs, settings)
    vt4 = [dict(r) for r in base_dicts]
    for r in vt4:
        if r["course_code"] in ("C1", "C2"):
            r.update(date="2026-01-12", start="09:00", end="11:00")
    assert "VT4" in {v["check_id"] for v in verify_timetable(vt4_raw, vt4)}

    # VT5: mismatched reported soft cost
    vt5_violations = verify_timetable(raw, base_dicts, reported_cost=cost + 5.0)
    assert [v["check_id"] for v in vt5_violations] == ["VT5"]


# ---------------------------------------------------------------------------
# T4: MRV seating check before release & settings gap / max_courses_per_room
# ---------------------------------------------------------------------------


def _unseatable_pair_inputs():
    """Two courses (C1=2 students, C2=1 student) with disjoint students, 1 accessible
    room R1 (2 rows x 2 cols, gap=1 -> only 1 occupied row -> max 1 course per room!).
    Total usable seats = 2? No, 3 students > 2 seats. Make R1 2 rows x 4 cols:
    gap=1 -> 1 occupied row -> 4 seats >= 3 total students, and max_courses_per_room=2
    passes sum checks, YET 1 occupied row can only hold 1 course (S3), so C1+C2 cannot
    share a session!"""
    buildings = [Building("B1", "Main", 1, True, True)]
    rooms = [Room("B1", "R1", 0, 2, 4)]
    courses = [Course("C1", 60), Course("C2", 60)]
    students = [
        Student("001", "A", False),
        Student("002", "B", False),
        Student("003", "C", False),
    ]
    attendance = {"C1": ["001", "002"], "C2": ["003"]}
    inputs = ExamInputs(buildings, rooms, [], courses, students, attendance)
    return inputs


def test_t4_mrv_seating_blocks_unseatable_single_session():
    inputs = _unseatable_pair_inputs()
    # Only 1 slot: C1 and C2 are forced into the same session -> sum checks pass
    # (3 <= 4 seats, 2 <= 2 courses), but MRV seating proves infeasible!
    one_slot = TimetableSettings([D1], time(9, 0), time(10, 0), 15, gap=1, max_courses_per_room=2)
    assert solve_plain(inputs, one_slot, time_limit_seconds=5).outcome == "proven_infeasible"
    assert solve_mrv_fc(inputs, one_slot, time_limit_seconds=5).outcome == "proven_infeasible"
    assert solve_ga(inputs, one_slot, time_limit_seconds=2).outcome == "search_limit"

    # With 2 slots on D1, plain/MRV/GA find a seatable split and verify cleanly.
    two_slots = TimetableSettings([D1], time(9, 0), time(12, 0), 15, gap=1, max_courses_per_room=2)
    for solver in (solve_plain, solve_mrv_fc, solve_ga):
        res = solver(inputs, two_slots, time_limit_seconds=5)
        assert res.outcome == "verified"
        assert seat_mrv_fc(inputs, res.plan, gap=1, max_courses_per_room=2).outcome == "verified"


def test_scheduler_respects_custom_gap_and_max_courses():
    inputs = build_inputs()
    # gap=2 on R101(3x4)->4, R201(5x3)->6, R001(3x3)->3 => 13 seats total
    settings = TimetableSettings([D1, D2, D3], time(9, 0), time(21, 0), 30, gap=2, max_courses_per_room=1)
    res = solve_mrv_fc(inputs, settings, time_limit_seconds=10)
    assert res.outcome == "verified"
    assert seat_mrv_fc(inputs, res.plan, gap=2, max_courses_per_room=1).outcome == "verified"


# ---------------------------------------------------------------------------
# Determinism & sample data end-to-end
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("method", ["plain", "mrv_fc", "ga"])
def test_sample_data_scheduler_passes_seating_s1(method):
    inputs, settings = load_sample_data()
    solver = {"plain": solve_plain, "mrv_fc": solve_mrv_fc, "ga": solve_ga}[method]
    tt_res = solver(inputs, settings, time_limit_seconds=15)
    assert tt_res.outcome == "verified", tt_res.violations
    seat_res = seat_mrv_fc(inputs, tt_res.plan, gap=settings.gap, max_courses_per_room=settings.max_courses_per_room)
    assert seat_res.outcome == "verified", seat_res.violations


@pytest.mark.parametrize("method", ["plain", "mrv_fc", "ga"])
def test_scheduler_deterministic_output(method):
    inputs, settings = load_sample_data()
    if method == "ga":
        r1 = solve_ga(inputs, settings, time_limit_seconds=10, seed=17)
        r2 = solve_ga(inputs, settings, time_limit_seconds=10, seed=17)
    elif method == "plain":
        r1 = solve_plain(inputs, settings, time_limit_seconds=10)
        r2 = solve_plain(inputs, settings, time_limit_seconds=10)
    else:
        r1 = solve_mrv_fc(inputs, settings, time_limit_seconds=10)
        r2 = solve_mrv_fc(inputs, settings, time_limit_seconds=10)
    assert r1.outcome == r2.outcome == "verified"
    assert timetable_to_dicts(r1.plan) == timetable_to_dicts(r2.plan)


# ---------------------------------------------------------------------------
# Clash handling & past-date readiness warning
# ---------------------------------------------------------------------------


def test_readiness_warns_on_past_dates():
    inputs = build_inputs()
    past = TimetableSettings([date(2020, 1, 10), date(2020, 1, 11)], time(9, 0), time(18, 0), 30)
    msgs = timetable_readiness(inputs, past)
    assert any(m["level"] == "warning" and "past" in m["message"].lower() for m in msgs)


def test_clash_pick_or_skip_and_recheck():
    inputs = build_inputs()
    settings = build_settings()
    bad = [
        make_entry("C1", D1, 0, S0, 120, 5),
        make_entry("C2", D1, 2, S2, 120, 4),
        make_entry("C3", D2, 0, S0, 90, 4),
        make_entry("C4", D1, 4, time(19, 0), 60, 4),  # 3rd exam for 001 on D1
        make_entry("C5", D3, 0, S0, 60, 2),
    ]
    clashes = find_clashes(inputs, settings, bad)
    c4_clash = [c for c in clashes if c["course_code"] == "C4"][0]
    assert c4_clash["valid_slots"]
    fixed_tt, skipped = apply_choice(inputs, settings, bad, [], "C4", c4_clash["valid_slots"][0])
    assert find_clashes(inputs, settings, fixed_tt, skipped) == []
    skipped_tt, skipped2 = apply_choice(inputs, settings, bad, [], "C4", "skip")
    assert find_clashes(inputs, settings, skipped_tt, skipped2) == []


# ---------------------------------------------------------------------------
# timetable.csv & Excel formula-injection guard
# ---------------------------------------------------------------------------


def test_timetable_csv_reuploads_cleanly_to_seating():
    inputs = build_inputs()
    settings = build_settings()
    plan = solve_mrv_fc(inputs, settings, time_limit_seconds=10).plan
    raw_csv = timetable_csv(plan)
    rows = list(csv.reader(io.StringIO(raw_csv.decode("utf-8"))))
    assert rows[0] == ["course_code", "date", "start_time"]
    assert len(rows) == len(plan) + 1

    # Re-upload via validate_timetable_upload and validate_timetable_csv
    entries, errs = validate_timetable_upload(io.BytesIO(raw_csv), "timetable.csv", [c.course_code for c in inputs.courses])
    assert errs == []
    assert len(entries) == len(plan)

    entries2, errs2, _notices = validate_timetable_csv(io.BytesIO(raw_csv), inputs.courses)
    assert errs2 == []
    assert len(entries2) == len(plan)


def test_timetable_xlsx_formula_injection_stored_as_string():
    entries = [
        TimetableEntry("=CMD()", D1, 0, S0, time(10, 0), 5),
        TimetableEntry("+SUM(1,2)", D1, 2, S2, time(15, 0), 4),
        TimetableEntry("-1+1", D2, 0, S0, time(10, 0), 3),
        TimetableEntry("@RISK", D2, 2, S2, time(15, 0), 2),
    ]
    data = timetable_xlsx(entries)
    wb = load_workbook(io.BytesIO(data))
    found = {}
    for sheet in wb.worksheets:
        for row in sheet.iter_rows(min_row=2):
            val = row[3].value
            if isinstance(val, str) and val.startswith(("=", "+", "-", "@")):
                found[val] = row[3].data_type
    assert found == {
        "=CMD()": "s",
        "+SUM(1,2)": "s",
        "-1+1": "s",
        "@RISK": "s",
    }


# ---------------------------------------------------------------------------
# Randomised timetable suite: 20 seeds x 3 sizes x 3 methods (1 s internal limit)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("size_students,n_courses", [(30, 6), (45, 8), (60, 10)])
@pytest.mark.parametrize("method", ["plain", "mrv_fc", "ga"])
def test_randomised_timetable_20_seeds(size_students, n_courses, method):
    solver = {"plain": solve_plain, "mrv_fc": solve_mrv_fc, "ga": solve_ga}[method]
    for seed in range(1, 21):
        dataset = generate_dataset(size_students, seed=seed)
        inputs, settings = dataset_to_inputs(dataset)
        # Trim to exact small size (6, 8, or 10 courses) with 2-4 rooms and 3 days
        kept_courses = inputs.courses[:n_courses]
        kept_codes = {c.course_code for c in kept_courses}
        kept_att = {c: rolls for c, rolls in inputs.attendance.items() if c in kept_codes}
        small_inputs = ExamInputs(
            buildings=inputs.buildings,
            rooms=inputs.rooms[:4],
            blocked=[
                b for b in inputs.blocked
                if any(b.building_id == r.building_id and b.room_id == r.room_id for r in inputs.rooms[:4])
            ],
            courses=kept_courses,
            students=inputs.students,
            attendance=kept_att,
        )
        small_settings = TimetableSettings(
            dates=settings.dates[:3],
            day_start=settings.day_start,
            day_end=settings.day_end,
            wait_minutes=settings.wait_minutes,
            alpha=settings.alpha,
            beta=settings.beta,
        )

        started = clock.perf_counter()
        result = solver(small_inputs, small_settings, time_limit_seconds=1.0)
        elapsed = clock.perf_counter() - started
        assert elapsed <= 1.5, f"seed={seed} size={n_courses} method={method} took {elapsed:.2f}s"
        if result.outcome == "verified":
            raw = to_raw_inputs(small_inputs, small_settings)
            cost = timetable_cost(result.plan, small_inputs, small_settings)
            assert verify_timetable(raw, timetable_to_dicts(result.plan), reported_cost=cost) == []


def test_recommend_methods_by_dataset_conditions():
    from core.clash import recommend_seating_method, recommend_timetable_method

    # Tiny zero-weight timetable -> plain
    tiny_inputs = build_inputs()
    tiny_settings = build_settings()
    tiny_settings.alpha = 0.0
    tiny_settings.beta = 0.0
    m_tiny, reason_tiny = recommend_timetable_method(tiny_inputs, tiny_settings, 30.0)
    assert m_tiny == "plain" and reason_tiny

    # Standard soft-cost timetable -> mrv_fc
    std_settings = build_settings()
    m_std, reason_std = recommend_timetable_method(tiny_inputs, std_settings, 30.0)
    assert m_std == "mrv_fc" and reason_std

    # Large spacious campus seating -> ga; tight/small seating -> mrv_fc
    sample_inputs, sample_settings = load_sample_data()
    tt_plan = solve_mrv_fc(sample_inputs, sample_settings, time_limit_seconds=10).plan
    m_small_seat, _ = recommend_seating_method(sample_inputs, tt_plan, gap=1, time_limit_seconds=30.0)
    assert m_small_seat == "mrv_fc"

    big_ds = generate_dataset(120, seed=7)
    big_inputs, big_settings = dataset_to_inputs(big_ds)
    big_tt = solve_mrv_fc(big_inputs, big_settings, time_limit_seconds=10).plan
    m_big_seat, _ = recommend_seating_method(big_inputs, big_tt, gap=1, time_limit_seconds=30.0)
    assert m_big_seat in ("ga", "mrv_fc")

    # University-scale (>500 students) chooses fast mrv_fc instead of GA
    uni_ds = generate_dataset(600, seed=11)
    uni_inputs, uni_settings = dataset_to_inputs(uni_ds)
    m_uni_seat, _ = recommend_seating_method(uni_inputs, big_tt, gap=1, time_limit_seconds=60.0)
    assert m_uni_seat == "mrv_fc"
