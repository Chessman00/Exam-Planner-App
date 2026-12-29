"""CSV input validation (SPEC: VALIDATION, POLISH).

Reads tables strictly as text (UTF-8 / UTF-8-BOM), treats empty cells and NaN
identically, and returns structured errors {file, row, column, message, fix}
plus non-blocking notices {level, file, row, column, message}.

If any validation error exists, callers show INVALID_INPUT_MESSAGE and run no solver.
"""

import io
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

import pandas as pd

from core.clean_input import read_csv_raw
from core.models import (
    BlockedSeat,
    Building,
    Course,
    ExamInputs,
    Room,
    Student,
    TimetableEntry,
)
from core.sessions import (
    group_overlapping_sessions,
    minutes_to_time,
    parse_time,
    time_to_minutes,
)

INVALID_INPUT_MESSAGE = (
    "No seating plan can be generated. Fix the CSV errors below and upload the corrected files."
)

BUILDING_COLUMNS = ["building_id", "name", "floors", "medical_assistance", "ramp"]
ROOM_COLUMNS = ["building_id", "room_id", "floor", "rows", "columns"]
BLOCKED_COLUMNS = ["building_id", "room_id", "row", "column"]
COURSE_COLUMNS = ["course_code", "duration_minutes"]
COURSE_TEMPLATE_COLUMNS = ["course_code", "duration_minutes", "section", "teacher_name"]
STUDENT_COLUMNS = ["roll_no", "name", "requires_accessible_ground_floor"]
ATTENDANCE_COLUMNS = ["roll_no"]
TIMETABLE_COLUMNS = ["course_code", "date", "start_time"]

MAX_DURATION_MINUTES = 600
MINUTES_PER_DAY = 24 * 60
DEFAULT_TIMEZONE = "Asia/Karachi"


def make_error(
    file: str, row: int | str, column: str, message: str, fix: str
) -> dict[str, Any]:
    """Build one blocking validation error dict."""
    return {
        "file": file,
        "row": row,
        "column": column,
        "message": message,
        "fix": fix,
    }


def make_notice(
    level: str, file: str, row: int | str, column: str, message: str
) -> dict[str, Any]:
    """Build one non-blocking notice dict (level is 'warning' or 'info')."""
    return {
        "level": level,
        "file": file,
        "row": row,
        "column": column,
        "message": message,
    }


def parse_int(text: Any) -> Optional[int]:
    """Parse an integer from text such as '120' or '120.0', or return None."""
    cleaned = str(text).strip()
    if not cleaned:
        return None
    try:
        return int(cleaned)
    except ValueError:
        pass
    try:
        number = float(cleaned)
    except ValueError:
        return None
    if number.is_integer():
        return int(number)
    return None


def parse_flag(text: Any) -> Optional[bool]:
    """Parse strictly 'true' or 'false' (case-insensitive) after cleaning."""
    lowered = str(text).strip().lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    return None


def clean_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Strip headers/cells and convert NaN/None into empty strings."""
    out = frame.copy()
    out.columns = [str(c).strip().lstrip("\ufeff") for c in out.columns]
    for column in out.columns:
        out[column] = [
            ("" if pd.isna(v) else str(v).strip()) for v in out[column]
        ]
    return out


def read_csv_as_text(
    source: Any, file_name: str, required_columns: list[str]
) -> tuple[Optional[pd.DataFrame], list[dict[str, Any]]]:
    """Read a CSV source as text and verify required header columns."""
    raw_df, read_err = read_csv_raw(source, file_name)
    if raw_df is None:
        return None, [
            make_error(
                file_name,
                1,
                "",
                read_err or "The file could not be read.",
                "Upload a valid UTF-8 CSV with header: " + ", ".join(required_columns) + ".",
            )
        ]
    frame = clean_frame(raw_df).reset_index(drop=True)
    errors: list[dict[str, Any]] = []
    for column in required_columns:
        if column not in frame.columns:
            errors.append(
                make_error(
                    file_name,
                    1,
                    column,
                    f"The column '{column}' is missing from the header.",
                    "Add a column named exactly '"
                    + column
                    + "'. Expected header: "
                    + ", ".join(required_columns)
                    + ".",
                )
            )
    if errors:
        return None, errors
    return frame, []


def row_number(index: int) -> int:
    """Convert 0-based DataFrame row index to 1-based spreadsheet row number."""
    return index + 2


def check_required_text(
    value: str, file_name: str, row: int, column: str, errors: list[dict[str, Any]]
) -> bool:
    """Add an error if `value` is empty; return True if non-empty."""
    if value == "":
        errors.append(
            make_error(
                file_name,
                row,
                column,
                "The cell is empty.",
                f"Enter a value in '{column}'.",
            )
        )
        return False
    return True


def check_number(
    value: Any,
    file_name: str,
    row: int,
    column: str,
    minimum: int,
    errors: list[dict[str, Any]],
    maximum: Optional[int] = None,
) -> Optional[int]:
    """Parse an integer within [minimum, maximum]; append error if invalid."""
    number = parse_int(value)
    if number is None:
        errors.append(
            make_error(
                file_name,
                row,
                column,
                f"'{value}' is not a whole number.",
                f"Write a whole number such as {max(minimum, 1)}.",
            )
        )
        return None
    if number < minimum:
        errors.append(
            make_error(
                file_name,
                row,
                column,
                f"'{value}' is too small (minimum {minimum}).",
                f"Use a number of {minimum} or more.",
            )
        )
        return None
    if maximum is not None and number > maximum:
        errors.append(
            make_error(
                file_name,
                row,
                column,
                f"'{value}' is too large (maximum {maximum}).",
                f"Use a number of {maximum} or less.",
            )
        )
        return None
    return number


def check_flag(
    value: Any, file_name: str, row: int, column: str, errors: list[dict[str, Any]]
) -> Optional[bool]:
    """Validate a boolean flag cell."""
    flag = parse_flag(value)
    if flag is None:
        errors.append(
            make_error(
                file_name,
                row,
                column,
                f"'{value}' is not true or false.",
                "Write true or false (or run Formatting fixes first).",
            )
        )
    return flag


# ---------------------------------------------------------------------------
# Campus validators
# ---------------------------------------------------------------------------


def validate_buildings(
    source: Any, file_name: str = "buildings.csv"
) -> tuple[Optional[list[Building]], list[dict[str, Any]]]:
    """Validate buildings.csv: unique building_id, floors >= 1, boolean flags."""
    frame, errors = read_csv_as_text(source, file_name, BUILDING_COLUMNS)
    if frame is None:
        return None, errors
    buildings: list[Building] = []
    seen: set[str] = set()
    for i, record in frame.iterrows():
        row = row_number(i)
        bid = record["building_id"]
        if check_required_text(bid, file_name, row, "building_id", errors):
            if bid in seen:
                errors.append(
                    make_error(
                        file_name,
                        row,
                        "building_id",
                        f"Building '{bid}' appears more than once.",
                        "Keep one row per building_id.",
                    )
                )
            seen.add(bid)
        check_required_text(record["name"], file_name, row, "name", errors)
        floors = check_number(record["floors"], file_name, row, "floors", 1, errors)
        medical = check_flag(
            record["medical_assistance"], file_name, row, "medical_assistance", errors
        )
        ramp = check_flag(record["ramp"], file_name, row, "ramp", errors)
        buildings.append(
            Building(
                bid,
                record["name"],
                floors or 0,
                bool(medical),
                bool(ramp),
            )
        )
    if frame.empty:
        errors.append(
            make_error(
                file_name,
                2,
                "",
                "There are no buildings.",
                "Add at least one building row.",
            )
        )
    return buildings, errors


def validate_rooms(
    source: Any, buildings: list[Building], file_name: str = "rooms.csv"
) -> tuple[Optional[list[Room]], list[dict[str, Any]]]:
    """Validate rooms.csv: known building, unique room, 0 <= floor < floors, rows/cols >= 1."""
    frame, errors = read_csv_as_text(source, file_name, ROOM_COLUMNS)
    if frame is None:
        return None, errors
    floors_of = {b.building_id: b.floors for b in buildings}
    rooms: list[Room] = []
    seen: set[tuple[str, str]] = set()
    for i, record in frame.iterrows():
        row = row_number(i)
        building_id, room_id = record["building_id"], record["room_id"]
        known = building_id in floors_of
        if not known:
            errors.append(
                make_error(
                    file_name,
                    row,
                    "building_id",
                    f"Building '{building_id}' is not in buildings.csv.",
                    "Use a building_id from buildings.csv or add the building.",
                )
            )
        if check_required_text(room_id, file_name, row, "room_id", errors):
            if (building_id, room_id) in seen:
                errors.append(
                    make_error(
                        file_name,
                        row,
                        "room_id",
                        f"Room '{room_id}' appears more than once in {building_id}.",
                        "Give each room in a building a unique room_id.",
                    )
                )
            seen.add((building_id, room_id))
        floor = check_number(record["floor"], file_name, row, "floor", 0, errors)
        if (
            known
            and floor is not None
            and floors_of[building_id] > 0
            and floor >= floors_of[building_id]
        ):
            errors.append(
                make_error(
                    file_name,
                    row,
                    "floor",
                    f"Floor {floor} does not exist in {building_id} "
                    f"(it has {floors_of[building_id]} floor(s), numbered from 0).",
                    f"Use a floor from 0 to {floors_of[building_id] - 1}.",
                )
            )
        count_rows = check_number(record["rows"], file_name, row, "rows", 1, errors)
        count_cols = check_number(record["columns"], file_name, row, "columns", 1, errors)
        rooms.append(
            Room(
                building_id,
                room_id,
                floor if floor is not None else 0,
                count_rows or 0,
                count_cols or 0,
            )
        )
    if frame.empty:
        errors.append(
            make_error(
                file_name,
                2,
                "",
                "There are no rooms.",
                "Add at least one room row.",
            )
        )
    return rooms, errors


def validate_blocked(
    source: Any, rooms: list[Room], file_name: str = "blocked.csv"
) -> tuple[Optional[list[BlockedSeat]], list[dict[str, Any]]]:
    """Validate blocked.csv: known room, coordinates inside room, no duplicates."""
    frame, errors = read_csv_as_text(source, file_name, BLOCKED_COLUMNS)
    if frame is None:
        return None, errors
    room_of = {(r.building_id, r.room_id): r for r in rooms}
    blocked: list[BlockedSeat] = []
    seen: set[tuple[tuple[str, str], int, int]] = set()
    for i, record in frame.iterrows():
        row = row_number(i)
        key = (record["building_id"], record["room_id"])
        seat_row = check_number(record["row"], file_name, row, "row", 1, errors)
        seat_col = check_number(record["column"], file_name, row, "column", 1, errors)
        if key not in room_of:
            errors.append(
                make_error(
                    file_name,
                    row,
                    "room_id",
                    f"Room {key[0]}/{key[1]} is not in rooms.csv.",
                    "Use a building_id and room_id that exist in rooms.csv.",
                )
            )
            continue
        room = room_of[key]
        if seat_row is not None and room.rows > 0 and seat_row > room.rows:
            errors.append(
                make_error(
                    file_name,
                    row,
                    "row",
                    f"Row {seat_row} is outside the room ({room.rows} rows).",
                    f"Use a row from 1 to {room.rows}.",
                )
            )
        elif seat_col is not None and room.columns > 0 and seat_col > room.columns:
            errors.append(
                make_error(
                    file_name,
                    row,
                    "column",
                    f"Column {seat_col} is outside the room ({room.columns} columns).",
                    f"Use a column from 1 to {room.columns}.",
                )
            )
        elif seat_row is not None and seat_col is not None:
            if (key, seat_row, seat_col) in seen:
                errors.append(
                    make_error(
                        file_name,
                        row,
                        "row",
                        f"Seat row {seat_row}, column {seat_col} of {key[0]}/{key[1]} is listed twice.",
                        "Remove the duplicate row (or run Formatting fixes).",
                    )
                )
            else:
                blocked.append(BlockedSeat(key[0], key[1], seat_row, seat_col))
            seen.add((key, seat_row, seat_col))
    return blocked, errors


def validate_campus(
    buildings_source: Any, rooms_source: Any, blocked_source: Any
) -> tuple[Optional[dict[str, Any]], list[dict[str, Any]]]:
    """Validate buildings, rooms, and blocked seats together."""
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


def validate_courses_table(
    frame: Any, file_name: str = "courses.csv"
) -> tuple[Optional[list[Course]], list[dict[str, Any]]]:
    """Validate courses.csv: unique course_code, 1 <= duration_minutes <= 600."""
    table, errors = read_csv_as_text(frame, file_name, COURSE_COLUMNS)
    if table is None:
        return None, errors
    courses: list[Course] = []
    seen: set[str] = set()
    for i, record in table.iterrows():
        row = row_number(i)
        code = record["course_code"].upper()
        if check_required_text(code, file_name, row, "course_code", errors):
            if code in seen:
                errors.append(
                    make_error(
                        file_name,
                        row,
                        "course_code",
                        f"Course '{code}' appears more than once.",
                        "Keep one row per course.",
                    )
                )
            seen.add(code)
        minutes = check_number(
            record["duration_minutes"],
            file_name,
            row,
            "duration_minutes",
            1,
            errors,
            maximum=MAX_DURATION_MINUTES,
        )
        section = str(record["section"]).strip() if "section" in table.columns else ""
        if "teacher_name" in table.columns:
            teacher_name = str(record["teacher_name"]).strip()
        elif "teacher" in table.columns:
            teacher_name = str(record["teacher"]).strip()
        else:
            teacher_name = ""
        courses.append(Course(code, minutes or 0, section, teacher_name))
    if table.empty:
        errors.append(
            make_error(
                file_name,
                2,
                "",
                "There are no courses.",
                "Add at least one course row.",
            )
        )
    if errors:
        return None, errors
    return courses, []


def validate_courses(
    source: Any, file_name: str = "courses.csv"
) -> tuple[Optional[list[Course]], list[dict[str, Any]]]:
    """Validate courses.csv from a path, file-like object, or DataFrame."""
    return validate_courses_table(source, file_name)


def validate_students(
    source: Any, file_name: str = "students.csv"
) -> tuple[Optional[list[Student]], list[dict[str, Any]]]:
    """Validate students.csv: unique roll_no (as text), name, true/false flag."""
    frame, errors = read_csv_as_text(source, file_name, STUDENT_COLUMNS)
    if frame is None:
        return None, errors
    students: list[Student] = []
    seen: set[str] = set()
    for i, record in frame.iterrows():
        row = row_number(i)
        roll = record["roll_no"]
        if check_required_text(roll, file_name, row, "roll_no", errors):
            if roll in seen:
                errors.append(
                    make_error(
                        file_name,
                        row,
                        "roll_no",
                        f"Roll number '{roll}' appears more than once.",
                        "Give each student a unique roll_no.",
                    )
                )
            seen.add(roll)
        check_required_text(record["name"], file_name, row, "name", errors)
        flag = check_flag(
            record["requires_accessible_ground_floor"],
            file_name,
            row,
            "requires_accessible_ground_floor",
            errors,
        )
        students.append(Student(roll, record["name"], bool(flag)))
    if frame.empty:
        errors.append(
            make_error(
                file_name,
                2,
                "",
                "There are no students.",
                "Add at least one student row.",
            )
        )
    return students, errors


def source_file_name(source: Any, default: str) -> str:
    """Best guess of the original file name of a source."""
    if isinstance(source, (str, Path)):
        return Path(source).name
    name = getattr(source, "name", None)
    if name:
        return Path(str(name)).name
    return default


def extract_attendance_course_code(file_name: str) -> Optional[str]:
    """Extract uppercase course code from 'attendance_<course>.csv' (case-insensitive)."""
    stem = Path(file_name).name
    lower = stem.lower()
    if lower.startswith("attendance_") and lower.endswith(".csv"):
        code = stem[len("attendance_") : -len(".csv")].strip().upper()
        return code if code else None
    return None


def normalize_attendance_map(
    attendance_sources: dict[str, Any],
) -> dict[str, tuple[str, Any]]:
    """Map uppercase course_code -> (original_key_or_filename, source) case-insensitively."""
    normalized: dict[str, tuple[str, Any]] = {}
    for key, src in (attendance_sources or {}).items():
        code = extract_attendance_course_code(str(key)) or str(key).strip().upper()
        normalized[code] = (str(key), src)
    return normalized


def validate_attendance_file(
    source: Any,
    course_code: str,
    roll_numbers: set[str],
    allow_empty: bool = True,
) -> tuple[Optional[list[str]], list[dict[str, Any]]]:
    """Validate one attendance_<course>.csv file (case-insensitive filename matching)."""
    expected = f"attendance_{course_code}.csv"
    actual = source_file_name(source, expected)
    errors: list[dict[str, Any]] = []
    if not isinstance(source, pd.DataFrame) and actual.lower() != expected.lower():
        errors.append(
            make_error(
                actual,
                "",
                "",
                f"The file name does not match course '{course_code}'.",
                f"Rename the file to {expected} (case-insensitive).",
            )
        )
    frame, read_errors = read_csv_as_text(source, actual or expected, ATTENDANCE_COLUMNS)
    if frame is None:
        return None, errors + read_errors
    if frame.empty and not allow_empty:
        errors.append(
            make_error(
                actual or expected,
                2,
                "roll_no",
                "The attendance file has no students.",
                "List at least one roll number, or remove the course.",
            )
        )
    rolls: list[str] = []
    seen: set[str] = set()
    for i, roll in enumerate(frame["roll_no"]):
        row = row_number(i)
        if roll == "":
            errors.append(
                make_error(
                    actual or expected,
                    row,
                    "roll_no",
                    "The cell is empty.",
                    "Type a roll number or delete the row.",
                )
            )
        elif roll in seen:
            errors.append(
                make_error(
                    actual or expected,
                    row,
                    "roll_no",
                    f"Roll number '{roll}' is listed twice for {course_code}.",
                    "Delete the repeated row.",
                )
            )
        elif roll not in roll_numbers:
            errors.append(
                make_error(
                    actual or expected,
                    row,
                    "roll_no",
                    f"Roll number '{roll}' is not in students.csv.",
                    "Add the student to students.csv or fix the roll number.",
                )
            )
        else:
            rolls.append(roll)
        seen.add(roll)
    return rolls, errors


def validate_students_and_attendance(
    students_source: Any,
    attendance_sources: dict[str, Any],
    course_codes: list[str],
    required_codes: Optional[list[str]] = None,
    allow_empty_attendance: bool = True,
) -> tuple[Optional[dict[str, Any]], list[dict[str, Any]]]:
    """Validate students.csv and attendance files.

    `required_codes` defaults to `course_codes`. For seating-only runs, passing
    only the timetabled course codes avoids requiring attendance for courses
    that are not in the timetable.
    """
    students, errors = validate_students(students_source)
    roll_numbers = {s.roll_no for s in (students or [])}
    att_map = normalize_attendance_map(attendance_sources)
    needed = set(course_codes if required_codes is None else required_codes)
    known = {c.upper() for c in course_codes}

    attendance: dict[str, list[str]] = {}
    for code in sorted(needed):
        if code.upper() not in att_map:
            errors.append(
                make_error(
                    f"attendance_{code}.csv",
                    "",
                    "",
                    f"There is no attendance file for course {code}.",
                    f"Upload attendance_{code}.csv (one roll_no column).",
                )
            )
            continue
        _, src = att_map[code.upper()]
        rolls, file_errors = validate_attendance_file(
            src, code, roll_numbers, allow_empty=allow_empty_attendance
        )
        errors += file_errors
        attendance[code] = rolls or []

    # Validate any extra uploaded attendance files too
    for code_upper, (orig_name, src) in att_map.items():
        if code_upper not in known:
            errors.append(
                make_error(
                    orig_name if "attendance_" in orig_name.lower() else f"attendance_{code_upper}.csv",
                    "",
                    "",
                    f"Course '{code_upper}' in attendance file is not in courses.csv.",
                    "Add the course to courses.csv or remove this attendance file.",
                )
            )
        elif code_upper not in {c.upper() for c in needed}:
            rolls, file_errors = validate_attendance_file(
                src, code_upper, roll_numbers, allow_empty=True
            )
            errors += file_errors
            attendance[code_upper] = rolls or []

    if errors:
        return None, errors
    return {"students": students, "attendance": attendance}, []


def validate_all(
    files: dict[str, Any],
    required_course_codes: Optional[list[str]] = None,
    allow_empty_attendance: bool = False,
) -> tuple[Optional[ExamInputs], list[dict[str, Any]]]:
    """Validate every CSV input file and return (ExamInputs, errors)."""
    errors: list[dict[str, Any]] = []
    for key in ["buildings", "rooms", "blocked", "courses", "students"]:
        if files.get(key) is None:
            errors.append(
                make_error(
                    f"{key}.csv",
                    "",
                    "",
                    f"The file {key}.csv is missing.",
                    f"Upload {key}.csv.",
                )
            )
    if errors:
        return None, errors

    campus, campus_errors = validate_campus(
        files["buildings"], files["rooms"], files["blocked"]
    )
    courses, course_errors = validate_courses(files["courses"])
    codes = [c.course_code for c in (courses or [])]
    people, people_errors = validate_students_and_attendance(
        files["students"],
        files.get("attendance") or {},
        codes,
        required_codes=required_course_codes,
        allow_empty_attendance=allow_empty_attendance,
    )
    errors = campus_errors + course_errors + people_errors
    if errors:
        return None, errors
    return (
        ExamInputs(
            campus["buildings"],
            campus["rooms"],
            campus["blocked"],
            courses or [],
            people["students"],
            people["attendance"],
        ),
        [],
    )


# ---------------------------------------------------------------------------
# Timetable CSV validation (course_code, date, start_time) & Seating bundle
# ---------------------------------------------------------------------------


def parse_date_text(text: str) -> Optional[date]:
    """Parse strict 'YYYY-MM-DD' text into a datetime.date, or return None."""
    try:
        return datetime.strptime(str(text).strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def validate_timetable_csv(
    source: Any,
    courses: list[Course],
    file_name: str = "timetable.csv",
    timezone_name: str = DEFAULT_TIMEZONE,
) -> tuple[Optional[list[TimetableEntry]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate timetable.csv (course_code, date, start_time) against `courses`.

    Returns (entries | None, errors, notices).
    Checks:
      - known course_code in courses.csv, no duplicate course_code
      - valid YYYY-MM-DD date and HH:MM start_time
      - exam does not cross midnight (start + duration < 24:00)
      - past exam dates produce a warning notice
      - courses in courses.csv absent from timetable produce an info notice
    """
    frame, errors = read_csv_as_text(source, file_name, TIMETABLE_COLUMNS)
    if frame is None:
        return None, errors, []

    duration_of = {c.course_code.upper(): c.duration_minutes for c in courses}
    entries: list[TimetableEntry] = []
    notices: list[dict[str, Any]] = []
    seen_courses: set[str] = set()
    today_local = datetime.now(ZoneInfo(timezone_name)).date()

    for i, record in frame.iterrows():
        row = row_number(i)
        code = record["course_code"].upper()
        day = parse_date_text(record["date"])
        if day is None:
            errors.append(
                make_error(
                    file_name,
                    row,
                    "date",
                    f"'{record['date']}' is not a valid YYYY-MM-DD date.",
                    "Write the date as YYYY-MM-DD (or run Formatting fixes).",
                )
            )
        elif day < today_local:
            notices.append(
                make_notice(
                    "warning",
                    file_name,
                    row,
                    "date",
                    f"Exam date {day.isoformat()} for {code or '?'} is in the past.",
                )
            )

        start_time_val = None
        try:
            start_time_val = parse_time(record["start_time"])
        except ValueError:
            errors.append(
                make_error(
                    file_name,
                    row,
                    "start_time",
                    f"'{record['start_time']}' is not a valid HH:MM time.",
                    "Write the time as 24-hour HH:MM (or run Formatting fixes).",
                )
            )

        if check_required_text(code, file_name, row, "course_code", errors):
            if code in seen_courses:
                errors.append(
                    make_error(
                        file_name,
                        row,
                        "course_code",
                        f"Course '{code}' appears more than once in {file_name}.",
                        "Each course can have only one exam slot.",
                    )
                )
            seen_courses.add(code)
            if code not in duration_of:
                errors.append(
                    make_error(
                        file_name,
                        row,
                        "course_code",
                        f"Course '{code}' is not in courses.csv.",
                        "Add the course to courses.csv or fix the course_code.",
                    )
                )
            elif day is not None and start_time_val is not None:
                duration = duration_of[code]
                start_min = time_to_minutes(start_time_val)
                end_min = start_min + duration
                if end_min >= MINUTES_PER_DAY:
                    errors.append(
                        make_error(
                            file_name,
                            row,
                            "start_time",
                            f"Course {code} ({duration} min starting at {record['start_time']}) "
                            "crosses midnight.",
                            "Choose an earlier start_time so the exam ends before 24:00.",
                        )
                    )
                else:
                    entries.append(
                        TimetableEntry(
                            course_code=code,
                            date=day,
                            session_index=-1,
                            start=start_time_val,
                            end=minutes_to_time(end_min),
                            student_count=0,
                            pinned=False,
                        )
                    )

    if frame.empty:
        errors.append(
            make_error(
                file_name,
                2,
                "",
                "There are no exams in the timetable file.",
                "Add one row per exam: " + ", ".join(TIMETABLE_COLUMNS) + ".",
            )
        )

    for course in courses:
        if course.course_code.upper() not in seen_courses:
            notices.append(
                make_notice(
                    "info",
                    "courses.csv",
                    "",
                    "course_code",
                    f"Course {course.course_code} is not in {file_name} and will not be seated.",
                )
            )

    if errors:
        return None, errors, notices
    return entries, [], notices


def validate_seating_inputs(
    files: dict[str, Any],
    timezone_name: str = DEFAULT_TIMEZONE,
) -> tuple[
    Optional[ExamInputs],
    Optional[list[TimetableEntry]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    """Validate all CSVs for Seating Arrangement including timetable.csv.

    Returns (ExamInputs | None, timetable | None, errors, notices).
    Checks:
      - all standard file/schema/value errors
      - attendance for a course not in timetable -> warning notice
      - timetable course with 0 students -> info notice (kept with 0 students so solver skips it)
      - student enrolled in two exams belonging to the same S1 overlapping session -> error
    """
    errors: list[dict[str, Any]] = []
    notices: list[dict[str, Any]] = []

    if files.get("courses") is None or files.get("timetable") is None:
        if files.get("courses") is None:
            errors.append(
                make_error(
                    "courses.csv",
                    "",
                    "",
                    "The file courses.csv is missing.",
                    "Upload courses.csv.",
                )
            )
        if files.get("timetable") is None:
            errors.append(
                make_error(
                    "timetable.csv",
                    "",
                    "",
                    "The file timetable.csv is missing.",
                    "Upload timetable.csv.",
                )
            )
        return None, None, errors, notices

    courses, course_errors = validate_courses(files["courses"])
    tt_entries: Optional[list[TimetableEntry]] = None
    if courses is not None and not course_errors:
        tt_entries, tt_errors, tt_notices = validate_timetable_csv(
            files["timetable"], courses, timezone_name=timezone_name
        )
        errors.extend(tt_errors)
        notices.extend(tt_notices)
    else:
        errors.extend(course_errors)

    timetabled_codes = [e.course_code for e in (tt_entries or [])]
    inputs, base_errors = validate_all(
        files,
        required_course_codes=timetabled_codes if tt_entries is not None else None,
        allow_empty_attendance=True,
    )
    # Deduplicate any duplicate course errors if courses already failed
    if course_errors:
        seen_err = {(e["file"], e["row"], e["column"], e["message"]) for e in errors}
        for err in base_errors:
            k = (err["file"], err["row"], err["column"], err["message"])
            if k not in seen_err:
                errors.append(err)
                seen_err.add(k)
    else:
        errors.extend(base_errors)

    if errors or inputs is None or tt_entries is None:
        return None, None, errors, notices

    tt_code_set = set(timetabled_codes)
    for code, rolls in inputs.attendance.items():
        if code not in tt_code_set:
            notices.append(
                make_notice(
                    "warning",
                    f"attendance_{code}.csv",
                    "",
                    "",
                    f"Attendance file for {code} was uploaded, but {code} is not in timetable.csv.",
                )
            )
    for entry in tt_entries:
        count = len(inputs.attendance.get(entry.course_code, []))
        entry.student_count = count
        if count == 0:
            notices.append(
                make_notice(
                    "info",
                    f"attendance_{entry.course_code}.csv",
                    "",
                    "roll_no",
                    f"Course {entry.course_code} has 0 registered students and will be skipped.",
                )
            )

    # S1 / V2: Check that no student sits two exams in the same overlapping session
    duration_map = {c.course_code: c.duration_minutes for c in inputs.courses}
    sessions = group_overlapping_sessions(tt_entries, duration_map)
    for session in sessions:
        seen_students: dict[str, str] = {}
        for code in session["courses"]:
            for roll in inputs.attendance.get(code, []):
                if roll in seen_students:
                    other = seen_students[roll]
                    errors.append(
                        make_error(
                            "timetable.csv",
                            "",
                            "start_time",
                            f"Student {roll} is registered in both {other} and {code} "
                            f"during overlapping session {session['label']}.",
                            "Move one of these exams to a non-overlapping time.",
                        )
                    )
                else:
                    seen_students[roll] = code

    if errors:
        return None, None, errors, notices
    return inputs, tt_entries, [], notices


def check_daily_window_fit(
    courses: list[Course], day_start: Any, day_end: Any
) -> list[dict[str, Any]]:
    """Reject any course whose duration exceeds the scheduler daily window."""
    window = time_to_minutes(day_end) - time_to_minutes(day_start)
    errors: list[dict[str, Any]] = []
    for course in courses:
        if course.duration_minutes > window:
            errors.append(
                make_error(
                    "courses.csv",
                    "",
                    "duration_minutes",
                    f"Course {course.course_code} ({course.duration_minutes} min) is longer "
                    f"than the daily window ({window} min).",
                    "Shorten the exam duration or widen the daily start/end window.",
                )
            )
    return errors


# ---------------------------------------------------------------------------
# Timetable upload: validates both CSV and the app's own timetable.xlsx
# ---------------------------------------------------------------------------

def _read_timetable_upload_csv(
    source: Any,
    file_name: str,
    known_codes: Optional[list[str]],
) -> tuple[Optional[list[TimetableEntry]], list[dict[str, Any]]]:
    """Parse a timetable CSV with columns date, start[_time], end, course_code.

    The CSV produced by the scheduler uses columns (course_code, date, start_time).
    A user-uploaded CSV may also have an 'end' column. We accept both layouts.
    """
    errors: list[dict[str, Any]] = []
    raw, read_err = read_csv_raw(source, file_name)
    if raw is None:
        return None, [make_error(file_name, 1, "", read_err or "Cannot read file.",
                                 "Upload a valid UTF-8 CSV.")]
    frame = raw.copy()
    frame.columns = [str(c).strip().lstrip("\ufeff").lower() for c in frame.columns]
    # Normalise column names: accept start_time and start interchangeably
    if "start_time" in frame.columns and "start" not in frame.columns:
        frame = frame.rename(columns={"start_time": "start"})

    required = {"course_code", "date", "start"}
    missing = required - set(frame.columns)
    if missing:
        return None, [make_error(file_name, 1, ", ".join(sorted(missing)),
                                 "Required columns are missing.",
                                 "Expected: date, start (or start_time), course_code.")]

    # Drop fully empty rows
    frame = frame.dropna(how="all").reset_index(drop=True)
    for col in frame.columns:
        frame[col] = ["" if (not isinstance(v, str) and pd.isna(v)) else str(v).strip()
                      for v in frame[col]]
    frame = frame[[str(v).strip() != "" for v in frame["course_code"]]].reset_index(drop=True)

    if frame.empty:
        return None, [make_error(file_name, 2, "",
                                 "There are no exams in the timetable file.",
                                 "Add one row per exam with date, start and course_code.")]

    known_set = {c.upper() for c in known_codes} if known_codes is not None else None
    entries: list[TimetableEntry] = []
    seen: set[str] = set()

    for i, record in frame.iterrows():
        row = i + 2  # 1-based row in the spreadsheet
        code = str(record.get("course_code", "")).strip().upper()
        date_text = str(record.get("date", "")).strip()
        start_text = str(record.get("start", "")).strip()

        day = parse_date_text(date_text)
        if day is None:
            errors.append(make_error(file_name, row, "date",
                                     f"'{date_text}' is not a valid YYYY-MM-DD date.",
                                     "Write the date as YYYY-MM-DD."))

        start_val = None
        try:
            start_val = parse_time(start_text) if start_text else None
        except ValueError:
            errors.append(make_error(file_name, row, "start",
                                     f"'{start_text}' is not a valid HH:MM time.",
                                     "Write the time as 24-hour HH:MM."))

        if not code:
            errors.append(make_error(file_name, row, "course_code",
                                     "The cell is empty.", "Enter a course code."))
            continue

        if known_set is not None and code not in known_set:
            errors.append(make_error(file_name, row, "course_code",
                                     f"Course '{code}' is not in the known course list.",
                                     "Use a course_code from courses.csv."))
            continue

        if code in seen:
            errors.append(make_error(file_name, row, "course_code",
                                     f"Course '{code}' appears more than once.",
                                     "Each course can have only one exam slot."))
            continue
        seen.add(code)

        if day is not None and start_val is not None:
            # Compute end from 'end' column if present, otherwise leave as start
            end_val = start_val
            if "end" in record and str(record["end"]).strip():
                try:
                    end_val = parse_time(str(record["end"]).strip())
                except ValueError:
                    pass
            sec_val = str(record.get("section", "")).strip()
            if sec_val in ("—", "-"):
                sec_val = ""
            teacher_raw = (
                record.get("teacher_name", "")
                if "teacher_name" in record
                else record.get("teacher", "")
            )
            teacher_val = str(teacher_raw).strip()
            if teacher_val in ("—", "-"):
                teacher_val = ""
            entries.append(TimetableEntry(
                course_code=code,
                date=day,
                session_index=-1,
                start=start_val,
                end=end_val,
                student_count=0,
                pinned=False,
                section=sec_val,
                teacher_name=teacher_val,
            ))

    if errors:
        return None, errors
    return entries, []


def _read_timetable_upload_xlsx(
    source: Any,
    file_name: str,
    known_codes: Optional[list[str]],
) -> tuple[Optional[list[TimetableEntry]], list[dict[str, Any]]]:
    """Parse the app's own timetable.xlsx: one day-sheet per date, rows with
    Session, Start, End, Course, Students.  Also accepts the Summary sheet (skipped)."""
    import openpyxl  # local import — only needed for xlsx upload
    errors: list[dict[str, Any]] = []
    try:
        if hasattr(source, "read"):
            data = source.read()
        else:
            with open(str(source), "rb") as fh:
                data = fh.read()
        workbook = openpyxl.load_workbook(io.BytesIO(data), data_only=True)
    except Exception as exc:
        return None, [make_error(file_name, 1, "", f"Cannot open the Excel file: {exc}",
                                 "Upload a valid .xlsx file.")]

    known_set = {c.upper() for c in known_codes} if known_codes is not None else None
    entries: list[TimetableEntry] = []
    seen: set[str] = set()

    for sheet in workbook.worksheets:
        if sheet.title.lower() == "summary":
            continue
        rows = list(sheet.iter_rows(values_only=True))
        if not rows:
            continue

        # Support both per-day tabs (YYYY-MM-DD) and unified "Schedule" sheet (Date, Start, End, Course).
        fixed_day = parse_date_text(sheet.title)
        if fixed_day is None:
            col_map: Optional[dict[str, int]] = None
            for row_idx, row in enumerate(rows, start=1):
                cells = [str(c).strip() if c is not None else "" for c in row]
                lowered = {c.lower(): i for i, c in enumerate(cells) if c}
                if {"date", "course", "start"}.issubset(lowered):
                    col_map = lowered
                    continue
                if col_map is None:
                    continue
                date_col = col_map["date"]
                course_col = col_map["course"]
                start_col = col_map["start"]
                end_col = col_map.get("end")
                section_col = col_map.get("section")
                teacher_col = col_map.get("teacher")
                if teacher_col is None:
                    teacher_col = col_map.get("teacher_name")

                raw_date = row[date_col] if date_col < len(row) else None
                raw_code = row[course_col] if course_col < len(row) else None
                raw_start = row[start_col] if start_col < len(row) else None
                raw_end = row[end_col] if end_col is not None and end_col < len(row) else None
                raw_sec = row[section_col] if section_col is not None and section_col < len(row) else None
                raw_teacher = row[teacher_col] if teacher_col is not None and teacher_col < len(row) else None

                if raw_date is None or raw_code is None or raw_start is None:
                    continue
                if isinstance(raw_date, datetime):
                    row_day: Optional[date] = raw_date.date()
                elif isinstance(raw_date, date):
                    row_day = raw_date
                else:
                    row_day = parse_date_text(str(raw_date).strip()[:10])
                if row_day is None:
                    continue

                code = str(raw_code).strip().upper()
                if not code:
                    continue
                if known_set is not None and code not in known_set:
                    errors.append(make_error(file_name, f"{sheet.title}, row {row_idx}", "Course",
                                             f"Course '{code}' is not in the known course list.",
                                             "Use a course_code from courses.csv."))
                    continue
                if code in seen:
                    continue
                try:
                    start_text = raw_start.strftime("%H:%M") if hasattr(raw_start, "strftime") else str(raw_start).strip()
                    start_time_val = parse_time(start_text)
                except (ValueError, AttributeError):
                    continue
                seen.add(code)
                end_time_val = start_time_val
                if raw_end:
                    try:
                        end_text = raw_end.strftime("%H:%M") if hasattr(raw_end, "strftime") else str(raw_end).strip()
                        end_time_val = parse_time(end_text)
                    except (ValueError, AttributeError):
                        pass
                sec_val = str(raw_sec).strip() if raw_sec is not None else ""
                if sec_val in ("—", "-"):
                    sec_val = ""
                teacher_val = str(raw_teacher).strip() if raw_teacher is not None else ""
                if teacher_val in ("—", "-"):
                    teacher_val = ""
                entries.append(TimetableEntry(
                    course_code=code,
                    date=row_day,
                    session_index=-1,
                    start=start_time_val,
                    end=end_time_val,
                    student_count=0,
                    pinned=False,
                    section=sec_val,
                    teacher_name=teacher_val,
                ))
            continue

        day = fixed_day
        header = [str(c).strip() if c else "" for c in rows[0]]
        # Find the Course, Start, End columns (case-insensitive)
        col_map = {h.lower(): i for i, h in enumerate(header)}
        course_col = col_map.get("course")
        start_col = col_map.get("start")
        end_col = col_map.get("end")
        section_col = col_map.get("section")
        teacher_col = col_map.get("teacher")
        if teacher_col is None:
            teacher_col = col_map.get("teacher_name")
        if course_col is None or start_col is None:
            continue

        for row_idx, row in enumerate(rows[1:], start=2):
            code_val = row[course_col] if course_col < len(row) else None
            start_val_raw = row[start_col] if start_col is not None and start_col < len(row) else None
            end_val_raw = row[end_col] if end_col is not None and end_col < len(row) else None
            sec_raw = row[section_col] if section_col is not None and section_col < len(row) else None
            teacher_raw = row[teacher_col] if teacher_col is not None and teacher_col < len(row) else None

            if not code_val:
                continue
            code = str(code_val).strip().upper()
            if not code:
                continue

            # Skip bold heading rows that just contain the course code
            if start_val_raw is None or str(start_val_raw).strip() == "":
                continue

            if known_set is not None and code not in known_set:
                row_label = f"{sheet.title}, row {row_idx}"
                errors.append(make_error(file_name, row_label, "Course",
                                         f"Course '{code}' is not in the known course list.",
                                         "Use a course_code from courses.csv."))
                continue

            if code in seen:
                continue
            seen.add(code)

            try:
                start_text = (
                    start_val_raw.strftime("%H:%M")
                    if hasattr(start_val_raw, "strftime")
                    else str(start_val_raw).strip()
                )
                start_time_val = parse_time(start_text)
            except (ValueError, AttributeError):
                continue

            end_time_val = start_time_val
            if end_val_raw:
                try:
                    end_text = (
                        end_val_raw.strftime("%H:%M")
                        if hasattr(end_val_raw, "strftime")
                        else str(end_val_raw).strip()
                    )
                    end_time_val = parse_time(end_text)
                except (ValueError, AttributeError):
                    pass

            sec_val = str(sec_raw).strip() if sec_raw is not None else ""
            if sec_val in ("—", "-"):
                sec_val = ""
            teacher_val = str(teacher_raw).strip() if teacher_raw is not None else ""
            if teacher_val in ("—", "-"):
                teacher_val = ""

            entries.append(TimetableEntry(
                course_code=code,
                date=day,
                session_index=-1,
                start=start_time_val,
                end=end_time_val,
                student_count=0,
                pinned=False,
                section=sec_val,
                teacher_name=teacher_val,
            ))

    if errors:
        return None, errors
    if not entries:
        return None, [make_error(file_name, 2, "",
                                 "No exams were found in the timetable file.",
                                 "Check the sheet names and column headers.")]
    return entries, []


def validate_timetable_upload(
    source: Any,
    file_name: str,
    known_codes: Optional[list[str]],
) -> tuple[Optional[list[TimetableEntry]], list[dict[str, Any]]]:
    """Validate an uploaded timetable: either a CSV or the app's own timetable.xlsx.

    `known_codes` is the list of accepted course codes (from courses.csv), or None
    to accept all codes.  Returns (entries | None, errors).

    CSV columns accepted: course_code, date, start (or start_time), [end].
    XLSX: the app's own timetable.xlsx with one sheet per day.
    """
    name_lower = str(file_name).lower()
    if name_lower.endswith(".xlsx") or name_lower.endswith(".xls"):
        return _read_timetable_upload_xlsx(source, file_name, known_codes)
    return _read_timetable_upload_csv(source, file_name, known_codes)





def csv_templates() -> dict[str, bytes]:
    """Return {file_name: UTF-8 CSV bytes} with header and one example row."""
    examples = {
        "buildings.csv": (BUILDING_COLUMNS, ["B1", "Main Block", "3", "true", "true"]),
        "rooms.csv": (ROOM_COLUMNS, ["B1", "R101", "0", "6", "8"]),
        "blocked.csv": (BLOCKED_COLUMNS, ["B1", "R101", "2", "3"]),
        "courses.csv": (COURSE_TEMPLATE_COLUMNS, ["C001", "120", "BSCS-A", "Dr. Nadia Khan"]),
        "students.csv": (STUDENT_COLUMNS, ["R0001", "Asha Rao", "false"]),
        "attendance_<course_code>.csv": (ATTENDANCE_COLUMNS, ["R0001"]),
        "timetable.csv": (TIMETABLE_COLUMNS, ["C001", "2027-01-11", "09:00"]),
        "timetable_upload.csv": (["course_code", "date", "start", "end"],
                                  ["C001", "2027-01-11", "09:00", "11:00"]),
    }
    result: dict[str, bytes] = {}
    for name, (header, example) in examples.items():
        buffer = io.StringIO()
        buffer.write(",".join(header) + "\n" + ",".join(example) + "\n")
        result[name] = buffer.getvalue().encode("utf-8")
    return result
