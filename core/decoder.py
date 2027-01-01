"""Shared seating decoder and domain builder (SPEC: ALGORITHMS, S2-S6).

Used by all seating solvers (plain backtracking, MRV + FC, and GA). Never
imported by core/verifier.py.

Per session, each room takes a value:
  - ()                         -> room stays empty
  - (course_1, ..., course_k)  -> ordered tuple of 1..max_courses_per_room courses
                                  whose rows rotate through the room (S3).

Given a list of room values (in S5 room order: building_id, floor, room_id),
decode_session() and materialise_session() deterministically place students
according to S2-S6.
"""

import itertools
from typing import Any

from core.models import ExamInputs, SeatAssignment, TimetableEntry
from core.sessions import (
    blocked_set_for_room,
    column_pattern_positions,
    group_overlapping_sessions,
    is_accessible_room,
    pattern_positions,
    room_order_key,
    usable_columns_in_row,
    usable_rows_in_column,
    usable_seats_in_column,
    usable_seats_in_row,
)


def candidate_positions_for_k(
    room: Any,
    blocked: set[tuple[int, int]],
    gap: int,
    k: int,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> list[list[int]]:
    """Return all distinct valid occupied-line patterns (>= k lines), front/left-first.

    For `row_alternating`, lines are rows (breaks after first pattern when `gap == 0`).
    For `column_alternating`, lines are columns (breaks after first pattern when `col_gap == 0`).
    """
    candidates: list[list[int]] = []
    seen: set[tuple[int, ...]] = set()
    if seating_layout == "column_alternating":
        for start_col in range(1, room.columns + 1):
            positions = column_pattern_positions(
                room, blocked, start_col, col_gap=col_gap, gap=gap
            )
            if len(positions) < k:
                continue
            key = tuple(positions)
            if key not in seen:
                seen.add(key)
                candidates.append(positions)
                if int(col_gap) == 0:
                    break
        return candidates
    for start_row in range(1, room.rows + 1):
        positions = pattern_positions(room, blocked, start_row, gap, col_gap=col_gap)
        if len(positions) < k:
            continue
        key = tuple(positions)
        if key not in seen:
            seen.add(key)
            candidates.append(positions)
            if int(gap) == 0:
                break
    return candidates


def best_positions_for_k(
    room: Any,
    blocked: set[tuple[int, int]],
    gap: int,
    k: int,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> list[int]:
    """Return the occupied line list (>= k lines) giving the most usable seats."""
    best_pos: list[int] = []
    best_seats = -1
    if seating_layout == "column_alternating":
        for start_col in range(1, room.columns + 1):
            positions = column_pattern_positions(
                room, blocked, start_col, col_gap=col_gap, gap=gap
            )
            if len(positions) < k:
                continue
            seats = sum(
                usable_seats_in_column(room, blocked, c, gap=gap) for c in positions
            )
            if seats > best_seats:
                best_seats = seats
                best_pos = positions
        return best_pos
    for start_row in range(1, room.rows + 1):
        positions = pattern_positions(room, blocked, start_row, gap, col_gap=col_gap)
        if len(positions) < k:
            continue
        seats = sum(usable_seats_in_row(room, blocked, r, col_gap=col_gap) for r in positions)
        if seats > best_seats:
            best_seats = seats
            best_pos = positions
    return best_pos


def describe_room(
    index: int,
    room: Any,
    inputs: ExamInputs,
    gap: int,
    max_courses_per_room: int,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> dict[str, Any]:
    """Precompute geometry, accessibility, and row/column patterns for one room."""
    blocked = blocked_set_for_room(room, inputs.blocked)
    if seating_layout == "column_alternating":
        row_seats = {
            col: usable_seats_in_column(room, blocked, col, gap=gap)
            for col in range(1, room.columns + 1)
        }
    else:
        row_seats = {
            row: usable_seats_in_row(room, blocked, row, col_gap=col_gap)
            for row in range(1, room.rows + 1)
        }
    best_positions: dict[int, list[int]] = {}
    best_seats_by_k: dict[int, int] = {}
    candidate_positions: dict[int, list[list[int]]] = {}
    for k in range(1, max_courses_per_room + 1):
        candidates = candidate_positions_for_k(
            room, blocked, gap, k, col_gap=col_gap, seating_layout=seating_layout
        )
        if candidates:
            candidate_positions[k] = candidates
        positions = best_positions_for_k(
            room, blocked, gap, k, col_gap=col_gap, seating_layout=seating_layout
        )
        if positions:
            best_positions[k] = positions
            best_seats_by_k[k] = sum(row_seats[r] for r in positions)
    best_overall = max(best_seats_by_k.values(), default=0)
    return {
        "index": index,
        "room": room,
        "blocked": blocked,
        "accessible": is_accessible_room(room, inputs.buildings),
        "row_seats": row_seats,
        "best_positions": best_positions,
        "best_seats_by_k": best_seats_by_k,
        "best_seats": best_overall,
        "candidate_positions": candidate_positions,
        "seating_layout": str(seating_layout),
    }


def build_seating_context(
    inputs: ExamInputs,
    gap: int = 1,
    max_courses_per_room: int = 2,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> dict[str, Any]:
    """Precompute room descriptors and S5-sorted student lists once per solver run."""
    ordered_rooms = sorted(inputs.rooms, key=room_order_key)
    rooms = [
        describe_room(
            i,
            room,
            inputs,
            gap,
            max_courses_per_room,
            col_gap=col_gap,
            seating_layout=seating_layout,
        )
        for i, room in enumerate(ordered_rooms)
    ]
    students_by_roll = {s.roll_no: s for s in inputs.students}
    flagged_of: dict[str, list[Any]] = {}
    regular_of: dict[str, list[Any]] = {}
    for course in inputs.courses:
        code = course.course_code
        rolls = sorted(set(inputs.attendance.get(code, [])))
        flagged_list = []
        regular_list = []
        for roll in rolls:
            student = students_by_roll[roll]
            if student.requires_accessible_ground_floor:
                flagged_list.append(student)
            else:
                regular_list.append(student)
        flagged_list.sort(key=lambda s: (s.name.casefold(), s.roll_no))
        regular_list.sort(key=lambda s: (s.name.casefold(), s.roll_no))
        flagged_of[code] = flagged_list
        regular_of[code] = regular_list

    return {
        "inputs": inputs,
        "gap": int(gap),
        "col_gap": int(col_gap),
        "max_courses_per_room": int(max_courses_per_room),
        "seating_layout": str(seating_layout),
        "rooms": rooms,
        "students_by_roll": students_by_roll,
        "flagged_of": flagged_of,
        "regular_of": regular_of,
        "durations": {c.course_code: c.duration_minutes for c in inputs.courses},
    }


def group_sessions(
    timetable: list[TimetableEntry], ctx: dict[str, Any]
) -> list[dict[str, Any]]:
    """Group timetable entries into S1 overlapping sessions, keeping active courses."""
    raw_sessions = group_overlapping_sessions(timetable, ctx["durations"])
    for session in raw_sessions:
        session["active_courses"] = [
            code
            for code in session["courses"]
            if (
                len(ctx["flagged_of"].get(code, []))
                + len(ctx["regular_of"].get(code, []))
            )
            > 0
        ]
    return raw_sessions


def build_room_domain(
    room_info: dict[str, Any],
    active_courses: list[str],
    ctx: dict[str, Any],
) -> list[tuple[str, ...]]:
    """Build all valid room values for one (session, room) using itertools (SPEC: ALGORITHMS).

    Each value is either () (empty) or an ordered tuple of 1..max_courses_per_room
    courses from `active_courses`.
    """
    if room_info["best_seats"] == 0 or not active_courses:
        return [()]

    if room_info["accessible"]:
        eligible_courses = list(active_courses)
    else:
        eligible_courses = [
            c for c in active_courses if len(ctx["regular_of"].get(c, [])) > 0
        ]

    domain: list[tuple[str, ...]] = []
    limit = min(ctx["max_courses_per_room"], len(eligible_courses))
    for k in range(1, limit + 1):
        if k not in room_info["best_positions"]:
            continue
        for perm in itertools.permutations(eligible_courses, k):
            domain.append(perm)
    domain.append(())
    return domain


def _simulate_pattern(
    room_info: dict[str, Any],
    value: tuple[str, ...],
    positions: list[int],
    rem_flagged: dict[str, int],
    rem_regular: dict[str, int],
) -> dict[str, Any]:
    """Simulate placing `value` along one candidate row pattern `positions`."""
    k = len(value)
    accessible = room_info["accessible"]
    row_seats = room_info["row_seats"]
    local_flag = {c: rem_flagged.get(c, 0) for c in value}
    local_reg = {c: rem_regular.get(c, 0) for c in value}
    rows_used: list[tuple[int, str, int]] = []
    taken: dict[str, list[int]] = {}
    seated_total = 0

    for idx, row in enumerate(positions):
        course = value[idx % k]
        avail = (
            local_flag[course] + local_reg[course]
            if accessible
            else local_reg[course]
        )
        seats_here = row_seats[row]
        take = min(seats_here, avail)
        if take <= 0:
            # Once a row in this room is occupied, skipping an intermediate row and
            # occupying a later row would violate S4 (gap between occupied rows).
            if rows_used:
                break
            continue
        rows_used.append((row, course, take))
        seated_total += take
        if accessible:
            take_flag = min(take, local_flag[course])
            take_reg = take - take_flag
            local_flag[course] -= take_flag
            local_reg[course] -= take_reg
        else:
            take_flag = 0
            take_reg = take
            local_reg[course] -= take_reg
        entry = taken.setdefault(course, [0, 0])
        entry[0] += take_flag
        entry[1] += take_reg

    pattern_seats = sum(row_seats[r] for r in positions)
    return {
        "rows": rows_used,
        "taken": {c: (v[0], v[1]) for c, v in taken.items()},
        "seated": seated_total,
        "pattern_seats": pattern_seats if seated_total > 0 else 0,
    }


def allocate_room_value(
    room_info: dict[str, Any],
    value: tuple[str, ...],
    rem_flagged: dict[str, int],
    rem_regular: dict[str, int],
) -> dict[str, Any]:
    """Simulate placing `value` into `room_info` given remaining waiting students.

    Evaluates candidate row patterns in ascending start_row order (front of room
    first) and selects the pattern maximizing seated students, breaking ties in
    favor of the earliest start_row.

    Returns a room allocation summary without mutating caller dicts:
      {"rows": [(row, course, count), ...], "taken": {course: (flag_cnt, reg_cnt)},
       "seated": int, "pattern_seats": int}
    """
    empty: dict[str, Any] = {"rows": [], "taken": {}, "seated": 0, "pattern_seats": 0}
    if not value:
        return empty

    k = len(value)
    candidates = room_info.get("candidate_positions", {}).get(k)
    if not candidates:
        best_pos = room_info["best_positions"].get(k)
        candidates = [best_pos] if best_pos else []
    if not candidates:
        return empty

    accessible = room_info["accessible"]
    max_avail = sum(
        (rem_flagged.get(c, 0) + rem_regular.get(c, 0))
        if accessible
        else rem_regular.get(c, 0)
        for c in dict.fromkeys(value)
    )
    if max_avail <= 0:
        return empty

    max_possible = min(max_avail, room_info["best_seats_by_k"].get(k, max_avail))
    row_seats = room_info["row_seats"]
    best_alloc = empty

    for positions in candidates:
        pattern_cap = sum(row_seats[r] for r in positions)
        if pattern_cap <= best_alloc["seated"]:
            continue
        alloc = _simulate_pattern(room_info, value, positions, rem_flagged, rem_regular)
        if alloc["seated"] > best_alloc["seated"]:
            best_alloc = alloc
            if best_alloc["seated"] >= max_possible:
                break

    return best_alloc


def decode_session(
    room_values: list[tuple[str, ...]],
    active_courses: list[str],
    ctx: dict[str, Any],
) -> dict[str, Any]:
    """Deterministically decode a full session assignment (one value per room).

    Returns:
      {
        "allocations": list of per-room allocation dicts,
        "unseated_total": int,
        "unseated_flagged": int,
        "rooms_used": int,
        "unused_seats": int,
      }
    """
    rem_flagged = {c: len(ctx["flagged_of"].get(c, [])) for c in active_courses}
    rem_regular = {c: len(ctx["regular_of"].get(c, [])) for c in active_courses}
    allocations: list[dict[str, Any]] = []
    rooms_used = 0
    unused_seats = 0

    for room_info, value in zip(ctx["rooms"], room_values):
        alloc = allocate_room_value(room_info, value, rem_flagged, rem_regular)
        for course, (take_flag, take_reg) in alloc["taken"].items():
            rem_flagged[course] -= take_flag
            rem_regular[course] -= take_reg
        if alloc["seated"] > 0:
            rooms_used += 1
            unused_seats += max(0, alloc["pattern_seats"] - alloc["seated"])
        allocations.append(alloc)

    unseated_flagged = sum(rem_flagged.values())
    unseated_total = unseated_flagged + sum(rem_regular.values())
    return {
        "allocations": allocations,
        "unseated_total": unseated_total,
        "unseated_flagged": unseated_flagged,
        "rooms_used": rooms_used,
        "unused_seats": unused_seats,
    }


def materialise_session(
    session: dict[str, Any],
    allocations: list[dict[str, Any]],
    ctx: dict[str, Any],
) -> list[SeatAssignment]:
    """Turn decoded room allocations into SeatAssignment objects under S5 and S6.

    S5 & S6 placement:
      1. For each course, place flagged students first into accessible rooms that
         host the course (in fixed S5 room order).
      2. Place regular students next across all rooms hosting the course in S5 room
         order (filling remaining slots in accessible rooms as well as non-accessible rooms).
      3. Within each (room, course) block, sort assigned students by (name.casefold(),
         roll_no) and seat front-to-back, left-to-right, skipping blocked seats.
    """
    active = session["active_courses"]
    flagged_idx = {c: 0 for c in active}
    regular_idx = {c: 0 for c in active}
    room_course_students: dict[tuple[int, str], list[Any]] = {}

    # Step 1: assign flagged students to accessible rooms in room order (S6)
    for r_idx, (room_info, alloc) in enumerate(zip(ctx["rooms"], allocations)):
        if not room_info["accessible"]:
            continue
        for course, (take_flag, _take_reg) in alloc["taken"].items():
            if take_flag <= 0:
                continue
            start = flagged_idx[course]
            picked = ctx["flagged_of"][course][start : start + take_flag]
            flagged_idx[course] = start + len(picked)
            room_course_students.setdefault((r_idx, course), []).extend(picked)

    # Step 2: assign regular students across all hosting rooms in room order (S5)
    for r_idx, alloc in enumerate(allocations):
        for course, (_take_flag, take_reg) in alloc["taken"].items():
            if take_reg <= 0:
                continue
            start = regular_idx[course]
            picked = ctx["regular_of"][course][start : start + take_reg]
            regular_idx[course] = start + len(picked)
            room_course_students.setdefault((r_idx, course), []).extend(picked)

    # Step 3: sort each room/course block A-Z and seat front-to-back, left-to-right
    seats: list[SeatAssignment] = []
    for r_idx, (room_info, alloc) in enumerate(zip(ctx["rooms"], allocations)):
        if not alloc["rows"]:
            continue
        room = room_info["room"]
        blocked = room_info["blocked"]
        rows_by_course: dict[str, list[tuple[int, int]]] = {}
        for row, course, count in alloc["rows"]:
            rows_by_course.setdefault(course, []).append((row, count))

        for course, line_specs in rows_by_course.items():
            block_students = list(room_course_students.get((r_idx, course), []))
            block_students.sort(key=lambda s: (s.name.casefold(), s.roll_no))
            coords: list[tuple[int, int]] = []
            if ctx.get("seating_layout", "row_alternating") == "column_alternating":
                row_gap = int(ctx.get("gap", 0))
                for col, count in sorted(line_specs):
                    rows_here = usable_rows_in_column(room, blocked, col, gap=row_gap)
                    for row in rows_here[:count]:
                        coords.append((row, col))
            else:
                col_gap = int(ctx.get("col_gap", 0))
                for row, count in sorted(line_specs):
                    cols = usable_columns_in_row(room, blocked, row, col_gap=col_gap)
                    for col in cols[:count]:
                        coords.append((row, col))
            for student, (row, col) in zip(block_students, coords):
                seats.append(
                    SeatAssignment(
                        date=session["date"],
                        start=session["start"],
                        course_code=course,
                        building_id=room.building_id,
                        room_id=room.room_id,
                        row=row,
                        column=col,
                        roll_no=student.roll_no,
                        name=student.name,
                    )
                )

    seats.sort(
        key=lambda s: (
            s.date,
            s.start,
            s.building_id.casefold(),
            s.room_id.casefold(),
            s.row,
            s.column,
        )
    )
    return seats
