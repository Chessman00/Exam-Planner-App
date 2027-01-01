"""Independent verifier (core/verifier.py): T2-T5 for timetables, S2-S6 for seating.

The verifier takes plain dicts only (PROGRESS.md "Implementation notes from the lead").
Every violation is a dict with keys rule, session, room, detail.
"""

import ast
import copy
import pathlib
import sys

from core.models import Student, seating_to_dicts, timetable_to_dicts, to_raw_inputs
from core.verifier import verify_seating, verify_timetable

from conftest import (D1, S0, build_inputs, build_settings,
                      make_entry, seat)

VERIFIER_PATH = pathlib.Path(__file__).resolve().parent.parent / "core" / "verifier.py"
VIOLATION_KEYS = {"rule", "session", "room", "detail"}


def rules_of(violations):
    """Return the set of rule codes, after checking every violation has the right keys."""
    for violation in violations:
        assert VIOLATION_KEYS <= set(violation), violation
    return {v["rule"] for v in violations}


def row_of(rows, course, roll):
    """Find the single seating/timetable dict for (course, roll_no) so a test can edit it."""
    found = [r for r in rows if r["course_code"] == course and r.get("roll_no") == roll]
    assert len(found) == 1
    return found[0]


def entry_of(timetable_dicts, course):
    found = [r for r in timetable_dicts if r["course_code"] == course]
    assert len(found) == 1
    return found[0]


# ---------------------------------------------------------------------------
# Independence (hard rule 1)
# ---------------------------------------------------------------------------

def test_verifier_imports_only_stdlib_and_pandas():
    tree = ast.parse(VERIFIER_PATH.read_text(encoding="utf-8"))
    allowed = set(sys.stdlib_module_names) | {"pandas"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in allowed, alias.name
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "relative import in verifier"
            assert node.module.split(".")[0] in allowed, node.module


def test_verifier_imports_nothing_from_core():
    tree = ast.parse(VERIFIER_PATH.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(a.name.split(".")[0] != "core" for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] != "core"


# ---------------------------------------------------------------------------
# Timetable (T2-T5)
# ---------------------------------------------------------------------------

def test_valid_timetable_has_no_violations(raw_inputs, timetable_dicts):
    assert verify_timetable(raw_inputs, timetable_dicts) == []


def test_t2_start_time_not_on_a_session_start(raw_inputs, timetable_dicts):
    entry_of(timetable_dicts, "C1").update(start="09:30", end="11:30")
    assert "T2" in rules_of(verify_timetable(raw_inputs, timetable_dicts))


def test_t2_exam_ending_after_day_end(raw_inputs, timetable_dicts):
    entry_of(timetable_dicts, "C1").update(start="20:00", end="22:00")
    assert "T2" in rules_of(verify_timetable(raw_inputs, timetable_dicts))


def test_t2_date_outside_exam_dates(raw_inputs, timetable_dicts):
    entry_of(timetable_dicts, "C1").update(date="2026-02-01")
    assert "T2" in rules_of(verify_timetable(raw_inputs, timetable_dicts))


def test_t3_course_scheduled_twice(raw_inputs, timetable_dicts):
    # "two sections of one course at different times" (D10)
    second = dict(entry_of(timetable_dicts, "C1"), date="2026-01-13")
    timetable_dicts.append(second)
    assert "T3" in rules_of(verify_timetable(raw_inputs, timetable_dicts))


def test_t3_course_missing(raw_inputs, timetable_dicts):
    timetable_dicts[:] = [r for r in timetable_dicts if r["course_code"] != "C4"]
    assert "T3" in rules_of(verify_timetable(raw_inputs, timetable_dicts))


def test_t3_missing_course_allowed_when_skipped(raw_inputs, timetable_dicts):
    timetable_dicts[:] = [r for r in timetable_dicts if r["course_code"] != "C4"]
    assert verify_timetable(raw_inputs, timetable_dicts, skipped=["C4"]) == []


def test_t4_three_exams_in_one_day(raw_inputs, timetable_dicts):
    # student 001 sits C1, C2 and C4: put all three on D1 in sessions 0, 2 and 4
    entry_of(timetable_dicts, "C4").update(date="2026-01-12", start="19:00", end="20:00")
    assert "T4" in rules_of(verify_timetable(raw_inputs, timetable_dicts))


def test_t4_consecutive_sessions(raw_inputs, timetable_dicts):
    # student 001 sits C1 (session 0) and C2 (now session 1) on the same day
    entry_of(timetable_dicts, "C2").update(start="11:30", end="13:30")
    assert "T4" in rules_of(verify_timetable(raw_inputs, timetable_dicts))


def test_t4_two_exams_with_one_session_between_is_allowed(raw_inputs, timetable_dicts):
    # the valid fixture already has C1 (session 0) and C2 (session 2) for student 001
    assert verify_timetable(raw_inputs, timetable_dicts) == []


def test_t4_same_session_overlap(raw_inputs, timetable_dicts):
    entry_of(timetable_dicts, "C2").update(start="09:00", end="11:00")  # 001 in C1 and C2
    assert "T4" in rules_of(verify_timetable(raw_inputs, timetable_dicts))


def extra_students_inputs(count, flagged, course="C1"):
    """Fixture campus plus `count` extra students registered for one course."""
    inputs = build_inputs()
    for number in range(count):
        roll = "X%03d" % number
        inputs.students.append(Student(roll, "Extra %03d" % number, flagged))
        inputs.attendance[course].append(roll)
    return inputs


def test_t5_session_with_more_students_than_usable_seats(timetable_dicts):
    # campus holds 7 + 9 + 6 = 22 students under gap 1; C1 gets 5 + 20 = 25
    inputs = extra_students_inputs(20, False)
    raw = to_raw_inputs(inputs, build_settings())
    assert "T5" in rules_of(verify_timetable(raw, timetable_dicts))


def test_t5_at_exact_capacity_is_allowed(timetable_dicts):
    inputs = extra_students_inputs(17, False)   # 5 + 17 = 22 = campus capacity
    raw = to_raw_inputs(inputs, build_settings())
    assert verify_timetable(raw, timetable_dicts) == []


def test_t5_flagged_students_exceed_accessible_seats(timetable_dicts):
    # accessible seats = R101 only = 7; C1 has bob (flagged) + 7 extra flagged = 8
    inputs = extra_students_inputs(7, True)
    raw = to_raw_inputs(inputs, build_settings())
    assert "T5" in rules_of(verify_timetable(raw, timetable_dicts))


def test_violation_dicts_have_required_keys(timetable_dicts):
    inputs = extra_students_inputs(20, False)
    raw = to_raw_inputs(inputs, build_settings())
    entry_of(timetable_dicts, "C2").update(start="09:30", end="11:30")
    violations = verify_timetable(raw, timetable_dicts)
    assert violations
    rules_of(violations)


# ---------------------------------------------------------------------------
# Seating (S2-S6)
# ---------------------------------------------------------------------------

def test_valid_seating_has_no_violations(raw_seating_inputs, timetable_dicts, seating_dicts):
    assert verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts) == []


def test_valid_two_course_room_has_no_violations(raw_seating_inputs, pair_timetable_dicts,
                                                 pair_seating_dicts):
    assert verify_seating(raw_seating_inputs, pair_timetable_dicts, pair_seating_dicts) == []


def test_s2_missing_student(raw_seating_inputs, timetable_dicts, seating_dicts):
    seating_dicts.remove(row_of(seating_dicts, "C1", "005"))
    assert "S2" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s2_seat_used_twice(raw_seating_inputs, timetable_dicts, seating_dicts):
    row_of(seating_dicts, "C1", "005").update(row=3, column=1)   # dave already sits at (3,1)
    assert "S2" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s2_blocked_seat_used(raw_seating_inputs, timetable_dicts, seating_dicts):
    row_of(seating_dicts, "C1", "003").update(row=1, column=4)   # (1,4) is blocked in R101
    assert "S2" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s2_student_seated_twice_for_one_exam(raw_seating_inputs, timetable_dicts, seating_dicts):
    extra = dict(row_of(seating_dicts, "C1", "005"), room_id="R201", building_id="B1",
                 row=5, column=1)
    seating_dicts.append(extra)
    assert "S2" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s2_student_not_registered_for_course(raw_seating_inputs, timetable_dicts, seating_dicts):
    seating_dicts.append(dict(row_of(seating_dicts, "C1", "005"), roll_no="009",
                              name="Ivy Stone", row=3, column=3))
    assert "S2" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s3_three_courses_in_one_room(raw_seating_inputs):
    timetable = timetable_to_dicts([make_entry("C2", D1, 0, S0, 120, 4),
                                    make_entry("C3", D1, 0, S0, 90, 4),
                                    make_entry("C5", D1, 0, S0, 60, 2)])
    seating = seating_to_dicts([
        seat(D1, S0, "C2", "B1", "R201", 1, 1, "001", "Alice Khan"),
        seat(D1, S0, "C3", "B1", "R201", 3, 1, "002", "bob Lee"),
        seat(D1, S0, "C5", "B1", "R201", 5, 1, "004", "dave Evans"),
    ])
    assert "S3" in rules_of(verify_seating(raw_seating_inputs, timetable, seating))


def test_s3_two_courses_in_one_row(raw_seating_inputs, pair_timetable_dicts, pair_seating_dicts):
    # Henry (C2) sits at R201 row 1; put Jack (C3) in the same row
    row_of(pair_seating_dicts, "C3", "010").update(building_id="B1", room_id="R201",
                                                   row=1, column=2)
    violations = verify_seating(raw_seating_inputs, pair_timetable_dicts, pair_seating_dicts)
    assert "S3" in rules_of(violations)


def test_s3_same_course_in_adjacent_occupied_rows_of_a_two_course_room(
        raw_seating_inputs, pair_timetable_dicts, pair_seating_dicts):
    # R201 gets rows 1,3,5 = C2, C2, C3 (A-A-B instead of A-B-A)
    row_of(pair_seating_dicts, "C2", "007").update(room_id="R201", row=1, column=1)
    row_of(pair_seating_dicts, "C2", "008").update(room_id="R201", row=3, column=1)
    row_of(pair_seating_dicts, "C3", "010").update(room_id="R201", row=5, column=1)
    violations = verify_seating(raw_seating_inputs, pair_timetable_dicts, pair_seating_dicts)
    assert "S3" in rules_of(violations)


def test_s4_occupied_rows_one_and_two(raw_seating_inputs, timetable_dicts, seating_dicts):
    row_of(seating_dicts, "C1", "004").update(row=2, column=1)
    row_of(seating_dicts, "C1", "005").update(row=2, column=2)
    assert "S4" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s4_gap_setting_is_respected(raw_seating_inputs, timetable_dicts, seating_dicts):
    # rows 1 and 3 are fine with gap 1 but too close with gap 2
    violations = verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts, gap=2)
    assert "S4" in rules_of(violations)


def test_s5_students_not_in_name_order(raw_seating_inputs, timetable_dicts, seating_dicts):
    alice = row_of(seating_dicts, "C1", "001")
    bob = row_of(seating_dicts, "C1", "002")
    alice["column"], bob["column"] = 2, 1
    assert "S5" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s5_hole_before_last_row(raw_seating_inputs, timetable_dicts, seating_dicts):
    # leave seat (1,3) empty while a later row is used
    row_of(seating_dicts, "C1", "003").update(row=3, column=1)
    row_of(seating_dicts, "C1", "004").update(row=3, column=2)
    row_of(seating_dicts, "C1", "005").update(row=3, column=3)
    assert "S5" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s6_flagged_student_on_floor_one(raw_seating_inputs, timetable_dicts, seating_dicts):
    row_of(seating_dicts, "C1", "002").update(room_id="R201", row=1, column=1)  # B1 floor 1
    assert "S6" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s6_flagged_student_in_building_without_ramp(raw_seating_inputs, timetable_dicts,
                                                     seating_dicts):
    row_of(seating_dicts, "C1", "002").update(building_id="B2", room_id="R001", row=1, column=1)
    assert "S6" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


# ---------------------------------------------------------------------------
# D24: flagged courses per session (T5)
# ---------------------------------------------------------------------------

def test_t5_flagged_courses_exceed_twice_accessible_rooms():
    """Only B1/R101 is accessible, so at most 2 courses with flagged students per session.
    C2 (006), C3 (009) and C5 (004) are disjoint and share one session -> T5."""
    inputs = build_inputs()
    for student in inputs.students:
        student.requires_accessible_ground_floor = student.roll_no in ("004", "006", "009")
    raw = to_raw_inputs(inputs, build_settings())
    timetable = [make_entry("C2", D1, 0, S0, 120, 4), make_entry("C3", D1, 0, S0, 90, 4),
                 make_entry("C5", D1, 0, S0, 60, 2)]
    violations = verify_timetable(raw, timetable_to_dicts(timetable), skipped=("C1", "C4"))
    assert "T5" in rules_of(violations)
    assert any("accessible" in v["detail"] for v in violations if v["rule"] == "T5")
    # two flagged courses in the session are fine
    ok = verify_timetable(raw, timetable_to_dicts(timetable[:2]), skipped=("C1", "C4", "C5"))
    assert "T5" not in rules_of(ok)


# ---------------------------------------------------------------------------
# More seating (S2, S5)
# ---------------------------------------------------------------------------

def test_s2_room_double_booked_by_overlapping_sessions(raw_seating_inputs, timetable_dicts,
                                                       seating_dicts):
    """C1 (09:00-11:00) and C2 moved to 10:00 both use B1/R101 on D1 -> S2."""
    entry_of(timetable_dicts, "C2").update(start="10:00", end="12:00")
    for row in seating_dicts:
        if row["course_code"] == "C2":
            row["start"] = "10:00"
    violations = verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts)
    assert "S2" in rules_of(violations)
    assert any("overlap" in v["detail"] for v in violations)


def test_s2_name_mismatch(raw_seating_inputs, timetable_dicts, seating_dicts):
    row_of(seating_dicts, "C1", "001")["name"] = "Somebody Else"
    assert "S2" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s2_seat_outside_room_grid(raw_seating_inputs, timetable_dicts, seating_dicts):
    row_of(seating_dicts, "C1", "005").update(row=9, column=9)   # R101 is 3 x 4
    assert "S2" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def test_s2_unknown_room(raw_seating_inputs, timetable_dicts, seating_dicts):
    row_of(seating_dicts, "C1", "005").update(room_id="R999")
    assert "S2" in rules_of(verify_seating(raw_seating_inputs, timetable_dicts, seating_dicts))


def single_block_inputs(raw_seating_inputs):
    """Only B1/R101 with seat (1,2) blocked; C5 (students 004, 005) alone on D1 09:00."""
    raw = copy.deepcopy(raw_seating_inputs)
    raw["blocked"] = [{"building_id": "B1", "room_id": "R101", "row": 1, "column": 2}]
    timetable = [{"course_code": "C5", "date": "2026-01-12", "start": "09:00", "end": "10:00"}]
    return raw, timetable


def seats_of(*cells):
    people = [("004", "dave Evans"), ("005", "Eve Adams")]
    return [{"date": "2026-01-12", "start": "09:00", "course_code": "C5",
             "building_id": "B1", "room_id": "R101", "row": r, "column": c,
             "roll_no": roll, "name": name}
            for (r, c), (roll, name) in zip(cells, people)]


def test_s5_block_skipping_blocked_seat_is_valid(raw_seating_inputs):
    raw, timetable = single_block_inputs(raw_seating_inputs)
    assert verify_seating(raw, timetable, seats_of((1, 1), (1, 3))) == []


def test_s5_block_not_skipping_blocked_seat_is_a_violation(raw_seating_inputs):
    raw, timetable = single_block_inputs(raw_seating_inputs)
    # sits on the blocked seat (1,2): not allowed
    assert verify_seating(raw, timetable, seats_of((1, 1), (1, 2)))
    # leaves the usable seat (1,3) empty and jumps to (1,4): fill rule S5 broken
    assert "S5" in rules_of(verify_seating(raw, timetable, seats_of((1, 1), (1, 4))))


def test_s4_col_gap_rejects_adjacent_columns(raw_seating_inputs):
    """Adjacent columns (1, 1) and (1, 2) must FAIL verification when col_gap=1."""
    raw = copy.deepcopy(raw_seating_inputs)
    raw["blocked"] = []
    timetable = [{"course_code": "C5", "date": "2026-01-12", "start": "09:00", "end": "10:00"}]
    violations = verify_seating(raw, timetable, seats_of((1, 1), (1, 2)), gap=0, col_gap=1)
    assert "S4" in rules_of(violations)
    assert any(v.get("check_id") == "V6" and v["rule"] == "S4" for v in violations)
    # Separating by 1 empty column ((1, 1) and (1, 3)) passes cleanly
    assert verify_seating(raw, timetable, seats_of((1, 1), (1, 3)), gap=0, col_gap=1) == []


def test_t5_capacity_respects_col_gap(timetable_dicts):
    """VT4/T5 timetable capacity check accounts for col_gap independently."""
    # Conftest campus rooms: R101 (3x4, (1,4) blocked), R201 (5x3), R001 (3x3).
    # With gap=1, col_gap=1:
    #   R101 allowed cols [1, 3] -> rows [1, 3] = 4 seats
    #   R201 allowed cols [1, 3] -> rows [1, 3, 5] = 6 seats
    #   R001 allowed cols [1, 3] -> rows [1, 3] = 4 seats
    #   Total = 14 seats per session.
    inputs_ok = extra_students_inputs(9, False)       # C1 has 5 + 9 = 14 students
    settings = build_settings()
    settings.col_gap = 1
    assert verify_timetable(to_raw_inputs(inputs_ok, settings), timetable_dicts) == []

    inputs_over = extra_students_inputs(10, False)    # C1 has 5 + 10 = 15 > 14 students
    assert "T5" in rules_of(verify_timetable(to_raw_inputs(inputs_over, settings), timetable_dicts))


def test_s4_gap_zero_allows_skipping_only_fully_blocked_row(raw_seating_inputs):
    """Under gap=0, jumping from Row 1 to Row 3 passes iff Row 2 is fully blocked."""
    raw = copy.deepcopy(raw_seating_inputs)
    timetable = [{"course_code": "C5", "date": "2026-01-12", "start": "09:00", "end": "10:00"}]
    seats = seats_of((1, 1), (3, 1))

    # Row 2 unblocked -> S4 violation must fire
    raw["blocked"] = []
    assert "S4" in rules_of(verify_seating(raw, timetable, seats, gap=0))

    # Row 2 completely blocked (all 4 columns of R101) -> no S4 violation.
    # Also block (1,2..4) so the 2-student fixture fills Row 1 before Row 3 (S5).
    raw["blocked"] = [
        {"building_id": "B1", "room_id": "R101", "row": 2, "column": col}
        for col in range(1, 5)
    ] + [
        {"building_id": "B1", "room_id": "R101", "row": 1, "column": col}
        for col in range(2, 5)
    ]
    assert verify_seating(raw, timetable, seats, gap=0) == []


# ---------------------------------------------------------------------------
# Independence (hard rule 2): only core/theme.py may import streamlit
# ---------------------------------------------------------------------------

def test_core_modules_do_not_import_streamlit():
    core_dir = VERIFIER_PATH.parent
    checked = 0
    for path in sorted(core_dir.glob("*.py")):
        if path.name == "theme.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            assert all(n.split(".")[0] != "streamlit" for n in names), path.name
        checked += 1
    assert checked > 5


def test_ui_helpers_module_no_longer_exists():
    assert not (VERIFIER_PATH.parent / "ui_helpers.py").exists()


# ---------------------------------------------------------------------------
# Column-alternating seating verification
# ---------------------------------------------------------------------------

def _two_course_col_raw():
    raw = {
        "buildings": [{"building_id": "B1", "name": "Main", "floors": 1, "medical_assistance": True, "ramp": True}],
        "rooms": [{"building_id": "B1", "room_id": "R101", "floor": 0, "rows": 4, "columns": 4}],
        "blocked": [],
        "courses": [{"course_code": "C1", "duration_minutes": 60}, {"course_code": "C2", "duration_minutes": 60}],
        "students": [
            {"roll_no": "A1", "name": "Alice", "requires_accessible_ground_floor": False},
            {"roll_no": "A2", "name": "Bob", "requires_accessible_ground_floor": False},
            {"roll_no": "B1", "name": "Cara", "requires_accessible_ground_floor": False},
            {"roll_no": "B2", "name": "Dan", "requires_accessible_ground_floor": False},
        ],
        "attendance": {"C1": ["A1", "A2"], "C2": ["B1", "B2"]},
        "settings": None,
    }
    tt = [
        {"course_code": "C1", "date": "2027-01-11", "start": "09:00", "end": "10:00"},
        {"course_code": "C2", "date": "2027-01-11", "start": "09:00", "end": "10:00"},
    ]
    valid = [
        {"date": "2027-01-11", "start": "09:00", "course_code": "C1", "building_id": "B1", "room_id": "R101", "row": 1, "column": 1, "roll_no": "A1", "name": "Alice"},
        {"date": "2027-01-11", "start": "09:00", "course_code": "C1", "building_id": "B1", "room_id": "R101", "row": 3, "column": 1, "roll_no": "A2", "name": "Bob"},
        {"date": "2027-01-11", "start": "09:00", "course_code": "C2", "building_id": "B1", "room_id": "R101", "row": 1, "column": 2, "roll_no": "B1", "name": "Cara"},
        {"date": "2027-01-11", "start": "09:00", "course_code": "C2", "building_id": "B1", "room_id": "R101", "row": 3, "column": 2, "roll_no": "B2", "name": "Dan"},
    ]
    return raw, tt, valid


def test_column_alternating_verifier_accepts_valid():
    raw, tt, valid = _two_course_col_raw()
    assert verify_seating(raw, tt, valid, gap=1, col_gap=0, seating_layout="column_alternating") == []


def test_column_alternating_verifier_rejects_mixed_column():
    raw, tt, seats = _two_course_col_raw()
    seats[1]["column"] = 2
    seats[2]["column"] = 1
    assert "S3" in rules_of(verify_seating(raw, tt, seats, gap=1, col_gap=0, seating_layout="column_alternating"))


def test_column_alternating_verifier_rejects_adjacent_same_course_columns():
    raw, tt, _ = _two_course_col_raw()
    seats = [
        {"date": "2027-01-11", "start": "09:00", "course_code": "C1", "building_id": "B1", "room_id": "R101", "row": 1, "column": 1, "roll_no": "A1", "name": "Alice"},
        {"date": "2027-01-11", "start": "09:00", "course_code": "C1", "building_id": "B1", "room_id": "R101", "row": 1, "column": 2, "roll_no": "A2", "name": "Bob"},
        {"date": "2027-01-11", "start": "09:00", "course_code": "C2", "building_id": "B1", "room_id": "R101", "row": 1, "column": 3, "roll_no": "B1", "name": "Cara"},
        {"date": "2027-01-11", "start": "09:00", "course_code": "C2", "building_id": "B1", "room_id": "R101", "row": 1, "column": 4, "roll_no": "B2", "name": "Dan"},
    ]
    assert "S3" in rules_of(verify_seating(raw, tt, seats, gap=0, col_gap=0, seating_layout="column_alternating"))


def test_column_alternating_verifier_rejects_bad_row_gap_and_col_gap():
    raw, tt, seats = _two_course_col_raw()
    # Adjacent rows (1 and 2) fail when gap=1
    seats[1]["row"] = 2
    assert "S4" in rules_of(verify_seating(raw, tt, seats, gap=1, col_gap=0, seating_layout="column_alternating"))

    # Adjacent columns (1 and 2) fail when col_gap=1
    raw2, tt2, seats2 = _two_course_col_raw()
    assert "S4" in rules_of(verify_seating(raw2, tt2, seats2, gap=1, col_gap=1, seating_layout="column_alternating"))


def test_column_alternating_verifier_rejects_wrong_name_order():
    raw, tt, seats = _two_course_col_raw()
    seats[0]["row"], seats[1]["row"] = seats[1]["row"], seats[0]["row"]
    assert "S5" in rules_of(verify_seating(raw, tt, seats, gap=1, col_gap=0, seating_layout="column_alternating"))
