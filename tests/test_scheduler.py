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


# ---------------------------------------------------------------------------
# T6 beta term and D24 (flagged courses per session)
# ---------------------------------------------------------------------------

from datetime import time as _time  # noqa: E402

from conftest import D1, D2, D3, S0, S2, build_inputs, make_entry  # noqa: E402


def beta_only(settings):
    settings.alpha, settings.beta = 0.0, 1.0
    return settings


def test_beta_two_exams_same_day_counts_student_once(inputs, settings):
    """T6/D2: student 001 sits C1 and C2 on D1 (only shared student) -> cost 1."""
    settings = beta_only(settings)
    timetable = [make_entry("C1", D1, 0, S0, 120, 5), make_entry("C2", D1, 2, S2, 120, 4)]
    assert timetable_cost(timetable, inputs, settings) == pytest.approx(1.0)


def test_beta_adjacent_dates_count(inputs, settings):
    """T6/D2: calendar-adjacent dates (D1, D2) count; D1 and D3 do not."""
    settings = beta_only(settings)
    adjacent = [make_entry("C1", D1, 0, S0, 120, 5), make_entry("C2", D2, 0, S0, 120, 4)]
    apart = [make_entry("C1", D1, 0, S0, 120, 5), make_entry("C2", D3, 0, S0, 120, 4)]
    assert timetable_cost(adjacent, inputs, settings) == pytest.approx(1.0)
    assert timetable_cost(apart, inputs, settings) == pytest.approx(0.0)


def test_beta_each_student_once_even_with_three_exams(inputs, settings):
    """C1 and C2 on D1, C4 on D2: affected students are 001, 004, 005, 008 -> 4."""
    settings = beta_only(settings)
    timetable = [make_entry("C1", D1, 0, S0, 120, 5), make_entry("C2", D1, 2, S2, 120, 4),
                 make_entry("C4", D2, 0, S0, 60, 4)]
    assert timetable_cost(timetable, inputs, settings) == pytest.approx(4.0)


def d24_inputs():
    """One accessible room (B1/R101). Students 004, 006, 009 are flagged, so C2, C3, C4
    and C5 each have a flagged student: at most 2 of them may share a session (D24)."""
    inputs = build_inputs()
    for student in inputs.students:
        student.requires_accessible_ground_floor = student.roll_no in ("004", "006", "009")
    return inputs


def flagged_courses_per_session(inputs, plan):
    flagged = {s.roll_no for s in inputs.students if s.requires_accessible_ground_floor}
    sessions = {}
    for entry in plan:
        if flagged & set(inputs.attendance[entry.course_code]):
            sessions.setdefault((entry.date, entry.start), []).append(entry.course_code)
    return sessions


@pytest.mark.parametrize("method", ["plain", "mrv_fc", "ga"])
def test_d24_solvers_never_overload_accessible_rooms(method, settings):
    from core.scheduler_ga import solve_ga
    solver = {"plain": solve_plain, "mrv_fc": solve_mrv_fc, "ga": solve_ga}[method]
    inputs = d24_inputs()
    settings.dates = [D1, D2]
    result = solver(inputs, settings, time_limit_seconds=10)
    assert result.outcome == "verified"
    for courses in flagged_courses_per_session(inputs, result.plan).values():
        assert len(courses) <= 2 * 1
    assert verify_timetable(to_raw_inputs(inputs, settings),
                            timetable_to_dicts(result.plan)) == []


@pytest.mark.parametrize("beta_val", [0.0, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0])
def test_rest_day_preferences_solver_and_verifier_agree(inputs, settings, beta_val):
    from core.scheduler_ga import solve_ga

    settings.alpha = 2.0
    settings.beta = beta_val
    mrv = solve_mrv_fc(inputs, settings, time_limit_seconds=10)
    assert mrv.outcome == "verified"
    mrv_cost = timetable_cost(mrv.plan, inputs, settings)
    assert verify_timetable(
        to_raw_inputs(inputs, settings),
        timetable_to_dicts(mrv.plan),
        reported_cost=mrv_cost,
    ) == []

    ga = solve_ga(inputs, settings, time_limit_seconds=10, seed=42)
    assert ga.outcome == "verified"
    ga_cost = timetable_cost(ga.plan, inputs, settings)
    assert verify_timetable(
        to_raw_inputs(inputs, settings),
        timetable_to_dicts(ga.plan),
        reported_cost=ga_cost,
    ) == []


def test_rest_day_window_distinguishes_levels(inputs, settings):
    from datetime import timedelta
    from core.scheduler_backtracking import rest_day_window

    assert rest_day_window(0.0) == 0
    assert rest_day_window(0.5) == 1
    assert rest_day_window(1.0) == 1
    assert rest_day_window(1.5) == 2
    assert rest_day_window(2.0) == 2
    assert rest_day_window(2.5) == 3
    assert rest_day_window(3.0) == 3

    # C1 and C2 share student 001; placed 2 calendar days apart (D1 vs D1+2)
    d_two_apart = D1 + timedelta(days=2)
    plan = [make_entry("C1", D1, 0, S0, 120, 5), make_entry("C2", d_two_apart, 0, S0, 120, 4)]
    settings.alpha = 0.0
    settings.beta = 1.0
    assert timetable_cost(plan, inputs, settings) == pytest.approx(0.0)
    settings.beta = 2.0
    assert timetable_cost(plan, inputs, settings) == pytest.approx(2.0)
    settings.beta = 2.5
    assert timetable_cost(plan, inputs, settings) == pytest.approx(2.5)
