"""Tests for the seating solvers (rules S1-S7) written from docs/SPEC.md.

Both solvers must return a verified plan on realistic data. Every rule is also
re-checked here with small independent helpers (not the solver code).
"""

import dataclasses
import inspect
from collections import defaultdict

import pytest

from core import seating_backtracking
from core.generator import dataset_to_inputs, generate_dataset
from core.models import (BlockedSeat, Building, ExamInputs, Room, SeatAssignment,
                         Student, seating_to_dicts, timetable_to_dicts, to_raw_inputs)
from core.scheduler_backtracking import solve_mrv_fc as schedule_mrv_fc
from core.verifier import verify_seating
from core.seating_backtracking import solve_mrv_fc, solve_plain

SOLVERS = [("plain", solve_plain), ("mrv_fc", solve_mrv_fc)]
IDS = ["plain", "mrv_fc"]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def run(solver, inputs, timetable, gap=1, col_gap=0):
    """Run a solver and assert it is verified; return the plan."""
    result = solver(inputs, timetable, gap=gap, col_gap=col_gap, time_limit_seconds=60)
    assert result.outcome == "verified", result.violations
    assert isinstance(result.plan, list)
    assert all(isinstance(item, SeatAssignment) for item in result.plan)
    return result.plan


def violations_of(inputs, timetable, plan, gap=1, col_gap=0):
    """Independent verifier check of a plan."""
    return verify_seating(to_raw_inputs(inputs, None), timetable_to_dicts(timetable),
                          seating_to_dicts(plan), gap, col_gap=col_gap)


def rooms_by_session(plan):
    """{(date, start, building, room): [SeatAssignment, ...]}."""
    groups = defaultdict(list)
    for item in plan:
        groups[(item.date, item.start, item.building_id, item.room_id)].append(item)
    return groups


def generated_case(n=60, seed=42):
    """A generated dataset with a timetable from the Phase 2 scheduler."""
    inputs, settings = dataset_to_inputs(generate_dataset(n, seed=seed))
    result = schedule_mrv_fc(inputs, settings, time_limit_seconds=60)
    assert result.outcome == "verified", result.violations
    return inputs, result.plan


@pytest.fixture(scope="module")
def generated():
    return generated_case()


def big_campus_inputs(inputs, rows=7, columns=5):
    """Same students and courses as conftest, but three roomy 7x5 rooms, no blocked seats."""
    rooms = [Room("B1", "R101", 0, rows, columns), Room("B1", "R201", 1, rows, columns),
             Room("B2", "R001", 0, rows, columns)]
    return dataclasses.replace(inputs, rooms=rooms, blocked=[])


def check_all_rules(inputs, timetable, plan, gap):
    """Assert S1-S7 with independent code."""
    assert violations_of(inputs, timetable, plan, gap) == []

    # S1 / S7: every session of the timetable is seated, in one plan.
    assert {(i.date, i.start) for i in plan} == {(e.date, e.start) for e in timetable}

    # S2: every registered student exactly once per exam.
    seen = defaultdict(list)
    for item in plan:
        seen[(item.date, item.start, item.course_code)].append(item.roll_no)
    for entry in timetable:
        got = seen[(entry.date, entry.start, entry.course_code)]
        assert sorted(got) == sorted(inputs.attendance[entry.course_code])

    # S2: no blocked seat, no shared seat, seat inside the room.
    blocked = {(b.building_id, b.room_id, b.row, b.column) for b in inputs.blocked}
    size = {(r.building_id, r.room_id): (r.rows, r.columns) for r in inputs.rooms}
    taken = set()
    for item in plan:
        assert (item.building_id, item.room_id, item.row, item.column) not in blocked
        rows, columns = size[(item.building_id, item.room_id)]
        assert 1 <= item.row <= rows and 1 <= item.column <= columns
        key = (item.date, item.start, item.building_id, item.room_id, item.row, item.column)
        assert key not in taken
        taken.add(key)

    for key, seats in rooms_by_session(plan).items():
        # S3: at most two courses per room per session, one course per row.
        courses = {s.course_code for s in seats}
        assert len(courses) <= 2
        row_course = defaultdict(set)
        for s in seats:
            row_course[s.row].add(s.course_code)
        assert all(len(v) == 1 for v in row_course.values())
        occupied = sorted(row_course)
        # S4: occupied rows exactly gap+1 apart.
        for a, b in zip(occupied, occupied[1:]):
            assert b - a == gap + 1
        # S3: with two courses the rows alternate A-B-A-B.
        if len(courses) == 2:
            order = [next(iter(row_course[r])) for r in occupied]
            for a, b in zip(order, order[1:]):
                assert a != b

    # S5: per (room, session, course), name order case-insensitive, ties by roll no,
    # reading front to back, left to right.
    blocks = defaultdict(list)
    for item in plan:
        blocks[(item.date, item.start, item.building_id, item.room_id, item.course_code)].append(item)
    for seats in blocks.values():
        by_position = sorted(seats, key=lambda s: (s.row, s.column))
        keys = [(s.name.casefold(), s.roll_no) for s in by_position]
        assert keys == sorted(keys)

    # S6: flagged students only in accessible rooms.
    flagged = {s.roll_no for s in inputs.students if s.requires_accessible_ground_floor}
    floor = {(r.building_id, r.room_id): r.floor for r in inputs.rooms}
    good_building = {b.building_id for b in inputs.buildings if b.ramp and b.medical_assistance}
    for item in plan:
        if item.roll_no in flagged:
            assert floor[(item.building_id, item.room_id)] == 0
            assert item.building_id in good_building


# ---------------------------------------------------------------------------
# Solver contract
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_conftest_data_verified_and_all_rules(method, solver, inputs, timetable):
    plan = run(solver, inputs, timetable)
    check_all_rules(inputs, timetable, plan, 1)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_generated_60_students_verified_and_all_rules(method, solver, generated):
    inputs, timetable = generated
    plan = run(solver, inputs, timetable)
    check_all_rules(inputs, timetable, plan, 1)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_gap_two_on_big_campus(method, solver, inputs, timetable):
    big = big_campus_inputs(inputs)
    plan = run(solver, big, timetable, gap=2)
    check_all_rules(big, timetable, plan, 2)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_result_method_name(method, solver, inputs, timetable):
    result = solver(inputs, timetable, time_limit_seconds=60)
    assert result.method == method


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_two_courses_in_one_session_alternate(method, solver, inputs):
    """C2 and C3 (disjoint students) in one session on the big campus: S3 holds."""
    from conftest import build_pair_timetable
    big = big_campus_inputs(inputs)
    timetable = build_pair_timetable(big)
    plan = run(solver, big, timetable)
    check_all_rules(big, timetable, plan, 1)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_all_sessions_seated_in_one_run(method, solver, inputs, timetable):
    """S1/S7: one call seats all three dates."""
    plan = run(solver, inputs, timetable)
    assert {i.date for i in plan} == {e.date for e in timetable}
    assert {(i.date, i.start) for i in plan} == {(e.date, e.start) for e in timetable}


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_three_row_room_gap_one_uses_rows_1_and_3(method, solver, inputs, timetable):
    """A 3-row room with gap 1 occupies rows 1 and 3 only (row 2 stays empty)."""
    small = dataclasses.replace(
        inputs,
        rooms=[Room("B1", "R101", 0, 3, 4)] + [Room("B2", "R001", 0, 3, 4)],
        blocked=[])
    plan = run(solver, small, timetable)
    assert {i.row for i in plan} <= {1, 3}
    assert 2 not in {i.row for i in plan}


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_flagged_students_in_accessible_rooms_only(method, solver, inputs, timetable):
    plan = run(solver, inputs, timetable)
    flagged_seen = [i for i in plan if i.roll_no in ("002", "006")]
    assert flagged_seen
    assert all(i.building_id == "B1" and i.room_id == "R101" for i in flagged_seen)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_name_order_case_insensitive_tie_by_roll(method, solver, inputs, timetable):
    """S5 with a name tie: 'sam lee' and 'Sam Lee' sit in roll-number order."""
    students = list(inputs.students) + [Student("012", "Sam Lee", False),
                                        Student("011", "sam lee", False)]
    attendance = {k: list(v) for k, v in inputs.attendance.items()}
    attendance["C5"] = attendance["C5"] + ["012", "011"]
    tweaked = dataclasses.replace(inputs, students=students, attendance=attendance)
    plan = run(solver, tweaked, timetable)
    check_all_rules(tweaked, timetable, plan, 1)
    sams = sorted((i for i in plan if i.course_code == "C5" and i.roll_no in ("011", "012")),
                  key=lambda s: (s.row, s.column))
    assert [i.roll_no for i in sams] == ["011", "012"]


def test_no_accessibility_field_exposed():
    names = {f.name for f in dataclasses.fields(SeatAssignment)}
    assert not any("access" in n or "flag" in n or "requires" in n for n in names)


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_solver_signature_has_no_timing_inputs(method, solver):
    """S1: seating asks for no start/end/wait/duration input."""
    params = set(inspect.signature(solver).parameters)
    assert {"inputs", "timetable", "gap", "time_limit_seconds"} <= params
    for forbidden in ("start", "end", "wait", "wait_minutes", "day_start", "day_end",
                      "duration", "settings"):
        assert forbidden not in params
    assert inspect.signature(solver).parameters["gap"].default == 1
    assert inspect.signature(solver).parameters["time_limit_seconds"].default == 60


def test_module_exposes_both_solvers():
    assert callable(seating_backtracking.solve_plain)
    assert callable(seating_backtracking.solve_mrv_fc)


# ---------------------------------------------------------------------------
# Regression (F1): either course of a pair may take the first occupied row
# ---------------------------------------------------------------------------

def pair_lead_case():
    """One 3 x 10 room whose row 3 has only column 1 usable; course A has 1 student and
    course B has 10. The only seating is B in row 1 and A in row 3 (S3/S4), so the
    small course must be allowed to FOLLOW even though it is first in code order."""
    from datetime import date, time
    from core.models import Course, TimetableEntry
    buildings = [Building("B1", "Main", 1, False, False)]
    rooms = [Room("B1", "R1", 0, 3, 10)]
    blocked = [BlockedSeat("B1", "R1", 3, column) for column in range(2, 11)]
    students = [Student("a1", "Aaron", False)]
    students += [Student("b%02d" % i, "Bname%02d" % i, False) for i in range(10)]
    attendance = {"A": ["a1"], "B": ["b%02d" % i for i in range(10)]}
    inputs = ExamInputs(buildings, rooms, blocked, [Course("A", 60), Course("B", 60)],
                        students, attendance)
    day, start, end = date(2027, 1, 11), time(9, 0), time(10, 0)
    timetable = [TimetableEntry("A", day, 0, start, end, 1),
                 TimetableEntry("B", day, 0, start, end, 10)]
    return inputs, timetable


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_pair_lead_order_is_part_of_the_search(method, solver):
    """F1: a valid plan exists, so the outcome must be verified, never proven_infeasible."""
    inputs, timetable = pair_lead_case()
    plan = run(solver, inputs, timetable)
    assert violations_of(inputs, timetable, plan) == []
    rows_of = {item.course_code: item.row for item in plan}
    assert rows_of == {"A": 3, "B": 1}


def test_pair_lead_order_ga():
    """F1: the seating GA can also let the second course of a pair lead."""
    from core import seating_ga
    inputs, timetable = pair_lead_case()
    result = seating_ga.solve_ga(inputs, timetable, gap=1, time_limit_seconds=30)
    assert result.outcome == "verified", result.violations
    assert violations_of(inputs, timetable, result.plan) == []


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_overlapping_staggered_exams_s1_verified(method, solver, inputs):
    """S1: staggered overlapping exams (09:00-11:00 and 10:00-11:30) merge into one
    session starting at 09:00 and pass both solver and independent verifier."""
    from datetime import date, time
    from core.models import TimetableEntry
    big = big_campus_inputs(inputs)
    day = date(2027, 1, 11)
    # C2 (students 001, 002, 007, 008) and C3 (003, 006, 009, 010) are disjoint.
    timetable = [
        TimetableEntry("C2", day, 0, time(9, 0), time(11, 0), 4),
        TimetableEntry("C3", day, 1, time(10, 0), time(11, 30), 4),
    ]
    plan = run(solver, big, timetable)
    assert violations_of(big, timetable, plan) == []
    assert {item.start for item in plan} == {time(9, 0)}


def test_overlapping_staggered_exams_s1_verified_ga(inputs):
    """S1: seating GA also verifies staggered overlapping exams."""
    from datetime import date, time
    from core import seating_ga
    from core.models import TimetableEntry
    big = big_campus_inputs(inputs)
    day = date(2027, 1, 11)
    timetable = [
        TimetableEntry("C2", day, 0, time(9, 0), time(11, 0), 4),
        TimetableEntry("C3", day, 1, time(10, 0), time(11, 30), 4),
    ]
    result = seating_ga.solve_ga(big, timetable, gap=1, time_limit_seconds=30)
    assert result.outcome == "verified", result.violations
    assert violations_of(big, timetable, result.plan) == []


# ---------------------------------------------------------------------------
# Regression: front-of-room row pattern preference (start_row=1 on ties)
# ---------------------------------------------------------------------------

def front_row_blocked_case(student_count):
    """One 8 x 7 room with 1 blocked seat at (7, 4):
      - start_row=1 -> rows [1, 3, 5, 7] = 27 usable seats
      - start_row=2 -> rows [2, 4, 6, 8] = 28 usable seats
    """
    from datetime import date, time
    from core.models import Course, TimetableEntry
    buildings = [Building("B1", "Main Block", 1, True, True)]
    rooms = [Room("B1", "R002", 0, 8, 7)]
    blocked = [BlockedSeat("B1", "R002", 7, 4)]
    students = [Student(f"S{i:03d}", f"Student {i:03d}", False) for i in range(1, student_count + 1)]
    attendance = {"C002": [s.roll_no for s in students]}
    inputs = ExamInputs(buildings, rooms, blocked, [Course("C002", 90)], students, attendance)
    day, start, end = date(2027, 1, 13), time(9, 0), time(10, 30)
    timetable = [TimetableEntry("C002", day, 0, start, end, student_count)]
    return inputs, timetable


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_front_row_preferred_when_26_students_fit_row1_pattern(method, solver):
    """8x7 room with blocked (7, 4) and 26 students must start at Row 1 ({1, 3, 5, 7})."""
    inputs, timetable = front_row_blocked_case(26)
    plan = run(solver, inputs, timetable, gap=1)
    check_all_rules(inputs, timetable, plan, 1)
    occupied_rows = {item.row for item in plan}
    assert occupied_rows == {1, 3, 5, 7}
    assert 1 in occupied_rows
    assert 2 not in occupied_rows


def test_front_row_preferred_when_26_students_fit_row1_pattern_ga():
    """GA also starts at Row 1 ({1, 3, 5, 7}) for 26 students in the 8x7 blocked-(7,4) room."""
    from core import seating_ga
    inputs, timetable = front_row_blocked_case(26)
    result = seating_ga.solve_ga(inputs, timetable, gap=1, time_limit_seconds=30)
    assert result.outcome == "verified", result.violations
    check_all_rules(inputs, timetable, result.plan, 1)
    occupied_rows = {item.row for item in result.plan}
    assert occupied_rows == {1, 3, 5, 7}
    assert 1 in occupied_rows
    assert 2 not in occupied_rows


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_row2_pattern_used_when_28_students_need_full_capacity(method, solver):
    """8x7 room with blocked (7, 4) and 28 students still uses {2, 4, 6, 8} (no capacity loss)."""
    inputs, timetable = front_row_blocked_case(28)
    plan = run(solver, inputs, timetable, gap=1)
    check_all_rules(inputs, timetable, plan, 1)
    assert {item.row for item in plan} == {2, 4, 6, 8}


def test_row2_pattern_used_when_28_students_need_full_capacity_ga():
    """GA still finds a verified solution using {2, 4, 6, 8} when all 28 seats are needed."""
    from core import seating_ga
    inputs, timetable = front_row_blocked_case(28)
    result = seating_ga.solve_ga(inputs, timetable, gap=1, time_limit_seconds=30)
    assert result.outcome == "verified", result.violations
    check_all_rules(inputs, timetable, result.plan, 1)
    assert {item.row for item in result.plan} == {2, 4, 6, 8}


# ---------------------------------------------------------------------------
# Column gap (col_gap) support across plain, mrv_fc, GA + verifier
# ---------------------------------------------------------------------------

def _assert_col_gap_respected(plan, col_gap):
    """Verify every (session, room) has occupied columns separated by >= col_gap."""
    for seats in rooms_by_session(plan).values():
        cols = sorted({s.column for s in seats})
        for left, right in zip(cols, cols[1:]):
            assert right - left >= col_gap + 1, (
                f"Expected >= {col_gap} empty columns between {left} and {right}"
            )


@pytest.mark.parametrize("gap,col_gap", [(0, 1), (1, 1), (0, 2)])
@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_col_gap_combinations_verified_backtracking(method, solver, inputs, timetable, gap, col_gap):
    """(gap=0, col_gap=1), (gap=1, col_gap=1), and (gap=0, col_gap=2) pass plain + mrv_fc + verifier."""
    big = big_campus_inputs(inputs, rows=7, columns=7)
    plan = run(solver, big, timetable, gap=gap, col_gap=col_gap)
    assert violations_of(big, timetable, plan, gap=gap, col_gap=col_gap) == []
    _assert_col_gap_respected(plan, col_gap)


@pytest.mark.parametrize("gap,col_gap", [(0, 1), (1, 1), (0, 2)])
def test_col_gap_combinations_verified_ga(inputs, timetable, gap, col_gap):
    """(gap=0, col_gap=1), (gap=1, col_gap=1), and (gap=0, col_gap=2) pass GA + verifier."""
    from core import seating_ga
    big = big_campus_inputs(inputs, rows=7, columns=7)
    result = seating_ga.solve_ga(big, timetable, gap=gap, col_gap=col_gap, time_limit_seconds=30)
    assert result.outcome == "verified", result.violations
    assert violations_of(big, timetable, result.plan, gap=gap, col_gap=col_gap) == []
    _assert_col_gap_respected(result.plan, col_gap)


# ---------------------------------------------------------------------------
# Regression: gap=0 always starts from Row 1 even when Row 2 is fully blocked
# ---------------------------------------------------------------------------

def blocked_row2_room1_case(student_count=15):
    """Matches sample B1-R001: 6x7 room, Row 2 fully blocked, (3, 1) blocked.
    With gap=0, col_gap=1:
      - Row 1 has 4 usable seats (cols 1,3,5,7)
      - Row 2 has 0 usable seats (all blocked)
      - Row 3 has 3 usable seats (cols 3,5,7)
      - Rows 4..6 have 4 usable seats each (cols 1,3,5,7)
    Total = 19 usable seats across rows {1, 3, 4, 5, 6}.
    """
    from datetime import date, time
    from core.models import Course, TimetableEntry
    buildings = [Building("B1", "Main Block", 1, True, True)]
    rooms = [Room("B1", "R001", 0, 6, 7)]
    blocked = [BlockedSeat("B1", "R001", 2, col) for col in range(1, 8)] + [
        BlockedSeat("B1", "R001", 3, 1)
    ]
    students = [Student(f"R{i:04d}", f"Student {i:02d}", False) for i in range(1, student_count + 1)]
    attendance = {"C003": [s.roll_no for s in students]}
    inputs = ExamInputs(buildings, rooms, blocked, [Course("C003", 60)], students, attendance)
    day, start, end = date(2027, 1, 11), time(9, 0), time(10, 0)
    timetable = [TimetableEntry("C003", day, 0, start, end, student_count)]
    return inputs, timetable


@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_gap_zero_starts_at_row1_skipping_fully_blocked_row2(method, solver):
    """With gap=0, col_gap=1, B1-R001 starts at Row 1 and skips fully blocked Row 2."""
    inputs, timetable = blocked_row2_room1_case(19)
    plan = run(solver, inputs, timetable, gap=0, col_gap=1)
    assert violations_of(inputs, timetable, plan, gap=0, col_gap=1) == []
    occupied_rows = {item.row for item in plan}
    assert occupied_rows == {1, 3, 4, 5, 6}
    assert 1 in occupied_rows
    assert 2 not in occupied_rows
    _assert_col_gap_respected(plan, 1)


def test_gap_zero_starts_at_row1_skipping_fully_blocked_row2_ga():
    """GA also starts at Row 1 and skips fully blocked Row 2 when gap=0, col_gap=1."""
    from core import seating_ga
    inputs, timetable = blocked_row2_room1_case(19)
    result = seating_ga.solve_ga(inputs, timetable, gap=0, col_gap=1, time_limit_seconds=30)
    assert result.outcome == "verified", result.violations
    assert violations_of(inputs, timetable, result.plan, gap=0, col_gap=1) == []
    occupied_rows = {item.row for item in result.plan}
    assert occupied_rows == {1, 3, 4, 5, 6}
    assert 1 in occupied_rows
    assert 2 not in occupied_rows
    _assert_col_gap_respected(result.plan, 1)


# ---------------------------------------------------------------------------
# Column-alternating seating layout (S3/S4/S5 transpose)
# ---------------------------------------------------------------------------

def _assert_column_alternation(plan):
    """Verify every column in a (session, room) holds 1 course, and 2 courses alternate."""
    for seats in rooms_by_session(plan).values():
        courses_per_col = {}
        for s in seats:
            courses_per_col.setdefault(s.column, set()).add(s.course_code)
        for col, courses in courses_per_col.items():
            assert len(courses) == 1, f"Column {col} mixes {courses}"
        all_courses = set().union(*courses_per_col.values())
        if len(all_courses) == 2:
            cols = sorted(courses_per_col)
            for c1, c2 in zip(cols, cols[1:]):
                assert courses_per_col[c1] != courses_per_col[c2], (
                    f"Adjacent occupied columns {c1} and {c2} hold same course"
                )


def two_course_column_case(per_course=6, gap_test_blocked=False):
    from datetime import date, time
    from core.models import Course, TimetableEntry
    buildings = [Building("B1", "Main Block", 1, True, True)]
    rooms = [Room("B1", "R001", 0, 6, 6)]
    blocked = [BlockedSeat("B1", "R001", 1, 2)] if gap_test_blocked else []
    students = [
        Student(f"A{i:02d}", f"Alpha {i:02d}", i == 1) for i in range(1, per_course + 1)
    ] + [
        Student(f"B{i:02d}", f"Beta {i:02d}", False) for i in range(1, per_course + 1)
    ]
    attendance = {
        "AI101": [f"A{i:02d}" for i in range(1, per_course + 1)],
        "CS101": [f"B{i:02d}" for i in range(1, per_course + 1)],
    }
    courses = [Course("AI101", 60), Course("CS101", 60)]
    inputs = ExamInputs(buildings, rooms, blocked, courses, students, attendance)
    day, start, end = date(2027, 1, 11), time(9, 0), time(10, 0)
    timetable = [
        TimetableEntry("AI101", day, 0, start, end, per_course),
        TimetableEntry("CS101", day, 0, start, end, per_course),
    ]
    return inputs, timetable


@pytest.mark.parametrize("gap,col_gap,per_course", [(1, 0, 8), (0, 1, 6)])
@pytest.mark.parametrize("method,solver", SOLVERS, ids=IDS)
def test_column_alternating_backtracking(method, solver, gap, col_gap, per_course):
    """plain and mrv_fc produce verified column-alternating layouts (with accessible student)."""
    inputs, timetable = two_course_column_case(per_course=per_course, gap_test_blocked=True)
    res = solver(
        inputs,
        timetable,
        gap=gap,
        max_courses_per_room=2,
        col_gap=col_gap,
        seating_layout="column_alternating",
    )
    assert res.outcome == "verified", res.violations
    assert (
        verify_seating(
            to_raw_inputs(inputs),
            timetable_to_dicts(timetable),
            seating_to_dicts(res.plan),
            gap=gap,
            max_courses_per_room=2,
            col_gap=col_gap,
            seating_layout="column_alternating",
        )
        == []
    )
    _assert_column_alternation(res.plan)


@pytest.mark.parametrize("gap,col_gap,per_course", [(1, 0, 8), (0, 1, 6)])
def test_column_alternating_ga(gap, col_gap, per_course):
    """GA produces verified column-alternating layouts with accessible students."""
    from core import seating_ga
    inputs, timetable = two_course_column_case(per_course=per_course, gap_test_blocked=True)
    res = seating_ga.solve_ga(
        inputs,
        timetable,
        gap=gap,
        max_courses_per_room=2,
        col_gap=col_gap,
        seating_layout="column_alternating",
        time_limit_seconds=30,
    )
    assert res.outcome == "verified", res.violations
    assert (
        verify_seating(
            to_raw_inputs(inputs),
            timetable_to_dicts(timetable),
            seating_to_dicts(res.plan),
            gap=gap,
            max_courses_per_room=2,
            col_gap=col_gap,
            seating_layout="column_alternating",
        )
        == []
    )
    _assert_column_alternation(res.plan)
