"""Session timing maths (T1, S1) and room row-pattern helpers (S2, S3, S4, S5, S6).

Timetable sessions (T1):
  With L = longest exam duration and w = waiting period, session k of a day
  starts at start + k*(L + w), and a day holds floor((end - start + w) / (L + w))
  sessions so the last session finishes by daily end.

Seating sessions (S1):
  Exam window = [start, start + duration). Two exams on the same date belong to
  the same session if their windows overlap, directly or via a chain of overlaps.

Row helpers (S3, S4):
  With empty-row gap g, occupied rows from start_row are start_row,
  start_row + (g + 1), start_row + 2*(g + 1), ... A fully blocked row may sit
  in an empty gap position, never in an occupied position.
"""

from datetime import datetime, time, timedelta
from typing import Any, Optional

from core.models import (
    BlockedSeat,
    Building,
    Course,
    ExamInputs,
    Room,
    TimetableEntry,
    TimetableSettings,
    format_time,
)


def time_to_minutes(value: time) -> int:
    """Convert a datetime.time into minutes after midnight (09:30 -> 570).

    Rejects times with seconds or microseconds (T1: whole minutes only).
    """
    if getattr(value, "second", 0) != 0 or getattr(value, "microsecond", 0) != 0:
        raise ValueError(f"Time {value!r} must be in whole minutes (HH:MM) without seconds.")
    return value.hour * 60 + value.minute


def minutes_to_time(minutes: int) -> time:
    """Convert minutes after midnight (0..1439) into a datetime.time."""
    if not isinstance(minutes, int) or minutes < 0 or minutes >= 24 * 60:
        raise ValueError(f"Minutes {minutes!r} out of valid 0..1439 day range.")
    return time(minutes // 60, minutes % 60)


def parse_time(text: str) -> time:
    """Parse 24-hour 'HH:MM' text into a datetime.time. Raises ValueError on bad input."""
    cleaned = str(text).strip()
    if ":" not in cleaned:
        raise ValueError(f"Time '{text}' must be HH:MM.")
    parts = cleaned.split(":")
    if len(parts) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise ValueError(f"Time '{text}' must parse to whole minutes (HH:MM).")
    return datetime.strptime(cleaned, "%H:%M").time()


def longest_duration(courses: list[Course]) -> int:
    """Return L, the longest exam duration in minutes (T1)."""
    longest = 0
    for course in courses:
        if course.duration_minutes > longest:
            longest = course.duration_minutes
    return longest


def sessions_per_day(
    day_start: time, day_end: time, longest_minutes: int, wait_minutes: int
) -> int:
    """T1: number of timetable sessions that fit in one day."""
    window = time_to_minutes(day_end) - time_to_minutes(day_start)
    if longest_minutes <= 0 or wait_minutes < 0 or window < longest_minutes:
        return 0
    return (window + wait_minutes) // (longest_minutes + wait_minutes)


def session_times(
    day_start: time, day_end: time, longest_minutes: int, wait_minutes: int
) -> list[tuple[time, time]]:
    """T1: list of (start, end) times for every session of one day."""
    count = sessions_per_day(day_start, day_end, longest_minutes, wait_minutes)
    first = time_to_minutes(day_start)
    result: list[tuple[time, time]] = []
    for k in range(count):
        start = first + k * (longest_minutes + wait_minutes)
        result.append((minutes_to_time(start), minutes_to_time(start + longest_minutes)))
    return result


def all_sessions(
    settings: TimetableSettings, courses: list[Course]
) -> list[tuple[Any, int]]:
    """Every (date, session_index) slot in the exam period, sorted by date then index."""
    longest = longest_duration(courses)
    count = sessions_per_day(
        settings.day_start, settings.day_end, longest, settings.wait_minutes
    )
    slots: list[tuple[Any, int]] = []
    for exam_date in sorted(settings.dates):
        for index in range(count):
            slots.append((exam_date, index))
    return slots


def session_start(
    settings: TimetableSettings, courses: list[Course], index: int
) -> time:
    """Start time of session `index` on any day (T1)."""
    longest = longest_duration(courses)
    minutes = time_to_minutes(settings.day_start) + index * (
        longest + settings.wait_minutes
    )
    return minutes_to_time(minutes)


def exam_end(start: time, duration_minutes: int) -> time:
    """End time of an exam = start + duration_minutes (caller ensures <= 23:59)."""
    return minutes_to_time(time_to_minutes(start) + int(duration_minutes))


def session_index_for_start(
    settings: TimetableSettings, courses: list[Course], start: time
) -> Optional[int]:
    """Return the session index matching `start`, or None if off-grid."""
    longest = longest_duration(courses)
    count = sessions_per_day(
        settings.day_start, settings.day_end, longest, settings.wait_minutes
    )
    for index in range(count):
        if session_start(settings, courses, index) == start:
            return index
    return None


def add_days(value: Any, days: int) -> Any:
    """Shift a date by `days` calendar days."""
    return value + timedelta(days=days)


# ---------------------------------------------------------------------------
# S1: Overlapping exam-window session grouping
# ---------------------------------------------------------------------------


def group_overlapping_sessions(
    timetable: list[TimetableEntry],
    durations_by_code: Optional[dict[str, int]] = None,
) -> list[dict[str, Any]]:
    """S1: group timetable entries into sessions by overlapping [start, end) windows.

    Two exams on the same date belong to the same session if their windows
    overlap directly or via a chain of overlaps. Half-open intervals [start, end)
    mean 09:00 (120 min -> 11:00) and 11:00 do NOT overlap, while 09:00 (180 min
    -> 12:00) and 11:00 DO overlap.

    Returns a sorted list of dicts:
      {
        "date": date,
        "start": time (earliest start in the session),
        "end": time (latest end in the session),
        "label": "YYYY-MM-DD HH:MM",
        "courses": [sorted course codes],
        "entries": [TimetableEntry, ...],
      }
    """
    by_date: dict[Any, list[tuple[int, int, str, TimetableEntry]]] = {}
    for entry in timetable:
        start_min = time_to_minutes(entry.start)
        if durations_by_code and entry.course_code in durations_by_code:
            end_min = start_min + int(durations_by_code[entry.course_code])
        else:
            end_min = time_to_minutes(entry.end)
        by_date.setdefault(entry.date, []).append(
            (start_min, end_min, entry.course_code, entry)
        )

    sessions: list[dict[str, Any]] = []
    for exam_date in sorted(by_date):
        items = sorted(by_date[exam_date], key=lambda item: (item[0], item[1], item[2]))
        cur_start, cur_end, _, first_entry = items[0]
        cur_entries = [first_entry]
        for start_min, end_min, _, entry in items[1:]:
            if start_min < cur_end:
                cur_end = max(cur_end, end_min)
                cur_entries.append(entry)
            else:
                s_time = minutes_to_time(cur_start)
                e_time = minutes_to_time(min(cur_end, 23 * 60 + 59))
                sessions.append(
                    {
                        "date": exam_date,
                        "start": s_time,
                        "end": e_time,
                        "label": f"{exam_date.isoformat()} {format_time(s_time)}",
                        "courses": sorted({e.course_code for e in cur_entries}),
                        "entries": cur_entries,
                    }
                )
                cur_start, cur_end = start_min, end_min
                cur_entries = [entry]
        s_time = minutes_to_time(cur_start)
        e_time = minutes_to_time(min(cur_end, 23 * 60 + 59))
        sessions.append(
            {
                "date": exam_date,
                "start": s_time,
                "end": e_time,
                "label": f"{exam_date.isoformat()} {format_time(s_time)}",
                "courses": sorted({e.course_code for e in cur_entries}),
                "entries": cur_entries,
            }
        )
    return sessions


# ---------------------------------------------------------------------------
# Room row helpers (S2, S3, S4, S5, S6)
# ---------------------------------------------------------------------------


def blocked_set_for_room(
    room: Room, blocked_seats: list[BlockedSeat]
) -> set[tuple[int, int]]:
    """Return the set of blocked (row, column) coordinates in `room` (S2)."""
    seats: set[tuple[int, int]] = set()
    for seat in blocked_seats:
        if seat.building_id == room.building_id and seat.room_id == room.room_id:
            seats.add((seat.row, seat.column))
    return seats


def allowed_columns_in_room(
    room: Room, blocked: set[tuple[int, int]], col_gap: int = 0
) -> list[int]:
    """Return allowed 1-based column indices in `room` under empty-column gap `col_gap`.

    When `col_gap <= 0`, every column 1..room.columns is allowed.
    When `col_gap > 0`, pick non-fully-blocked columns starting from the first
    non-fully-blocked column and stepping by `col_gap + 1`.
    """
    if int(col_gap) <= 0:
        return list(range(1, room.columns + 1))
    non_blocked = [
        column
        for column in range(1, room.columns + 1)
        if any((row, column) not in blocked for row in range(1, room.rows + 1))
    ]
    return non_blocked[:: int(col_gap) + 1]


def usable_columns_in_row(
    room: Room, blocked: set[tuple[int, int]], row: int, col_gap: int = 0
) -> list[int]:
    """Return non-blocked allowed column numbers in `row` from left to right (S5)."""
    return [
        column
        for column in allowed_columns_in_room(room, blocked, col_gap=col_gap)
        if (row, column) not in blocked
    ]


def usable_seats_in_row(
    room: Room, blocked: set[tuple[int, int]], row: int, col_gap: int = 0
) -> int:
    """Count non-blocked allowed seats in `row` of `room` (S2, S4)."""
    return len(usable_columns_in_row(room, blocked, row, col_gap=col_gap))


def occupied_rows(start_row: int, count: int, gap: int = 1) -> list[int]:
    """Return occupied row indices starting at `start_row` with `gap` empty rows between (S4)."""
    return [start_row + k * (gap + 1) for k in range(count)]


def pattern_positions(
    room: Room,
    blocked: set[tuple[int, int]],
    start_row: int,
    gap: int = 1,
    col_gap: int = 0,
) -> list[int]:
    """All occupied-row positions available from `start_row` under `(gap, col_gap)` (S4).

    When `gap == 0`, returns all usable rows from `start_row` through the back of
    the room (skipping fully blocked rows so seating always starts at Row 1).
    When `gap > 0`, walks by `gap + 1` and stops at an unusable row because
    skipping it would violate the exact `gap` spacing between occupied rows.
    """
    if int(gap) == 0:
        if usable_seats_in_row(room, blocked, start_row, col_gap=col_gap) == 0:
            return []
        return [
            row
            for row in range(start_row, room.rows + 1)
            if usable_seats_in_row(room, blocked, row, col_gap=col_gap) > 0
        ]
    positions: list[int] = []
    row = start_row
    while row <= room.rows:
        if usable_seats_in_row(room, blocked, row, col_gap=col_gap) == 0:
            break
        positions.append(row)
        row += gap + 1
    return positions


def row_patterns(
    room: Room, blocked: set[tuple[int, int]], gap: int = 1, col_gap: int = 0
) -> list[tuple[int, int]]:
    """Return every valid (start_row, occupied_count) pair for `room` (S3, S4)."""
    patterns: list[tuple[int, int]] = []
    for start_row in range(1, room.rows + 1):
        positions = pattern_positions(room, blocked, start_row, gap, col_gap=col_gap)
        for count in range(1, len(positions) + 1):
            patterns.append((start_row, count))
    return patterns


def pattern_capacity(
    room: Room,
    blocked: set[tuple[int, int]],
    start_row: int,
    gap: int = 1,
    col_gap: int = 0,
) -> int:
    """Count total usable seats along `pattern_positions` starting at `start_row`."""
    return sum(
        usable_seats_in_row(room, blocked, row, col_gap=col_gap)
        for row in pattern_positions(room, blocked, start_row, gap, col_gap=col_gap)
    )


def allowed_rows_in_room(
    room: Room, blocked: set[tuple[int, int]], gap: int = 0
) -> list[int]:
    """Return allowed 1-based row indices in `room` under empty-row gap `gap`.

    Used by column-alternating seating where `gap` is the secondary spacing axis.
    """
    if int(gap) <= 0:
        return list(range(1, room.rows + 1))
    non_blocked = [
        row
        for row in range(1, room.rows + 1)
        if any((row, col) not in blocked for col in range(1, room.columns + 1))
    ]
    return non_blocked[:: int(gap) + 1]


def usable_rows_in_column(
    room: Room, blocked: set[tuple[int, int]], column: int, gap: int = 0
) -> list[int]:
    """Return non-blocked allowed row numbers in `column` from front to back (S5)."""
    return [
        row
        for row in allowed_rows_in_room(room, blocked, gap=gap)
        if (row, column) not in blocked
    ]


def usable_seats_in_column(
    room: Room, blocked: set[tuple[int, int]], column: int, gap: int = 0
) -> int:
    """Count non-blocked allowed seats in `column` of `room` (S2, S4)."""
    return len(usable_rows_in_column(room, blocked, column, gap=gap))


def column_pattern_positions(
    room: Room,
    blocked: set[tuple[int, int]],
    start_col: int,
    col_gap: int = 0,
    gap: int = 0,
) -> list[int]:
    """All occupied-column positions available from `start_col` under `(col_gap, gap)` (S4).

    When `col_gap == 0`, returns all usable columns from `start_col` through the right
    side of the room (skipping fully blocked columns so seating starts at Column 1).
    When `col_gap > 0`, walks by `col_gap + 1` and stops at an unusable column.
    """
    if int(col_gap) == 0:
        if usable_seats_in_column(room, blocked, start_col, gap=gap) == 0:
            return []
        return [
            col
            for col in range(start_col, room.columns + 1)
            if usable_seats_in_column(room, blocked, col, gap=gap) > 0
        ]
    positions: list[int] = []
    col = start_col
    while col <= room.columns:
        if usable_seats_in_column(room, blocked, col, gap=gap) == 0:
            break
        positions.append(col)
        col += int(col_gap) + 1
    return positions


def best_usable_seats(
    room: Room,
    blocked: set[tuple[int, int]],
    gap: int = 1,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> int:
    """Maximum students `room` can seat in one session under S2 and S4."""
    if seating_layout == "column_alternating":
        best = 0
        for start_col in range(1, room.columns + 1):
            seats = sum(
                usable_seats_in_column(room, blocked, col, gap=gap)
                for col in column_pattern_positions(
                    room, blocked, start_col, col_gap=col_gap, gap=gap
                )
            )
            if seats > best:
                best = seats
        return best
    best = 0
    for start_row in range(1, room.rows + 1):
        seats = pattern_capacity(room, blocked, start_row, gap, col_gap=col_gap)
        if seats > best:
            best = seats
    return best


def is_accessible_room(room: Room, buildings: list[Building]) -> bool:
    """S6: True iff `room` is on floor 0 of a building with both ramp and medical assistance."""
    if room.floor != 0:
        return False
    for building in buildings:
        if building.building_id == room.building_id:
            return building.ramp and building.medical_assistance
    return False


def campus_capacity(
    inputs: ExamInputs,
    gap: int = 1,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> dict[str, int]:
    """Total usable seats, accessible seats, and room count across the campus."""
    total = 0
    accessible = 0
    for room in inputs.rooms:
        blocked = blocked_set_for_room(room, inputs.blocked)
        seats = best_usable_seats(
            room, blocked, gap, col_gap=col_gap, seating_layout=seating_layout
        )
        total += seats
        if is_accessible_room(room, inputs.buildings):
            accessible += seats
    return {
        "total_seats": total,
        "accessible_seats": accessible,
        "room_count": len(inputs.rooms),
    }


def room_order_key(room: Room) -> tuple[str, int, str, str, str]:
    """S5 fixed room order: building_id, floor, room_id (case-insensitive text)."""
    return (
        room.building_id.casefold(),
        int(room.floor),
        room.room_id.casefold(),
        room.building_id,
        room.room_id,
    )
