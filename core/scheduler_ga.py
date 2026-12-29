"""Timetable solver by a genetic algorithm (GA) (T2-T6, ALGORITHMS, OUTCOMES).

The idea in plain words: instead of building ONE timetable course by course (like
backtracking), we keep a whole POPULATION of complete timetables, most of them wrong.
Each generation we pick good timetables as parents, mix them (crossover), change them
a little at random (mutation), fix a few obvious mistakes (repair), and keep the best
ones (elitism). Over the generations the population gets better.

  - individual : one complete timetable
  - gene       : the slot (date, session_index) of ONE course (D1); the courses are
                 always listed in the same fixed order (sorted course_code), so gene k
                 always belongs to course k
  - fitness    : (hard violations, T6 soft cost), compared lexicographically: a
                 timetable with fewer broken hard rules always wins; the soft cost only
                 decides between timetables with the same number of hard violations
                 ("rank by hard violations first, then soft cost", ALGORITHMS)
      hard = T4 problems: for each student and day, every exam beyond 2, plus every
                 pair of exams whose session indices differ by less than 2
           + T5 problems: for each session, 1 if the students exceed the campus seats,
                 1 if the flagged students exceed the accessible seats, 1 if there are
                 more courses than 2 x rooms, 1 if there are more courses with a
                 flagged student than 2 x accessible rooms (D3, D24; a necessary
                 condition only)
      soft = T6 cost: alpha * exam days used + beta * students with two exams on one
                 day or on calendar-adjacent dates (D2)

The GA can never PROVE that no timetable exists (it does not try every timetable), so
it never returns "proven_infeasible". If its best timetable still breaks a hard rule,
or the verifier rejects it, the outcome is "search_limit" and no plan is released.
"""

import random
import time as clock

from core.models import (OUTCOME_PROVEN_INFEASIBLE, OUTCOME_SEARCH_LIMIT, OUTCOME_VERIFIED,
                         SolverResult, TimetableEntry, timetable_to_dicts, to_raw_inputs)
from core.scheduler_backtracking import (added_cost, build_context, build_entries,
                                         check_sessions_seatable, has_flagged,
                                         impossible_before_search, new_assignment, place, reason,
                                         student_is_affected, unplace)
from core.sessions import exam_end, session_start
from core.verifier import verify_timetable

# GA settings fixed by the spec (ALGORITHMS).
POPULATION_SIZE = 100
TOURNAMENT_SIZE = 3
CROSSOVER_RATE = 0.90
MUTATION_RATE = 0.20
ELITE_COUNT = 2
MAX_GENERATIONS = 500

# Repair: at most this many broken courses are moved per child (see repair()).
REPAIR_COURSES = 3

# Early stop: once the best timetable breaks no hard rule, we keep going only while its
# T6 cost keeps improving. If the cost has not gone down for this many generations we
# stop. Why: the GA can never prove a cost is the lowest possible, so without this rule
# every run on easy data would use all 500 generations (or the whole time limit) for
# little or no gain. 30 generations = 3000 new timetables tried without any progress.
PATIENCE_GENERATIONS = 30


# ===========================================================================
# 1. Facts the GA needs, computed once
# ===========================================================================

def build_ga_context(inputs, settings):
    """The backtracking context (courses, slots, sizes, limits, T6 weights) plus, for
    every student, the positions of their courses in the fixed course order.

    Output: the dict of scheduler_backtracking.build_context with one extra key
      courses_of_student  list of lists of course positions (one list per student)
    """
    ctx = build_context(inputs, settings)
    ctx["inputs"] = inputs
    ctx["settings"] = settings
    ctx["seating_cache"] = {}
    position = {code: k for k, code in enumerate(ctx["courses"])}
    by_student = {}
    for code in ctx["courses"]:
        for roll in ctx["students_of"][code]:
            by_student.setdefault(roll, []).append(position[code])
    ctx["courses_of_student"] = [by_student[roll] for roll in sorted(by_student)]
    return ctx


# ===========================================================================
# 2. Fitness: count hard violations (T4, T5) and the soft cost (T6)
# ===========================================================================

def slot_problems(genes, ctx):
    """T5 (D3, D24): count the overfull sessions and remember the courses in them.

    Output: (number of problems, set of course positions involved).
    """
    load = {}
    flagged = {}
    flagged_courses = {}
    members = {}
    for k, slot in enumerate(genes):
        code = ctx["courses"][k]
        load[slot] = load.get(slot, 0) + ctx["size"][code]
        flagged[slot] = flagged.get(slot, 0) + ctx["flagged"][code]
        flagged_courses[slot] = flagged_courses.get(slot, 0) + has_flagged(code, ctx)
        members.setdefault(slot, []).append(k)
    problems = 0
    bad = set()
    for slot, courses_here in members.items():
        broken = 0
        if load[slot] > ctx["total_seats"]:
            broken += 1           # T5: not enough usable seats
        if flagged[slot] > ctx["accessible_seats"]:
            broken += 1           # T5/S6: not enough accessible seats
        if len(courses_here) > ctx["max_courses"]:
            broken += 1           # T5/S3: at most two courses per room
        if flagged_courses[slot] > ctx["max_flagged_courses"]:
            broken += 1           # T5/D24: flagged students only fit in accessible
                                  # rooms, and each holds at most two courses (S3)
        if broken:
            problems += broken
            bad.update(courses_here)
    return problems, bad


def day_problems(entries):
    """T4 (D1): problems of ONE student on ONE day.

    Input: list of (session_index, course position) for that student and day.
    Every exam beyond the second is one problem, and so is every pair of exams with
    no full session between them (indices differ by less than 2).
    """
    problems = max(0, len(entries) - 2)
    for i in range(len(entries)):
        for j in range(i + 1, len(entries)):
            if abs(entries[i][0] - entries[j][0]) < 2:
                problems += 1
    return problems


def evaluate(genes, ctx):
    """The fitness of one timetable.

    Input: genes = list of (date, session_index), one per course in the fixed order.
    Output: (hard violations, soft cost, set of course positions that break a hard
    rule). The pair (hard, soft) is the fitness; smaller is better on both.
    """
    hard, bad = slot_problems(genes, ctx)
    affected = 0
    for course_positions in ctx["courses_of_student"]:
        by_day = {}
        for k in course_positions:
            day, index = genes[k]
            by_day.setdefault(day, []).append((index, k))
        for entries in by_day.values():
            if len(entries) < 2:
                continue
            problems = day_problems(entries)
            if problems:
                hard += problems
                for index, k in entries:
                    bad.add(k)
        if student_is_affected(by_day, ctx.get("rest_window", 1)):        # T6/D2: same day or within rest window
            affected += 1
    if hard == 0 and ctx.get("inputs") is not None:
        by_slot = {}
        for k, slot in enumerate(genes):
            by_slot.setdefault(slot, []).append(k)
        durations = ctx["duration"]
        for (day, idx), course_indices in by_slot.items():
            if len(course_indices) <= 1 and not ctx["inputs"].blocked:
                continue
            start = session_start(ctx["settings"], ctx["inputs"].courses, idx)
            sess_entries = [
                TimetableEntry(
                    course_code=ctx["courses"][k],
                    date=day,
                    session_index=idx,
                    start=start,
                    end=exam_end(start, durations[ctx["courses"][k]]),
                    student_count=ctx["size"][ctx["courses"][k]],
                )
                for k in course_indices
            ]
            ok, outcome, _ = check_sessions_seatable(
                sess_entries, ctx["inputs"], ctx["settings"],
                per_session_limit=0.5, cache=ctx.get("seating_cache"),
            )
            if not ok and outcome == OUTCOME_PROVEN_INFEASIBLE:
                hard += 1
                bad.update(course_indices)
    days_used = len(set(day for day, index in genes))
    cost = ctx["alpha"] * days_used + ctx["beta"] * affected
    return hard, cost, bad


def make_individual(genes, ctx):
    """Bundle genes with their fitness so it is computed only once.
    Output: dict {"genes", "hard", "cost", "bad"}."""
    hard, cost, bad = evaluate(genes, ctx)
    return {"genes": genes, "hard": hard, "cost": cost, "bad": bad}


def fitness(individual):
    """The value we rank by: hard violations first, then soft cost (lexicographic)."""
    return (individual["hard"], individual["cost"])


# ===========================================================================
# 3. The genetic operators
# ===========================================================================

def random_genes(ctx, rng):
    """A completely random timetable: every course gets a random slot."""
    return [rng.choice(ctx["slots"]) for code in ctx["courses"]]


def tournament_select(population, rng):
    """Tournament selection (size TOURNAMENT_SIZE = 3).

    In plain words: pick 3 timetables at random and let the best of those 3 become a
    parent. Good timetables win more often, but weaker ones still get a chance now
    and then, which keeps the population varied.
    """
    contestants = [rng.choice(population) for i in range(TOURNAMENT_SIZE)]
    best = contestants[0]
    for other in contestants[1:]:
        if fitness(other) < fitness(best):
            best = other
    return best


def uniform_crossover(mother, father, rng):
    """Uniform crossover: the child takes each course's slot from either parent, 50/50.

    Why uniform and not one-point: the courses are listed in code order, so courses
    next to each other in the list have nothing special in common. One-point crossover
    keeps neighbouring genes together, which only helps when neighbours belong
    together. Uniform crossover makes no such assumption.
    """
    child = []
    for k in range(len(mother)):
        if rng.random() < 0.5:
            child.append(mother[k])
        else:
            child.append(father[k])
    return child


def mutate(genes, ctx, rng):
    """Mutation: move ONE random course to a random slot.

    In plain words: a small random change, so the population can reach timetables
    that no parent contains (crossover alone can only reshuffle existing slots).
    """
    if not genes:
        return
    k = rng.randrange(len(genes))
    genes[k] = rng.choice(ctx["slots"])


def slot_conflicts(course, slot, assignment, ctx):
    """How many hard problems `course` would cause in `slot`, against the courses in
    `assignment` (same counting as evaluate(): T4 per student, T5 per limit)."""
    day, position = slot
    problems = 0
    if assignment["load"].get(slot, 0) + ctx["size"][course] > ctx["total_seats"]:
        problems += 1
    if assignment["flagged"].get(slot, 0) + ctx["flagged"][course] > ctx["accessible_seats"]:
        problems += 1
    if assignment["count"].get(slot, 0) + 1 > ctx["max_courses"]:
        problems += 1
    if (assignment["flagged_courses"].get(slot, 0) + has_flagged(course, ctx)
            > ctx["max_flagged_courses"]):
        problems += 1                         # T5/D24: too many flagged courses
    for roll in ctx["students_of"][course]:
        days = assignment["student_days"].get(roll)
        if not days:
            continue
        positions = days.get(day)
        if not positions:
            continue
        if len(positions) >= 2:
            problems += 1                     # T4: a third exam that day
        for other in positions:
            if abs(other - position) < 2:
                problems += 1                 # T4: no full session in between
    return problems


def least_violating_slot(course, assignment, ctx, rng):
    """The slot where `course` causes the fewest hard problems; ties go to the slot that
    raises the T6 cost least, then a random choice (so repairs differ between children)."""
    best_slot = None
    best_key = None
    for slot in ctx["slots"]:
        key = (slot_conflicts(course, slot, assignment, ctx),
               added_cost(course, slot, assignment, ctx), rng.random())
        if best_key is None or key < best_key:
            best_key = key
            best_slot = slot
    return best_slot


def repair(genes, bad, ctx, rng):
    """Repair: fix a few obvious mistakes in a child.

    In plain words: pick up to REPAIR_COURSES courses that break a hard rule (T4 or T5),
    and move each one to the slot where it breaks the fewest rules given where all the
    other courses are. This is a small local fix; the GA still does the main work.
    Changes `genes` in place.
    """
    if not bad:
        return
    chosen = rng.sample(sorted(bad), min(REPAIR_COURSES, len(bad)))
    assignment = new_assignment()
    for k, slot in enumerate(genes):
        place(ctx["courses"][k], slot, assignment, ctx)
    for k in chosen:
        course = ctx["courses"][k]
        unplace(course, assignment, ctx)
        genes[k] = least_violating_slot(course, assignment, ctx, rng)
        place(course, genes[k], assignment, ctx)


def make_child(population, ctx, rng):
    """One new timetable: select two parents, cross them over (probability 0.90,
    otherwise copy the first parent), mutate (probability 0.20), then repair."""
    mother = tournament_select(population, rng)
    father = tournament_select(population, rng)
    if rng.random() < CROSSOVER_RATE:
        genes = uniform_crossover(mother["genes"], father["genes"], rng)
    else:
        genes = list(mother["genes"])
    if rng.random() < MUTATION_RATE:
        mutate(genes, ctx, rng)
    child = make_individual(genes, ctx)
    if child["hard"] > 0:
        repair(genes, child["bad"], ctx, rng)
        child = make_individual(genes, ctx)
    return child


def best_of(population):
    """The individual with the best fitness (first one on ties)."""
    best = population[0]
    for other in population[1:]:
        if fitness(other) < fitness(best):
            best = other
    return best


# ===========================================================================
# 4. The main loop and the outcome
# ===========================================================================

def solve_ga(inputs, settings, time_limit_seconds=60, seed=42, progress_callback=None):
    """Timetable by a genetic algorithm (T2-T6). Output: SolverResult, method "ga".

    Stops after MAX_GENERATIONS, at the time limit, or (early stop) once the best
    timetable breaks no hard rule and its T6 cost has not improved for
    PATIENCE_GENERATIONS generations. progress_callback(generation, best_violations,
    best_cost) is called once per generation (generation 0 = the first population).
    Outcome: "verified" only if the best timetable has 0 hard violations AND passes
    core/verifier.py; otherwise "search_limit" with the reason. Never
    "proven_infeasible": a GA does not search every timetable, so it proves nothing.
    """
    started = clock.perf_counter()
    deadline = started + max(0.0, float(time_limit_seconds))
    rng = random.Random(seed)                 # hard rule 4: all randomness from here
    stats = {"generations": 0, "best_violations": None, "best_cost": None,
             "soft_cost": None, "stopped_by": "time_limit"}
    if clock.perf_counter() >= deadline:      # time limit 0: no search at all
        return search_limit(stats, started, reason("time limit", (
            "The time limit was reached before the genetic algorithm started.")))

    ctx = build_ga_context(inputs, settings)
    problem = impossible_before_search(ctx)
    if problem is not None:
        # A sound proof exists, but the GA reports only what it did: it did not search
        # the space, so the outcome stays "search_limit" (never proven_infeasible).
        stats["stopped_by"] = "pre_check"
        return search_limit(stats, started, problem)

    if not ctx["courses"]:
        stats["soft_cost"] = 0.0
        stats["best_cost"] = 0.0
        return SolverResult(OUTCOME_VERIFIED, "ga", [], [], clock.perf_counter() - started, stats)

    best = evolve(ctx, rng, deadline, stats, progress_callback)
    if best is None or best["hard"] > 0:
        return search_limit(stats, started, no_plan_reason(best, stats))
    plan = build_entries(dict(zip(ctx["courses"], best["genes"])), inputs, settings)
    stats["soft_cost"] = best["cost"]
    violations = verify_timetable(
        to_raw_inputs(inputs, settings), timetable_to_dicts(plan), reported_cost=best["cost"]
    )
    if not violations:
        check_deadline = max(deadline, clock.perf_counter() + 2.0)
        ok, _outcome, err = check_sessions_seatable(
            plan, inputs, settings, deadline=check_deadline,
            per_session_limit=1.0, cache=ctx["seating_cache"],
        )
        if not ok:
            violations = [err]
    duration = clock.perf_counter() - started
    if violations:
        # Trust the verifier (hard rule 8): release nothing.
        return SolverResult(OUTCOME_SEARCH_LIMIT, "ga", None, violations, duration, stats)
    return SolverResult(OUTCOME_VERIFIED, "ga", plan, [], duration, stats)


def evolve(ctx, rng, deadline, stats, progress_callback):
    """Run the generations. Returns the best individual found (None if time ran out
    before the first population was complete). Fills in `stats`."""
    population = []
    while len(population) < POPULATION_SIZE:
        if clock.perf_counter() >= deadline:
            stats["stopped_by"] = "time_limit"
            return best_of(population) if population else None
        genes = random_genes(ctx, rng)
        individual = make_individual(genes, ctx)
        if individual["hard"] > 0:
            repair(genes, individual["bad"], ctx, rng)
            individual = make_individual(genes, ctx)
        population.append(individual)

    best = best_of(population)
    record(stats, 0, best, progress_callback)
    stalled = 0                               # generations without a cheaper valid plan
    for generation in range(1, MAX_GENERATIONS + 1):
        if clock.perf_counter() >= deadline:
            stats["stopped_by"] = "time_limit"
            return best
        next_population = elites(population)
        while len(next_population) < POPULATION_SIZE:
            if clock.perf_counter() >= deadline:
                stats["stopped_by"] = "time_limit"
                return best
            next_population.append(make_child(population, ctx, rng))
        population = next_population
        new_best = best_of(population)
        if best["hard"] == 0 and fitness(new_best) >= fitness(best):
            stalled += 1
        else:
            stalled = 0
        best = new_best
        record(stats, generation, best, progress_callback)
        if best["hard"] == 0 and stalled >= PATIENCE_GENERATIONS:
            stats["stopped_by"] = "patience"
            return best
    stats["stopped_by"] = "max_generations"
    return best


def elites(population):
    """Elitism: the ELITE_COUNT best timetables go to the next generation unchanged.

    In plain words: we never lose the best timetable found so far, so the best
    fitness can only stay the same or get better from one generation to the next.
    """
    ranked = sorted(population, key=fitness)
    return ranked[:ELITE_COUNT]


def record(stats, generation, best, progress_callback):
    """Update the stats and report progress (U4: the UI shows a progress bar)."""
    stats["generations"] = generation
    stats["best_violations"] = best["hard"]
    stats["best_cost"] = best["cost"]
    if progress_callback is not None:
        progress_callback(generation, best["hard"], best["cost"])


def no_plan_reason(best, stats):
    """Explain in plain words why the GA has no plan to release."""
    if best is None:
        return reason("time limit", "The time limit was reached before the first "
                                    "population of timetables was built.")
    return reason("T4/T5", (
        "The genetic algorithm stopped (%s) after %d generations; its best timetable "
        "still breaks %d hard rule(s) (T4 student limits or T5 capacity). This does not "
        "prove that no timetable exists. Try a longer time limit or MRV + forward "
        "checking." % (stats["stopped_by"].replace("_", " "), stats["generations"],
                       best["hard"])))


def search_limit(stats, started, why):
    """A "search_limit" result with no plan and the reason."""
    return SolverResult(OUTCOME_SEARCH_LIMIT, "ga", None, [why],
                        clock.perf_counter() - started, stats)
