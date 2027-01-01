"""Plain data classes shared by the whole app.

No solver or UI logic lives here so every rule can be traced cleanly to its own
module during a viva. Helper functions at the bottom convert dataclasses into
plain dictionaries for core/verifier.py, which never imports from core/.
"""

from dataclasses import dataclass, field
from datetime import date, time
from typing import Any, Optional

# Allowed solver outcomes (SPEC: Outcomes).
OUTCOME_VERIFIED = "verified"
OUTCOME_INVALID_INPUT = "invalid_input"
OUTCOME_PROVEN_INFEASIBLE = "proven_infeasible"
OUTCOME_SEARCH_LIMIT = "search_limit"
ALL_OUTCOMES = (
    OUTCOME_VERIFIED,
    OUTCOME_INVALID_INPUT,
    OUTCOME_PROVEN_INFEASIBLE,
    OUTCOME_SEARCH_LIMIT,
)

# Allowed room seating alternation layouts (S3).
SEATING_LAYOUT_ROW = "row_alternating"
SEATING_LAYOUT_COLUMN = "column_alternating"
VALID_SEATING_LAYOUTS = (SEATING_LAYOUT_ROW, SEATING_LAYOUT_COLUMN)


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
    """One row of rooms.csv. Rows and columns are 1-indexed (row 1 = front, col 1 = left)."""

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
    section: str = ""
    teacher_name: str = ""


@dataclass
class Student:
    """One row of students.csv. roll_no is always stored as text."""

    roll_no: str
    name: str
    requires_accessible_ground_floor: bool


@dataclass
class ExamInputs:
    """Validated inputs shared by both tools.

    attendance maps each course_code to its list of registered roll numbers.
    """

    buildings: list[Building]
    rooms: list[Room]
    blocked: list[BlockedSeat]
    courses: list[Course]
    students: list[Student]
    attendance: dict[str, list[str]]


@dataclass
class TimetableSettings:
    """Scheduler and shared seating settings."""

    dates: list[date]
    day_start: time
    day_end: time
    wait_minutes: int
    alpha: float = 1.0
    beta: float = 1.0
    gap: int = 1
    max_courses_per_room: int = 2
    col_gap: int = 0
    seating_layout: str = SEATING_LAYOUT_ROW


@dataclass
class Session:
    """One exam session: date, index (for timetable grid), start and end."""

    date: date
    index: int
    start: time
    end: time


@dataclass
class TimetableEntry:
    """Scheduled exam for one course (T2)."""

    course_code: str
    date: date
    session_index: int
    start: time
    end: time
    student_count: int
    pinned: bool = False
    section: str = ""
    teacher_name: str = ""


@dataclass
class SeatAssignment:
    """One student assigned to one physical seat in a session.

    `start` is the S1 session start time (the earliest exam start in that session).
    """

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
    """Result object returned by every timetable and seating solver."""

    outcome: str
    method: str
    plan: Optional[list[Any]] = None
    violations: list[dict[str, Any]] = field(default_factory=list)
    duration_seconds: float = 0.0
    stats: dict[str, Any] = field(default_factory=dict)


def format_time(value: time) -> str:
    """Format a datetime.time as 24-hour 'HH:MM' text."""
    return value.strftime("%H:%M")


def to_raw_inputs(
    inputs: ExamInputs, settings: Optional[TimetableSettings] = None
) -> dict[str, Any]:
    """Convert validated inputs into plain dicts for core/verifier.py."""
    raw: dict[str, Any] = {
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
            "alpha": float(settings.alpha),
            "beta": float(settings.beta),
            "gap": int(settings.gap),
            "max_courses_per_room": int(settings.max_courses_per_room),
            "col_gap": int(settings.col_gap),
            "seating_layout": str(getattr(settings, "seating_layout", SEATING_LAYOUT_ROW)),
        }
    return raw


def timetable_to_dicts(timetable: list[TimetableEntry]) -> list[dict[str, str]]:
    """Convert TimetableEntry objects into plain dicts for core/verifier.py."""
    return [
        {
            "course_code": entry.course_code,
            "date": entry.date.isoformat(),
            "start": format_time(entry.start),
            "end": format_time(entry.end),
        }
        for entry in timetable
    ]


def seating_to_dicts(seating: list[SeatAssignment]) -> list[dict[str, Any]]:
    """Convert SeatAssignment objects into plain dicts for core/verifier.py."""
    return [
        {
            "date": seat.date.isoformat(),
            "start": format_time(seat.start),
            "course_code": seat.course_code,
            "building_id": seat.building_id,
            "room_id": seat.room_id,
            "row": int(seat.row),
            "column": int(seat.column),
            "roll_no": str(seat.roll_no),
            "name": str(seat.name),
        }
        for seat in seating
    ]
