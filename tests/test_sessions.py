"""T2 session maths and S2-S4 row helpers (core/sessions.py)."""

from datetime import date, time

from core.models import Building, Room, TimetableSettings
from core.sessions import (all_sessions, best_usable_seats, exam_end, is_accessible_room,
                           occupied_rows, pattern_positions, row_patterns, session_times,
                           sessions_per_day, usable_seats_in_row)


def starts(day_start, day_end, longest, wait):
    return [s for s, _ in session_times(day_start, day_end, longest, wait)]


def test_five_sessions_for_120_minute_exams():
    result = starts(time(9, 0), time(21, 0), 120, 30)
    assert result == [time(9, 0), time(11, 30), time(14, 0), time(16, 30), time(19, 0)]
    assert sessions_per_day(time(9, 0), time(21, 0), 120, 30) == 5


def test_three_sessions_for_180_minute_exams():
    result = starts(time(9, 0), time(21, 0), 180, 30)
    assert result == [time(9, 0), time(12, 30), time(16, 0)]
    assert sessions_per_day(time(9, 0), time(21, 0), 180, 30) == 3


def test_last_session_ends_by_day_end():
    for longest, wait in [(120, 30), (180, 30), (90, 15), (60, 0), (100, 45)]:
        for _, end in session_times(time(9, 0), time(21, 0), longest, wait):
            assert end <= time(21, 0)


def test_last_session_may_end_exactly_at_day_end():
    # 09:00-21:00, L=120, w=30 -> last session 19:00-21:00
    assert session_times(time(9, 0), time(21, 0), 120, 30)[-1] == (time(19, 0), time(21, 0))


def test_session_end_is_start_plus_longest():
    assert session_times(time(9, 0), time(21, 0), 120, 30)[0] == (time(9, 0), time(11, 0))


def test_zero_sessions_when_window_too_short():
    assert sessions_per_day(time(9, 0), time(10, 0), 120, 30) == 0
    assert session_times(time(9, 0), time(10, 0), 120, 30) == []


def test_exactly_one_session_when_window_equals_exam():
    assert sessions_per_day(time(9, 0), time(11, 0), 120, 30) == 1


def test_all_sessions_covers_every_date(inputs, settings):
    slots = all_sessions(settings, inputs.courses)
    assert len(slots) == 3 * 5
    assert slots[0] == (settings.dates[0], 0)
    assert slots[-1] == (settings.dates[-1], 4)


def test_all_sessions_empty_when_no_session_fits(inputs):
    short = TimetableSettings([date(2026, 1, 12)], time(9, 0), time(10, 0), 30)
    assert all_sessions(short, inputs.courses) == []


def test_exam_end_uses_own_duration():
    # D9: an exam ends at start + its own duration, not start + L
    assert exam_end(time(9, 0), 90) == time(10, 30)
    assert exam_end(time(11, 30), 60) == time(12, 30)


def test_three_row_room_gap_one_allows_rows_one_and_three_only():
    room = Room("B1", "R", 0, 3, 4)
    assert pattern_positions(room, set(), 1, 1) == [1, 3]
    assert occupied_rows(1, 2, 1) == [1, 3]
    patterns = row_patterns(room, set(), 1)
    assert (1, 2) in patterns
    assert max(count for start, count in patterns if start == 1) == 2
    # no pattern ever occupies rows 1 and 2, or 2 and 3
    for start, count in patterns:
        rows = occupied_rows(start, count, 1)
        assert not ({1, 2} <= set(rows)) and not ({2, 3} <= set(rows))
        assert all(r <= 3 for r in rows)
    assert best_usable_seats(room, set(), 1) == 8  # rows 1 and 3, 4 seats each


def test_row_patterns_of_three_row_room_are_exact():
    room = Room("B1", "R", 0, 3, 4)
    assert sorted(row_patterns(room, set(), 1)) == [(1, 1), (1, 2), (2, 1), (3, 1)]


def test_gap_zero_allows_every_row():
    room = Room("B1", "R", 0, 3, 4)
    assert pattern_positions(room, set(), 1, 0) == [1, 2, 3]


def test_fully_blocked_row_is_never_occupied():
    room = Room("B1", "R", 0, 5, 2)
    blocked = {(3, 1), (3, 2)}
    for start, count in row_patterns(room, blocked, 1):
        assert 3 not in occupied_rows(start, count, 1)
    assert pattern_positions(room, blocked, 1, 1) == [1]
    assert pattern_positions(room, blocked, 2, 1) == [2, 4]  # row 3 is an empty position


def test_fully_blocked_row_can_be_the_empty_row():
    room = Room("B1", "R", 0, 3, 2)
    blocked = {(2, 1), (2, 2)}
    assert (1, 2) in row_patterns(room, blocked, 1)
    assert best_usable_seats(room, blocked, 1) == 4


def test_usable_seats_in_row():
    room = Room("B1", "R", 0, 3, 4)
    blocked = {(1, 4), (2, 1), (2, 2), (2, 3), (2, 4)}
    assert usable_seats_in_row(room, blocked, 1) == 3
    assert usable_seats_in_row(room, blocked, 2) == 0
    assert usable_seats_in_row(room, blocked, 3) == 4


def test_best_usable_seats_with_blocked_seat():
    room = Room("B1", "R101", 0, 3, 4)
    assert best_usable_seats(room, {(1, 4)}, 1) == 7  # rows 1 and 3: 3 + 4


def test_best_usable_seats_can_prefer_other_start_row():
    room = Room("B1", "R", 0, 4, 3)
    blocked = {(1, 1), (1, 2), (3, 1)}
    # start 1: rows 1,3 = 1 + 2 = 3 ; start 2: rows 2,4 = 3 + 3 = 6
    assert best_usable_seats(room, blocked, 1) == 6


def test_best_usable_seats_of_fixture_rooms(inputs):
    seats = {r.room_id: best_usable_seats(r, {(b.row, b.column) for b in inputs.blocked
                                              if b.room_id == r.room_id}, 1)
             for r in inputs.rooms}
    assert seats == {"R101": 7, "R201": 9, "R001": 6}


def test_is_accessible_room(inputs):
    by_id = {r.room_id: r for r in inputs.rooms}
    assert is_accessible_room(by_id["R101"], inputs.buildings) is True     # floor 0, ramp+medical
    assert is_accessible_room(by_id["R201"], inputs.buildings) is False    # floor 1
    assert is_accessible_room(by_id["R001"], inputs.buildings) is False    # B2 has no ramp


def test_accessible_needs_both_ramp_and_medical():
    room = Room("X", "R", 0, 2, 2)
    assert not is_accessible_room(room, [Building("X", "x", 1, True, False)])
    assert not is_accessible_room(room, [Building("X", "x", 1, False, True)])
    assert is_accessible_room(room, [Building("X", "x", 1, True, True)])
