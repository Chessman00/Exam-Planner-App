"""Seating solvers by backtracking (S1-S7): a plain baseline and MRV + forward checking.

The problem as a CSP, solved one exam session at a time (S1: same date + start time):
  - variables : the rooms of the campus
  - values    : a "room plan" (D4, D11): the room stays empty, OR it holds one course
                from a start row, OR it holds a pair of courses from a start row with
                their rows alternating A-B-A-B (S3). The occupied rows are
                start, start + (gap+1), ... (S4), from sessions.pattern_positions.
  - goal      : every student of every course of the session gets a seat (S2), and
                every flagged student gets a seat in an accessible room (S6).

How many students a plan seats (the "greedy fill", D5):
  - one course: as many of its waiting students as its rows hold;
  - two courses: the course needing more rows leads (gets rows 1, 3, 5 ... of the
    pattern), and the two row counts differ by at most 1 (D11); the bigger one is
    trimmed if needed;
  - S6 reserve: in a room that is NOT accessible a course may only take the students
    that do not still need an accessible seat. So a course always keeps enough waiting
    students to cover its flagged students, and once every student has a place the
    flagged students are guaranteed to fit in accessible rooms.
Because only these counts matter to the rest of the search, two plans of one room that
seat the same numbers are treated as one value (the first one, lowest start row, wins).

Once every session has room plans, students are put into actual seats (materialise):
flagged students first into the accessible rooms that host their course (S6), then
everybody else in name order in the fixed room order (D5); inside a room each course
block is sorted by name (case-insensitive, then roll_no) and fills its rows front to
back, left to right, skipping blocked seats (S5).

Two solvers share these helpers:
  solve_plain  - fixed room order, fixed value order, first solution per session; a rule
                 is only checked once all its rooms have a plan (no look-ahead).
  solve_mrv_fc - MRV picks the room with the fewest useful plans, values seating the most
                 students go first, and forward checking stops hopeless branches early.

All sessions are seated in one run with one shared deadline (S7). If any session fails,
NOTHING is released and the report names that session. A finished plan is always checked
by core/verifier.py (hard rule 3); the verifier never imports this file.
"""

import time as clock

from core.models import (OUTCOME_PROVEN_INFEASIBLE, OUTCOME_SEARCH_LIMIT, OUTCOME_VERIFIED,
                         SeatAssignment, SolverResult, format_time, seating_to_dicts,
                         timetable_to_dicts, to_raw_inputs)
from core.sessions import (best_usable_seats, blocked_set_for_room, is_accessible_room,
                           pattern_positions, room_order_key, usable_columns_in_row,
                           usable_seats_in_row)
from core.verifier import verify_seating


# ===========================================================================
# 1. Sessions, rooms and students: facts computed once per run
# ===========================================================================

def session_label(session_key):
    """The text that names a session in reports, e.g. "2026-01-12 09:00"."""
    exam_date, start = session_key
    return exam_date.isoformat() + " " + format_time(start)


def group_sessions(timetable):
    """S1: exams with the same date and start time form one session.

    Input: list of TimetableEntry. Output: list of ((date, start), [course codes]) in
    date then start order; course codes sorted and each listed once.
    """
    groups = {}
    for entry in timetable:
        codes = groups.setdefault((entry.date, entry.start), [])
        if entry.course_code not in codes:
            codes.append(entry.course_code)
    result = []
    for key in sorted(groups):
        result.append((key, sorted(groups[key])))
    return result


def describe_room(index, room, inputs, gap):
    """Everything the search needs to know about one room (S2, S4, S6, D4).

    Output dict:
      index       position in the fixed room order (D12)
      room        the Room object
      blocked     set of blocked (row, column) seats (S2)
      accessible  True if flagged students may sit here (S6)
      best        most students the room can hold in one session (D3)
      starts      list of (start_row, occupied-row positions) with at least one position
      row_seats   {row: usable seats in that row}
    """
    blocked = blocked_set_for_room(room, inputs.blocked)
    starts = []
    for start_row in range(1, room.rows + 1):
        positions = pattern_positions(room, blocked, start_row, gap)
        if positions:
            starts.append((start_row, positions))
    row_seats = {}
    for row in range(1, room.rows + 1):
        row_seats[row] = usable_seats_in_row(room, blocked, row)
    return {"index": index, "room": room, "blocked": blocked,
            "accessible": is_accessible_room(room, inputs.buildings),
            "best": best_usable_seats(room, blocked, gap), "starts": starts,
            "row_seats": row_seats}


def build_seating_context(inputs, gap=1):
    """Collect the run-wide facts: rooms in fixed order (D12), students by roll number,
    who is flagged (S6) and where the last accessible room sits in the room order.
    Output: a plain dict."""
    rooms = sorted(inputs.rooms, key=room_order_key)
    room_infos = []
    for index, room in enumerate(rooms):
        room_infos.append(describe_room(index, room, inputs, gap))
    students = {}
    for student in inputs.students:
        students[student.roll_no] = student
    flagged_rolls = set(s.roll_no for s in inputs.students if s.requires_accessible_ground_floor)
    last_accessible = -1                 # position of the last accessible room, -1 if none
    for info in room_infos:
        if info["accessible"]:
            last_accessible = info["index"]
    return {"rooms": room_infos, "students": students, "flagged_rolls": flagged_rolls,
            "gap": gap, "last_accessible": last_accessible}


def new_session_state(session_key, codes, inputs, ctx):
    """The running totals of one session's search.

      remaining         {course: students still without a place}
      flagged           {course: flagged students of the course} (S6)
      accessible_given  {course: places given to the course in accessible rooms}
      plans             {room index: plan} for rooms that hold somebody
    """
    students_of = {}
    flagged = {}
    for code in codes:
        rolls = []
        for roll in inputs.attendance.get(code, []):
            if roll not in rolls:
                rolls.append(roll)
        students_of[code] = rolls
        flagged[code] = sum(1 for roll in rolls if roll in ctx["flagged_rolls"])
    return {"key": session_key, "label": session_label(session_key), "courses": list(codes),
            "students_of": students_of, "flagged": flagged,
            "remaining": {code: len(students_of[code]) for code in codes},
            "accessible_given": {code: 0 for code in codes}, "plans": {}, "nodes": 0}


def flagged_need(state, code):
    """S6: flagged students of `code` who do not yet have an accessible place."""
    return max(0, state["flagged"][code] - state["accessible_given"][code])


def available_in_room(state, code, room_info):
    """How many of the course's waiting students this room may take (S6 reserve).

    An accessible room may take any waiting student. Any other room must leave behind
    enough students to cover the course's flagged students who still need an
    accessible seat, so those seats are "reserved first" (S6).
    """
    if room_info["accessible"]:
        return state["remaining"][code]
    return state["remaining"][code] - flagged_need(state, code)


def flagged_still_waiting(state):
    """S6: True if some course still has flagged students without an accessible place."""
    for code in state["courses"]:
        if flagged_need(state, code) > 0:
            return True
    return False


def total_remaining(state):
    """Students of the session who still have no place."""
    return sum(state["remaining"].values())


# ===========================================================================
# 2. Room plans (the values of a room variable) and the greedy fill
# ===========================================================================

def seats_in_rows(rows, room_info):
    """Usable seats in a list of rows (S2: blocked seats do not count)."""
    return sum(room_info["row_seats"][row] for row in rows)


def rows_needed(rows, room_info, students):
    """How many of `rows`, taken front to back, are needed to seat `students`
    (at most all of them)."""
    used = 0
    seats = 0
    for row in rows:
        if seats >= students:
            break
        used += 1
        seats += room_info["row_seats"][row]
    return used


def fill_counts(room_info, positions, codes, available):
    """The greedy fill of one room plan (D5, D11).

    Inputs: the room, the occupied-row positions of the start row, one or two course
    codes, and {code: students the room may take}.
    Output: list of parts (course, students seated, rows used), or None if the plan
    is not worth trying (it seats nobody, or a pair that cannot alternate).

    One course takes the rows it needs, front to back.
    Two courses alternate A-B-A-B (S3). The FIRST code leads (it gets positions
    1, 3, 5, ...); callers offer both orders (see pair_orders). The leader may have at
    most one row more than the other course and never fewer (D11), so the bigger one
    is trimmed to fit that rule.
    Every row handed out holds at least one student, so the occupied rows really are
    exactly gap+1 apart (S4).
    """
    if len(codes) == 1:
        code = codes[0]
        used = rows_needed(positions, room_info, available[code])
        rows = positions[:used]
        count = min(available[code], seats_in_rows(rows, room_info))
        if count <= 0:
            return None
        return [(code, count, rows)]

    first, second = codes
    lead_slots = positions[0::2]
    follow_slots = positions[1::2]
    if not follow_slots:
        return None
    lead_rows = rows_needed(lead_slots, room_info, available[first])
    follow_rows = rows_needed(follow_slots, room_info, available[second])
    lead_rows = min(lead_rows, follow_rows + 1)      # D11: at most one row more
    follow_rows = min(follow_rows, lead_rows)        # D11: never more than the leader
    if lead_rows == 0 or follow_rows == 0:
        return None
    parts = []
    for code, rows in ((first, lead_slots[:lead_rows]), (second, follow_slots[:follow_rows])):
        parts.append((code, min(available[code], seats_in_rows(rows, room_info)), rows))
    return parts


def pair_orders(room_info, positions, pair, available):
    """Both lead orders of a pair of courses, the more promising one first (S3).

    Either course may take the first occupied row, so both orders are real values of
    the room variable; leaving one out would make "proven infeasible" untrue (F1).
    The course needing more rows is tried as leader first, because it usually seats
    more students.
    Output: [(leader, follower), (follower, leader)].
    """
    first, second = pair
    lead_slots = positions[0::2]
    if rows_needed(lead_slots, room_info, available[second]) > \
            rows_needed(lead_slots, room_info, available[first]):
        first, second = second, first
    return [[first, second], [second, first]]


def plan_effect(parts):
    """What a plan changes in the search: (course, students seated) pairs. Two plans with
    the same effect lead to exactly the same remaining problem."""
    return tuple(sorted((code, count) for code, count, rows in parts))


def room_plans_for_session(room_info, state):
    """All useful non-empty plans for one room, in the fixed value order.

    Order: start row ascending; for each start row first the single courses in code
    order, then the pairs (both lead orders, see pair_orders). Only courses that still have students this room may take
    are offered, plans that seat nobody are skipped, and a plan with the same effect as
    an earlier one is skipped. The empty plan is not listed (callers add it last).
    Output: list of dicts {"room": index, "start": start_row, "parts": [...]}.
    """
    available = {}
    codes = []
    for code in state["courses"]:
        available[code] = available_in_room(state, code, room_info)
        if available[code] > 0:
            codes.append(code)
    pairs = []
    for i in range(len(codes)):
        for j in range(i + 1, len(codes)):
            pairs.append((codes[i], codes[j]))

    plans = []
    seen = set()
    for start_row, positions in room_info["starts"]:
        choices = [[code] for code in codes]
        for pair in pairs:
            choices += pair_orders(room_info, positions, pair, available)
        for choice in choices:
            parts = fill_counts(room_info, positions, choice, available)
            if parts is None:
                continue
            effect = plan_effect(parts)
            if effect in seen:
                continue
            seen.add(effect)
            plans.append({"room": room_info["index"], "start": start_row, "parts": parts})
    return plans


def empty_plan(room_info):
    """The value "this room stays empty in this session"."""
    return {"room": room_info["index"], "start": None, "parts": []}


def apply_plan(state, plan, room_info):
    """Give the plan's places to its courses (update the running totals)."""
    for code, count, rows in plan["parts"]:
        state["remaining"][code] -= count
        if room_info["accessible"]:
            state["accessible_given"][code] += count
    if plan["parts"]:
        state["plans"][plan["room"]] = plan


def undo_plan(state, plan, room_info):
    """Take the plan back again (the "back" in backtracking)."""
    for code, count, rows in plan["parts"]:
        state["remaining"][code] += count
        if room_info["accessible"]:
            state["accessible_given"][code] -= count
    state["plans"].pop(plan["room"], None)


# ===========================================================================
# 3. Quick proofs that a session cannot be seated (sound, so "proven_infeasible")
# ===========================================================================

def session_problem(state, ctx):
    """Return a plain-language reason if the session can NEVER be seated, else None.

    These are true for every possible seating, not just ours:
      - more students than the best seat count of all rooms together (S2-S4, D3);
      - more flagged students than the best seat count of accessible rooms (S6);
      - more courses than 2 x rooms (S3: at most two courses per room);
      - D24: more courses with a flagged student than 2 x accessible rooms. Each such
        course needs at least one place in an accessible room (S6), and an accessible
        room holds at most two courses (S3), so this many courses can never all get
        their accessible places.
    """
    students = total_remaining(state)
    seats = sum(info["best"] for info in ctx["rooms"])
    if students > seats:
        return ("S2", "This session has %d students but all rooms together hold at most %d "
                      "under the row rules." % (students, seats))
    flagged = sum(state["flagged"].values())
    accessible = sum(info["best"] for info in ctx["rooms"] if info["accessible"])
    if flagged > accessible:
        return ("S6", "This session has %d students who need an accessible ground-floor "
                      "seat but the accessible rooms hold at most %d." % (flagged, accessible))
    courses = sum(1 for code in state["courses"] if state["remaining"][code] > 0)
    if courses > 2 * len(ctx["rooms"]):
        return ("S3", "This session has %d courses but %d rooms can hold at most %d "
                      "(two per room)." % (courses, len(ctx["rooms"]), 2 * len(ctx["rooms"])))
    flagged_courses = count_flagged_courses(state)
    accessible_rooms = sum(1 for info in ctx["rooms"] if info["accessible"])
    if flagged_courses > 2 * accessible_rooms:
        return ("S6", "This session has %d courses with students who need an accessible "
                      "ground-floor seat, but the %d accessible room(s) can hold at most %d "
                      "courses (two per room, S3), so not every flagged student can get an "
                      "accessible seat (D24)." % (flagged_courses, accessible_rooms,
                                                  2 * accessible_rooms))
    return None


def count_flagged_courses(state):
    """D24: courses that still have flagged students without an accessible place.
    Each of them needs a room plan in some accessible room that is still free."""
    return sum(1 for code in state["courses"] if flagged_need(state, code) > 0)


# ===========================================================================
# 4. Plain backtracking (the baseline)
# ===========================================================================

def plain_session_search(k, state, ctx, run):
    """Try every plan, in the fixed order, for the k-th room; recurse to the next room.

    A session is solved as soon as nobody is left without a place (the rooms after
    that stay empty). If all rooms are used up and somebody is still waiting, this
    branch fails and we go back to the previous room's next plan.
    Like any plain backtracking, a rule is checked as soon as all of its variables have
    a value and no earlier: the S6 rule ("flagged students fit in accessible places")
    only involves the accessible rooms, so it is checked once the last accessible room
    in the room order has its plan. There is no look-ahead (that is forward checking).
    Returns True when the session is seated.
    """
    run["nodes"] += 1
    state["nodes"] += 1
    if out_of_time(run):
        return False
    if total_remaining(state) == 0:
        return True
    if k == len(ctx["rooms"]):
        return False
    if k > ctx["last_accessible"] and flagged_still_waiting(state):
        return False
    room_info = ctx["rooms"][k]
    values = room_plans_for_session(room_info, state) + [empty_plan(room_info)]
    for plan in values:
        apply_plan(state, plan, room_info)
        if plain_session_search(k + 1, state, ctx, run):
            return True
        undo_plan(state, plan, room_info)
        if run["stopped"]:
            return False
    return False


def solve_plain(inputs, timetable, gap=1, time_limit_seconds=60):
    """Plain backtracking seating: rooms in the fixed room order (D12), plans in the fixed
    value order, the first complete seating of each session is kept (S1-S7).
    Output: SolverResult with method "plain"."""
    return solve_all_sessions("plain", inputs, timetable, gap, time_limit_seconds)


# ===========================================================================
# 5. MRV + forward checking
# ===========================================================================

def choose_room_mrv(unassigned, state, ctx):
    """MRV ("minimum remaining values"): pick the room with the FEWEST useful plans.

    In plain words: a room that can take only one or two things is the hardest to get
    right, so decide it first. Ties: the room with the smallest capacity (scarcest
    capacity), then the fixed room order. Rooms with no useful plan at all are left
    out: they will simply stay empty.
    Output: (room_info, its plans) or (None, None) if no room can take anybody.
    """
    best_key = None
    best = (None, None)
    for index in sorted(unassigned):
        room_info = ctx["rooms"][index]
        plans = room_plans_for_session(room_info, state)
        if not plans:
            continue
        key = (len(plans), room_info["best"], index)
        if best_key is None or key < best_key:
            best_key = key
            best = (room_info, plans)
    return best


def value_order(plans, state, room_info):
    """Order the plans of the chosen room: in an accessible room, plans that give places
    to courses whose flagged students still need them come first (S6); then plans that
    seat the most students. The stable sort keeps the fixed order for ties."""
    def key(plan):
        covered = 0
        if room_info["accessible"]:
            for code, count, rows in plan["parts"]:
                covered += min(count, flagged_need(state, code))
        seated = sum(count for code, count, rows in plan["parts"])
        return (-covered, -seated)
    return sorted(plans, key=key)


def forward_check(state, unassigned, ctx):
    """Forward checking after a choice: can the rooms still free possibly finish the job?

    In plain words: before going deeper, look ahead and stop at once if the remaining
    rooms obviously cannot seat the remaining students. Four checks:
      - students still waiting <= best capacity of the free rooms (S2);
      - flagged students still needing an accessible place <= best capacity of the free
        accessible rooms (S6);
      - courses still waiting <= 2 x free rooms (S3);
      - courses whose flagged students still need an accessible place <= 2 x free
        accessible rooms (D24: rooms already planned are fixed, so these courses can
        only get their places in the free accessible rooms, at most two per room, S3).
    Returns True if the branch may still work.
    """
    if total_remaining(state) == 0:
        return True
    free_seats = 0
    free_accessible = 0
    free_accessible_rooms = 0
    for index in unassigned:
        info = ctx["rooms"][index]
        free_seats += info["best"]
        if info["accessible"]:
            free_accessible += info["best"]
            free_accessible_rooms += 1
    if total_remaining(state) > free_seats:
        return False
    need = sum(flagged_need(state, code) for code in state["courses"])
    if need > free_accessible:
        return False
    if count_flagged_courses(state) > 2 * free_accessible_rooms:
        return False
    waiting = sum(1 for code in state["courses"] if state["remaining"][code] > 0)
    return waiting <= 2 * len(unassigned)


def mrv_session_search(state, unassigned, ctx, run):
    """One node of the MRV + forward checking search for one session.

    Pick the most constrained room (MRV), try its plans best first and the empty plan
    last; after each choice run forward checking and only go deeper if it passes.
    Returns True when the session is seated.
    """
    run["nodes"] += 1
    state["nodes"] += 1
    if out_of_time(run):
        return False
    if total_remaining(state) == 0:
        return True
    room_info, plans = choose_room_mrv(unassigned, state, ctx)
    if room_info is None:
        return False                 # students wait but no free room can take any
    values = value_order(plans, state, room_info) + [empty_plan(room_info)]
    unassigned.discard(room_info["index"])
    for plan in values:
        apply_plan(state, plan, room_info)
        if forward_check(state, unassigned, ctx):
            if mrv_session_search(state, unassigned, ctx, run):
                unassigned.add(room_info["index"])
                return True
        undo_plan(state, plan, room_info)
        if run["stopped"]:
            break
    unassigned.add(room_info["index"])
    return False


def solve_mrv_fc(inputs, timetable, gap=1, time_limit_seconds=60):
    """Seating by backtracking with MRV and forward checking (S1-S7).
    Output: SolverResult with method "mrv_fc"."""
    return solve_all_sessions("mrv_fc", inputs, timetable, gap, time_limit_seconds)


# ===========================================================================
# 6. Putting students into seats (S5, S6, D5, D13)
# ===========================================================================

def name_key(roll, ctx):
    """S5 order: name ignoring case (D22), ties by roll number."""
    student = ctx["students"].get(roll)
    name = student.name if student is not None else roll
    return (name.casefold(), roll)


def seats_of_rows(room_info, rows):
    """The usable seats of `rows`, front to back, left to right (S5)."""
    seats = []
    for row in rows:
        for column in usable_columns_in_row(room_info["room"], room_info["blocked"], row):
            seats.append((row, column))
    return seats


def split_course_between_rooms(code, state, ctx):
    """Decide which students of one course go to which room (S6, D5).

    The course's places come from the room plans, in the fixed room order. Flagged
    students fill the accessible rooms first (S6); everybody else then takes the
    remaining places in room order, in name order (D5).
    Output: {room index: list of roll numbers}.
    """
    places = []                                    # [room index, places left]
    for index in sorted(state["plans"]):
        for part_code, count, rows in state["plans"][index]["parts"]:
            if part_code == code:
                places.append([index, count])
    rolls = sorted(state["students_of"][code], key=lambda roll: name_key(roll, ctx))
    flagged = [roll for roll in rolls if roll in ctx["flagged_rolls"]]
    others = [roll for roll in rolls if roll not in ctx["flagged_rolls"]]
    given = {}
    for group, accessible_only in ((flagged, True), (others, False)):
        for roll in group:
            for place in places:
                if place[1] > 0 and (ctx["rooms"][place[0]]["accessible"] or not accessible_only):
                    given.setdefault(place[0], []).append(roll)
                    place[1] -= 1
                    break
    return given


def materialise_session(state, ctx):
    """Turn the room plans of one solved session into SeatAssignment objects.

    Inside each room the course block is sorted by name (D13: flagged or not) and fills
    the course's rows front to back, left to right, skipping blocked seats (S5), so
    there is no empty usable seat before the last student.
    """
    exam_date, start = state["key"]
    seating = []
    for code in state["courses"]:
        given = split_course_between_rooms(code, state, ctx)
        for index in sorted(given):
            room_info = ctx["rooms"][index]
            rows = []
            for part_code, count, part_rows in state["plans"][index]["parts"]:
                if part_code == code:
                    rows = part_rows
            block = sorted(given[index], key=lambda roll: name_key(roll, ctx))
            seats = seats_of_rows(room_info, rows)
            for roll, (row, column) in zip(block, seats):
                student = ctx["students"].get(roll)
                seating.append(SeatAssignment(
                    date=exam_date, start=start, course_code=code,
                    building_id=room_info["room"].building_id,
                    room_id=room_info["room"].room_id, row=row, column=column,
                    roll_no=roll, name=student.name if student is not None else roll))
    return seating


# ===========================================================================
# 7. The whole run: every session, one deadline, one verdict (S7, OUTCOMES)
# ===========================================================================

def out_of_time(run):
    """Check the clock; once time is up, remember it so every level stops."""
    if clock.perf_counter() >= run["deadline"]:
        run["stopped"] = True
    return run["stopped"]


def failure(rule, state_label, detail):
    """A violation-style dict naming the failing session (S7)."""
    return {"rule": rule, "session": state_label, "room": "",
            "detail": detail + " No seating was released for any session (S7)."}


def seat_one_session(method, state, ctx, run):
    """Seat one session with the chosen method.

    Output: None if the session is seated, otherwise (outcome, violation dict).
    "proven_infeasible" means: a sound quick check failed, or the search tried every
    room plan (with the greedy fill above) and none seats everybody. So the proof is
    over this room-plan space, not over every imaginable way to place students.
    """
    problem = session_problem(state, ctx)
    if problem is not None:
        return OUTCOME_PROVEN_INFEASIBLE, failure(problem[0], state["label"], problem[1])
    if method == "plain":
        found = plain_session_search(0, state, ctx, run)
    else:
        unassigned = set(info["index"] for info in ctx["rooms"])
        found = mrv_session_search(state, unassigned, ctx, run)
    if found:
        return None
    if run["stopped"]:
        return OUTCOME_SEARCH_LIMIT, failure("time limit", state["label"], (
            "The time limit was reached while seating this session. Try a longer time "
            "limit or MRV + forward checking."))
    return OUTCOME_PROVEN_INFEASIBLE, failure("S2-S6", state["label"], (
        "Every room plan was tried; the rooms cannot seat all students of this session "
        "with the row, gap and accessibility rules."))


def seating_stats(states, ctx, run, plan):
    """Numbers for the report and benchmark: sessions, nodes (total and per session),
    rooms used, seats used and seat utilisation (seated students / non-blocked seats of
    the rooms actually used, D21)."""
    rooms_used = 0
    open_seats = 0
    for state in states:
        for index in state["plans"]:
            room = ctx["rooms"][index]["room"]
            rooms_used += 1
            open_seats += room.rows * room.columns - len(ctx["rooms"][index]["blocked"])
    seated = len(plan) if plan else 0
    utilisation = seated / open_seats if (plan and open_seats) else 0.0
    return {"sessions": run["sessions"], "nodes": run["nodes"],
            "session_nodes": [{"session": s["label"], "nodes": s["nodes"]} for s in states],
            "rooms_used": rooms_used if plan else 0, "seats_used": seated,
            "seat_utilisation": round(utilisation, 4)}


def solve_all_sessions(method, inputs, timetable, gap, time_limit_seconds):
    """S7: seat every session in one run with one shared deadline.

    The run stops at the first session that fails; then no plan is released at all
    and the violation names that session. If every session is seated, the complete
    plan is checked by the verifier; zero violations -> "verified". If the verifier
    disagrees we trust it and release nothing ("search_limit" with its violations).
    """
    started = clock.perf_counter()
    run = {"deadline": started + max(0.0, float(time_limit_seconds)), "nodes": 0,
           "stopped": False, "sessions": 0}
    sessions = group_sessions(timetable)
    run["sessions"] = len(sessions)
    states = []
    if out_of_time(run):                 # time limit 0: not even one node
        return finish(method, OUTCOME_SEARCH_LIMIT, None, [failure(
            "time limit", "", "The time limit was reached before any session was seated.")],
            states, None, run, started)
    ctx = build_seating_context(inputs, gap)
    for session_key, codes in sessions:
        state = new_session_state(session_key, codes, inputs, ctx)
        states.append(state)
        problem = seat_one_session(method, state, ctx, run)
        if problem is not None:
            return finish(method, problem[0], None, [problem[1]], states, ctx, run, started)

    plan = []
    for state in states:
        plan += materialise_session(state, ctx)
    violations = verify_seating(to_raw_inputs(inputs, None), timetable_to_dicts(timetable),
                                seating_to_dicts(plan), gap)
    if violations:
        return finish(method, OUTCOME_SEARCH_LIMIT, None, violations, states, ctx, run, started)
    return finish(method, OUTCOME_VERIFIED, plan, [], states, ctx, run, started)


def finish(method, outcome, plan, violations, states, ctx, run, started):
    """Build the SolverResult (a plan only when verified, hard rule 3)."""
    if ctx is None:
        stats = {"sessions": run["sessions"], "nodes": 0, "session_nodes": [],
                 "rooms_used": 0, "seats_used": 0, "seat_utilisation": 0.0}
    else:
        stats = seating_stats(states, ctx, run, plan)
    duration = clock.perf_counter() - started
    return SolverResult(outcome, method, plan, violations, duration, stats)
