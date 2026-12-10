"""Outcome tests for the timetable solvers (OUTCOMES section of the spec).

Seating and GA outcome tests are added in later phases.
"""

import dataclasses
from datetime import time

import pytest

from core.generator import dataset_to_inputs, generate_dataset
from core.models import ALL_OUTCOMES
from core.scheduler_backtracking import solve_mrv_fc, solve_plain

SOLVERS = [("plain", solve_plain), ("mrv_fc", solve_mrv_fc)]
IDS = ["plain", "mrv_fc"]


@pytest.fixture
def one_day_settings(settings):
    """One date, 09:00-18:00, L=120, w=30 -> exactly 3 sessions (indexes 0, 1, 2)."""
    return dataclasses.replace(settings, dates=settings.dates[:1], day_end=time(18, 0))


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_proven_infeasible_tiny_case(method, solver, inputs, one_day_settings):
    """Student 001 sits C1, C2, C4; three exams in one day with 3 sessions is impossible (T4)."""
    result = solver(inputs, one_day_settings, time_limit_seconds=20)
    assert result.outcome == "proven_infeasible"
    assert result.plan is None
    assert result.method == method


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_proven_infeasible_generated(method, solver):
    inputs, settings = dataset_to_inputs(generate_dataset(30, seed=42, kind="infeasible"))
    result = solver(inputs, settings, time_limit_seconds=20)
    assert result.outcome == "proven_infeasible"
    assert result.plan is None
    assert result.duration_seconds < 20


@pytest.mark.parametrize("limit", [0.0, 0.001])
@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_search_limit_with_tiny_time(method, solver, limit):
    inputs, settings = dataset_to_inputs(generate_dataset(250, seed=5))
    result = solver(inputs, settings, time_limit_seconds=limit)
    assert result.outcome == "search_limit"
    assert result.plan is None


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_outcome_allowed_and_plan_only_when_verified(method, solver, inputs, settings,
                                                     one_day_settings):
    for case in (settings, one_day_settings):
        result = solver(inputs, case, time_limit_seconds=20)
        assert result.outcome in ALL_OUTCOMES
        assert (result.plan is not None) == (result.outcome == "verified")


def test_three_outcomes_are_distinct(inputs, settings, one_day_settings):
    good = solve_plain(inputs, settings, time_limit_seconds=20).outcome
    impossible = solve_plain(inputs, one_day_settings, time_limit_seconds=20).outcome
    big_inputs, big_settings = dataset_to_inputs(generate_dataset(250, seed=5))
    limited = solve_plain(big_inputs, big_settings, time_limit_seconds=0.0).outcome
    assert len({good, impossible, limited}) == 3


# ---------------------------------------------------------------------------
# Seating outcomes (S7 and OUTCOMES section)
# ---------------------------------------------------------------------------

from conftest import D1, D2, D3, S0, S2, build_inputs, build_timetable, make_entry  # noqa: E402
from core.models import Room  # noqa: E402


# Imported lazily so the timetable tests above still collect if the module is broken.
def seat_plain(*args, **kwargs):
    from core.seating_backtracking import solve_plain
    return solve_plain(*args, **kwargs)


def seat_mrv_fc(*args, **kwargs):
    from core.seating_backtracking import solve_mrv_fc
    return solve_mrv_fc(*args, **kwargs)


SEATING_SOLVERS = [("plain", seat_plain), ("mrv_fc", seat_mrv_fc)]


def one_bad_session_case():
    """R101 only (7 seats). Session D1 09:00 holds C2 + C3 (8 students) -> too many.

    The other sessions (C1 on D2 with 5, C4 and C5 later) fit, so only one session fails.
    """
    inputs = build_inputs()
    inputs.rooms = [Room("B1", "R101", 0, 3, 4)]
    inputs.blocked = [b for b in inputs.blocked if b.room_id == "R101"]
    timetable = [make_entry("C2", D1, 0, S0, 120, 4), make_entry("C3", D1, 0, S0, 90, 4),
                 make_entry("C1", D2, 0, S0, 120, 5), make_entry("C4", D2, 2, S2, 60, 4),
                 make_entry("C5", D3, 0, S0, 60, 2)]
    return inputs, timetable


@pytest.mark.parametrize("method,solver", SEATING_SOLVERS, ids=IDS)
def test_one_failing_session_blocks_whole_release(method, solver):
    """S7: one over-full session means no plan at all, and the report names it."""
    inputs, timetable = one_bad_session_case()
    result = solver(inputs, timetable, gap=1, time_limit_seconds=20)
    assert result.outcome != "verified"
    assert result.plan is None
    assert result.violations
    text = " ".join(str(v) for v in result.violations)
    assert "2026-01-12 09:00" in text
    assert "2026-01-13" not in text  # the fine sessions are not blamed


@pytest.mark.parametrize("method,solver", SEATING_SOLVERS, ids=IDS)
def test_flagged_exceed_accessible_seats_proven_infeasible(method, solver):
    """Three flagged students in C1 but the accessible room has only 2 usable seats."""
    inputs = build_inputs()
    for student in inputs.students:
        if student.roll_no in ("001", "002", "003"):
            student.requires_accessible_ground_floor = True
    inputs.rooms = [Room("B1", "R101", 0, 3, 1), Room("B1", "R201", 1, 5, 3),
                    Room("B2", "R001", 0, 3, 3)]
    inputs.blocked = []
    timetable = build_timetable(inputs)
    result = solver(inputs, timetable, gap=1, time_limit_seconds=20)
    assert result.outcome == "proven_infeasible"
    assert result.plan is None
    assert "2026-01-12 09:00" in " ".join(str(v) for v in result.violations)


@pytest.mark.parametrize("method,solver", SEATING_SOLVERS, ids=IDS)
def test_seating_search_limit_with_zero_time(method, solver):
    inputs = build_inputs()
    result = solver(inputs, build_timetable(inputs), gap=1, time_limit_seconds=0)
    assert result.outcome == "search_limit"
    assert result.plan is None


@pytest.mark.parametrize("method,solver", SEATING_SOLVERS, ids=IDS)
def test_seating_outcome_allowed_and_plan_only_when_verified(method, solver):
    good = build_inputs()
    bad, bad_timetable = one_bad_session_case()
    for inputs, timetable, limit in ((good, build_timetable(good), 20),
                                     (bad, bad_timetable, 20),
                                     (good, build_timetable(good), 0)):
        result = solver(inputs, timetable, gap=1, time_limit_seconds=limit)
        assert result.outcome in ALL_OUTCOMES
        assert (result.plan is not None) == (result.outcome == "verified")


# ---------------------------------------------------------------------------
# D24: too many flagged courses for the accessible rooms
# ---------------------------------------------------------------------------

def d24_seating_case():
    """One accessible room; C2, C3, C5 each have a flagged student and share a session."""
    inputs = build_inputs()
    for student in inputs.students:
        student.requires_accessible_ground_floor = student.roll_no in ("004", "006", "009")
    timetable = [make_entry("C2", D1, 0, S0, 120, 4), make_entry("C3", D1, 0, S0, 90, 4),
                 make_entry("C5", D1, 0, S0, 60, 2)]
    return inputs, timetable


@pytest.mark.parametrize("method,solver", SEATING_SOLVERS, ids=IDS)
def test_d24_seating_backtracking_proves_infeasible_quickly(method, solver):
    import time as clock
    inputs, timetable = d24_seating_case()
    started = clock.perf_counter()
    result = solver(inputs, timetable, gap=1, time_limit_seconds=20)
    assert clock.perf_counter() - started < 5
    assert result.outcome == "proven_infeasible"
    assert result.plan is None


def test_d24_seating_ga_reports_search_limit():
    from core import seating_ga
    inputs, timetable = d24_seating_case()
    result = seating_ga.solve_ga(inputs, timetable, time_limit_seconds=2)
    assert result.outcome == "search_limit"
    assert result.plan is None
