"""Tests for clash handling (T7) and the readiness checks in core/clash.py."""

import dataclasses
from datetime import time

import pytest

from conftest import D1, D2, D3, S0, S2, S4, build_inputs, build_timetable, make_entry
from core.clash import apply_choice, find_clashes, seating_readiness, timetable_readiness
from core.generator import load_sample_data
from core.models import Room


def rules(clashes):
    return {c["rule"] for c in clashes}


def replace_entry(timetable, code, new_entry):
    """Return a new list with the entry of `code` replaced."""
    return [new_entry if e.course_code == code else e for e in timetable]


def three_exams_timetable(inputs):
    """Student 001 sits C1, C2 and C4: put all three on D1 (sessions 0, 2, 4)."""
    timetable = build_timetable(inputs)
    timetable = replace_entry(timetable, "C4", make_entry("C4", D1, 4, S4, 60, 4))
    return timetable


def test_clean_timetable_has_no_clashes(inputs, settings, timetable):
    assert find_clashes(inputs, settings, timetable) == []


def test_clash_dict_keys(inputs, settings):
    clashes = find_clashes(inputs, settings, three_exams_timetable(inputs))
    assert clashes
    for clash in clashes:
        assert {"course_code", "rule", "detail", "valid_slots"} <= set(clash)


def test_three_exams_in_a_day_is_t4(inputs, settings):
    clashes = find_clashes(inputs, settings, three_exams_timetable(inputs))
    t4 = [c for c in clashes if c["rule"] == "T4"]
    assert t4
    listed = {c["course_code"] for c in t4}
    assert listed & {"C1", "C2", "C4"}
    assert all(c["valid_slots"] for c in t4)


def test_every_valid_slot_removes_the_clash_t7(inputs, settings):
    timetable = three_exams_timetable(inputs)
    clashes = find_clashes(inputs, settings, timetable)
    assert clashes
    for clash in clashes:
        assert clash["valid_slots"]
        for slot in clash["valid_slots"]:
            new_timetable, new_skipped = apply_choice(inputs, settings, timetable, [],
                                                      clash["course_code"], slot)
            remaining = find_clashes(inputs, settings, new_timetable)
            assert not [c for c in remaining if c["course_code"] == clash["course_code"]], slot


def test_consecutive_sessions_is_t4(inputs, settings, timetable):
    # Student 001: C1 session 0 and C2 session 1 on D1 (no full session between).
    bad = replace_entry(timetable, "C2", make_entry("C2", D1, 1, time(11, 30), 120, 4))
    assert "T4" in rules(find_clashes(inputs, settings, bad))


def test_over_capacity_session_is_t5(inputs, settings, timetable):
    """Only the 6-seat room remains; C2 (4) and C3 (4) share a session -> 8 > 6."""
    small = build_inputs()
    small.rooms = [r for r in small.rooms if r.room_id == "R001"]
    small.blocked = []
    bad = replace_entry(timetable, "C3", make_entry("C3", D1, 0, S0, 90, 4))
    bad = replace_entry(bad, "C2", make_entry("C2", D1, 0, S0, 120, 4))
    assert "T5" in rules(find_clashes(small, settings, bad))


def test_course_at_two_times_is_t3(inputs, settings, timetable):
    bad = timetable + [make_entry("C1", D3, 4, S4, 120, 5)]
    assert "T3" in rules(find_clashes(inputs, settings, bad))


def test_start_not_a_session_start_is_t2(inputs, settings, timetable):
    bad = replace_entry(timetable, "C5", make_entry("C5", D3, 0, time(9, 10), 60, 2))
    assert "T2" in rules(find_clashes(inputs, settings, bad))


def test_apply_choice_move_sets_pinned_and_does_not_mutate(inputs, settings, timetable):
    before = list(timetable)
    new_timetable, skipped = apply_choice(inputs, settings, timetable, [], "C5", (D3, 2))
    moved = [e for e in new_timetable if e.course_code == "C5"]
    assert len(moved) == 1
    assert (moved[0].date, moved[0].session_index) == (D3, 2)
    assert moved[0].start == S2
    assert moved[0].end == time(15, 0)  # D9: start + own 60 minutes
    assert moved[0].pinned is True
    assert skipped == []
    assert timetable == before
    assert [e.pinned for e in timetable] == [False] * 5
    assert new_timetable is not timetable


def test_apply_choice_skip_returns_new_lists(inputs, settings, timetable):
    skipped_before = []
    new_timetable, new_skipped = apply_choice(inputs, settings, timetable, skipped_before,
                                              "C5", "skip")
    assert "C5" not in [e.course_code for e in new_timetable]
    assert "C5" in new_skipped
    assert len(timetable) == 5 and skipped_before == []
    assert new_timetable is not timetable and new_skipped is not skipped_before


def test_skipped_course_is_not_a_clash(inputs, settings, timetable):
    new_timetable, new_skipped = apply_choice(inputs, settings, timetable, [], "C5", "skip")
    assert find_clashes(inputs, settings, new_timetable, new_skipped) == []


# ---------------------------------------------------------------------------
# timetable_readiness
# ---------------------------------------------------------------------------

def test_readiness_sample_data_has_no_errors():
    inputs, settings = load_sample_data()
    messages = timetable_readiness(inputs, settings)
    assert messages
    assert {m["level"] for m in messages} <= {"ok", "warning"}
    assert all({"level", "rule", "message"} <= set(m) for m in messages)


def test_readiness_error_when_enrolment_exceeds_campus(inputs, settings):
    inputs.rooms = [Room("B2", "R001", 0, 3, 3)]  # 6 seats
    inputs.blocked = []
    inputs.attendance["C1"] = ["001", "002", "003", "004", "005", "006", "007"]
    assert any(m["level"] == "error" for m in timetable_readiness(inputs, settings))


def test_readiness_error_when_window_fits_no_session(inputs, settings):
    narrow = dataclasses.replace(settings, day_end=time(10, 0))
    assert any(m["level"] == "error" for m in timetable_readiness(inputs, narrow))


# ---------------------------------------------------------------------------
# seating_readiness
# ---------------------------------------------------------------------------

def errors(messages):
    return [m for m in messages if m["level"] == "error"]


def test_seating_readiness_clean_timetable(inputs, timetable):
    assert errors(seating_readiness(inputs, timetable)) == []


def test_seating_readiness_student_in_two_exams_of_one_session(inputs, timetable):
    # C1 and C3 share students 002 and 003.
    bad = replace_entry(timetable, "C3", make_entry("C3", D1, 0, S0, 90, 4))
    assert errors(seating_readiness(inputs, bad))


def test_seating_readiness_overlapping_sessions_on_one_date(inputs, timetable):
    # C1 09:00-11:00 and C5 10:00-11:00 on the same date (D19: rooms double-booked).
    bad = replace_entry(timetable, "C5", make_entry("C5", D1, 0, time(10, 0), 60, 2))
    assert errors(seating_readiness(inputs, bad))


def test_seating_readiness_session_over_capacity(inputs, timetable):
    small = build_inputs()
    small.rooms = [r for r in small.rooms if r.room_id == "R001"]
    small.blocked = []
    bad = replace_entry(timetable, "C3", make_entry("C3", D1, 2, S2, 90, 4))
    bad = replace_entry(bad, "C2", make_entry("C2", D1, 2, S2, 120, 4))  # 8 students > 6
    assert errors(seating_readiness(small, bad, gap=1))


# ---------------------------------------------------------------------------
# Uploaded entries (T2) and D24
# ---------------------------------------------------------------------------

from core.models import TimetableEntry  # noqa: E402


def uploaded(code, day, start, end):
    """An uploaded entry: session_index -1 and student_count 0 until clash fills them."""
    return TimetableEntry(code, day, -1, start, end, 0)


def test_uploaded_end_not_start_plus_duration_is_t2(inputs, settings, timetable):
    # C1 lasts 120 minutes, but the upload says 09:00-10:00
    bad = replace_entry(timetable, "C1", uploaded("C1", D1, S0, time(10, 0)))
    clashes = find_clashes(inputs, settings, bad)
    assert any(c["rule"] == "T2" and c["course_code"] == "C1" for c in clashes)


def test_exam_at_2300_for_120_minutes_is_t2_without_exception(inputs, settings, timetable):
    bad = replace_entry(timetable, "C1", uploaded("C1", D1, time(23, 0), time(1, 0)))
    clashes = find_clashes(inputs, settings, bad)     # must not raise
    assert any(c["rule"] == "T2" and c["course_code"] == "C1" for c in clashes)


def test_applying_a_listed_valid_slot_clears_the_upload_clash(inputs, settings, timetable):
    bad = replace_entry(timetable, "C1", uploaded("C1", D1, S0, time(10, 0)))
    clash = [c for c in find_clashes(inputs, settings, bad)
             if c["course_code"] == "C1" and c["rule"] == "T2"][0]
    assert clash["valid_slots"]
    new_timetable, _ = apply_choice(inputs, settings, bad, [], "C1", clash["valid_slots"][0])
    assert not [c for c in find_clashes(inputs, settings, new_timetable)
                if c["course_code"] == "C1"]


def d24_case():
    """One accessible room; C2, C3, C5 (each with a flagged student) in one session."""
    inputs = build_inputs()
    for student in inputs.students:
        student.requires_accessible_ground_floor = student.roll_no in ("004", "006", "009")
    timetable = [make_entry("C2", D1, 0, S0, 120, 4), make_entry("C3", D1, 0, S0, 90, 4),
                 make_entry("C5", D1, 0, S0, 60, 2)]
    return inputs, timetable


def test_seating_readiness_reports_too_many_flagged_courses(inputs, timetable):
    bad_inputs, bad_timetable = d24_case()
    messages = seating_readiness(bad_inputs, bad_timetable)
    assert [m for m in messages if m["level"] == "error" and "accessible" in m["message"]]
    # two flagged courses in the session are fine
    assert not errors(seating_readiness(bad_inputs, bad_timetable[:2]))
