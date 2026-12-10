"""Session maths (T2) and room row-pattern helpers (S3, S4, D4).

Session maths: with L = the longest exam and w = the waiting period, session k of a
day starts at start + k*(L + w), and a day holds floor((end - start + w) / (L + w))
sessions, so the last session still ends by the daily end time.

Row helpers: with an empty-row gap g, the occupied rows of a room are
start_row, start_row + (g+1), start_row + 2(g+1), ... (D4). A fully blocked row can sit
in an empty position but never in an occupied one.
These helpers are shared by the scheduler capacity check (T5, D3) and both seating
solvers. The verifier does NOT use them; it has its own copy of the maths.
"""

from datetime import datetime, time, timedelta


def time_to_minutes(value):
    """Convert a datetime.time into minutes after midnight (09:30 -> 570)."""
    return value.hour * 60 + value.minute


def minutes_to_time(minutes):
    """Convert minutes after midnight back into a datetime.time (570 -> 09:30)."""
    return time(minutes // 60, minutes % 60)


def parse_time(text):
    """Read "HH:MM" (24-hour) text into a datetime.time. Raises ValueError if bad."""
    return datetime.strptime(str(text).strip(), "%H:%M").time()


def longest_duration(courses):
    """Return L, the longest exam duration in minutes (T2). Input: list of Course."""
    longest = 0
    for course in courses:
        if course.duration_minutes > longest:
            longest = course.duration_minutes
    return longest


def sessions_per_day(day_start, day_end, longest_minutes, wait_minutes):
    """T2: number of sessions that fit in one day.

    Formula: floor((end - start + w) / (L + w)). Adding w on top is what lets the
    last session end exactly at the daily end time (it needs no waiting period after it).
    Returns 0 when not even one exam fits.
    """
    window = time_to_minutes(day_end) - time_to_minutes(day_start)
    if longest_minutes <= 0 or window < longest_minutes:
        return 0
    return (window + wait_minutes) // (longest_minutes + wait_minutes)


def session_times(day_start, day_end, longest_minutes, wait_minutes):
    """T2: list of (start, end) times of every session of a day.

    Session k starts at start + k*(L + w) and is L minutes long.
    Example: 09:00-21:00, L=120, w=30 -> 09:00, 11:30, 14:00, 16:30, 19:00.
    """
    count = sessions_per_day(day_start, day_end, longest_minutes, wait_minutes)
    first = time_to_minutes(day_start)
    result = []
    for k in range(count):
        start = first + k * (longest_minutes + wait_minutes)
        result.append((minutes_to_time(start), minutes_to_time(start + longest_minutes)))
    return result


def all_sessions(settings, courses):
    """Every (date, session_index) slot of the exam period, in date then index order.

    Inputs: TimetableSettings and list of Course. Output: list of (date, index) tuples.
    """
    longest = longest_duration(courses)
    count = sessions_per_day(settings.day_start, settings.day_end, longest, settings.wait_minutes)
    slots = []
    for exam_date in sorted(settings.dates):
        for index in range(count):
            slots.append((exam_date, index))
    return slots


def session_start(settings, courses, index):
    """Start time of session number `index` on any day (T2)."""
    longest = longest_duration(courses)
    minutes = time_to_minutes(settings.day_start) + index * (longest + settings.wait_minutes)
    return minutes_to_time(minutes)


def exam_end(start, duration_minutes):
    """D9: an exam ends at its session start plus its OWN duration."""
    return minutes_to_time(time_to_minutes(start) + int(duration_minutes))


def session_index_for_start(settings, courses, start):
    """Return the session index whose start time equals `start`, or None (T2 check)."""
    longest = longest_duration(courses)
    count = sessions_per_day(settings.day_start, settings.day_end, longest, settings.wait_minutes)
    for index in range(count):
        if session_start(settings, courses, index) == start:
            return index
    return None


def add_days(value, days):
    """Shift a date by a number of days."""
    return value + timedelta(days=days)


# ---------------------------------------------------------------------------
# Room row helpers (S2, S3, S4, D4)
# ---------------------------------------------------------------------------

def blocked_set_for_room(room, blocked_seats):
    """Return the set of (row, column) seats blocked in this room (S2)."""
    seats = set()
    for seat in blocked_seats:
        if seat.building_id == room.building_id and seat.room_id == room.room_id:
            seats.add((seat.row, seat.column))
    return seats


def usable_seats_in_row(room, blocked, row):
    """Number of non-blocked seats in one row (S2). blocked is a set of (row, column)."""
    count = 0
    for column in range(1, room.columns + 1):
        if (row, column) not in blocked:
            count += 1
    return count


def usable_columns_in_row(room, blocked, row):
    """Column numbers of the non-blocked seats of a row, left to right (S5)."""
    columns = []
    for column in range(1, room.columns + 1):
        if (row, column) not in blocked:
            columns.append(column)
    return columns


def occupied_rows(start_row, count, gap=1):
    """D4: the rows used when `count` rows are occupied from start_row with this gap.

    Example: start 1, count 2, gap 1 -> [1, 3]  (row 2 stays empty, S4).
    """
    rows = []
    for k in range(count):
        rows.append(start_row + k * (gap + 1))
    return rows


def pattern_positions(room, blocked, start_row, gap=1):
    """All occupied-row positions available from start_row (S4, D4).

    We walk down the room in steps of gap+1. A fully blocked row cannot be an
    occupied row, so the pattern stops there (the rows after it would no longer be
    separated by exactly `gap` empty rows from the previous occupied row).
    """
    positions = []
    row = start_row
    while row <= room.rows:
        if usable_seats_in_row(room, blocked, row) == 0:
            break
        positions.append(row)
        row += gap + 1
    return positions


def row_patterns(room, blocked, gap=1):
    """Every valid (start_row, occupied_count) for a room (S3, S4, D4).

    Example: a 3-row room with gap 1 gives (1,1), (1,2), (2,1), (3,1); the largest
    pattern occupies rows 1 and 3 only.
    """
    patterns = []
    for start_row in range(1, room.rows + 1):
        positions = pattern_positions(room, blocked, start_row, gap)
        for count in range(1, len(positions) + 1):
            patterns.append((start_row, count))
    return patterns


def pattern_capacity(room, blocked, start_row, gap=1):
    """Usable seats when every available position from start_row is occupied."""
    total = 0
    for row in pattern_positions(room, blocked, start_row, gap):
        total += usable_seats_in_row(room, blocked, row)
    return total


def best_usable_seats(room, blocked, gap=1):
    """D3: the most students this room can hold in one session under S2-S4."""
    best = 0
    for start_row in range(1, room.rows + 1):
        seats = pattern_capacity(room, blocked, start_row, gap)
        if seats > best:
            best = seats
    return best


def is_accessible_room(room, buildings):
    """S6: True if the room is on floor 0 of a building with a ramp AND medical help."""
    if room.floor != 0:
        return False
    for building in buildings:
        if building.building_id == room.building_id:
            return building.ramp and building.medical_assistance
    return False


def campus_capacity(inputs, gap=1):
    """D3/T5: total seats and accessible seats of the campus for one session.

    Output: dict with total_seats, accessible_seats, room_count.
    """
    total = 0
    accessible = 0
    for room in inputs.rooms:
        blocked = blocked_set_for_room(room, inputs.blocked)
        seats = best_usable_seats(room, blocked, gap)
        total += seats
        if is_accessible_room(room, inputs.buildings):
            accessible += seats
    return {"total_seats": total, "accessible_seats": accessible, "room_count": len(inputs.rooms)}


def room_order_key(room):
    """D12: the fixed room order, building then room, as case-insensitive text."""
    return (room.building_id.casefold(), room.room_id.casefold())
