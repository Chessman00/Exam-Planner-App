"""Input validation (INPUT FILES section, D20) for core/validate_input.py.

Assumed shape of `files` for validate_all (see tests/conftest.py write_input_files):
  {"buildings": path, "rooms": path, "blocked": path, "courses": path,
   "students": path, "attendance": {course_code: path}}
"""

import pytest

from core.models import ExamInputs
from core.validate_input import INVALID_INPUT_MESSAGE, validate_all

ERROR_KEYS = {"file", "row", "column", "message", "fix"}


def run(write_files, tables, attendance):
    """Write the (edited) tables to CSV and validate them."""
    return validate_all(write_files(tables, attendance))


def assert_invalid(result, file_part):
    """The inputs were rejected and at least one error mentions file_part in its file."""
    inputs, errors = result
    assert inputs is None
    assert errors
    for error in errors:
        assert ERROR_KEYS <= set(error)
    assert any(file_part in str(e["file"]) for e in errors), errors
    return errors


def test_message_text_is_exact():
    assert INVALID_INPUT_MESSAGE == ("No seating plan can be generated. "
                                     "Fix the CSV errors below and upload the corrected files.")


def test_valid_files_pass(tables, write_files, inputs):
    inputs_read, errors = run(write_files, *tables)
    assert errors == []
    assert isinstance(inputs_read, ExamInputs)
    assert inputs_read.buildings == inputs.buildings
    assert inputs_read.rooms == inputs.rooms
    assert inputs_read.blocked == inputs.blocked
    assert inputs_read.courses == inputs.courses
    assert inputs_read.students == inputs.students
    assert {c: list(r) for c, r in inputs_read.attendance.items()} == inputs.attendance


def test_roll_no_is_read_as_text(tables, write_files):
    table_set, attendance = tables
    # fixture rolls such as "007" have leading zeros: they must not become the number 7
    inputs_read, errors = run(write_files, table_set, attendance)
    assert errors == []
    rolls = [s.roll_no for s in inputs_read.students]
    assert "007" in rolls and "001" in rolls
    assert all(isinstance(r, str) for r in rolls)
    assert "007" in inputs_read.attendance["C2"]
    assert 7 not in inputs_read.attendance["C2"]


def test_missing_header_column(tables, write_files):
    table_set, attendance = tables
    header, rows = table_set["students"]
    table_set["students"] = (["roll_no", "requires_accessible_ground_floor"],
                             [[r[0], r[2]] for r in rows])
    errors = assert_invalid(run(write_files, table_set, attendance), "students")
    assert any("name" in str(e["column"]) for e in errors)


def test_duplicate_roll_no_in_students(tables, write_files):
    table_set, attendance = tables
    table_set["students"][1].append(["003", "Carol Again", "false"])
    assert_invalid(run(write_files, table_set, attendance), "students")


def test_duplicate_course(tables, write_files):
    table_set, attendance = tables
    table_set["courses"][1].append(["C1", "90"])
    assert_invalid(run(write_files, table_set, attendance), "courses")


def test_unknown_roll_in_attendance(tables, write_files):
    table_set, attendance = tables
    attendance["C1"][1].append(["999"])
    assert_invalid(run(write_files, table_set, attendance), "attendance_C1")


def test_missing_attendance_file_for_course(tables, write_files):
    table_set, attendance = tables
    del attendance["C2"]
    errors = assert_invalid(run(write_files, table_set, attendance), "C2")
    assert errors


def test_attendance_file_for_unknown_course(tables, write_files):
    table_set, attendance = tables
    attendance["C9"] = (["roll_no"], [["001"]])
    assert_invalid(run(write_files, table_set, attendance), "C9")


def test_duplicate_roll_inside_one_attendance_file(tables, write_files):
    table_set, attendance = tables
    attendance["C1"][1].append(["001"])
    assert_invalid(run(write_files, table_set, attendance), "attendance_C1")


def test_bad_true_false_flag(tables, write_files):
    table_set, attendance = tables
    table_set["students"][1][0][2] = "maybe"
    errors = assert_invalid(run(write_files, table_set, attendance), "students")
    assert any("requires_accessible_ground_floor" in str(e["column"]) for e in errors)


def test_flags_are_case_insensitive(tables, write_files):
    table_set, attendance = tables
    table_set["students"][1][1][2] = "TRUE"
    table_set["students"][1][0][2] = "False"
    inputs_read, errors = run(write_files, table_set, attendance)
    assert errors == []
    flags = {s.roll_no: s.requires_accessible_ground_floor for s in inputs_read.students}
    assert flags["002"] is True and flags["001"] is False


def test_bad_building_flag(tables, write_files):
    table_set, attendance = tables
    table_set["buildings"][1][0][4] = "yes"
    assert_invalid(run(write_files, table_set, attendance), "buildings")


def test_blocked_seat_outside_room(tables, write_files):
    table_set, attendance = tables
    table_set["blocked"][1].append(["B1", "R101", "9", "1"])   # R101 has 3 rows
    assert_invalid(run(write_files, table_set, attendance), "blocked")


def test_blocked_seat_column_outside_room(tables, write_files):
    table_set, attendance = tables
    table_set["blocked"][1].append(["B1", "R101", "1", "5"])   # R101 has 4 columns
    assert_invalid(run(write_files, table_set, attendance), "blocked")


def test_blocked_seat_in_unknown_room(tables, write_files):
    table_set, attendance = tables
    table_set["blocked"][1].append(["B1", "NOPE", "1", "1"])
    assert_invalid(run(write_files, table_set, attendance), "blocked")


@pytest.mark.parametrize("floor", ["2", "-1"])
def test_room_floor_out_of_range(tables, write_files, floor):
    table_set, attendance = tables
    table_set["rooms"][1][0][2] = floor    # B1 has floors 0 and 1 only
    assert_invalid(run(write_files, table_set, attendance), "rooms")


@pytest.mark.parametrize("value", ["0", "-30"])
def test_non_positive_duration(tables, write_files, value):
    table_set, attendance = tables
    table_set["courses"][1][0][1] = value
    assert_invalid(run(write_files, table_set, attendance), "courses")


def test_non_numeric_duration(tables, write_files):
    table_set, attendance = tables
    table_set["courses"][1][0][1] = "two hours"
    assert_invalid(run(write_files, table_set, attendance), "courses")


def test_room_in_unknown_building(tables, write_files):
    table_set, attendance = tables
    table_set["rooms"][1][0][0] = "B9"
    assert_invalid(run(write_files, table_set, attendance), "rooms")


def test_empty_attendance_file_is_an_error(tables, write_files):
    table_set, attendance = tables
    attendance["C5"] = (["roll_no"], [])
    assert_invalid(run(write_files, table_set, attendance), "C5")


def test_every_error_has_all_keys_for_many_mistakes(tables, write_files):
    table_set, attendance = tables
    table_set["courses"][1][0][1] = "0"
    table_set["students"][1][0][2] = "maybe"
    attendance["C1"][1].append(["999"])
    inputs_read, errors = run(write_files, table_set, attendance)
    assert inputs_read is None
    assert len(errors) >= 3
    for error in errors:
        assert ERROR_KEYS <= set(error)
        assert error["message"] and error["fix"]


# ---------------------------------------------------------------------------
# Robustness (D20 and amendments)
# ---------------------------------------------------------------------------

def test_non_numeric_floors_in_buildings_gives_errors(tables, write_files):
    table_set, attendance = tables
    table_set["buildings"][1][0][2] = "two"
    errors = assert_invalid(run(write_files, table_set, attendance), "buildings")
    assert any("floors" in str(e["column"]) for e in errors)


def test_duplicate_blocked_seat_is_an_error(tables, write_files):
    table_set, attendance = tables
    table_set["blocked"][1].append(list(table_set["blocked"][1][0]))
    assert_invalid(run(write_files, table_set, attendance), "blocked")


def test_row_with_more_fields_than_header_gives_errors_not_exception(tables, write_files):
    table_set, attendance = tables
    files = write_files(table_set, attendance)
    with open(files["rooms"], "a", encoding="utf-8") as handle:
        handle.write("B1,R301,0,3,3,extra,fields\n")
    inputs_read, errors = validate_all(files)   # must not raise
    # the file is either rejected with errors or the extra fields are reported; never silent
    assert inputs_read is None
    assert errors
    for error in errors:
        assert ERROR_KEYS <= set(error)


def test_header_only_timetable_csv_is_an_error():
    """F4: a timetable CSV with a header but no exams is invalid input, not an empty plan."""
    import io
    from core.validate_input import validate_timetable_upload
    source = io.BytesIO(b"date,start,end,course_code\n")
    entries, errors = validate_timetable_upload(source, "timetable.csv", None)
    assert entries is None
    assert len(errors) == 1
    assert ERROR_KEYS <= set(errors[0])
    assert errors[0]["file"] == "timetable.csv"


def test_unknown_course_in_timetable_csv_names_its_row():
    """F6 (G5): the unknown-course error gives the spreadsheet row of that exam."""
    import io
    from core.validate_input import validate_timetable_upload
    source = io.BytesIO(b"date,start,end,course_code\n"
                        b"2027-01-11,09:00,10:00,C001\n"
                        b"2027-01-11,09:00,10:00,XX9\n")
    entries, errors = validate_timetable_upload(source, "t.csv", ["C001"])
    assert entries is None
    assert len(errors) == 1
    assert errors[0]["row"] == 3
    assert errors[0]["column"] == "course_code"


def test_unknown_course_in_timetable_xlsx_names_sheet_and_row():
    """F6 (G5): for this app's timetable.xlsx the error names the day sheet and row."""
    import io
    from datetime import date, time
    from core.excel_export import timetable_xlsx
    from core.models import TimetableEntry
    from core.validate_input import validate_timetable_upload
    timetable = [TimetableEntry("XX9", date(2027, 1, 11), 0, time(9, 0), time(10, 0), 5)]
    source = io.BytesIO(timetable_xlsx(timetable, []))
    entries, errors = validate_timetable_upload(source, "timetable.xlsx", ["C001"])
    assert entries is None
    assert len(errors) == 1
    assert errors[0]["row"].startswith("2027-01-11, row ")
    assert errors[0]["column"] == "Course"
