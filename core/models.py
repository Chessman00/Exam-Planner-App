"""Plain data classes shared by the whole app.

There is no logic here on purpose: every rule lives in its own module so that a
student can point at one file per idea in the viva. The two helper functions at the
bottom turn these objects into plain dictionaries for the verifier, because the
verifier is not allowed to import anything from core/ (hard rule 1).
"""

from dataclasses import dataclass, field
from datetime import date, time


# The four allowed solver outcomes (hard rule 3 and the OUTCOMES section of the spec).
OUTCOME_VERIFIED = "verified"
OUTCOME_INVALID_INPUT = "invalid_input"
OUTCOME_PROVEN_INFEASIBLE = "proven_infeasible"
OUTCOME_SEARCH_LIMIT = "search_limit"
ALL_OUTCOMES = (OUTCOME_VERIFIED, OUTCOME_INVALID_INPUT,
                OUTCOME_PROVEN_INFEASIBLE, OUTCOME_SEARCH_LIMIT)


@dataclass
class Building:
    """One row of buildings.csv."""
    building_id: str
    name: str
    floors: int
    medical_assistance: bool
    ramp: bool


@dataclass
class Room:
    """One row of rooms.csv. Rows and columns are numbered from 1 (D12)."""
    building_id: str
    room_id: str
    floor: int
    rows: int
    columns: int


@dataclass
class BlockedSeat:
    """One row of blocked.csv: a seat that may never be used (S2)."""
    building_id: str
    room_id: str
    row: int
    column: int


@dataclass
class Course:
    """One row of courses.csv."""
    course_code: str
    duration_minutes: int


@dataclass
class Student:
    """One row of students.csv. roll_no is always text (hard rule 6)."""
    roll_no: str
    name: str
    requires_accessible_ground_floor: bool


@dataclass
class ExamInputs:
    """Everything read from the CSV files, after validation.

    attendance maps a course code to the list of roll numbers registered for it.
    """
    buildings: list
    rooms: list
    blocked: list
    courses: list
    students: list
    attendance: dict


@dataclass
class TimetableSettings:
    """The timetable inputs typed in by the user (T1, T6)."""
    dates: list
    day_start: time
    day_end: time
    wait_minutes: int
    alpha: float = 1.0
    beta: float = 1.0


@dataclass
class Session:
    """One exam session: a date and its index within the day (D1)."""
    date: date
    index: int
    start: time
    end: time


@dataclass
class TimetableEntry:
    """The single exam of one course (T3). pinned is True when the user moved it by hand."""
    course_code: str
    date: date
    session_index: int
    start: time
    end: time
    student_count: int
    pinned: bool = False


@dataclass
class SeatAssignment:
    """One student in one seat for one exam."""
    date: date
    start: time
    course_code: str
    building_id: str
    room_id: str
    row: int
    column: int
    roll_no: str
    name: str


@dataclass
class SolverResult:
    """What every solver returns (hard rule 3).

    outcome    - one of ALL_OUTCOMES
    method     - "plain", "mrv_fc" or "ga"
    plan       - list of TimetableEntry or SeatAssignment, only when outcome is verified
    violations - verifier violations or the reason the search failed
    stats      - numbers for the report and benchmark (nodes, generations, cost ...)
    """
    outcome: str
    method: str
    plan: list = None
    violations: list = field(default_factory=list)
    duration_seconds: float = 0.0
    stats: dict = field(default_factory=dict)


def format_time(value):
    """Turn a datetime.time into "HH:MM" text."""
    return value.strftime("%H:%M")


def to_raw_inputs(inputs, settings=None):
    """Convert validated inputs into plain dictionaries for core/verifier.py (D23).

    Inputs: ExamInputs and optional TimetableSettings.
    Output: a dict of lists of plain dicts and plain values (no core classes).
    """
    raw = {
        "buildings": [dict(vars(b)) for b in inputs.buildings],
        "rooms": [dict(vars(r)) for r in inputs.rooms],
        "blocked": [dict(vars(s)) for s in inputs.blocked],
        "courses": [dict(vars(c)) for c in inputs.courses],
        "students": [dict(vars(s)) for s in inputs.students],
        "attendance": {code: list(rolls) for code, rolls in inputs.attendance.items()},
        "settings": None,
    }
    if settings is not None:
        raw["settings"] = {
            "dates": [d.isoformat() for d in settings.dates],
            "day_start": format_time(settings.day_start),
            "day_end": format_time(settings.day_end),
            "wait_minutes": int(settings.wait_minutes),
        }
    return raw


def timetable_to_dicts(timetable):
    """Convert TimetableEntry objects into plain dicts for the verifier."""
    rows = []
    for entry in timetable:
        rows.append({
            "course_code": entry.course_code,
            "date": entry.date.isoformat(),
            "start": format_time(entry.start),
            "end": format_time(entry.end),
        })
    return rows


def seating_to_dicts(seating):
    """Convert SeatAssignment objects into plain dicts for the verifier."""
    rows = []
    for seat in seating:
        rows.append({
            "date": seat.date.isoformat(),
            "start": format_time(seat.start),
            "course_code": seat.course_code,
            "building_id": seat.building_id,
            "room_id": seat.room_id,
            "row": seat.row,
            "column": seat.column,
            "roll_no": seat.roll_no,
            "name": seat.name,
        })
    return rows
