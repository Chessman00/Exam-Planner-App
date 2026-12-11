"""CSV input validation (INPUT FILES section, D20).

Every file is read as text (hard rule 6), cells are stripped, and every problem is
collected as a dict {file, row, column, message, fix} (G5). Row numbers are the ones a
spreadsheet shows (header = row 1, first data row = row 2). If any error is found the
caller shows INVALID_INPUT_MESSAGE and runs no solver.

A "source" can be a path (str / Path), a file-like object (Streamlit UploadedFile) or a
pandas DataFrame (used by the in-app course editor and the generator).
"""

import io
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from core.models import (BlockedSeat, Building, Course, ExamInputs, Room, Student,
                         TimetableEntry)
from core.sessions import parse_time

INVALID_INPUT_MESSAGE = ("No seating plan can be generated. "
                         "Fix the CSV errors below and upload the corrected files.")

BUILDING_COLUMNS = ["building_id", "name", "floors", "medical_assistance", "ramp"]
ROOM_COLUMNS = ["building_id", "room_id", "floor", "rows", "columns"]
BLOCKED_COLUMNS = ["building_id", "room_id", "row", "column"]
COURSE_COLUMNS = ["course_code", "duration_minutes"]
STUDENT_COLUMNS = ["roll_no", "name", "requires_accessible_ground_floor"]
ATTENDANCE_COLUMNS = ["roll_no"]
TIMETABLE_COLUMNS = ["date", "start", "end", "course_code"]


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def make_error(file, row, column, message, fix):
    """Build one error dict (G5): file, row, column, plain message, suggested fix."""
    return {"file": file, "row": row, "column": column, "message": message, "fix": fix}


def parse_int(text):
    """Read text such as "120" or "120.0" as an int; return None if it is not a whole number."""
    try:
        return int(str(text).strip())
    except ValueError:
        pass
    try:
        number = float(str(text).strip())
    except ValueError:
        return None
    if number.is_integer():
        return int(number)
    return None


def parse_flag(text):
    """D20: flags are "true" or "false" in any letter case. Returns True/False/None."""
    lowered = str(text).strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    return None


def clean_frame(frame):
    """Turn every cell into stripped text; missing values become empty text."""
    frame = frame.copy()
    frame.columns = [str(c).strip().lstrip("﻿") for c in frame.columns]
    for column in frame.columns:
        frame[column] = [("" if pd.isna(v) else str(v).strip()) for v in frame[column]]
    return frame


def read_csv_as_text(source, file_name, required_columns):
    """Read one table as text and check its header.

    Returns (DataFrame, errors). The frame is None when the file cannot be read or a
    required column is missing. Extra columns are ignored.
    """
    try:
        if isinstance(source, pd.DataFrame):
            frame = source
        else:
            if hasattr(source, "seek"):
                source.seek(0)
            frame = pd.read_csv(source, dtype=str, keep_default_na=False,
                                encoding="utf-8-sig", index_col=False)
    except pd.errors.EmptyDataError:
        return None, [make_error(file_name, 1, "", "The file is empty.",
                                 "Add a header row: " + ", ".join(required_columns) + ".")]
    except (OSError, UnicodeDecodeError, pd.errors.ParserError) as problem:
        return None, [make_error(file_name, "", "", "The file could not be read (" +
                                 str(problem)[:80] + ").",
                                 "Save it again as a plain CSV file (UTF-8) and upload it.")]
    frame = clean_frame(frame).reset_index(drop=True)
    errors = []
    for column in required_columns:
        if column not in frame.columns:
            errors.append(make_error(
                file_name, 1, column, "The column '" + column + "' is missing from the header.",
                "Add a column named exactly '" + column + "'. Expected header: " +
                ", ".join(required_columns) + "."))
    if errors:
        return None, errors
    return frame, []


def row_number(index):
    """Spreadsheet row number of a 0-based data row (header is row 1)."""
    return index + 2


def check_required_text(value, file_name, row, column, errors):
    """Add an error if a cell that must be filled is empty. Returns True if it is filled."""
    if value == "":
        errors.append(make_error(file_name, row, column, "The cell is empty.",
                                 "Type a value in '" + column + "'."))
        return False
    return True


def check_number(value, file_name, row, column, minimum, errors):
    """Read a whole number >= minimum from a cell; add an error and return None if not."""
    number = parse_int(value)
    if number is None:
        errors.append(make_error(file_name, row, column, "'" + value + "' is not a whole number.",
                                 "Write a whole number such as " + str(max(minimum, 1)) + "."))
        return None
    if number < minimum:
        errors.append(make_error(file_name, row, column,
                                 "'" + value + "' is too small (minimum " + str(minimum) + ").",
                                 "Use a number of " + str(minimum) + " or more."))
        return None
    return number


def check_flag(value, file_name, row, column, errors):
    """D20: read a true/false cell; add an error and return None if it is anything else."""
    flag = parse_flag(value)
    if flag is None:
        errors.append(make_error(file_name, row, column, "'" + value + "' is not true or false.",
                                 "Write exactly true or false."))
    return flag


# ---------------------------------------------------------------------------
# One validator per campus file
# ---------------------------------------------------------------------------

def validate_buildings(source, file_name="buildings.csv"):
    """Check buildings.csv: unique ids, floors >= 1, medical_assistance and ramp flags."""
    frame, errors = read_csv_as_text(source, file_name, BUILDING_COLUMNS)
    if frame is None:
        return None, errors
    buildings, seen = [], set()
    for i, record in frame.iterrows():
        row = row_number(i)
        ok = check_required_text(record["building_id"], file_name, row, "building_id", errors)
        if ok and record["building_id"] in seen:
            errors.append(make_error(file_name, row, "building_id",
                                     "Building '" + record["building_id"] + "' appears twice.",
                                     "Give every building its own id."))
        seen.add(record["building_id"])
        floors = check_number(record["floors"], file_name, row, "floors", 1, errors)
        medical = check_flag(record["medical_assistance"], file_name, row,
                             "medical_assistance", errors)
        ramp = check_flag(record["ramp"], file_name, row, "ramp", errors)
        buildings.append(Building(record["building_id"], record["name"], floors, medical, ramp))
    if frame.empty:
        errors.append(make_error(file_name, 2, "", "There are no buildings.",
                                 "Add at least one building row."))
    return buildings, errors


def validate_rooms(source, buildings, file_name="rooms.csv"):
    """Check rooms.csv: known building, unique room, 0 <= floor < building floors, size >= 1."""
    frame, errors = read_csv_as_text(source, file_name, ROOM_COLUMNS)
    if frame is None:
        return None, errors
    floors_of = {b.building_id: b.floors for b in buildings}
    rooms, seen = [], set()
    for i, record in frame.iterrows():
        row = row_number(i)
        building_id, room_id = record["building_id"], record["room_id"]
        known = building_id in floors_of
        if not known:
            errors.append(make_error(file_name, row, "building_id",
                                     "Building '" + building_id + "' is not in buildings.csv.",
                                     "Use a building_id from buildings.csv or add the building."))
        if check_required_text(room_id, file_name, row, "room_id", errors):
            if (building_id, room_id) in seen:
                errors.append(make_error(file_name, row, "room_id",
                                         "Room '" + room_id + "' appears twice in " + building_id + ".",
                                         "Give each room in a building its own id."))
            seen.add((building_id, room_id))
        floor = check_number(record["floor"], file_name, row, "floor", 0, errors)
        if (known and floor is not None and floors_of[building_id] is not None
                and floor >= floors_of[building_id]):
            errors.append(make_error(
                file_name, row, "floor",
                "Floor " + str(floor) + " does not exist in " + building_id +
                " (it has " + str(floors_of[building_id]) + " floors, numbered from 0).",
                "Use a floor from 0 to " + str(floors_of[building_id] - 1) + "."))
        count_rows = check_number(record["rows"], file_name, row, "rows", 1, errors)
        count_cols = check_number(record["columns"], file_name, row, "columns", 1, errors)
        rooms.append(Room(building_id, room_id, floor, count_rows, count_cols))
    if frame.empty:
        errors.append(make_error(file_name, 2, "", "There are no rooms.",
                                 "Add at least one room row."))
    return rooms, errors


def validate_blocked(source, rooms, file_name="blocked.csv"):
    """Check blocked.csv: the room exists and the seat lies inside it (S2). May be empty."""
    frame, errors = read_csv_as_text(source, file_name, BLOCKED_COLUMNS)
    if frame is None:
        return None, errors
    room_of = {(r.building_id, r.room_id): r for r in rooms}
    blocked, seen = [], set()
    for i, record in frame.iterrows():
        row = row_number(i)
        key = (record["building_id"], record["room_id"])
        seat_row = check_number(record["row"], file_name, row, "row", 1, errors)
        seat_col = check_number(record["column"], file_name, row, "column", 1, errors)
        if key not in room_of:
            errors.append(make_error(file_name, row, "room_id",
                                     "Room " + key[0] + "/" + key[1] + " is not in rooms.csv.",
                                     "Use a building_id and room_id that exist in rooms.csv."))
            continue
        room = room_of[key]
        if seat_row is not None and room.rows is not None and seat_row > room.rows:
            errors.append(make_error(file_name, row, "row",
                                     "Row " + str(seat_row) + " is outside the room (it has " +
                                     str(room.rows) + " rows).",
                                     "Use a row from 1 to " + str(room.rows) + "."))
        elif seat_col is not None and room.columns is not None and seat_col > room.columns:
            errors.append(make_error(file_name, row, "column",
                                     "Column " + str(seat_col) + " is outside the room (it has " +
                                     str(room.columns) + " columns).",
                                     "Use a column from 1 to " + str(room.columns) + "."))
        elif seat_row is not None and seat_col is not None:
            if (key, seat_row, seat_col) in seen:
                errors.append(make_error(
                    file_name, row, "row",
                    "Seat row " + str(seat_row) + ", column " + str(seat_col) + " of " +
                    key[0] + "/" + key[1] + " is listed twice.",
                    "Remove the duplicate row."))
            else:
                blocked.append(BlockedSeat(key[0], key[1], seat_row, seat_col))
            seen.add((key, seat_row, seat_col))
    return blocked, errors


def validate_campus(buildings_source, rooms_source, blocked_source):
    """Validate the three campus files together. Returns ({buildings, rooms, blocked}, errors)."""
    buildings, errors = validate_buildings(buildings_source)
    if buildings is None:
        buildings = []
    rooms, room_errors = validate_rooms(rooms_source, buildings)
    errors += room_errors
    blocked, blocked_errors = validate_blocked(blocked_source, rooms or [])
    errors += blocked_errors
    if errors:
        return None, errors
    return {"buildings": buildings, "rooms": rooms, "blocked": blocked}, []


# ---------------------------------------------------------------------------
# Courses, students, attendance
# ---------------------------------------------------------------------------

def validate_courses_table(frame, file_name="courses.csv"):
    """Check a courses table held in memory (the UI's course editor): unique codes, duration > 0.

    Returns (list[Course] | None, errors).
    """
    table, errors = read_csv_as_text(frame, file_name, COURSE_COLUMNS)
    if table is None:
        return None, errors
    courses, seen = [], set()
    for i, record in table.iterrows():
        row = row_number(i)
        code = record["course_code"]
        if check_required_text(code, file_name, row, "course_code", errors):
            if code in seen:
                errors.append(make_error(file_name, row, "course_code",
                                         "Course '" + code + "' appears twice.",
                                         "Keep one row per course."))
            seen.add(code)
        minutes = check_number(record["duration_minutes"], file_name, row,
                               "duration_minutes", 1, errors)
        courses.append(Course(code, minutes))
    if table.empty:
        errors.append(make_error(file_name, 2, "", "There are no courses.",
                                 "Add at least one course row."))
    if errors:
        return None, errors
    return courses, []


def validate_courses(source, file_name="courses.csv"):
    """Check courses.csv (a path, file object or DataFrame). Same checks as the editor table."""
    return validate_courses_table(source, file_name)


def validate_students(source, file_name="students.csv"):
    """Check students.csv: unique roll_no, a name, and a true/false accessibility flag (S6)."""
    frame, errors = read_csv_as_text(source, file_name, STUDENT_COLUMNS)
    if frame is None:
        return None, errors
    students, seen = [], set()
    for i, record in frame.iterrows():
        row = row_number(i)
        roll = record["roll_no"]
        if check_required_text(roll, file_name, row, "roll_no", errors):
            if roll in seen:
                errors.append(make_error(file_name, row, "roll_no",
                                         "Roll number '" + roll + "' appears twice.",
                                         "Every student needs a unique roll number."))
            seen.add(roll)
        check_required_text(record["name"], file_name, row, "name", errors)
        flag = check_flag(record["requires_accessible_ground_floor"], file_name, row,
                          "requires_accessible_ground_floor", errors)
        students.append(Student(roll, record["name"], flag))
    if frame.empty:
        errors.append(make_error(file_name, 2, "", "There are no students.",
                                 "Add at least one student row."))
    return students, errors


def source_file_name(source, default):
    """Best guess of the original file name of a source (path or uploaded file)."""
    if isinstance(source, (str, Path)):
        return Path(source).name
    name = getattr(source, "name", None)
    if name:
        return Path(str(name)).name
    return default


def validate_attendance_file(source, course_code, roll_numbers):
    """Check one attendance file: right name, not empty, known rolls, no repeats (D20).

    Returns (list of roll numbers, errors).
    """
    expected = "attendance_" + course_code + ".csv"
    actual = source_file_name(source, expected)
    errors = []
    if not isinstance(source, pd.DataFrame) and actual != expected:
        errors.append(make_error(actual, "", "", "The file name does not match course '" +
                                 course_code + "'.", "Rename the file to exactly " + expected + "."))
    frame, read_errors = read_csv_as_text(source, expected, ATTENDANCE_COLUMNS)
    if frame is None:
        return None, errors + read_errors
    if frame.empty:
        errors.append(make_error(expected, 2, "roll_no", "The attendance file has no students.",
                                 "List at least one roll number, or remove the course."))
    rolls, seen = [], set()
    for i, roll in enumerate(frame["roll_no"]):
        row = row_number(i)
        if roll == "":
            errors.append(make_error(expected, row, "roll_no", "The cell is empty.",
                                     "Type a roll number or delete the row."))
        elif roll in seen:
            errors.append(make_error(expected, row, "roll_no",
                                     "Roll number '" + roll + "' is listed twice for this course.",
                                     "Delete the repeated row."))
        elif roll not in roll_numbers:
            errors.append(make_error(expected, row, "roll_no",
                                     "Roll number '" + roll + "' is not in students.csv.",
                                     "Add the student to students.csv or fix the roll number."))
        else:
            rolls.append(roll)
        seen.add(roll)
    return rolls, errors


def validate_students_and_attendance(students_source, attendance_sources, course_codes):
    """Validate students.csv and one attendance file per course (D20).

    attendance_sources is {course_code: source}. A missing file or a file for an unknown
    course is an error. Returns ({students, attendance}, errors).
    """
    students, errors = validate_students(students_source)
    roll_numbers = {s.roll_no for s in (students or [])}
    attendance = {}
    for code in course_codes:
        if code not in attendance_sources:
            errors.append(make_error("attendance_" + code + ".csv", "", "",
                                     "There is no attendance file for course " + code + ".",
                                     "Upload attendance_" + code + ".csv (one roll_no column)."))
            continue
        rolls, file_errors = validate_attendance_file(attendance_sources[code], code, roll_numbers)
        errors += file_errors
        attendance[code] = rolls
    for code in attendance_sources:
        if code not in course_codes:
            errors.append(make_error("attendance_" + code + ".csv", "", "",
                                     "Course " + code + " is not in courses.csv.",
                                     "Add the course to courses.csv or remove this file."))
    if errors:
        return None, errors
    return {"students": students, "attendance": attendance}, []


def validate_all(files):
    """Validate every input file (INPUT FILES, D20). Returns (ExamInputs, []) or (None, errors).

    files = {"buildings", "rooms", "blocked", "courses", "students": source,
             "attendance": {course_code: source}}
    """
    errors = []
    for key in ["buildings", "rooms", "blocked", "courses", "students"]:
        if files.get(key) is None:
            errors.append(make_error(key + ".csv", "", "", "The file " + key + ".csv is missing.",
                                     "Upload " + key + ".csv."))
    if errors:
        return None, errors
    campus, campus_errors = validate_campus(files["buildings"], files["rooms"], files["blocked"])
    courses, course_errors = validate_courses(files["courses"])
    codes = [c.course_code for c in (courses or [])]
    people, people_errors = validate_students_and_attendance(
        files["students"], files.get("attendance") or {}, codes)
    errors = campus_errors + course_errors + people_errors
    if errors:
        return None, errors
    return ExamInputs(campus["buildings"], campus["rooms"], campus["blocked"], courses,
                      people["students"], people["attendance"]), []


# ---------------------------------------------------------------------------
# Timetable upload (D7)
# ---------------------------------------------------------------------------

def parse_date_text(text):
    """Read YYYY-MM-DD text into a date, or None."""
    try:
        return datetime.strptime(str(text).strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def cell_to_time_text(value):
    """Turn an Excel cell (text, time or datetime) into 'HH:MM' text, or '' if not a time."""
    if hasattr(value, "strftime"):
        return value.strftime("%H:%M")
    return str(value).strip() if value is not None else ""


def make_placeholder_entry(code, day, start, end):
    """TimetableEntry with session_index=-1 and student_count=0 (filled in later by the clash module)."""
    return TimetableEntry(code, day, -1, start, end, 0)


def read_timetable_csv(source, file_name):
    """D7: read a CSV with columns date, start, end, course_code.

    Returns (entries, rows, errors); rows[i] is the spreadsheet row of entries[i], so
    later checks can name the row (G5).
    """
    frame, errors = read_csv_as_text(source, file_name, TIMETABLE_COLUMNS)
    if frame is None:
        return [], [], errors
    entries = []
    rows = []
    for i, record in frame.iterrows():
        row = row_number(i)
        day = parse_date_text(record["date"])
        if day is None:
            errors.append(make_error(file_name, row, "date", "'" + record["date"] +
                                     "' is not a date.", "Write the date as YYYY-MM-DD."))
        times = []
        for column in ["start", "end"]:
            try:
                times.append(parse_time(record[column]))
            except ValueError:
                errors.append(make_error(file_name, row, column, "'" + record[column] +
                                         "' is not a time.", "Write the time as HH:MM (24-hour)."))
        if check_required_text(record["course_code"], file_name, row, "course_code", errors) \
                and day is not None and len(times) == 2:
            if times[1] <= times[0]:
                errors.append(make_error(file_name, row, "end", "The exam ends before it starts.",
                                         "Make the end time later than the start time."))
            else:
                entries.append(make_placeholder_entry(record["course_code"], day, times[0], times[1]))
                rows.append(row)
    if frame.empty:
        # A header with no exams is not a timetable (same rule as the xlsx reader).
        errors.append(make_error(file_name, 2, "", "There are no exams in the file.",
                                 "Add one row per exam: " + ", ".join(TIMETABLE_COLUMNS) + "."))
    return entries, rows, errors


def read_timetable_xlsx(source, file_name):
    """D7/D8: read this app's timetable.xlsx. Day sheets are named YYYY-MM-DD.

    A data row is any row whose Course cell is non-empty and whose Start parses as HH:MM;
    the bold heading rows are skipped that way.
    Returns (entries, rows, errors); rows[i] is "<sheet>, row <n>" for entries[i] (G5).
    """
    from openpyxl import load_workbook
    try:
        if hasattr(source, "seek"):
            source.seek(0)
        workbook = load_workbook(source, data_only=True)
    except Exception as problem:
        return [], [], [make_error(file_name, "", "", "The Excel file could not be opened (" +
                               str(problem)[:80] + ").", "Upload the timetable.xlsx made by this app.")]
    entries = []
    rows = []
    for sheet in workbook.worksheets:
        day = parse_date_text(sheet.title)
        if day is None:
            continue
        for row_index, cells in enumerate(sheet.iter_rows(values_only=True), start=1):
            if len(cells) < 4 or not cells[3]:
                continue
            try:
                start, end = parse_time(cell_to_time_text(cells[1])), parse_time(cell_to_time_text(cells[2]))
            except ValueError:
                continue
            entries.append(make_placeholder_entry(str(cells[3]).strip(), day, start, end))
            rows.append("%s, row %d" % (sheet.title, row_index))
    if not entries:
        return [], [], [make_error(file_name, "", "", "No exams were found in the Excel file.",
                               "Upload the timetable.xlsx made by this app, or a CSV with columns " +
                               ", ".join(TIMETABLE_COLUMNS) + ".")]
    return entries, rows, []


def validate_timetable_upload(source, file_name, course_codes=None):
    """D7: read an uploaded timetable (CSV or this app's xlsx) and check course codes.

    Returns (list[TimetableEntry] | None, errors). Entries have session_index=-1 and
    student_count=0 until the clash module fills them in.
    """
    if str(file_name).lower().endswith(".xlsx"):
        entries, rows, errors = read_timetable_xlsx(source, file_name)
        course_column = "Course"
    else:
        entries, rows, errors = read_timetable_csv(source, file_name)
        course_column = "course_code"
    if course_codes is not None:
        for entry, row in zip(entries, rows):
            if entry.course_code not in course_codes:
                errors.append(make_error(file_name, row, course_column,
                                         "Course '" + entry.course_code + "' is not in your courses.",
                                         "Use a course code from your course list."))
    if errors:
        return None, errors
    return entries, []


# ---------------------------------------------------------------------------
# Templates (G5)
# ---------------------------------------------------------------------------

def csv_templates():
    """G5: {file name: CSV bytes} with the header and one example row for every upload."""
    examples = {
        "buildings.csv": (BUILDING_COLUMNS, ["B1", "Main Block", "3", "true", "true"]),
        "rooms.csv": (ROOM_COLUMNS, ["B1", "R101", "0", "6", "8"]),
        "blocked.csv": (BLOCKED_COLUMNS, ["B1", "R101", "2", "3"]),
        "courses.csv": (COURSE_COLUMNS, ["C001", "120"]),
        "students.csv": (STUDENT_COLUMNS, ["R0001", "Asha Rao", "false"]),
        "attendance_<course_code>.csv": (ATTENDANCE_COLUMNS, ["R0001"]),
        "timetable_upload.csv": (TIMETABLE_COLUMNS, ["2027-01-11", "09:00", "11:00", "C001"]),
    }
    result = {}
    for name, (header, example) in examples.items():
        buffer = io.StringIO()
        buffer.write(",".join(header) + "\n" + ",".join(example) + "\n")
        result[name] = buffer.getvalue().encode("utf-8")
    return result
