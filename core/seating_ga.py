"""Seating solver by a genetic algorithm (GA) (S1-S7, ALGORITHMS, OUTCOMES).

Each exam session (S1: same date + start time) is its own small problem, so the GA
seats the sessions one after another, all in ONE run with ONE shared deadline (S7).
For each session it keeps a POPULATION of complete room assignments, picks good ones as
parents (tournament selection), mixes them (crossover), changes them a little
(mutation), fixes obvious waste (repair) and always keeps the best two (elitism).

  - individual : one choice for every room of the campus, for one session
  - gene       : the room-pattern choice of ONE room (D4): an index into that room's
                 list of options. Option 0 = the room stays empty; every other option
                 is (one course, or a pair of courses, + a start row). The rooms are
                 always listed in the fixed room order (D12), so gene i belongs to room i.
  - decoding   : turn the genes into real room plans. Rooms are visited in the fixed
                 order; each room seats as many waiting students of its course(s) as its
                 rows hold (the same "greedy fill" as backtracking, D5/D11), keeping back
                 the students that still need an accessible seat (the S6 reserve). If the
                 chosen courses have nobody left to seat, the room simply stays empty.
  - fitness    : (hard violations, rooms used), compared lexicographically
      hard = students left without a seat (S2)
           + flagged students left without an accessible seat (S6)
      rooms used = how many rooms the session occupies (fewer is more compact)

Seating has no soft goal in the spec: every seating that passes S2-S6 is equally good.
So a session stops as soon as its best individual has 0 hard violations; "rooms used"
only breaks ties while the GA is still searching.

When every session has a seating, students are put into actual seats with the same
code as backtracking (materialise_session: S5 name order, S6 accessible rooms first)
and the whole plan is checked by core/verifier.py. One failing session blocks the whole
release (S7). The GA never returns "proven_infeasible": it does not try every seating,
so it cannot prove that none exists.
"""

import random
import time as clock

from core.models import (OUTCOME_SEARCH_LIMIT, OUTCOME_VERIFIED, SolverResult,
                         seating_to_dicts, timetable_to_dicts, to_raw_inputs)
from core.seating_backtracking import (apply_plan, available_in_room, build_seating_context,
                                       failure, fill_counts, flagged_need, group_sessions,
                                       materialise_session, new_session_state,
                                       seating_stats, seats_in_rows, session_problem,
                                       total_remaining)
from core.verifier import verify_seating

# GA settings fixed by the spec (ALGORITHMS).
POPULATION_SIZE = 100
TOURNAMENT_SIZE = 3
CROSSOVER_RATE = 0.90
MUTATION_RATE = 0.20
ELITE_COUNT = 2
MAX_GENERATIONS = 500       # per session: each session is its own small GA run

# Only the start rows with the most seats are offered to the GA (D4 allows any start
# row; the best one or two are enough in practice and keep the gene lists short).
STARTS_PER_ROOM = 2

# Repair: at most this many unused rooms are given a course per child (see repair()).
REPAIR_ROOMS = 3


# ===========================================================================
# 1. The options of every room (the possible values of a gene)
# ===========================================================================

def best_starts(room_info):
    """The STARTS_PER_ROOM start rows with the most usable seats (ties: lower start row).
    Output: list of (start_row, occupied-row positions)."""
    ranked = sorted(room_info["starts"],
                    key=lambda item: (-seats_in_rows(item[1], room_info), item[0]))
    return ranked[:STARTS_PER_ROOM]


def room_options(room_info, codes):
    """All gene values of one room for one session (D4).

    Option 0 is None (the room stays empty). Then, for each of the best start rows,
    every single course and every pair of courses (S3: at most two per room). A pair
    is listed in both lead orders, because either course may take the first occupied
    row (the first code of an option leads, see fill_counts).
    Output: (options, single) where options is the list and single[code] is the index
    of the "this course alone, from the best start row" option (used by repair).
    """
    options = [None]
    single = {}
    for start_row, positions in best_starts(room_info):
        for code in codes:
            if code not in single:
                single[code] = len(options)
            options.append((start_row, positions, (code,)))
        if len(positions) < 2:
            continue                  # a pair needs two occupied rows (A-B, S3)
        for i in range(len(codes)):
            for j in range(i + 1, len(codes)):
                options.append((start_row, positions, (codes[i], codes[j])))
                options.append((start_row, positions, (codes[j], codes[i])))
    return options, single


# ===========================================================================
# 2. Decoding and fitness
# ===========================================================================

def reset_state(state):
    """Put a session state back to "nobody seated yet" (cheaper than building it again)."""
    for code in state["courses"]:
        state["remaining"][code] = len(state["students_of"][code])
        state["accessible_given"][code] = 0
    state["plans"] = {}


def decode(genes, state, session, ctx):
    """Turn one individual into room plans, in the fixed room order (D5, D12).

    Each chosen option is filled greedily: as many waiting students as the rows hold,
    never taking the students that still need an accessible seat into a room that is
    not accessible (S6 reserve, same rule as backtracking). An option whose courses
    have nobody left to seat leaves the room empty. Updates `state` in place.
    """
    reset_state(state)
    for room_info in ctx["rooms"]:
        option = session["options"][room_info["index"]][genes[room_info["index"]]]
        if option is None:
            continue
        start_row, positions, codes = option
        available = {}
        for code in codes:
            available[code] = available_in_room(state, code, room_info)
        parts = fill_counts(room_info, positions, list(codes), available)
        if parts is None:
            continue
        apply_plan(state, {"room": room_info["index"], "start": start_row, "parts": parts},
                   room_info)


def unplaced_flagged(state):
    """S6: flagged students still without a place in an accessible room."""
    return sum(flagged_need(state, code) for code in state["courses"])


def make_individual(genes, state, session, ctx):
    """Decode genes and score them. Output: dict {"genes", "hard", "rooms"}."""
    decode(genes, state, session, ctx)
    hard = total_remaining(state) + unplaced_flagged(state)
    return {"genes": genes, "hard": hard, "rooms": len(state["plans"])}


def fitness(individual):
    """The value we rank by: hard violations first, then rooms used (lexicographic)."""
    return (individual["hard"], individual["rooms"])


# ===========================================================================
# 3. The genetic operators
# ===========================================================================

def random_genes(session, rng):
    """A completely random individual: every room gets a random option."""
    return [rng.randrange(len(options)) for options in session["options"]]


def tournament_select(population, rng):
    """Tournament selection (size TOURNAMENT_SIZE = 3).

    In plain words: pick 3 individuals at random and let the best of those 3 become a
    parent. Good ones win more often, but weaker ones still get a chance, which keeps
    the population varied.
    """
    contestants = [rng.choice(population) for i in range(TOURNAMENT_SIZE)]
    best = contestants[0]
    for other in contestants[1:]:
        if fitness(other) < fitness(best):
            best = other
    return best


def uniform_crossover(mother, father, rng):
    """Uniform crossover: the child takes each room's option from either parent, 50/50.

    Why uniform and not one-point: it treats every room the same way and does not
    assume that rooms next to each other in the room order belong together.
    """
    child = []
    for i in range(len(mother)):
        if rng.random() < 0.5:
            child.append(mother[i])
        else:
            child.append(father[i])
    return child


def mutate(genes, session, rng):
    """Mutation: give ONE random room a random option (possibly "empty").

    In plain words: a small random change, so the GA can reach room choices that no
    parent has.
    """
    if not genes:
        return
    i = rng.randrange(len(genes))
    genes[i] = rng.randrange(len(session["options"][i]))


def repair(genes, state, session, ctx, rng):
    """Repair: put unused rooms to work while students are still waiting.

    In plain words: after decoding, look at the rooms that seat nobody (empty, or their
    courses had nobody left). Pick up to REPAIR_ROOMS of them at random and give each
    one the course that still has the most waiting students it may take: in an
    accessible room the course with the most flagged students still waiting (S6), in
    any other room the course with the most students outside the S6 reserve.
    `state` must hold the decoded genes. Changes `genes` in place.
    """
    unused = [info for info in ctx["rooms"] if info["index"] not in state["plans"]]
    rng.shuffle(unused)
    waiting = dict(state["remaining"])
    need = {code: flagged_need(state, code) for code in state["courses"]}
    changed = 0
    for room_info in unused:
        if changed == REPAIR_ROOMS:
            break
        code = course_for_room(room_info, waiting, need, session)
        if code is None:
            continue
        genes[room_info["index"]] = session["single"][room_info["index"]][code]
        # Assume the room takes its full capacity, so the next room picks another course.
        taken = min(waiting[code], room_info["best"])
        waiting[code] -= taken
        if room_info["accessible"]:
            need[code] = max(0, need[code] - taken)
        changed += 1


def course_for_room(room_info, waiting, need, session):
    """The course an unused room should take in repair (see repair()), or None."""
    best_code = None
    best_key = None
    for code in sorted(waiting):
        if code not in session["single"][room_info["index"]]:
            continue
        if room_info["accessible"]:
            key = (need[code], waiting[code])
        else:
            key = (waiting[code] - need[code], 0)
        if key[0] <= 0 and key[1] <= 0:
            continue
        if best_key is None or key > best_key:
            best_key = key
            best_code = code
    return best_code


def repaired_individual(genes, state, session, ctx, rng):
    """Score an individual; if it leaves students waiting, repair it and score again."""
    individual = make_individual(genes, state, session, ctx)
    if individual["hard"] > 0:
        repair(genes, state, session, ctx, rng)
        individual = make_individual(genes, state, session, ctx)
    return individual


def make_child(population, state, session, ctx, rng):
    """One new individual: select two parents, cross them over (probability 0.90,
    otherwise copy the first parent), mutate (probability 0.20), then repair."""
    mother = tournament_select(population, rng)
    father = tournament_select(population, rng)
    if rng.random() < CROSSOVER_RATE:
        genes = uniform_crossover(mother["genes"], father["genes"], rng)
    else:
        genes = list(mother["genes"])
    if rng.random() < MUTATION_RATE:
        mutate(genes, session, rng)
    return repaired_individual(genes, state, session, ctx, rng)


def elites(population):
    """Elitism: the ELITE_COUNT best individuals go to the next generation unchanged,
    so the best seating found so far is never lost."""
    return sorted(population, key=fitness)[:ELITE_COUNT]


def best_of(population):
    """The individual with the best fitness (first one on ties)."""
    best = population[0]
    for other in population[1:]:
        if fitness(other) < fitness(best):
            best = other
    return best


# ===========================================================================
# 4. One session
# ===========================================================================

def evolve_session(state, session, ctx, rng, deadline, run, progress_callback):
    """Run the GA for one session.

    Stops as soon as the best individual has 0 hard violations (seating has no soft
    goal, see the module docstring), after MAX_GENERATIONS, or at the shared deadline.
    progress_callback(generation, best_violations, best_rooms_used) is called once per
    generation; the generation number counts within this session (0 = first population).
    Output: the best individual, or None if time ran out before the first population.
    """
    population = []
    while len(population) < POPULATION_SIZE:
        if clock.perf_counter() >= deadline:
            run["stopped_by"] = "time_limit"
            return best_of(population) if population else None
        population.append(repaired_individual(random_genes(session, rng), state,
                                               session, ctx, rng))
    best = best_of(population)
    report(run, 0, best, progress_callback)
    for generation in range(1, MAX_GENERATIONS + 1):
        if best["hard"] == 0:
            return best
        next_population = elites(population)
        while len(next_population) < POPULATION_SIZE:
            if clock.perf_counter() >= deadline:
                run["stopped_by"] = "time_limit"
                return best
            next_population.append(make_child(population, state, session, ctx, rng))
        population = next_population
        best = best_of(population)
        report(run, generation, best, progress_callback)
    if best["hard"] > 0:
        run["stopped_by"] = "max_generations"
    return best


def report(run, generation, best, progress_callback):
    """Count the generation, remember the latest best, and tell the UI (U4)."""
    if generation > 0:
        run["generations"] += 1
    run["session_generations"][-1]["generations"] = generation
    run["best_violations"] = best["hard"]
    run["best_cost"] = best["rooms"]
    if progress_callback is not None:
        progress_callback(generation, best["hard"], best["rooms"])


def seat_session_ga(state, ctx, rng, deadline, run, progress_callback):
    """Seat one session with the GA. Output: None when seated (the decoded best plan is
    left in `state`), otherwise a violation dict naming the session (S7)."""
    problem = session_problem(state, ctx)
    if problem is not None:
        # A sound proof that this session cannot fit; the GA still reports only
        # "search_limit" (it did not search, so it proves nothing itself).
        run["stopped_by"] = "pre_check"
        return failure(problem[0], state["label"], problem[1])
    codes = list(state["courses"])
    options = []
    single = []
    for room_info in ctx["rooms"]:
        room_list, room_single = room_options(room_info, codes)
        options.append(room_list)
        single.append(room_single)
    session = {"options": options, "single": single}
    run["session_generations"].append({"session": state["label"], "generations": 0})

    best = evolve_session(state, session, ctx, rng, deadline, run, progress_callback)
    if best is None:
        return failure("time limit", state["label"], (
            "The time limit was reached while seating this session."))
    decode(best["genes"], state, session, ctx)
    if best["hard"] == 0:
        return None
    why = ("The genetic algorithm's best seating for this session still leaves %d "
           "student(s) without a seat and %d flagged student(s) without an accessible "
           "ground-floor seat (stopped by %s). This does not prove that no seating "
           "exists; try a longer time limit or MRV + forward checking."
           % (total_remaining(state), unplaced_flagged(state),
              run["stopped_by"].replace("_", " ")))
    rule = "time limit" if run["stopped_by"] == "time_limit" else "S2/S6"
    return failure(rule, state["label"], why)


# ===========================================================================
# 5. The whole run (S7, OUTCOMES)
# ===========================================================================

def solve_ga(inputs, timetable, gap=1, time_limit_seconds=60, seed=42, progress_callback=None):
    """Seating for every session by a genetic algorithm (S1-S7). Output: SolverResult,
    method "ga".

    All sessions share one deadline and one random.Random(seed) (hard rule 4). The run
    stops at the first session the GA cannot seat; then nothing is released and the
    violation names that session (S7). Otherwise the complete plan goes to the
    verifier: zero violations -> "verified", else "search_limit". Never
    "proven_infeasible".
    """
    started = clock.perf_counter()
    deadline = started + max(0.0, float(time_limit_seconds))
    rng = random.Random(seed)
    sessions = group_sessions(timetable)
    run = {"sessions": len(sessions), "nodes": 0, "generations": 0,
           "session_generations": [], "best_violations": None, "best_cost": None,
           "stopped_by": "all_sessions_seated"}
    if clock.perf_counter() >= deadline:      # time limit 0: no search at all
        run["stopped_by"] = "time_limit"
        return finish(OUTCOME_SEARCH_LIMIT, None, [failure(
            "time limit", "", "The time limit was reached before any session was seated.")],
            [], None, run, started)

    ctx = build_seating_context(inputs, gap)
    states = []
    for session_key, codes in sessions:
        state = new_session_state(session_key, codes, inputs, ctx)
        states.append(state)
        problem = seat_session_ga(state, ctx, rng, deadline, run, progress_callback)
        if problem is not None:
            return finish(OUTCOME_SEARCH_LIMIT, None, [problem], states, ctx, run, started)

    run["stopped_by"] = "all_sessions_seated"
    plan = []
    for state in states:
        plan += materialise_session(state, ctx)
    violations = verify_seating(to_raw_inputs(inputs, None), timetable_to_dicts(timetable),
                                seating_to_dicts(plan), gap)
    if violations:
        # Trust the verifier (hard rule 8): release nothing.
        return finish(OUTCOME_SEARCH_LIMIT, None, violations, states, ctx, run, started)
    return finish(OUTCOME_VERIFIED, plan, [], states, ctx, run, started)


def finish(outcome, plan, violations, states, ctx, run, started):
    """Build the SolverResult (a plan only when verified, hard rule 3) with the stats:
    rooms used, seats used and utilisation as in backtracking (D21), plus the GA
    numbers (total generations, generations per session, best values, stop reason)."""
    if ctx is None:
        stats = {"sessions": run["sessions"], "rooms_used": 0, "seats_used": 0,
                 "seat_utilisation": 0.0}
    else:
        stats = seating_stats(states, ctx, run, plan)
        del stats["nodes"]
        del stats["session_nodes"]
    stats["generations"] = run["generations"]
    stats["session_generations"] = run["session_generations"]
    stats["best_violations"] = run["best_violations"]
    stats["best_cost"] = run["best_cost"]
    stats["stopped_by"] = run["stopped_by"]
    duration = clock.perf_counter() - started
    return SolverResult(outcome, "ga", plan, violations, duration, stats)
