"""Timetable solvers by backtracking (T1-T6): a plain baseline and MRV + forward checking.

The problem as a CSP (constraint satisfaction problem):
  - variables : the courses (one exam each, T3)
  - values    : the slots (date, session_index) of the exam period (T2, D1)
  - hard rules: T4 (a student sits at most 2 exams a day, with at least one full
                session between them, so same-day session indices differ by >= 2)
                T5 (each session fits the campus seats, the accessible seats,
                at most 2 courses per room, and at most 2 courses with flagged
                students per accessible room - a necessary condition only, D3, D24)
  - soft goal : T6 cost = alpha * exam days used + beta * students with two exams on
                one day or on calendar-adjacent dates (each student counted once, D2)

Two solvers share the same small helpers:
  solve_plain  - fixed course order, fixed slot order, stops at the FIRST valid
                 timetable (the baseline, D16).
  solve_mrv_fc - picks the most constrained course first (MRV), crosses out slots that
                 became impossible after every choice (forward checking), and keeps
                 searching for cheaper timetables (branch-and-bound) until the search
                 space is exhausted, no better timetable has turned up for
                 PATIENCE_SECONDS, or the time limit is reached (D16, refined in Phase 3).

Every plan is checked by core/verifier.py before it is returned (hard rule 3).
The verifier never imports this file; this file imports the verifier.
"""

import math
import time as clock
from datetime import timedelta

from core.models import (OUTCOME_PROVEN_INFEASIBLE, OUTCOME_SEARCH_LIMIT, OUTCOME_VERIFIED,
                         SolverResult, TimetableEntry, timetable_to_dicts, to_raw_inputs)
from core.sessions import (all_sessions, campus_capacity, exam_end, is_accessible_room,
                           session_start)
from core.verifier import verify_timetable

ONE_DAY = timedelta(days=1)

# D16 refinement (lead decision, Phase 3): once MRV + FC has a valid timetable it keeps
# improving it only while improvements keep coming. If no cheaper timetable is found for
# this many seconds it stops. Why: on realistic data branch-and-bound can rarely PROVE the
# best timetable is optimal (the tree is too big), so without this rule every run would
# last the full time limit, and the user would wait a minute for little or no gain.
PATIENCE_SECONDS = 5.0


# ===========================================================================
# 1. The problem context: everything the search needs, computed once
# ===========================================================================

def rest_day_window(beta):
    """Calendar-day span treated as insufficient rest between two exams of one student.

    beta <= 0 -> 0 (rest days ignored);
    0 < beta <= 1 -> 1 (same day or consecutive days, i.e., < 1 full rest day);
    1 < beta <= 2 -> 2 (fewer than 2 full rest days between exams);
    2 < beta <= 3 -> 3 (fewer than 3 full rest days between exams).
    """
    b = float(beta)
    if b <= 0.0:
        return 0
    return max(1, math.ceil(b))


def build_context(inputs, settings):
    """Collect the facts the search looks up again and again (T2, T4, T5).

    Inputs: ExamInputs and TimetableSettings.
    Output: a plain dict with
      courses        sorted course codes (the fixed course order)
      duration       {course: minutes}
      students_of    {course: list of roll numbers}  (duplicates removed)
      size           {course: number of students}
      flagged        {course: number of students needing an accessible seat (S6)}
      neighbours     {course: set of courses that share at least one student (T4)}
      slots          every (date, session_index), in date then index order (T2)
      slot_order     {slot: position in that order} (used to break ties)
      total_seats, accessible_seats, max_courses   the per-session limits of T5 (D3)
      max_flagged_courses  the D24 limit: 2 x accessible rooms
      alpha, beta    the T6 weights
    """
    courses = sorted(course.course_code for course in inputs.courses)
    duration = {course.course_code: course.duration_minutes for course in inputs.courses}
    flagged_rolls = set(s.roll_no for s in inputs.students if s.requires_accessible_ground_floor)

    students_of = {}
    flagged = {}
    for code in courses:
        rolls = []
        seen = set()
        for roll in inputs.attendance.get(code, []):
            if roll not in seen:
                seen.add(roll)
                rolls.append(roll)
        students_of[code] = rolls
        flagged[code] = sum(1 for roll in rolls if roll in flagged_rolls)
    size = {code: len(students_of[code]) for code in courses}

    neighbours = find_neighbours(courses, students_of)

    # Duplicate dates (if any) would create duplicate slots, so keep each slot once.
    slots = []
    for slot in all_sessions(settings, inputs.courses):
        if slot not in slots:
            slots.append(slot)
    slot_order = {slot: position for position, slot in enumerate(slots)}

    # D3/D18: per-session limits under the configured gap, col_gap, max_courses_per_room & layout.
    # Passing these is a NECESSARY condition; MRV seating verifies feasibility before release (T4).
    gap = int(getattr(settings, "gap", 1))
    col_gap = int(getattr(settings, "col_gap", 0))
    max_c = int(getattr(settings, "max_courses_per_room", 2))
    seating_layout = str(getattr(settings, "seating_layout", "row_alternating"))
    capacity = campus_capacity(
        inputs, gap=gap, col_gap=col_gap, seating_layout=seating_layout
    )
    return {
        "courses": courses,
        "duration": duration,
        "students_of": students_of,
        "size": size,
        "flagged": flagged,
        "neighbours": neighbours,
        "slots": slots,
        "slot_order": slot_order,
        "gap": gap,
        "col_gap": col_gap,
        "max_courses_per_room": max_c,
        "seating_layout": seating_layout,
        "total_seats": capacity["total_seats"],
        "accessible_seats": capacity["accessible_seats"],
        "max_courses": max_c * capacity["room_count"],
        "max_flagged_courses": max_c * count_accessible_rooms(inputs),
        "alpha": settings.alpha,
        "beta": settings.beta,
        "rest_window": rest_day_window(settings.beta),
    }


def count_accessible_rooms(inputs):
    """S6/D24: how many rooms may hold flagged students (floor 0, ramp + medical help)."""
    count = 0
    for room in inputs.rooms:
        if is_accessible_room(room, inputs.buildings):
            count += 1
    return count


def has_flagged(course, ctx):
    """D24: 1 if the course has at least one flagged student (S6), else 0."""
    if ctx["flagged"].get(course, 0) > 0:
        return 1
    return 0


def find_neighbours(courses, students_of):
    """T4: two courses are neighbours when at least one student takes both.

    Only neighbours can break T4 for each other, so forward checking only has to look
    at the neighbours of the course it just placed.
    Output: {course: set of neighbour courses}.
    """
    courses_of_student = {}
    for code in courses:
        for roll in students_of[code]:
            courses_of_student.setdefault(roll, []).append(code)
    neighbours = {code: set() for code in courses}
    for codes in courses_of_student.values():
        for a in codes:
            for b in codes:
                if a != b:
                    neighbours[a].add(b)
    return neighbours


# ===========================================================================
# 2. The partial assignment and its bookkeeping
# ===========================================================================

def new_assignment():
    """Return an empty partial assignment with its running totals.

    Keeping totals up to date as courses are placed and removed (instead of recounting
    the whole timetable) is what makes each consistency check fast.
      slot_of       {course: (date, position)}
      load          {slot: students in that session}             (T5)
      flagged       {slot: flagged students in that session}     (T5, S6)
      count         {slot: courses in that session}              (T5, 2 per room)
      flagged_courses {slot: courses with a flagged student}     (T5, D24)
      student_days  {roll: {date: list of session positions}}    (T4, T6)
      day_count     {date: courses on that date}                 (T6 exam days used)
      affected      set of students with two exams on one day or on adjacent dates (T6)
    A "position" is the session index. The clash module also places exams that start
    off the session grid; their position is a fraction (see core/clash.py).
    """
    return {"slot_of": {}, "load": {}, "flagged": {}, "count": {}, "flagged_courses": {},
            "student_days": {}, "day_count": {}, "affected": set()}


def student_is_affected(days, rest_window=1):
    """T6/D2: True if a student has two exams on one day or within `rest_window` days.

    Input: {date: list of positions} for one student, integer rest_window (from beta).
    """
    if rest_window <= 0:
        return False
    for day, positions in days.items():
        if len(positions) >= 2:
            return True
    sorted_days = sorted(days)
    for idx in range(len(sorted_days) - 1):
        if (sorted_days[idx + 1] - sorted_days[idx]).days <= rest_window:
            return True
    return False


def place(course, slot, assignment, ctx):
    """Put `course` into `slot` and update every running total."""
    day, position = slot
    rw = ctx.get("rest_window", 1)
    assignment["slot_of"][course] = slot
    assignment["load"][slot] = assignment["load"].get(slot, 0) + ctx["size"].get(course, 0)
    assignment["flagged"][slot] = assignment["flagged"].get(slot, 0) + ctx["flagged"].get(course, 0)
    assignment["count"][slot] = assignment["count"].get(slot, 0) + 1
    assignment["flagged_courses"][slot] = (assignment["flagged_courses"].get(slot, 0)
                                           + has_flagged(course, ctx))
    assignment["day_count"][day] = assignment["day_count"].get(day, 0) + 1
    for roll in ctx["students_of"].get(course, []):
        days = assignment["student_days"].setdefault(roll, {})
        days.setdefault(day, []).append(position)
        if student_is_affected(days, rw):
            assignment["affected"].add(roll)


def unplace(course, assignment, ctx):
    """Take `course` out of its slot again (the undo step of backtracking)."""
    slot = assignment["slot_of"].pop(course)
    day, position = slot
    rw = ctx.get("rest_window", 1)
    assignment["load"][slot] -= ctx["size"][course]
    assignment["flagged"][slot] -= ctx["flagged"][course]
    assignment["count"][slot] -= 1
    assignment["flagged_courses"][slot] -= has_flagged(course, ctx)
    assignment["day_count"][day] -= 1
    if assignment["day_count"][day] == 0:
        del assignment["day_count"][day]
    for roll in ctx["students_of"][course]:
        days = assignment["student_days"][roll]
        days[day].remove(position)
        if not days[day]:
            del days[day]
        if student_is_affected(days, rw):
            assignment["affected"].add(roll)
        else:
            assignment["affected"].discard(roll)


# ===========================================================================
# 3. Consistency check (hard rules T4 and T5) and cost (soft rule T6)
# ===========================================================================

def capacity_is_ok(course, slot, assignment, ctx):
    """T5 (D3, D24): would the session still fit the campus with `course` added?

    Four necessary conditions: students <= usable seats, flagged students <= accessible
    seats, courses <= 2 x rooms (a room holds at most 2 courses, S3), and courses with
    a flagged student <= 2 x accessible rooms (D24: every flagged student must sit in an
    accessible room, S6, and each of those rooms also holds at most 2 courses, S3).
    """
    if assignment["load"].get(slot, 0) + ctx["size"].get(course, 0) > ctx["total_seats"]:
        return False
    if assignment["flagged"].get(slot, 0) + ctx["flagged"].get(course, 0) > ctx["accessible_seats"]:
        return False
    if assignment["count"].get(slot, 0) + 1 > ctx["max_courses"]:
        return False
    if (assignment["flagged_courses"].get(slot, 0) + has_flagged(course, ctx)
            > ctx["max_flagged_courses"]):
        return False
    return True


def students_are_ok(course, slot, assignment, ctx):
    """T4 (D1): would every student of `course` still be fine with it in `slot`?

    A student may already have at most 1 exam that day, and that exam's session index
    must differ from this one by at least 2 (one full session in between).
    """
    day, position = slot
    for roll in ctx["students_of"].get(course, []):
        days = assignment["student_days"].get(roll)
        if days is None:
            continue
        positions = days.get(day)
        if not positions:
            continue
        if len(positions) >= 2:
            return False          # T4: this would be a third exam on one day
        for other in positions:
            if abs(other - position) < 2:
                return False      # T4: no full session between the two exams
    return True


def slot_is_consistent(course, slot, assignment, ctx):
    """True if `course` can go into `slot` without breaking T4 or T5 against the
    courses already placed in the partial assignment. (T2 always holds: every slot
    comes from all_sessions, and T3 holds because each course gets one slot.)"""
    return capacity_is_ok(course, slot, assignment, ctx) and students_are_ok(course, slot, assignment, ctx)


def partial_cost(assignment, ctx):
    """T6 cost of the courses placed so far.

    Adding a course can only add a new exam day or make more students "affected", never
    fewer, so this number never goes down as the timetable grows. That is why it is a
    safe lower bound for branch-and-bound.
    """
    return ctx["alpha"] * len(assignment["day_count"]) + ctx["beta"] * len(assignment["affected"])


def added_cost(course, slot, assignment, ctx):
    """T6: how much the cost goes up if `course` is placed in `slot`.

    alpha if the date is not used yet, plus beta for each student of the course who is
    not yet counted and would now have an exam on the same day or an adjacent date.
    """
    day = slot[0]
    cost = 0.0
    if assignment["day_count"].get(day, 0) == 0:
        cost += ctx["alpha"]
    rw = ctx.get("rest_window", 1)
    if rw <= 0 or ctx["beta"] <= 0:
        return cost
    newly_affected = 0
    for roll in ctx["students_of"].get(course, []):
        if roll in assignment["affected"]:
            continue
        days = assignment["student_days"].get(roll)
        if not days:
            continue
        if any(abs((day - other_day).days) <= rw for other_day in days):
            newly_affected += 1
    return cost + ctx["beta"] * newly_affected


def timetable_cost(timetable, inputs, settings):
    """T6: alpha * (exam days used) + beta * (students with two exams on one day or within
    rest_day_window(beta) calendar days). Each affected student is counted once (D2).

    Inputs: list of TimetableEntry, ExamInputs, TimetableSettings. Output: float.
    """
    days_used = set(entry.date for entry in timetable)
    dates_of_student = {}
    for entry in timetable:
        for roll in set(inputs.attendance.get(entry.course_code, [])):
            dates_of_student.setdefault(roll, []).append(entry.date)
    rw = rest_day_window(settings.beta)
    affected = 0
    if rw > 0:
        for dates in dates_of_student.values():
            days = {}
            for day in dates:
                days.setdefault(day, []).append(0)
            if student_is_affected(days, rw):
                affected += 1
    return settings.alpha * len(days_used) + settings.beta * affected


# ===========================================================================
# 4. Turning an assignment into a timetable, and the final verdict
# ===========================================================================

def build_entries(slot_of, inputs, settings):
    """Turn {course: (date, index)} into TimetableEntry objects.

    start = session start (T2); end = start + the course's OWN duration (D9);
    student_count = enrolment (D22). Sorted by date, session, course.
    """
    durations = {course.course_code: course.duration_minutes for course in inputs.courses}
    course_meta = {course.course_code: course for course in inputs.courses}
    entries = []
    for code in sorted(slot_of):
        day, index = slot_of[code]
        start = session_start(settings, inputs.courses, index)
        course_obj = course_meta.get(code)
        entries.append(TimetableEntry(
            course_code=code, date=day, session_index=index, start=start,
            end=exam_end(start, durations[code]),
            student_count=len(set(inputs.attendance.get(code, []))), pinned=False,
            section=getattr(course_obj, "section", "") if course_obj else "",
            teacher_name=getattr(course_obj, "teacher_name", "") if course_obj else ""))
    entries.sort(key=lambda e: (e.date, e.session_index, e.course_code))
    return entries


def reason(rule, detail, check_id=None, session="", location=None):
    """A violation-style dict explaining why no plan was returned."""
    return {
        "check_id": check_id or rule,
        "rule": rule,
        "location": location if location is not None else session,
        "message": detail,
        "session": session,
        "room": "",
        "detail": detail,
    }


def check_sessions_seatable(plan, inputs, settings, deadline=None, per_session_limit=1.0, cache=None):
    """T4: run the MRV seating solver on each session before releasing a timetable."""
    from core.seating_backtracking import solve_mrv_fc as solve_session_seating

    gap = int(getattr(settings, "gap", 1))
    col_gap = int(getattr(settings, "col_gap", 0))
    max_c = int(getattr(settings, "max_courses_per_room", 2))
    seating_layout = str(getattr(settings, "seating_layout", "row_alternating"))
    by_session = {}
    for entry in plan:
        by_session.setdefault((entry.date, entry.start), []).append(entry)

    for (day, start) in sorted(by_session):
        session_entries = by_session[(day, start)]
        active_key = tuple(sorted(
            e.course_code for e in session_entries if inputs.attendance.get(e.course_code)
        ))
        if not active_key:
            continue
        session_str = f"{day.isoformat()} {start.strftime('%H:%M')}"
        if cache is not None and active_key in cache:
            ok, outcome, msg = cache[active_key]
            if not ok:
                return False, outcome, reason("T4", f"Session {session_str}: {msg}",
                                              check_id="VT4", session=session_str)
            continue

        if deadline is not None:
            remaining = deadline - clock.perf_counter()
            if remaining <= 0:
                return False, OUTCOME_SEARCH_LIMIT, reason(
                    "time limit",
                    f"Time limit reached while verifying seating for session {session_str}.",
                    session=session_str,
                )
            limit = min(per_session_limit, remaining)
        else:
            limit = per_session_limit

        res = solve_session_seating(
            inputs, session_entries, gap=gap, max_courses_per_room=max_c,
            time_limit_seconds=limit, col_gap=col_gap, seating_layout=seating_layout,
        )
        if res.outcome == OUTCOME_VERIFIED:
            if cache is not None:
                cache[active_key] = (True, OUTCOME_VERIFIED, "")
        elif res.outcome == OUTCOME_PROVEN_INFEASIBLE:
            msg = (res.violations[0].get("detail") or res.violations[0].get("message")
                   or "Session cannot be seated.") if res.violations else "Session cannot be seated."
            if cache is not None:
                cache[active_key] = (False, OUTCOME_PROVEN_INFEASIBLE, msg)
            return False, OUTCOME_PROVEN_INFEASIBLE, reason(
                "T4", f"Session {session_str}: {msg}", check_id="VT4", session=session_str
            )
        else:
            return False, OUTCOME_SEARCH_LIMIT, reason(
                "T4", f"Session {session_str}: seating verification reached time limit.",
                check_id="VT4", session=session_str,
            )
    return True, OUTCOME_VERIFIED, None


def assignment_sessions_seatable(assignment, inputs, settings, run):
    """Check T4 MRV seating feasibility at a complete search leaf using cached session checks."""
    plan = build_entries(assignment["slot_of"], inputs, settings)
    ok, outcome, err = check_sessions_seatable(
        plan, inputs, settings, deadline=run["deadline"],
        per_session_limit=1.0, cache=run["seating_cache"],
    )
    if ok:
        return True
    if outcome == OUTCOME_SEARCH_LIMIT:
        run["stopped"] = True
    elif outcome == OUTCOME_PROVEN_INFEASIBLE:
        run["seating_why"] = err
    return False


def make_result(method, best, inputs, settings, run, started):
    """Decide the outcome (OUTCOMES section) and build the SolverResult."""
    stats = {"nodes": run["nodes"], "best_cost": run["best_cost"],
             "soft_cost": run["best_cost"],
             "exhausted": run["exhausted"], "solutions_found": run["solutions"],
             "first_solution_seconds": run["first_solution_seconds"],
             "stopped_by": stopped_by(run)}
    if best is not None:
        plan = build_entries(best, inputs, settings)
        cost = timetable_cost(plan, inputs, settings)
        stats["best_cost"] = cost
        stats["soft_cost"] = cost
        violations = verify_timetable(
            to_raw_inputs(inputs, settings), timetable_to_dicts(plan), reported_cost=cost
        )
        if not violations:
            ok, outcome, err = check_sessions_seatable(
                plan, inputs, settings, deadline=run["deadline"],
                per_session_limit=1.0, cache=run["seating_cache"],
            )
            if not ok:
                violations = [err]
        duration = clock.perf_counter() - started
        if not violations:
            return SolverResult(OUTCOME_VERIFIED, method, plan, [], duration, stats)
        return SolverResult(OUTCOME_SEARCH_LIMIT, method, None, violations, duration, stats)
    duration = clock.perf_counter() - started
    if run["exhausted"]:
        why = run.get("why") or run.get("seating_why") or reason("T4/T5", (
            "Every possible timetable was tried; none satisfies T1-T4 with these dates, "
            "times and rooms."))
        return SolverResult(OUTCOME_PROVEN_INFEASIBLE, method, None, [why], duration, stats)
    why = reason("time limit", (
        "The time limit was reached before a valid timetable was found. Try a longer "
        "time limit or MRV + forward checking."))
    return SolverResult(OUTCOME_SEARCH_LIMIT, method, None, [why], duration, stats)


def new_run(time_limit_seconds, started):
    """The search counters shared by both solvers."""
    return {"deadline": started + max(0.0, float(time_limit_seconds)), "nodes": 0,
            "stopped": False, "exhausted": False, "solutions": 0, "best_cost": None,
            "first_solution_seconds": None, "started": started, "why": None,
            "seating_why": None, "seating_cache": {},
            "last_improvement": None, "patience_hit": False}


def out_of_time(run):
    """Check the clock; once time is up, remember it so every level stops."""
    if clock.perf_counter() >= run["deadline"]:
        run["stopped"] = True
    return run["stopped"]


def out_of_patience(run):
    """D16 refinement: True once a timetable exists and no cheaper one has been found
    for PATIENCE_SECONDS. Like the time limit, it is remembered so every level stops."""
    if run["stopped"]:
        return True
    if run["last_improvement"] is None:
        return False            # no timetable yet: keep searching until the time limit
    if clock.perf_counter() - run["last_improvement"] >= PATIENCE_SECONDS:
        run["stopped"] = True
        run["patience_hit"] = True
    return run["stopped"]


def stopped_by(run):
    """Why the search ended, for the stats: "exhausted", "patience" or "time_limit"
    (plain backtracking also has "first_solution": it stops at its first timetable)."""
    if run.get("first_only"):
        return "first_solution"
    if run["exhausted"]:
        return "exhausted"
    if run["patience_hit"]:
        return "patience"
    return "time_limit"


def impossible_before_search(ctx):
    """Quick proofs of infeasibility that need no search (sound, so they may return
    "proven_infeasible"):
      - T2: the daily window fits no session, so there are no slots at all;
      - T5: a course is bigger than the campus on its own (seats, accessible seats);
      - T5/D24: flagged students exist but no room is accessible, or there are more
        courses with flagged students than all sessions can hold (2 per accessible
        room per session, because a room holds at most 2 courses, S3).
    Returns a reason dict, or None if nothing is wrong yet.
    """
    if ctx["courses"] and not ctx["slots"]:
        return reason("T2", "The daily window is too short for even one session of the "
                            "longest exam, so no exam can be placed.")
    for code in ctx["courses"]:
        if ctx["size"][code] > ctx["total_seats"]:
            return reason("T5", "Course %s has %d students but the campus holds only %d "
                                "per session." % (code, ctx["size"][code], ctx["total_seats"]))
        if ctx["flagged"][code] > ctx["accessible_seats"]:
            return reason("T5", "Course %s has %d students who need an accessible seat but "
                                "only %d exist." % (code, ctx["flagged"][code],
                                                    ctx["accessible_seats"]))
    if ctx["courses"] and ctx["max_courses"] == 0:
        return reason("T5", "There are no rooms, so no exam can be seated.")
    flagged_courses = sum(has_flagged(code, ctx) for code in ctx["courses"])
    if flagged_courses > 0 and ctx["max_flagged_courses"] == 0:
        return reason("T5", "%d course(s) have students who need an accessible ground-floor "
                            "seat but no room is accessible (D24, S6)." % flagged_courses)
    if flagged_courses > len(ctx["slots"]) * ctx["max_flagged_courses"]:
        return reason("T5", "%d courses have students who need an accessible seat, but %d "
                            "sessions x %d accessible room(s) x 2 courses hold at most %d "
                            "(D24, S6)." % (flagged_courses, len(ctx["slots"]),
                                            ctx["max_flagged_courses"] // 2,
                                            len(ctx["slots"]) * ctx["max_flagged_courses"]))
    return None


def record_solution(run, assignment, ctx):
    """Remember a complete timetable (and its T6 cost) found by the search."""
    run["solutions"] += 1
    if run["first_solution_seconds"] is None:
        run["first_solution_seconds"] = clock.perf_counter() - run["started"]
    run["best_cost"] = partial_cost(assignment, ctx)
    run["last_improvement"] = clock.perf_counter()
    return dict(assignment["slot_of"])


# ===========================================================================
# 5. Plain backtracking (the baseline)
# ===========================================================================

def solve_plain(inputs, settings, time_limit_seconds=60):
    """Plain backtracking: fixed course order (course_code), fixed slot order (date,
    session index). Rules T2-T5 are hard; T6 is ignored. Stops at the FIRST complete
    consistent timetable (D16). Output: SolverResult with method "plain".
    """
    started = clock.perf_counter()
    run = new_run(time_limit_seconds, started)
    if out_of_time(run):                       # time limit 0: not even one node
        return make_result("plain", None, inputs, settings, run, started)
    ctx = build_context(inputs, settings)
    ctx["inputs"] = inputs
    ctx["settings"] = settings
    problem = impossible_before_search(ctx)
    if problem is not None:
        run["exhausted"] = True
        run["why"] = problem
        return make_result("plain", None, inputs, settings, run, started)

    assignment = new_assignment()
    found = plain_search(0, assignment, ctx, run)
    best = None
    if found:
        best = record_solution(run, assignment, ctx)
        run["first_only"] = True
    elif not run["stopped"]:
        run["exhausted"] = True                # every branch was tried
    return make_result("plain", best, inputs, settings, run, started)


def plain_search(k, assignment, ctx, run):
    """Try every slot, in order, for the k-th course; recurse to the next course.

    Returns True when all courses are placed. On a dead end it undoes its choice and
    tries the next slot (that undo is the "back" in backtracking).
    """
    run["nodes"] += 1
    if out_of_time(run):
        return False
    if k == len(ctx["courses"]):
        return assignment_sessions_seatable(assignment, ctx["inputs"], ctx["settings"], run)
    course = ctx["courses"][k]
    for slot in ctx["slots"]:
        if not slot_is_consistent(course, slot, assignment, ctx):
            continue
        place(course, slot, assignment, ctx)
        if plain_search(k + 1, assignment, ctx, run):
            return True
        unplace(course, assignment, ctx)
        if run["stopped"]:
            return False
    return False


# ===========================================================================
# 6. MRV + forward checking + branch-and-bound
# ===========================================================================

def solve_mrv_fc(inputs, settings, time_limit_seconds=60):
    """Backtracking with MRV, forward checking and branch-and-bound on the T6 cost.

    Hard rules T2-T5 are never broken; among valid timetables it keeps the cheapest one
    found (T6). Stops when the search space is exhausted (the best plan is then optimal),
    when no cheaper timetable has been found for PATIENCE_SECONDS (patience rule), or at
    the time limit; with a plan in hand the outcome is still verified (D16).
    stats["stopped_by"] records which of the three ended the run.
    Output: SolverResult with method "mrv_fc".
    """
    started = clock.perf_counter()
    run = new_run(time_limit_seconds, started)
    if out_of_time(run):
        return make_result("mrv_fc", None, inputs, settings, run, started)
    ctx = build_context(inputs, settings)
    ctx["inputs"] = inputs
    ctx["settings"] = settings
    problem = impossible_before_search(ctx)
    if problem is not None:
        run["exhausted"] = True
        run["why"] = problem
        return make_result("mrv_fc", None, inputs, settings, run, started)

    assignment = new_assignment()
    # Start-up domains: the slots where each course fits on its own (only T5 can fail
    # in an empty timetable).
    domains = {}
    for code in ctx["courses"]:
        domains[code] = set(s for s in ctx["slots"] if slot_is_consistent(code, s, assignment, ctx))
    search = {"best": None, "unassigned": set(ctx["courses"])}
    mrv_search(assignment, domains, ctx, run, search)
    if not run["stopped"]:
        run["exhausted"] = True
    return make_result("mrv_fc", search["best"], inputs, settings, run, started)


def spare_seats(course, domain, assignment, ctx):
    """Tie-breaker for MRV: seats left over in the course's feasible slots after
    placing it there. A small number means the course competes for scarce capacity."""
    spare = 0
    for slot in domain:
        spare += ctx["total_seats"] - assignment["load"].get(slot, 0) - ctx["size"][course]
    return spare


def choose_course_mrv(unassigned, domains, assignment, ctx):
    """MRV ("minimum remaining values"): pick the course with the FEWEST valid slots.

    Ties break by largest enrolment first, then course_code for determinism.
    """
    fewest = min(len(domains[code]) for code in unassigned)
    tied = sorted(code for code in unassigned if len(domains[code]) == fewest)
    if len(tied) == 1:
        return tied[0]
    best_code = None
    best_key = None
    for code in tied:
        key = (-ctx["size"][code], code)
        if best_key is None or key < best_key:
            best_key = key
            best_code = code
    return best_code


def forward_check(course, slot, assignment, domains, unassigned, ctx):
    """Forward checking after `course` was placed in `slot`.

    In plain words: look ahead at the courses still waiting and cross out every slot
    that has just become impossible for them, so we never try it later.
      - neighbours (shared students, T4): every slot on the same date is re-checked; if
        a shared student now has 2 exams that day, the whole day disappears, and slots
        too close to the new exam disappear too;
      - every other course: the chosen slot is re-checked for capacity (T5: seats,
        accessible seats, courses per room, and - D24 - courses with flagged students
        per accessible room, so a session whose accessible rooms are full of
        flagged courses is crossed out for every other course with a flagged student).
    Crossed-out slots are written down in `removed` so the caller can put them back
    when it backtracks. Returns (ok, removed); ok is False when some waiting course has
    no slot left (a "wipe-out"), which means this choice cannot lead to a timetable.
    """
    day = slot[0]
    removed = []
    neighbours = ctx["neighbours"][course]
    for other in unassigned:
        domain = domains[other]
        if other in neighbours:
            to_check = [s for s in domain if s[0] == day]
        elif slot in domain:
            to_check = [slot]
        else:
            to_check = []
        for candidate in to_check:
            if not slot_is_consistent(other, candidate, assignment, ctx):
                domain.discard(candidate)
                removed.append((other, candidate))
        if not domain:
            return False, removed
    return True, removed


def restore(domains, removed):
    """Undo forward checking: put the crossed-out slots back."""
    for code, slot in removed:
        domains[code].add(slot)


def mrv_search(assignment, domains, ctx, run, search):
    """One node of the MRV + forward checking + branch-and-bound search.

    Branch-and-bound in plain words: once we have a valid timetable with cost C, any
    half-built timetable whose cost is already >= C can only get worse (the cost never
    goes down when courses are added), so we stop exploring it.
    Value order: try the slot that raises the T6 cost the least first, so good
    timetables are found early and the bound starts pruning sooner.
    Stops at the time limit, or by the patience rule once a timetable exists.
    """
    run["nodes"] += 1
    if out_of_time(run) or out_of_patience(run):
        return
    unassigned = search["unassigned"]
    if not unassigned:
        if assignment_sessions_seatable(assignment, ctx["inputs"], ctx["settings"], run):
            search["best"] = record_solution(run, assignment, ctx)
        return

    course = choose_course_mrv(unassigned, domains, assignment, ctx)
    base = partial_cost(assignment, ctx)
    choices = []
    for slot in domains[course]:
        choices.append((added_cost(course, slot, assignment, ctx), ctx["slot_order"][slot], slot))
    choices.sort()

    unassigned.discard(course)
    saved_domain = domains.pop(course)
    for extra, _, slot in choices:
        if run["best_cost"] is not None and base + extra >= run["best_cost"]:
            break                       # bound: this and every later choice cannot win
        place(course, slot, assignment, ctx)
        ok, removed = forward_check(course, slot, assignment, domains, unassigned, ctx)
        if ok:
            mrv_search(assignment, domains, ctx, run, search)
        restore(domains, removed)
        unplace(course, assignment, ctx)
        if run["stopped"]:
            break
    domains[course] = saved_domain
    unassigned.add(course)
