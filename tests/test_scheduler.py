"""Tests for the timetable solvers (T1-T6): plain backtracking and MRV + forward checking."""

import time as clock
from collections import defaultdict

import pytest

from core.generator import dataset_to_inputs, generate_dataset
from core.models import TimetableEntry, timetable_to_dicts, to_raw_inputs
from core.scheduler_backtracking import solve_mrv_fc, solve_plain, timetable_cost
from core.sessions import all_sessions, exam_end, session_start
from core.verifier import verify_timetable

SOLVERS = [("plain", solve_plain), ("mrv_fc", solve_mrv_fc)]
SOLVER_IDS = ["plain", "mrv_fc"]


@pytest.fixture(scope="module")
def generated60():
    return dataset_to_inputs(generate_dataset(60, seed=7))


@pytest.fixture(params=["tiny", "gen60"])
def data(request, inputs, settings, generated60):
    """Both feasible data sets: the conftest campus and a generated 60-student set."""
    if request.param == "tiny":
        return inputs, settings
    return generated60


def check_plan(inputs, settings, plan):
    """Assert T2-T5 through the independent verifier."""
    raw = to_raw_inputs(inputs, settings)
    assert verify_timetable(raw, timetable_to_dicts(plan)) == []


@pytest.mark.parametrize("method,solver", SOLVERS, ids=SOLVER_IDS)
def test_verified_with_zero_violations(method, solver, data):
    inputs, settings = data
    result = solver(inputs, settings, time_limit_seconds=20)
    assert result.outcome == "verified"
    assert result.method == method
    assert result.duration_seconds >= 0
    check_plan(inputs, settings, result.plan)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=SOLVER_IDS)
def test_one_entry_per_course_t3(method, solver, data):
    inputs, settings = data
    plan = solver(inputs, settings, time_limit_seconds=20).plan
    assert all(isinstance(e, TimetableEntry) for e in plan)
    codes = [e.course_code for e in plan]
    assert sorted(codes) == sorted(c.course_code for c in inputs.courses)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=SOLVER_IDS)
def test_end_is_start_plus_own_duration_d9(method, solver, data):
    inputs, settings = data
    plan = solver(inputs, settings, time_limit_seconds=20).plan
    durations = {c.course_code: c.duration_minutes for c in inputs.courses}
    for entry in plan:
        assert entry.end == exam_end(entry.start, durations[entry.course_code])


@pytest.mark.parametrize("method,solver", SOLVERS, ids=SOLVER_IDS)
def test_start_is_a_session_start_t2(method, solver, data):
    inputs, settings = data
    plan = solver(inputs, settings, time_limit_seconds=20).plan
    # all_sessions returns (date, index) tuples (see test_sessions.py); the start
    # time of each comes from session_start (T2).
    valid = {(d, i): session_start(settings, inputs.courses, i)
             for d, i in all_sessions(settings, inputs.courses)}
    for entry in plan:
        assert valid[(entry.date, entry.session_index)] == entry.start


@pytest.mark.parametrize("method,solver", SOLVERS, ids=SOLVER_IDS)
def test_student_limits_t4(method, solver, data):
    inputs, settings = data
    plan = solver(inputs, settings, time_limit_seconds=20).plan
    slot = {e.course_code: (e.date, e.session_index) for e in plan}
    per_student = defaultdict(list)
    for code, rolls in inputs.attendance.items():
        for roll in rolls:
            per_student[roll].append(slot[code])
    for roll, slots in per_student.items():
        by_day = defaultdict(list)
        for day, index in slots:
            by_day[day].append(index)
        for day, indexes in by_day.items():
            assert len(indexes) <= 2, (roll, day)
            if len(indexes) == 2:
                assert abs(indexes[0] - indexes[1]) >= 2, (roll, day)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=SOLVER_IDS)
def test_session_capacity_t5(method, solver, data):
    """Session enrolment never exceeds the total usable seats (a necessary condition, D3)."""
    from core.sessions import campus_capacity
    inputs, settings = data
    plan = solver(inputs, settings, time_limit_seconds=20).plan
    capacity = campus_capacity(inputs, gap=1)
    totals = defaultdict(int)
    for entry in plan:
        totals[(entry.date, entry.session_index)] += len(inputs.attendance[entry.course_code])
    seats = capacity["total_seats"]
    for key, total in totals.items():
        assert total <= seats, key


def test_mrv_fc_cost_not_worse_than_plain_t6(data):
    inputs, settings = data
    plain = solve_plain(inputs, settings, time_limit_seconds=20)
    mrv = solve_mrv_fc(inputs, settings, time_limit_seconds=20)
    assert plain.outcome == mrv.outcome == "verified"
    assert (timetable_cost(mrv.plan, inputs, settings)
            <= timetable_cost(plain.plan, inputs, settings) + 1e-9)


def test_cost_counts_exam_days(inputs, settings, timetable):
    """T6: with beta=0 the cost is alpha x exam days used (build_timetable uses 3 days)."""
    settings.alpha, settings.beta = 1.0, 0.0
    assert timetable_cost(timetable, inputs, settings) == pytest.approx(3.0)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=SOLVER_IDS)
def test_time_limit_respected(method, solver):
    inputs, settings = dataset_to_inputs(generate_dataset(250, seed=3))
    started = clock.perf_counter()
    result = solver(inputs, settings, time_limit_seconds=1)
    elapsed = clock.perf_counter() - started
    assert elapsed < 3.5
    assert result.outcome in ("verified", "search_limit")
    if result.outcome == "verified":
        check_plan(inputs, settings, result.plan)
    else:
        assert result.plan is None
