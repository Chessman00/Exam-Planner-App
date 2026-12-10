"""Tests for the genetic algorithms (scheduler and seating), from the SPEC ALGORITHMS/OUTCOMES.

The GA files do not need to exist for this file to be collected; tests fail until they do.
"""

import dataclasses
import time as clock
from datetime import time

import pytest

from core import scheduler_ga, seating_ga
from core.generator import dataset_to_inputs, generate_dataset
from core.models import (ALL_OUTCOMES, Student, SeatAssignment, seating_to_dicts,
                         timetable_to_dicts, to_raw_inputs)
from core.scheduler_backtracking import solve_mrv_fc
from core.verifier import verify_seating, verify_timetable

GA_LIMIT = 20  # generous per-run limit; the GA should stop as soon as it is verified


@pytest.fixture(scope="module")
def generated():
    """A 60-student generated feasible dataset: (inputs, settings)."""
    return dataset_to_inputs(generate_dataset(60, seed=42))


@pytest.fixture(scope="module")
def generated_timetable(generated):
    """A verified timetable for the generated data, from MRV + FC."""
    inputs, settings = generated
    result = solve_mrv_fc(inputs, settings, time_limit_seconds=20)
    assert result.outcome == "verified"
    return result.plan


def plan_key(result):
    """Comparable form of a result's plan."""
    if result.plan is None:
        return None
    return [repr(item) for item in result.plan]


def check_timetable_plan(inputs, settings, plan):
    return verify_timetable(to_raw_inputs(inputs, settings), timetable_to_dicts(plan))


def check_seating_plan(inputs, timetable, plan, gap=1):
    return verify_seating(to_raw_inputs(inputs, None), timetable_to_dicts(timetable),
                          seating_to_dicts(plan), gap)


# ---------------------------------------------------------------------------
# Constants (SPEC values)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("module", [scheduler_ga, seating_ga], ids=["scheduler", "seating"])
def test_ga_settings_constants(module):
    assert module.POPULATION_SIZE == 100
    assert module.TOURNAMENT_SIZE == 3
    assert module.CROSSOVER_RATE == pytest.approx(0.90)
    assert module.MUTATION_RATE == pytest.approx(0.20)
    assert module.ELITE_COUNT == 2
    assert module.MAX_GENERATIONS == 500


# ---------------------------------------------------------------------------
# Scheduler GA
# ---------------------------------------------------------------------------

def test_scheduler_ga_conftest_data(inputs, settings):
    result = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=GA_LIMIT)
    assert result.outcome == "verified"
    assert result.method == "ga"
    assert result.outcome in ALL_OUTCOMES
    assert check_timetable_plan(inputs, settings, result.plan) == []


def test_scheduler_ga_generated_60(generated):
    inputs, settings = generated
    result = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=GA_LIMIT)
    assert result.outcome == "verified"
    assert check_timetable_plan(inputs, settings, result.plan) == []


def test_scheduler_ga_same_seed_same_result(inputs, settings):
    first = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=GA_LIMIT, seed=7)
    second = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=GA_LIMIT, seed=7)
    assert first.outcome == second.outcome
    assert plan_key(first) == plan_key(second)


def test_scheduler_ga_same_seed_generated(generated):
    inputs, settings = generated
    first = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=GA_LIMIT, seed=42)
    second = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=GA_LIMIT, seed=42)
    assert plan_key(first) == plan_key(second)


def test_scheduler_ga_never_proven_infeasible_tiny(inputs, settings):
    """Three exams for student 001 in a one-day, 3-session timetable is impossible (T4)."""
    one_day = dataclasses.replace(settings, dates=settings.dates[:1], day_end=time(18, 0))
    result = scheduler_ga.solve_ga(inputs, one_day, time_limit_seconds=2)
    assert result.outcome == "search_limit"
    assert result.plan is None
    assert result.method == "ga"


def test_scheduler_ga_never_proven_infeasible_generated():
    inputs, settings = dataset_to_inputs(generate_dataset(30, seed=42, kind="infeasible"))
    result = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=2)
    assert result.outcome != "proven_infeasible"
    assert result.outcome == "search_limit"
    assert result.plan is None


def test_scheduler_ga_plan_only_when_verified(inputs, settings):
    for limit in (0, GA_LIMIT):
        result = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=limit)
        assert (result.plan is not None) == (result.outcome == "verified")


def test_scheduler_ga_time_limit_zero(generated):
    inputs, settings = generated
    result = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=0)
    assert result.outcome == "search_limit"
    assert result.plan is None


def test_scheduler_ga_respects_time_limit():
    inputs, settings = dataset_to_inputs(generate_dataset(250, seed=5))
    started = clock.perf_counter()
    result = scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=1)
    assert clock.perf_counter() - started < 3.0
    assert result.outcome in ("verified", "search_limit")
    assert (result.plan is not None) == (result.outcome == "verified")


def test_scheduler_ga_progress_callback(inputs, settings):
    calls = []
    scheduler_ga.solve_ga(inputs, settings, time_limit_seconds=2,
                          progress_callback=lambda g, v, c: calls.append((g, v, c)))
    assert calls, "callback was never called"
    assert all(len(call) == 3 for call in calls)
    assert all(call[0] <= 500 for call in calls)


def test_scheduler_ga_generation_cap_on_infeasible(inputs, settings):
    """On an impossible case the callback still never reports more than 500 generations."""
    one_day = dataclasses.replace(settings, dates=settings.dates[:1], day_end=time(18, 0))
    generations = []
    scheduler_ga.solve_ga(inputs, one_day, time_limit_seconds=20, seed=1,
                          progress_callback=lambda g, v, c: generations.append(g))
    assert generations
    assert max(generations) <= 500


# ---------------------------------------------------------------------------
# Seating GA
# ---------------------------------------------------------------------------

def test_seating_ga_conftest_data(inputs, timetable):
    result = seating_ga.solve_ga(inputs, timetable, time_limit_seconds=GA_LIMIT)
    assert result.outcome == "verified"
    assert result.method == "ga"
    assert check_seating_plan(inputs, timetable, result.plan) == []


def test_seating_ga_seats_every_session_in_one_run(inputs, timetable):
    """Every student of every course gets exactly one seat (all sessions in one run)."""
    result = seating_ga.solve_ga(inputs, timetable, time_limit_seconds=GA_LIMIT)
    assert result.outcome == "verified"
    seated = sorted((s.course_code, s.roll_no) for s in result.plan)
    expected = sorted((code, roll) for code, rolls in inputs.attendance.items()
                      for roll in rolls)
    assert seated == expected


def test_seating_ga_generated_60(generated, generated_timetable):
    inputs, _ = generated
    result = seating_ga.solve_ga(inputs, generated_timetable, time_limit_seconds=GA_LIMIT)
    assert result.outcome == "verified"
    assert check_seating_plan(inputs, generated_timetable, result.plan) == []
    expected = sum(len(rolls) for rolls in inputs.attendance.values())
    assert len(result.plan) == expected


def test_seating_ga_same_seed_same_result(inputs, timetable):
    first = seating_ga.solve_ga(inputs, timetable, time_limit_seconds=GA_LIMIT, seed=3)
    second = seating_ga.solve_ga(inputs, timetable, time_limit_seconds=GA_LIMIT, seed=3)
    assert first.outcome == second.outcome
    assert plan_key(first) == plan_key(second)


def test_seating_ga_same_seed_generated(generated, generated_timetable):
    inputs, _ = generated
    first = seating_ga.solve_ga(inputs, generated_timetable, time_limit_seconds=GA_LIMIT)
    second = seating_ga.solve_ga(inputs, generated_timetable, time_limit_seconds=GA_LIMIT)
    assert plan_key(first) == plan_key(second)


def test_seating_ga_time_limit_zero(inputs, timetable):
    result = seating_ga.solve_ga(inputs, timetable, time_limit_seconds=0)
    assert result.outcome == "search_limit"
    assert result.plan is None


def test_seating_ga_progress_callback(inputs, timetable):
    calls = []
    seating_ga.solve_ga(inputs, timetable, time_limit_seconds=2,
                        progress_callback=lambda g, v, c: calls.append((g, v, c)))
    assert all(len(call) == 3 for call in calls)
    assert all(call[0] <= 500 for call in calls)


def test_seating_ga_respects_time_limit():
    inputs, settings = dataset_to_inputs(generate_dataset(250, seed=5))
    timetable = solve_mrv_fc(inputs, settings, time_limit_seconds=20).plan
    if timetable is None:
        pytest.skip("no timetable for the large dataset within 20 s")
    started = clock.perf_counter()
    result = seating_ga.solve_ga(inputs, timetable, time_limit_seconds=1)
    assert clock.perf_counter() - started < 3.0
    assert (result.plan is not None) == (result.outcome == "verified")


def test_seating_ga_session_that_cannot_fit(inputs, timetable):
    """C1 has 5 students; with only B2/R001 (6 seats, gap 1 -> 6) and 4 extra students,
    C1's session cannot fit. The GA must not return a plan and must name the session."""
    extra = [Student("9%02d" % i, "Extra %d" % i, False) for i in range(4)]
    attendance = dict(inputs.attendance)
    attendance["C1"] = attendance["C1"] + [s.roll_no for s in extra]
    small = dataclasses.replace(
        inputs, rooms=[r for r in inputs.rooms if r.room_id == "R001"],
        blocked=[], students=inputs.students + extra, attendance=attendance)
    result = seating_ga.solve_ga(small, timetable, time_limit_seconds=3)
    assert result.outcome != "verified"
    assert result.outcome != "proven_infeasible"
    assert result.plan is None
    text = str(result.violations) + str(result.stats)
    assert "C1" in text or "2026-01-12" in text
