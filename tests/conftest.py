"""Shared tiny fixtures for the Smart Exam Planner tests.

The campus is hand-built so every expected number can be checked by eye:

  B1  floors 2, ramp + medical assistance  -> its floor-0 rooms are accessible (S6)
  B2  floors 2, no ramp, no medical        -> never accessible
  B1/R101  floor 0, 3 rows x 4 cols, seat (1,4) blocked   best seats (gap 1) = 3 + 4 = 7
  B1/R201  floor 1, 5 rows x 3 cols, seat (2,2) blocked   best seats (gap 1) = 9
  B2/R001  floor 0, 3 rows x 3 cols                       best seats (gap 1) = 6

Courses (L = 120): C1 120, C2 120, C3 90, C4 60, C5 60 minutes.
Students 001..010 (roll numbers have leading zeros on purpose); 002 and 006 are flagged.
Settings: three days, 09:00-21:00, wait 30 -> sessions 09:00, 11:30, 14:00, 16:30, 19:00.
"""

import copy
import csv
from datetime import date, time

import pytest

from core.models import (BlockedSeat, Building, Course, ExamInputs, Room, SeatAssignment,
                         Student, TimetableEntry, TimetableSettings, seating_to_dicts,
                         timetable_to_dicts, to_raw_inputs)

D1 = date(2026, 1, 12)
D2 = date(2026, 1, 13)
D3 = date(2026, 1, 14)

# Session start times for 09:00-21:00, L=120, w=30.
S0, S1, S2, S3, S4 = time(9, 0), time(11, 30), time(14, 0), time(16, 30), time(19, 0)


# ---------------------------------------------------------------------------
# Data builders
# ---------------------------------------------------------------------------

def build_inputs():
    """Return a fresh ExamInputs for the tiny campus."""
    buildings = [
        Building("B1", "Main Block", 2, True, True),
        Building("B2", "Annex", 2, False, False),
    ]
    rooms = [
        Room("B1", "R101", 0, 3, 4),
        Room("B1", "R201", 1, 5, 3),
        Room("B2", "R001", 0, 3, 3),
    ]
    blocked = [BlockedSeat("B1", "R101", 1, 4), BlockedSeat("B1", "R201", 2, 2)]
    courses = [Course("C1", 120), Course("C2", 120), Course("C3", 90),
               Course("C4", 60), Course("C5", 60)]
    students = [
        Student("001", "Alice Khan", False),
        Student("002", "bob Lee", True),
        Student("003", "Carol Diaz", False),
        Student("004", "dave Evans", False),
        Student("005", "Eve Adams", False),
        Student("006", "Frank Moore", True),
        Student("007", "Grace Hall", False),
        Student("008", "Henry Ford", False),
        Student("009", "Ivy Stone", False),
        Student("010", "Jack Wu", False),
    ]
    attendance = {
        "C1": ["001", "002", "003", "004", "005"],
        "C2": ["001", "006", "007", "008"],
        "C3": ["002", "003", "009", "010"],
        "C4": ["001", "004", "005", "008"],
        "C5": ["004", "005"],
    }
    return ExamInputs(buildings, rooms, blocked, courses, students, attendance)


def build_settings():
    """Three exam days, 09:00-21:00, wait 30 minutes."""
    return TimetableSettings([D1, D2, D3], time(9, 0), time(21, 0), 30)


def build_timetable(inputs=None):
    """A valid timetable (T2-T5 hold).

    C1 D1 09:00, C2 D1 14:00, C3 D2 09:00, C4 D2 14:00, C5 D3 09:00.
    Student 001 sits C1 and C2 on D1 in sessions 0 and 2 (one full session between).
    """
    inputs = inputs or build_inputs()
    durations = {c.course_code: c.duration_minutes for c in inputs.courses}
    slots = [("C1", D1, 0, S0), ("C2", D1, 2, S2), ("C3", D2, 0, S0),
             ("C4", D2, 2, S2), ("C5", D3, 0, S0)]
    entries = []
    for code, day, index, start in slots:
        end_minutes = start.hour * 60 + start.minute + durations[code]
        end = time(end_minutes // 60, end_minutes % 60)
        entries.append(TimetableEntry(code, day, index, start, end,
                                      len(inputs.attendance[code])))
    return entries


def make_entry(code, day, index, start, minutes, count=0):
    """Build one TimetableEntry with end = start + minutes."""
    total = start.hour * 60 + start.minute + minutes
    return TimetableEntry(code, day, index, start, time(total // 60, total % 60), count)


def seat(day, start, code, building, room, row, column, roll, name):
    """Build one SeatAssignment."""
    return SeatAssignment(day, start, code, building, room, row, column, roll, name)


def build_seating():
    """A valid seating for build_timetable(). Names in comments for easy checking.

    C1 (D1 09:00) all in B1/R101 rows 1 and 3 (gap 1). Seat (1,4) is blocked, so row 1
    holds columns 1-3. Name order: Alice, bob, Carol, dave, Eve.
    C2 (D1 14:00) B1/R101: Alice, Frank, Grace, Henry.
    C3 (D2 09:00) B1/R101: bob, Carol, Ivy, Jack.
    C4 (D2 14:00) B1/R201 rows 1 and 3: Alice, dave, Eve, Henry.
    C5 (D3 09:00) B2/R001 row 1: dave, Eve.
    """
    rows = []
    r101 = [
        ("C1", D1, S0, [("001", "Alice Khan", 1, 1), ("002", "bob Lee", 1, 2),
                        ("003", "Carol Diaz", 1, 3), ("004", "dave Evans", 3, 1),
                        ("005", "Eve Adams", 3, 2)]),
        ("C2", D1, S2, [("001", "Alice Khan", 1, 1), ("006", "Frank Moore", 1, 2),
                        ("007", "Grace Hall", 1, 3), ("008", "Henry Ford", 3, 1)]),
        ("C3", D2, S0, [("002", "bob Lee", 1, 1), ("003", "Carol Diaz", 1, 2),
                        ("009", "Ivy Stone", 1, 3), ("010", "Jack Wu", 3, 1)]),
    ]
    for code, day, start, people in r101:
        for roll, name, row, col in people:
            rows.append(seat(day, start, code, "B1", "R101", row, col, roll, name))
    for roll, name, row, col in [("001", "Alice Khan", 1, 1), ("004", "dave Evans", 1, 2),
                                 ("005", "Eve Adams", 1, 3), ("008", "Henry Ford", 3, 1)]:
        rows.append(seat(D2, S2, "C4", "B1", "R201", row, col, roll, name))
    for roll, name, col in [("004", "dave Evans", 1), ("005", "Eve Adams", 2)]:
        rows.append(seat(D3, S0, "C5", "B2", "R001", 1, col, roll, name))
    return rows


def build_pair_timetable(inputs=None):
    """C2 and C3 share one session (D1 09:00); their students are disjoint."""
    inputs = inputs or build_inputs()
    return [make_entry("C2", D1, 0, S0, 120, 4), make_entry("C3", D1, 0, S0, 90, 4)]


def build_pair_seating():
    """A valid two-course room: B1/R101 holds C2 in row 1 and C3 in row 3 (A-B).

    Henry (C2) does not fit in row 1 of R101, so he sits in B1/R201 row 1.
    Flagged students Frank (C2) and bob (C3) are in the accessible room R101.
    """
    d, s = D1, S0
    return [
        seat(d, s, "C2", "B1", "R101", 1, 1, "001", "Alice Khan"),
        seat(d, s, "C2", "B1", "R101", 1, 2, "006", "Frank Moore"),
        seat(d, s, "C2", "B1", "R101", 1, 3, "007", "Grace Hall"),
        seat(d, s, "C2", "B1", "R201", 1, 1, "008", "Henry Ford"),
        seat(d, s, "C3", "B1", "R101", 3, 1, "002", "bob Lee"),
        seat(d, s, "C3", "B1", "R101", 3, 2, "003", "Carol Diaz"),
        seat(d, s, "C3", "B1", "R101", 3, 3, "009", "Ivy Stone"),
        seat(d, s, "C3", "B1", "R101", 3, 4, "010", "Jack Wu"),
    ]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def inputs():
    return build_inputs()


@pytest.fixture
def settings():
    return build_settings()


@pytest.fixture
def raw_inputs(inputs, settings):
    """Plain-dict inputs for the timetable verifier."""
    return to_raw_inputs(inputs, settings)


@pytest.fixture
def raw_seating_inputs(inputs):
    """Plain-dict inputs for a seating-only run (settings is None)."""
    return to_raw_inputs(inputs, None)


@pytest.fixture
def timetable(inputs):
    return build_timetable(inputs)


@pytest.fixture
def timetable_dicts(timetable):
    return timetable_to_dicts(timetable)


@pytest.fixture
def seating():
    return build_seating()


@pytest.fixture
def seating_dicts(seating):
    return seating_to_dicts(seating)


@pytest.fixture
def pair_timetable_dicts(inputs):
    return timetable_to_dicts(build_pair_timetable(inputs))


@pytest.fixture
def pair_seating_dicts():
    return seating_to_dicts(build_pair_seating())


# ---------------------------------------------------------------------------
# CSV files for validation tests
# ---------------------------------------------------------------------------

def build_tables(inputs=None):
    """The same data as CSV tables: {name: (header, rows)}; attendance is {code: (header, rows)}.

    Tests copy and edit these to create one specific mistake at a time.
    """
    inputs = inputs or build_inputs()
    tables = {
        "buildings": (["building_id", "name", "floors", "medical_assistance", "ramp"],
                      [[b.building_id, b.name, str(b.floors), str(b.medical_assistance).lower(),
                        str(b.ramp).lower()] for b in inputs.buildings]),
        "rooms": (["building_id", "room_id", "floor", "rows", "columns"],
                  [[r.building_id, r.room_id, str(r.floor), str(r.rows), str(r.columns)]
                   for r in inputs.rooms]),
        "blocked": (["building_id", "room_id", "row", "column"],
                    [[b.building_id, b.room_id, str(b.row), str(b.column)]
                     for b in inputs.blocked]),
        "courses": (["course_code", "duration_minutes"],
                    [[c.course_code, str(c.duration_minutes)] for c in inputs.courses]),
        "students": (["roll_no", "name", "requires_accessible_ground_floor"],
                     [[s.roll_no, s.name, str(s.requires_accessible_ground_floor).lower()]
                      for s in inputs.students]),
    }
    attendance = {code: (["roll_no"], [[roll] for roll in rolls])
                  for code, rolls in inputs.attendance.items()}
    return tables, attendance


def write_csv(path, header, rows):
    """Write one CSV file."""
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def write_input_files(folder, tables, attendance):
    """Write all CSV files into folder and return the `files` dict for validate_all.

    Returned shape (documented assumption for validate_all):
      {"buildings": path, "rooms": path, "blocked": path, "courses": path,
       "students": path, "attendance": {course_code: path}}
    Paths are str. Attendance files are named attendance_<code>.csv (D20).
    """
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, (header, rows) in tables.items():
        path = folder / (name + ".csv")
        write_csv(path, header, rows)
        files[name] = str(path)
    files["attendance"] = {}
    for code, (header, rows) in attendance.items():
        path = folder / ("attendance_" + code + ".csv")
        write_csv(path, header, rows)
        files["attendance"][code] = str(path)
    return files


@pytest.fixture
def tables():
    """Fresh (tables, attendance) pair, safe to edit inside a test."""
    return copy.deepcopy(build_tables())


@pytest.fixture
def write_files(tmp_path):
    """Callable: write_files(tables, attendance) -> files dict in a temp folder."""
    def _write(table_set, attendance_set):
        return write_input_files(tmp_path / "inputs", table_set, attendance_set)
    return _write
