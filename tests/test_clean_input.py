"""Tests for core/clean_input.py (SPEC: CLEANING, UTF-8 / UTF-8-BOM)."""

from __future__ import annotations

import io
from pathlib import Path

import pandas as pd

from core.clean_input import (
    clean_all,
    clean_table,
    dedupe_blocked_seats,
    drop_empty_rows,
    drop_exact_duplicates,
    normalize_booleans,
    normalize_dates,
    normalize_times,
    read_csv_raw,
    trim_whitespace,
    uppercase_course_codes,
)
from core.validate_input import validate_all

ROOT = Path(__file__).resolve().parent.parent


def test_clean_functions_fix_and_report_changes():
    courses = pd.DataFrame(
        {
            " course_code ": [" cs101 ", "   ", "cs101", "MATH2"],
            "duration_minutes": ["120", "   ", "120", "90"],
        }
    )
    cleaned_courses, ch_courses = clean_table(courses, "courses.csv", "courses")
    assert list(cleaned_courses["course_code"]) == ["CS101", "MATH2"]
    assert len(ch_courses) >= 4
    assert all(
        set(c.keys()) == {"file", "row", "column", "old", "new"} for c in ch_courses
    )
    # Input DataFrame must never be mutated
    assert list(courses[" course_code "]) == [" cs101 ", "   ", "cs101", "MATH2"]

    students = pd.DataFrame(
        {
            "roll_no": [" r01 ", "r02", "r03"],
            "name": ["Alice", "Bob", "Cara"],
            "requires_accessible_ground_floor": ["YES", "n", "maybe"],
        }
    )
    cleaned_stu, ch_stu = clean_table(students, "students.csv", "students")
    assert cleaned_stu.loc[0, "roll_no"] == "r01"  # trimmed only, not uppercased
    assert list(cleaned_stu["requires_accessible_ground_floor"]) == [
        "true",
        "false",
        "maybe",  # unrecognized left for validation
    ]
    assert any(c["column"] == "requires_accessible_ground_floor" for c in ch_stu)

    tt = pd.DataFrame(
        {
            "course_code": ["c001", "c002", "c003"],
            "date": ["05/01/2026", "05 Jan 2026", "not-a-date"],
            "start_time": ["9:00 AM", "14:30:00", "25:99"],
        }
    )
    cleaned_tt, ch_tt = clean_table(tt, "timetable.csv", "timetable")
    assert list(cleaned_tt["course_code"]) == ["C001", "C002", "C003"]
    assert list(cleaned_tt["date"]) == ["2026-01-05", "2026-01-05", "not-a-date"]
    assert list(cleaned_tt["start_time"]) == ["09:00", "14:30", "25:99"]
    assert any(c["column"] == "date" for c in ch_tt)
    assert any(c["column"] == "start_time" for c in ch_tt)

    blocked = pd.DataFrame(
        {
            "building_id": ["B1", "B1"],
            "room_id": ["R1", "R1"],
            "row": ["1", "1"],
            "column": ["2", "2"],
        }
    )
    cleaned_blk, ch_blk = dedupe_blocked_seats(blocked, "blocked.csv")
    assert len(cleaned_blk) == 1
    assert len(ch_blk) == 1


def test_clean_leaves_conflicting_duplicates_and_unknown_rolls_for_validation():
    tables = {
        "buildings": pd.DataFrame(
            {
                "building_id": ["B1"],
                "name": ["Main"],
                "floors": ["2"],
                "medical_assistance": ["yes"],
                "ramp": ["1"],
            }
        ),
        "rooms": pd.DataFrame(
            {
                "building_id": ["B1"],
                "room_id": ["R1"],
                "floor": ["0"],
                "rows": ["4"],
                "columns": ["5"],
            }
        ),
        "blocked": pd.DataFrame(columns=["building_id", "room_id", "row", "column"]),
        "courses": pd.DataFrame(
            {"course_code": [" c001 "], "duration_minutes": ["60"]}
        ),
        "students": pd.DataFrame(
            {
                "roll_no": ["R001", "R001"],
                "name": ["Alice", "Bob"],  # conflicting duplicate!
                "requires_accessible_ground_floor": ["no", "false"],
            }
        ),
        "attendance": {
            "C001": pd.DataFrame({"roll_no": ["R001", "R999"]}),  # unknown roll R999!
        },
    }
    cleaned, changes = clean_all(tables)
    assert len(changes) >= 4
    # Conflicting duplicate rows remain (2 rows) and unknown roll R999 remains
    assert len(cleaned["students"]) == 2
    assert "R999" in list(cleaned["attendance"]["C001"]["roll_no"])

    _, errors = validate_all(cleaned)
    messages = " ".join(e["message"].lower() for e in errors)
    assert "more than once" in messages
    assert "r999" in messages or "unknown" in messages


def test_clean_all_fixes_messy_sample_data_to_pass_validation():
    messy_dir = ROOT / "sample_data" / "messy"
    raw = {
        name: pd.read_csv(messy_dir / f"{name}.csv", dtype=str, keep_default_na=False)
        for name in ("buildings", "rooms", "blocked", "courses", "students")
    }
    raw["attendance"] = {
        f.stem[len("attendance_") :]: pd.read_csv(f, dtype=str, keep_default_na=False)
        for f in sorted(messy_dir.glob("attendance_*.csv"))
    }
    cleaned, changes = clean_all(raw)
    assert len(changes) > 0
    inputs, errors = validate_all(cleaned)
    assert errors == []
    assert inputs is not None


def test_read_csv_raw_accepts_utf8_bom_and_rejects_bad_encoding():
    bom_bytes = "\ufeffcourse_code,duration_minutes\nC001,60\n".encode("utf-8")
    frame, err = read_csv_raw(io.BytesIO(bom_bytes), "courses.csv")
    assert err is None
    assert list(frame.columns) == ["course_code", "duration_minutes"]

    bad_bytes = b"roll_no,name\n1,\xff\xfe\n"
    frame2, err2 = read_csv_raw(io.BytesIO(bad_bytes), "students.csv")
    assert frame2 is None
    assert "students.csv" in err2
    assert "UTF-8" in err2
