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
