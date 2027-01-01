"""Genetic algorithm seating solver (SPEC: ALGORITHMS, S1-S7).

Fixed GA parameters from SPEC:
  - population: 100
  - tournament size: 3
  - crossover rate: 0.90
  - mutation rate: 0.20 (replace one room's value)
  - elitism: 2
  - max generations: 500 per session
  - deterministic seeded random.Random(seed)

Fitness is lexicographic (smaller is better):
  (hard_violations, rooms_used, unused_seats)
where hard_violations = unseated students + unseated flagged students.
GA never returns 'proven_infeasible'. Every returned plan is verified by
core/verifier.py before release.
"""

import random
import time as clock
from typing import Any, Callable, Optional

from core.decoder import (
    build_room_domain,
    build_seating_context,
    decode_session,
    group_sessions,
    materialise_session,
)
from core.models import (
    OUTCOME_SEARCH_LIMIT,
    OUTCOME_VERIFIED,
    ExamInputs,
    SolverResult,
    TimetableEntry,
    seating_to_dicts,
    timetable_to_dicts,
    to_raw_inputs,
)
from core.verifier import verify_seating

POPULATION_SIZE = 100
TOURNAMENT_SIZE = 3
CROSSOVER_RATE = 0.90
MUTATION_RATE = 0.20
ELITE_COUNT = 2
MAX_GENERATIONS = 500
COMPACT_PATIENCE = 20


def _fitness(individual: dict[str, Any]) -> tuple[int, int, int]:
    """Lexicographic fitness: hard violations, then rooms used, then unused seats."""
    return (
        individual["hard"],
        individual["rooms_used"],
        individual["unused_seats"],
    )


def _evaluate(
    genes: list[int],
    domains: list[list[tuple[str, ...]]],
    active_courses: list[str],
    ctx: dict[str, Any],
) -> dict[str, Any]:
    """Decode an integer-indexed chromosome and compute its fitness."""
    room_values = [domains[i][gene] for i, gene in enumerate(genes)]
    decoded = decode_session(room_values, active_courses, ctx)
    hard = decoded["unseated_total"] + decoded["unseated_flagged"]
    return {
        "genes": genes,
        "hard": hard,
        "rooms_used": decoded["rooms_used"],
        "unused_seats": decoded["unused_seats"],
        "decoded": decoded,
    }


def _tournament_select(
    population: list[dict[str, Any]], rng: random.Random
) -> dict[str, Any]:
    """Pick TOURNAMENT_SIZE individuals and return the fittest."""
    contestants = [rng.choice(population) for _ in range(TOURNAMENT_SIZE)]
    best = contestants[0]
    for other in contestants[1:]:
        if _fitness(other) < _fitness(best):
            best = other
    return best


def _uniform_crossover(
    mother: list[int], father: list[int], rng: random.Random
) -> list[int]:
    """Per-room uniform crossover."""
    return [
        mother[i] if rng.random() < 0.5 else father[i]
        for i in range(len(mother))
    ]


def _mutate(
    genes: list[int], domains: list[list[tuple[str, ...]]], rng: random.Random
) -> None:
    """Replace one random room's value with a random entry from its domain."""
    if not genes:
        return
    idx = rng.randrange(len(genes))
    if len(domains[idx]) > 1:
        genes[idx] = rng.randrange(len(domains[idx]))


def _solve_session_ga(
    session: dict[str, Any],
    ctx: dict[str, Any],
    rng: random.Random,
    deadline: float,
    progress_callback: Optional[Callable[[int, int, tuple[int, int]], None]] = None,
) -> tuple[Optional[dict[str, Any]], int, bool]:
    """Evolve room assignments for one session up to MAX_GENERATIONS or deadline."""
    active = session["active_courses"]
    domains = [build_room_domain(r, active, ctx) for r in ctx["rooms"]]

    population: list[dict[str, Any]] = []
    for _ in range(POPULATION_SIZE):
        genes = [rng.randrange(len(d)) for d in domains]
        population.append(_evaluate(genes, domains, active, ctx))

    population.sort(key=_fitness)
    best = population[0]
    stale = 0
    generations_run = 0

    for gen in range(1, MAX_GENERATIONS + 1):
        if clock.perf_counter() >= deadline:
            return (best if best["hard"] == 0 else None), generations_run, True
        generations_run = gen

        if best["hard"] == 0 and stale >= COMPACT_PATIENCE:
            break

        next_pop = [
            {
                "genes": list(ind["genes"]),
                "hard": ind["hard"],
                "rooms_used": ind["rooms_used"],
                "unused_seats": ind["unused_seats"],
                "decoded": ind["decoded"],
            }
            for ind in population[:ELITE_COUNT]
        ]

        while len(next_pop) < POPULATION_SIZE:
            p1 = _tournament_select(population, rng)
            p2 = _tournament_select(population, rng)
            if rng.random() < CROSSOVER_RATE:
                child_genes = _uniform_crossover(p1["genes"], p2["genes"], rng)
            else:
                child_genes = list(p1["genes"])
            if rng.random() < MUTATION_RATE:
                _mutate(child_genes, domains, rng)
            next_pop.append(_evaluate(child_genes, domains, active, ctx))

        next_pop.sort(key=_fitness)
        population = next_pop
        if _fitness(population[0]) < _fitness(best):
            best = population[0]
            stale = 0
        else:
            stale += 1

        if progress_callback is not None:
            progress_callback(gen, best["hard"], (best["rooms_used"], best["unused_seats"]))

    if best["hard"] == 0:
        return best, generations_run, False
    return None, generations_run, clock.perf_counter() >= deadline


def solve_ga(
    inputs: ExamInputs,
    timetable: list[TimetableEntry],
    gap: int = 1,
    max_courses_per_room: int = 2,
    time_limit_seconds: float = 60,
    seed: int = 42,
    progress_callback: Optional[Callable[[int, int, tuple[int, int]], None]] = None,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> SolverResult:
    """Genetic algorithm seating solver across all sessions in one run (S1-S7)."""
    started = clock.perf_counter()
    deadline = started + max(0.0, float(time_limit_seconds))
    rng = random.Random(seed)

    if clock.perf_counter() >= deadline:
        return SolverResult(
            OUTCOME_SEARCH_LIMIT,
            "ga",
            None,
            [
                {
                    "check_id": "time limit",
                    "rule": "time limit",
                    "session": "",
                    "room": "",
                    "message": "Time limit expired before GA started.",
                    "detail": "Time limit expired before GA started.",
                }
            ],
            clock.perf_counter() - started,
            {"generations": 0, "sessions": 0, "seed": seed},
        )

    ctx = build_seating_context(
        inputs,
        gap=gap,
        max_courses_per_room=max_courses_per_room,
        col_gap=col_gap,
        seating_layout=seating_layout,
    )
    sessions = group_sessions(timetable, ctx)
    all_seats = []
    total_gens = 0
    rooms_used_total = 0

    for session in sessions:
        if not session["active_courses"]:
            continue
        best, gens, timed_out = _solve_session_ga(
            session, ctx, rng, deadline, progress_callback=progress_callback
        )
        total_gens += gens
        if best is None:
            reason = (
                f"Time limit reached while seating session {session['label']}."
                if timed_out
                else f"GA could not seat all students for session {session['label']} within {MAX_GENERATIONS} generations."
            )
            return SolverResult(
                OUTCOME_SEARCH_LIMIT,
                "ga",
                None,
                [
                    {
                        "check_id": "S2/S6",
                        "rule": "S2/S6",
                        "session": session["label"],
                        "room": "",
                        "message": reason,
                        "detail": reason,
                    }
                ],
                clock.perf_counter() - started,
                {"generations": total_gens, "sessions": len(sessions), "seed": seed},
            )
        rooms_used_total += best["rooms_used"]
        all_seats.extend(materialise_session(session, best["decoded"]["allocations"], ctx))

    raw = to_raw_inputs(inputs)
    violations = verify_seating(
        raw,
        timetable_to_dicts(timetable),
        seating_to_dicts(all_seats),
        gap=gap,
        max_courses_per_room=max_courses_per_room,
        col_gap=col_gap,
        seating_layout=seating_layout,
    )
    duration = clock.perf_counter() - started
    stats = {
        "generations": total_gens,
        "sessions": len(sessions),
        "rooms_used": rooms_used_total,
        "seats_assigned": len(all_seats),
        "seed": seed,
    }
    if violations:
        return SolverResult(OUTCOME_SEARCH_LIMIT, "ga", None, violations, duration, stats)
    return SolverResult(OUTCOME_VERIFIED, "ga", all_seats, [], duration, stats)
