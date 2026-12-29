"""Excel export and run report tests (SPEC: EXCEL OUTPUT, D8, D15).

Plans come from the real MRV + forward-checking solvers on the tiny conftest campus,
so the workbooks are checked with data the solvers really produce.
"""

import io
import re

import pytest
from openpyxl import load_workbook

from core.excel_export import run_report_txt, seating_xlsx, timetable_csv, timetable_xlsx
from core.scheduler_backtracking import solve_mrv_fc as solve_timetable
from core.seating_backtracking import solve_mrv_fc as solve_seating
from conftest import build_inputs, build_settings

DATE_NAME = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SESSION_HEADING = re.compile(r"^Session \d+ - \d{2}:\d{2}-\d{2}:\d{2}$")
FORBIDDEN_WORDS = ("requires_accessible", "accessible", "flag")


@pytest.fixture(scope="module")
def plans():
    """Solve the tiny campus once: (timetable result, seating result, inputs)."""
    inputs = build_inputs()
    timetable_result = solve_timetable(inputs, build_settings())
    assert timetable_result.outcome == "verified"
    seating_result = solve_seating(inputs, timetable_result.plan)
    assert seating_result.outcome == "verified"
    return timetable_result, seating_result, inputs


def open_workbook(data):
    """Load xlsx bytes with openpyxl."""
    assert isinstance(data, bytes) and len(data) > 0
    return load_workbook(io.BytesIO(data))


def all_cell_values(workbook):
    """Every non-empty cell value in every sheet."""
    values = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.value is not None:
                    values.append(cell.value)
    return values


def day_names(timetable):
    """Sorted YYYY-MM-DD names of the days that have an exam."""
    return sorted({entry.date.isoformat() for entry in timetable})


def first_row(sheet):
    return [cell.value for cell in sheet[1]]


def bold_row_texts(sheet):
    """Text of every bold row below the header (session/course heading rows)."""
    texts = []
    for row in sheet.iter_rows(min_row=2):
        if any(cell.value is not None and cell.font and cell.font.bold for cell in row):
            texts.append(" ".join(str(c.value) for c in row if c.value is not None))
    return texts


# ---------------------------------------------------------------------------
# timetable.xlsx & timetable.csv
# ---------------------------------------------------------------------------

def test_timetable_sheet_order_and_names(plans):
    timetable = plans[0].plan
    workbook = open_workbook(timetable_xlsx(timetable, []))
    assert workbook.sheetnames == day_names(timetable)
    assert all(DATE_NAME.match(name) for name in workbook.sheetnames)


def test_timetable_header_and_freeze_and_widths(plans):
    workbook = open_workbook(timetable_xlsx(plans[0].plan, []))
    for sheet in workbook.worksheets:
        assert first_row(sheet)[:5] == ["Session", "Start", "End", "Course", "Students"]
        assert sheet.freeze_panes is not None
        assert sheet.freeze_panes.endswith("2")  # header row 1 frozen
        for letter in "ABCDE":
            assert sheet.column_dimensions[letter].width, letter + " width not set"


def test_timetable_rows_grouped_by_session_with_bold_heading(plans):
    timetable = plans[0].plan
    workbook = open_workbook(timetable_xlsx(timetable, []))
    for day in day_names(timetable):
        sheet = workbook[day]
        headings = bold_row_texts(sheet)
        assert headings, day
        assert all(SESSION_HEADING.match(h) for h in headings), headings
        text = " ".join(str(v) for v in all_cell_values_of(sheet))
        for entry in timetable:
            if entry.date.isoformat() == day:
                assert entry.course_code in text


def all_cell_values_of(sheet):
    return [c.value for row in sheet.iter_rows() for c in row if c.value is not None]


def test_timetable_student_counts_present(plans):
    timetable = plans[0].plan
    workbook = open_workbook(timetable_xlsx(timetable, []))
    for entry in timetable:
        values = all_cell_values_of(workbook[entry.date.isoformat()])
        assert entry.student_count in values or str(entry.student_count) in values


def test_timetable_excludes_skipped_from_files(plans):
    timetable = [e for e in plans[0].plan if e.course_code != "C4"]
    workbook = open_workbook(timetable_xlsx(timetable, ["C4"]))
    all_text = " ".join(str(v) for v in all_cell_values(workbook))
    assert "C4" not in all_text
    csv_text = timetable_csv(timetable).decode("utf-8")
    assert "C4" not in csv_text


def test_timetable_no_accessibility_flag(plans):
    workbook = open_workbook(timetable_xlsx(plans[0].plan, []))
    check_no_flags(workbook)


def check_no_flags(workbook):
    """No accessibility wording and no True/False values anywhere (SPEC)."""
    for value in all_cell_values(workbook):
        assert not isinstance(value, bool), "boolean flag cell"
        text = str(value).lower()
        assert text not in ("true", "false")
        for word in FORBIDDEN_WORDS:
            assert word not in text, word + " found in " + repr(value)


# ---------------------------------------------------------------------------
# seating.xlsx
# ---------------------------------------------------------------------------

def test_seating_sheet_order_and_header(plans):
    timetable, seating = plans[0].plan, plans[1].plan
    workbook = open_workbook(seating_xlsx(timetable, seating))
    assert workbook.sheetnames[0] == "Summary"
    assert workbook.sheetnames[1:] == day_names(timetable)
    for sheet in workbook.worksheets[1:]:
        assert first_row(sheet)[:6] == ["Session", "Room", "Row", "Seat", "Roll No", "Name"]
        assert sheet.freeze_panes is not None and sheet.freeze_panes.endswith("2")
        for letter in "ABCDEF":
            assert sheet.column_dimensions[letter].width, letter


def test_seating_every_student_appears_once_per_exam(plans):
    timetable, seating = plans[0].plan, plans[1].plan
    workbook = open_workbook(seating_xlsx(timetable, seating))
    for day in day_names(timetable):
        sheet = workbook[day]
        header = first_row(sheet)
        roll_col = header.index("Roll No")
        name_col = header.index("Name")
        written = []
        for row in sheet.iter_rows(min_row=2):
            if row[roll_col].value not in (None, ""):
                written.append((str(row[roll_col].value), row[name_col].value))
        expected = [(s.roll_no, s.name) for s in seating if s.date.isoformat() == day]
        assert sorted(written) == sorted(expected)


def test_seating_course_headings_are_bold(plans):
    timetable, seating = plans[0].plan, plans[1].plan
    workbook = open_workbook(seating_xlsx(timetable, seating))
    for day in day_names(timetable):
        headings = bold_row_texts(workbook[day])
        for code in {s.course_code for s in seating if s.date.isoformat() == day}:
            assert any(code in h for h in headings), code


def test_seating_roll_numbers_stay_text(plans):
    timetable, seating = plans[0].plan, plans[1].plan
    assert any(s.roll_no == "007" for s in seating)
    workbook = open_workbook(seating_xlsx(timetable, seating))
    found = []
    for sheet in workbook.worksheets[1:]:
        roll_col = first_row(sheet).index("Roll No")
        for row in sheet.iter_rows(min_row=2):
            value = row[roll_col].value
            if value not in (None, ""):
                assert isinstance(value, str), value
                found.append(value)
    assert "007" in found and "001" in found


def test_seating_no_accessibility_flag(plans):
    workbook = open_workbook(seating_xlsx(plans[0].plan, plans[1].plan))
    check_no_flags(workbook)


def test_seating_skipped_exam_not_required(plans):
    """A timetable without an exam still exports (D15): only seated exams appear."""
    timetable, seating = plans[0].plan, plans[1].plan
    kept = [e for e in timetable if e.course_code != "C5"]
    seats = [s for s in seating if s.course_code != "C5"]
    workbook = open_workbook(seating_xlsx(kept, seats))
    assert workbook.sheetnames[0] == "Summary"
    assert workbook.sheetnames[1:] == day_names(kept)


# ---------------------------------------------------------------------------
# run_report.txt
# ---------------------------------------------------------------------------

def test_run_report_contents(plans):
    result = plans[0]
    text = run_report_txt(result, "Timetable Scheduler", 3, 2)
    assert isinstance(text, str)
    lowered = text.lower()
    assert "timetable scheduler" in lowered
    assert result.method.lower() in lowered or "forward checking" in lowered
    assert result.outcome in lowered
    assert "duration" in lowered or "time" in lowered
    assert re.search(r"clash\w*\D*3", lowered)
    assert "verif" in lowered
    assert "no violations" in lowered or "0 violations" in lowered or "passed" in lowered \
        or "verified" in lowered


def test_run_report_seating_tool(plans):
    text = run_report_txt(plans[1], "Seating Arrangement", 0, 0)
    assert "Seating Arrangement" in text
    assert "verified" in text.lower()


def test_run_report_includes_clashes_fixed_and_skipped(plans):
    text = run_report_txt(plans[0], "Timetable Scheduler", 5, 3, skipped=["C4", "C5"])
    lowered = text.lower()
    assert re.search(r"clashes fixed\D*3", lowered)
    assert "skipped" in lowered and "C4" in text and "C5" in text


def failed_results():
    """Real solver results for search_limit and proven_infeasible (not hand-made)."""
    from conftest import build_inputs, build_settings
    from core.scheduler_backtracking import solve_plain
    inputs, settings = build_inputs(), build_settings()
    limit = solve_plain(inputs, settings, time_limit_seconds=0)
    settings.dates = settings.dates[:1]
    infeasible = solve_plain(inputs, settings, time_limit_seconds=20)
    return {"search_limit": limit, "proven_infeasible": infeasible}


@pytest.mark.parametrize("outcome", ["search_limit", "proven_infeasible"])
def test_run_report_failed_run_says_reason_not_passed(outcome):
    result = failed_results()[outcome]
    assert result.outcome == outcome
    text = run_report_txt(result, "Timetable Scheduler", 0, 0)
    assert "Reason" in text
    assert "passed" not in text.lower()


def test_seating_xlsx_formula_injection_stored_as_string():
    from datetime import date, time
    from core.models import SeatAssignment, TimetableEntry

    day = date(2026, 1, 12)
    start = time(9, 0)
    timetable = [TimetableEntry("=C1", day, 0, start, time(11, 0), 4)]
    seating = [
        SeatAssignment(day, start, "=C1", "+B1", "-R1", 1, 1, "=001", "=CMD()"),
        SeatAssignment(day, start, "=C1", "+B1", "-R1", 1, 2, "+002", "+SUM(1,2)"),
        SeatAssignment(day, start, "=C1", "+B1", "-R1", 1, 3, "-003", "-1+1"),
        SeatAssignment(day, start, "=C1", "+B1", "-R1", 1, 4, "@004", "@RISK"),
    ]
    wb = load_workbook(io.BytesIO(seating_xlsx(timetable, seating)))
    sheet = wb[day.isoformat()]
    found_names = {}
    found_rolls = {}
    for row in sheet.iter_rows(min_row=2):
        roll_cell = row[4]
        name_cell = row[5]
        if isinstance(name_cell.value, str) and name_cell.value.startswith(("=", "+", "-", "@")):
            found_names[name_cell.value] = (name_cell.data_type, name_cell.number_format)
        if isinstance(roll_cell.value, str) and roll_cell.value.startswith(("=", "+", "-", "@")):
            found_rolls[roll_cell.value] = (roll_cell.data_type, roll_cell.number_format)
    assert found_names == {
        "=CMD()": ("s", "@"),
        "+SUM(1,2)": ("s", "@"),
        "-1+1": ("s", "@"),
        "@RISK": ("s", "@"),
    }
    assert found_rolls == {
        "=001": ("s", "@"),
        "+002": ("s", "@"),
        "-003": ("s", "@"),
        "@004": ("s", "@"),
    }

    summary = wb["Summary"]
    summary_tricky = {}
    for row in summary.iter_rows():
        for cell in row:
            if isinstance(cell.value, str) and cell.value in ("+B1--R1", "=C1"):
                summary_tricky[cell.value] = (cell.data_type, cell.number_format)
    assert summary_tricky == {
        "+B1--R1": ("s", "@"),
        "=C1": ("s", "@"),
    }


def test_timetable_pdf_builds_valid_multipage_pdf(plans):
    from datetime import date, time, timedelta
    from core.models import TimetableEntry
    from core.pdf_export import timetable_pdf

    timetable = plans[0].plan
    pdf_bytes = timetable_pdf(
        timetable,
        skipped=[],
        method="MRV + forward checking",
        duration_seconds=0.42,
    )
    assert isinstance(pdf_bytes, bytes)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 5000
    assert b"/Type /Page" in pdf_bytes

    # Empty timetable still produces a valid PDF
    empty_pdf = timetable_pdf([])
    assert empty_pdf.startswith(b"%PDF-")

    # >7 dates wraps cleanly into multiple calendar grid pages
    many = [
        TimetableEntry(
            f"C{i+1:02d}",
            date(2027, 1, 11) + timedelta(days=i),
            0,
            time(9, 0),
            time(11, 0),
            20,
            pinned=(i == 0),
        )
        for i in range(9)
    ]
    many_pdf = timetable_pdf(many)
    assert many_pdf.startswith(b"%PDF-")


def test_seating_pdf_builds_valid_multipage_pdf(plans):
    from core.pdf_export import seating_pdf

    timetable, seating, inputs = plans[0].plan, plans[1].plan, plans[2]
    pdf_bytes = seating_pdf(
        timetable,
        seating,
        inputs,
        method="MRV + forward checking",
        duration_seconds=0.15,
    )
    assert isinstance(pdf_bytes, bytes)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 5000
    assert b"/Type /Page" in pdf_bytes

    # Empty seating still produces a valid PDF
    empty_pdf = seating_pdf(timetable, [], inputs)
    assert empty_pdf.startswith(b"%PDF-")


def test_seating_summary_includes_room_schedule_table(plans):
    from core.models import format_time

    timetable, seating = plans[0].plan, plans[1].plan
    wb = open_workbook(seating_xlsx(timetable, seating))
    check_no_flags(wb)
    assert wb.sheetnames[0] == "Summary"
    assert wb.sheetnames[1:] == day_names(timetable)

    summary = wb["Summary"]
    for letter in "ABCDEFG":
        assert summary.column_dimensions[letter].width, letter + " width not set"

    rows = [
        [cell.value for cell in row[:7]]
        for row in summary.iter_rows()
    ]
    assert any(r[0] == "Room Schedule" for r in rows)

    expected_header = ["Date", "Start", "End", "Room", "Course", "Students seated", "Rows used"]
    hdr_indices = [idx for idx, r in enumerate(rows) if r == expected_header]
    assert len(hdr_indices) == 1
    hdr_idx = hdr_indices[0]

    end_by_exam = {(e.date, e.start, e.course_code): format_time(e.end) for e in timetable}
    expected_blocks = {}
    for s in seating:
        key = (s.date.isoformat(), format_time(s.start), f"{s.building_id}-{s.room_id}", s.course_code)
        expected_blocks.setdefault(key, []).append(s)

    found_blocks = {}
    for r in rows[hdr_idx + 1 :]:
        if r[0] is not None and r[1] is not None and DATE_NAME.match(str(r[0])):
            key = (str(r[0]), str(r[1]), str(r[3]), str(r[4]))
            found_blocks[key] = (str(r[2]), int(r[5]), str(r[6]))

    assert set(found_blocks) == set(expected_blocks)
    for key, seats in expected_blocks.items():
        day_s, start_s, _room_s, course = key
        sample = seats[0]
        expected_end = end_by_exam[(sample.date, sample.start, course)]
        expected_rows = ", ".join(str(r) for r in sorted({s.row for s in seats}))
        assert found_blocks[key] == (expected_end, len(seats), expected_rows)


def test_timetable_schedule_xlsx_single_sheet_day_broken(plans):
    from datetime import date, time
    from core.excel_export import timetable_schedule_xlsx
    from core.models import TimetableEntry

    timetable = plans[0].plan
    wb = load_workbook(io.BytesIO(timetable_schedule_xlsx(timetable, skipped=[])))
    check_no_flags(wb)
    assert wb.sheetnames == ["Schedule"]
    sheet = wb["Schedule"]
    assert sheet.freeze_panes == "A4"
    for letter in "ABCDEF":
        assert sheet.column_dimensions[letter].width, letter + " width not set"

    expected_headers = [
        "Date", "Session", "Start", "End", "Course", "Section",
        "Teacher", "Students", "Building", "Floor", "Room(s)",
    ]
    header_rows = [
        [cell.value for cell in row[:11]]
        for row in sheet.iter_rows(min_row=4)
        if [cell.value for cell in row[:11]] == expected_headers
    ]
    assert len(header_rows) == len(day_names(timetable))
    assert sheet.max_column == 11

    text = " ".join(str(v) for v in all_cell_values_of(sheet))
    for entry in timetable:
        assert entry.date.isoformat() in text
        assert entry.course_code in text
    assert "Moved by you" not in text

    # Formula-injection prefixes in course_code are still stored safely as text (column index 4)
    tricky = [TimetableEntry("=CMD()", date(2027, 1, 11), 0, time(9, 0), time(11, 0), 10, pinned=True)]
    wb2 = load_workbook(io.BytesIO(timetable_schedule_xlsx(tricky)))
    s2 = wb2["Schedule"]
    found = [
        (row[4].value, row[4].data_type, row[4].number_format)
        for row in s2.iter_rows(min_row=4)
        if row[4].value == "=CMD()"
    ]
    assert found == [("=CMD()", "s", "@")]


def test_timetable_schedule_xlsx_reupload_roundtrip(plans):
    from core.excel_export import timetable_schedule_xlsx
    from core.validate_input import validate_timetable_upload

    timetable = plans[0].plan
    data = timetable_schedule_xlsx(timetable, skipped=[])
    parsed, errors = validate_timetable_upload(io.BytesIO(data), "timetable_schedule.xlsx", None)
    assert errors == []
    assert parsed is not None
    expected = {(e.course_code, e.date, e.start, e.end) for e in timetable}
    got = {(e.course_code, e.date, e.start, e.end) for e in parsed}
    assert got == expected


def test_pdf_reports_visual_only_and_omit_method_and_solve_time(plans, monkeypatch):
    from matplotlib.axes import Axes
    from core.pdf_export import seating_pdf, timetable_pdf

    orig_text = Axes.text

    def capture_texts(fn):
        recorded: list[str] = []

        def spy_text(self, x, y, s, *args, **kwargs):
            recorded.append(str(s))
            return orig_text(self, x, y, s, *args, **kwargs)

        monkeypatch.setattr(Axes, "text", spy_text)
        pdf_bytes = fn()
        return pdf_bytes, "\n".join(recorded)

    tt, seats, inputs = plans[0].plan, plans[1].plan, plans[2]
    tt_pdf, tt_text = capture_texts(
        lambda: timetable_pdf(tt, method="MRV + forward checking", duration_seconds=1.23)
    )
    se_pdf, se_text = capture_texts(
        lambda: seating_pdf(tt, seats, inputs, method="MRV + forward checking", duration_seconds=1.23)
    )
    assert tt_pdf.startswith(b"%PDF-")
    assert se_pdf.startswith(b"%PDF-")

    # Timetable PDF: Calendar Grid visuals only (no Daily Schedule Breakdown, no Edited manually)
    assert "Calendar grid" in tt_text
    assert "Exam days" in tt_text
    assert "Exams scheduled" in tt_text
    assert "Total exam seats" in tt_text
    assert "Daily Schedule Breakdown" not in tt_text
    assert "Edited manually" not in tt_text
    assert "Moved by you" not in tt_text

    # Seating PDF: Room Seat Map visuals only (no repeated subtitle/Building/Floor/Room in info strip)
    assert "FRONT OF ROOM" in se_text
    assert "Building " in se_text
    assert "Floor " in se_text
    assert "Room " in se_text
    assert "Date:" in se_text
    assert "Session:" in se_text
    assert "Occupancy:" in se_text
    assert "Courses:" in se_text
    assert "Room Seat Map ·" not in se_text
    assert "Verified plan" not in se_text
    assert "Building:" not in se_text
    assert "Floor:" not in se_text
    assert "Room:" not in se_text
    assert "Room Schedule" not in se_text
    assert "Daily Student Seats Roster" not in se_text
    assert "Student seats" not in se_text
    for word in FORBIDDEN_WORDS:
        assert word not in se_text.lower()

    # Neither PDF shows Method / Solve time
    for joined in (tt_text, se_text):
        assert "Method:" not in joined
        assert "Solve time:" not in joined
        assert "Backtracking" not in joined


def test_seating_pdf_ordered_by_building_floor_room_and_headers(monkeypatch):
    from datetime import date, time
    from matplotlib.axes import Axes
    from core.models import Building, Course, ExamInputs, Room, SeatAssignment, Student, TimetableEntry
    from core.pdf_export import seating_pdf

    day = date(2027, 1, 11)
    start, end = time(9, 0), time(11, 0)
    buildings = [
        Building("B2", "South Hall", 2, True, True),
        Building("B1", "North Hall", 3, True, True),
    ]
    rooms = [
        Room("B2", "R001", 0, 2, 2),
        Room("B1", "R201", 2, 2, 2),
        Room("B1", "R002", 0, 2, 2),
        Room("B1", "R001", 0, 2, 2),
        Room("B1", "R101", 1, 2, 2),
    ]
    students = [Student(f"00{i}", f"Student {i}", False) for i in range(1, 6)]
    inputs = ExamInputs(
        buildings=buildings,
        rooms=rooms,
        blocked=[],
        courses=[Course("C1", 120)],
        students=students,
        attendance={"C1": [s.roll_no for s in students]},
    )
    timetable = [TimetableEntry("C1", day, 0, start, end, len(students))]
    # Deliberately unsorted seat assignments across buildings and floors
    seating = [
        SeatAssignment(day, start, "C1", "B2", "R001", 1, 1, "005", "Student 5"),
        SeatAssignment(day, start, "C1", "B1", "R201", 1, 1, "004", "Student 4"),
        SeatAssignment(day, start, "C1", "B1", "R002", 1, 1, "002", "Student 2"),
        SeatAssignment(day, start, "C1", "B1", "R101", 1, 1, "003", "Student 3"),
        SeatAssignment(day, start, "C1", "B1", "R001", 1, 1, "001", "Student 1"),
    ]

    recorded: list[str] = []
    orig_text = Axes.text

    def spy_text(self, x, y, s, *args, **kwargs):
        recorded.append(str(s))
        return orig_text(self, x, y, s, *args, **kwargs)

    monkeypatch.setattr(Axes, "text", spy_text)

    pdf_bytes = seating_pdf(
        timetable, seating, inputs, method="MRV + forward checking", duration_seconds=0.55
    )
    assert pdf_bytes.startswith(b"%PDF-")

    titles = [t for t in recorded if t.startswith("Building ") and " · Page " not in t]
    assert titles == [
        "Building B1 (North Hall) · Floor 0 · Room R001",
        "Building B1 (North Hall) · Floor 0 · Room R002",
        "Building B1 (North Hall) · Floor 1 · Room R101",
        "Building B1 (North Hall) · Floor 2 · Room R201",
        "Building B2 (South Hall) · Floor 0 · Room R001",
    ]

    footers = [t for t in recorded if t.startswith("Building ") and " · Page " in t]
    assert footers == [
        "Building B1 · Floor 0 · Room R001 · Page 1",
        "Building B1 · Floor 0 · Room R002 · Page 2",
        "Building B1 · Floor 1 · Room R101 · Page 3",
        "Building B1 · Floor 2 · Room R201 · Page 4",
        "Building B2 · Floor 0 · Room R001 · Page 5",
    ]

    info_strips = [t for t in recorded if t.startswith("Date: 2027-01-11 · Session: 09:00–11:00")]
    assert len(info_strips) == 5
    for strip in info_strips:
        assert strip == "Date: 2027-01-11 · Session: 09:00–11:00 · Occupancy: 1 / 4 · Courses: C1"
        assert "Building:" not in strip
        assert "Floor:" not in strip
        assert "Room:" not in strip

    joined = "\n".join(recorded)
    assert "Room Seat Map ·" not in joined
    assert "Verified plan" not in joined
    assert "Method:" not in joined
    assert "Solve time:" not in joined
    assert "Room Schedule" not in joined
    assert "Daily Student Seats Roster" not in joined
    for word in FORBIDDEN_WORDS:
        assert word not in joined.lower()


def test_seating_detailed_xlsx_summary_and_hierarchy(plans):
    from cloud import jobs
    from core.excel_export import seating_detailed_xlsx

    assert jobs.export_seating_detailed_xlsx is seating_detailed_xlsx

    timetable, seating, inputs = plans[0].plan, plans[1].plan, plans[2]
    wb = open_workbook(seating_detailed_xlsx(timetable, seating, inputs))
    check_no_flags(wb)
    assert wb.sheetnames[0] == "Seating Plan"
    assert wb.active.title == "Seating Plan"
    assert wb.sheetnames[1:-1] == day_names(timetable)
    assert wb.sheetnames[-1] == "Summary"

    expected_detail_header = [
        "Start", "End", "Course", "Section", "Teacher", "Room", "Row", "Seat", "Roll No", "Name",
    ]
    b_names = {b.building_id: b.name for b in inputs.buildings}

    # Sheet 1 ('Seating Plan'): immediately displays student names & 10 columns across all dates
    plan_sheet = wb["Seating Plan"]
    assert plan_sheet.freeze_panes == "A2"
    for letter in "ABCDEFGHIJ":
        assert plan_sheet.column_dimensions[letter].width, letter + " width not set"
    plan_rows = [[cell.value for cell in row[:10]] for row in plan_sheet.iter_rows()]
    assert expected_detail_header in plan_rows
    plan_text = " ".join(str(v) for v in all_cell_values_of(plan_sheet))
    for day in day_names(timetable):
        assert day in plan_text
    for b_id in {s.building_id for s in seating}:
        assert f"Building {b_id} — {b_names[b_id]}" in plan_text
    plan_written = []
    for row in plan_sheet.iter_rows(min_row=2):
        vals = [c.value for c in row[:10]]
        if vals == expected_detail_header or vals[8] in (None, ""):
            continue
        roll_cell = row[8]
        assert isinstance(roll_cell.value, str)
        assert roll_cell.data_type == "s"
        assert roll_cell.number_format == "@"
        plan_written.append((roll_cell.value, str(vals[9])))
    assert sorted(plan_written) == sorted((s.roll_no, s.name) for s in seating)

    # Sheets 2..N: per-day YYYY-MM-DD tabs
    found_rolls = []
    for day in day_names(timetable):
        sheet = wb[day]
        assert sheet.freeze_panes == "A2"
        for letter in "ABCDEFGHIJ":
            assert sheet.column_dimensions[letter].width, letter + " width not set"
        rows_vals = [[cell.value for cell in row[:10]] for row in sheet.iter_rows()]
        assert expected_detail_header in rows_vals

        day_seats = [s for s in seating if s.date.isoformat() == day]
        sheet_text = " ".join(str(v) for v in all_cell_values_of(sheet))
        for b_id in {s.building_id for s in day_seats}:
            assert f"Building {b_id} — {b_names[b_id]}" in sheet_text
        for b_id, r_id in {(s.building_id, s.room_id) for s in day_seats}:
            assert f"Room {b_id}-{r_id}" in sheet_text
            assert "Floor " in sheet_text

        written = []
        for row in sheet.iter_rows(min_row=2):
            vals = [c.value for c in row[:10]]
            if vals == expected_detail_header or vals[8] in (None, ""):
                continue
            roll_cell = row[8]
            assert isinstance(roll_cell.value, str)
            assert roll_cell.data_type == "s"
            assert roll_cell.number_format == "@"
            found_rolls.append(roll_cell.value)
            written.append((roll_cell.value, str(vals[9])))
        expected = [(s.roll_no, s.name) for s in day_seats]
        assert sorted(written) == sorted(expected)

    assert "007" in found_rolls and "001" in found_rolls

    # Last Sheet ('Summary'): Overview KPIs, Daily Totals, and Room Schedule
    summary = wb["Summary"]
    for letter in "ABCDEFGHIJK":
        assert summary.column_dimensions[letter].width, letter + " width not set"
    summary_text = " ".join(str(v) for v in all_cell_values_of(summary))
    assert "Smart Exam Planner — Detailed Seating Plan" in summary_text
    for kpi in ("Sessions", "Buildings", "Rooms used", "Exam days", "Distinct students", "Total seatings"):
        assert kpi in summary_text

    expected_rs_header = [
        "Date",
        "Building",
        "Floor",
        "Room",
        "Start",
        "End",
        "Course",
        "Section",
        "Teacher",
        "Students seated",
        "Rows used",
    ]
    summary_rows = [[cell.value for cell in row[:11]] for row in summary.iter_rows()]
    assert expected_rs_header in summary_rows

    # Also works cleanly when inputs=None (omits Floor label from sub-banners)
    wb_no_inputs = open_workbook(seating_detailed_xlsx(timetable, seating, None))
    check_no_flags(wb_no_inputs)
    assert wb_no_inputs.sheetnames[0] == "Seating Plan"
    assert wb_no_inputs.sheetnames[-1] == "Summary"
    assert "Floor " not in " ".join(str(v) for v in all_cell_values_of(wb_no_inputs["Seating Plan"]))
    for day in day_names(timetable):
        sheet_text = " ".join(str(v) for v in all_cell_values_of(wb_no_inputs[day]))
        assert "Floor " not in sheet_text


def test_seating_detailed_xlsx_sorting_and_formula_injection():
    from datetime import date, time
    from core.excel_export import seating_detailed_xlsx
    from core.models import Building, Course, ExamInputs, Room, SeatAssignment, Student, TimetableEntry

    day = date(2026, 1, 12)
    start, end = time(9, 0), time(11, 0)
    buildings = [
        Building("B2", "Annex", 1, True, True),
        Building("B1", "Main Block", 2, True, True),
    ]
    rooms = [
        Room("B2", "R1", 0, 2, 2),
        Room("B1", "R2", 1, 2, 2),
        Room("B1", "R1", 0, 2, 2),
    ]
    students = [
        Student("=001", "=CMD()", False),
        Student("+002", "+SUM(1,2)", False),
        Student("-003", "-1+1", False),
        Student("@004", "@RISK", False),
    ]
    inputs = ExamInputs(
        buildings=buildings,
        rooms=rooms,
        blocked=[],
        courses=[Course("=C1", 120)],
        students=students,
        attendance={"=C1": [s.roll_no for s in students]},
    )
    timetable = [TimetableEntry("=C1", day, 0, start, end, 4)]
    seating = [
        SeatAssignment(day, start, "=C1", "B2", "R1", 1, 1, "@004", "@RISK"),
        SeatAssignment(day, start, "=C1", "B1", "R2", 1, 1, "-003", "-1+1"),
        SeatAssignment(day, start, "=C1", "B1", "R1", 1, 2, "+002", "+SUM(1,2)"),
        SeatAssignment(day, start, "=C1", "B1", "R1", 1, 1, "=001", "=CMD()"),
    ]

    wb = open_workbook(seating_detailed_xlsx(timetable, seating, inputs))
    check_no_flags(wb)
    assert wb.sheetnames == ["Seating Plan", day.isoformat(), "Summary"]

    # Verify Building -> Floor -> Room order and formula-injection safety on both Seating Plan and per-day sheet
    for sheet_name in ("Seating Plan", day.isoformat()):
        sheet = wb[sheet_name]
        banners = [
            str(row[0].value)
            for row in sheet.iter_rows(min_row=2)
            if row[0].value is not None
            and (str(row[0].value).startswith("Building ") or str(row[0].value).startswith("Floor "))
        ]
        assert banners == [
            "Building B1 — Main Block",
            "Floor 0 · Room B1-R1 — 2 student(s) (=C1)",
            "Floor 1 · Room B1-R2 — 1 student(s) (=C1)",
            "Building B2 — Annex",
            "Floor 0 · Room B2-R1 — 1 student(s) (=C1)",
        ]

        found_names = {}
        found_rolls = {}
        found_courses = set()
        for row in sheet.iter_rows(min_row=2):
            c_cell, r_cell, n_cell = row[2], row[8], row[9]
            if c_cell.value == "=C1":
                found_courses.add((c_cell.data_type, c_cell.number_format))
            if isinstance(r_cell.value, str) and r_cell.value.startswith(("=", "+", "-", "@")):
                found_rolls[r_cell.value] = (r_cell.data_type, r_cell.number_format)
            if isinstance(n_cell.value, str) and n_cell.value.startswith(("=", "+", "-", "@")):
                found_names[n_cell.value] = (n_cell.data_type, n_cell.number_format)

        assert found_courses == {("s", "@")}
        assert found_rolls == {
            "=001": ("s", "@"),
            "+002": ("s", "@"),
            "-003": ("s", "@"),
            "@004": ("s", "@"),
        }
        assert found_names == {
            "=CMD()": ("s", "@"),
            "+SUM(1,2)": ("s", "@"),
            "-1+1": ("s", "@"),
            "@RISK": ("s", "@"),
        }

    # Verify Summary Room Schedule ordering and formula-injection safety on Course (=C1)
    summary = wb["Summary"]
    rs_rooms = []
    for row in summary.iter_rows():
        if row[0].value == day.isoformat() and row[3].value is not None:
            rs_rooms.append((str(row[1].value), row[2].value, str(row[3].value)))
            assert row[6].value == "=C1"
            assert row[6].data_type == "s"
            assert row[6].number_format == "@"
    assert rs_rooms == [
        ("B1 — Main Block", 0, "B1-R1"),
        ("B1 — Main Block", 1, "B1-R2"),
        ("B2 — Annex", 0, "B2-R1"),
    ]


# ---------------------------------------------------------------------------
# New tests: blank spacer rows, Room Schedule Excel, Section/Teacher, Venue
# ---------------------------------------------------------------------------

def _is_blank_row(row_cells):
    return all(c.value is None for c in row_cells)


def test_excel_spacer_rows_after_every_table_block(plans):
    from core.excel_export import (
        seating_detailed_xlsx,
        seating_room_schedule_xlsx,
        timetable_schedule_xlsx,
    )

    timetable, seating, inputs = plans[0].plan, plans[1].plan, plans[2]

    # 1. timetable_schedule_xlsx: blank row before every day banner (except first day has spacer after subtitle)
    wb_tt = open_workbook(timetable_schedule_xlsx(timetable, inputs=inputs))
    s_tt = wb_tt["Schedule"]
    assert _is_blank_row(list(s_tt.iter_rows(min_row=3, max_row=3))[0])
    banner_rows = [
        r_idx for r_idx in range(4, s_tt.max_row + 1)
        if s_tt.cell(r_idx, 1).value and "exam(s)" in str(s_tt.cell(r_idx, 1).value)
    ]
    assert len(banner_rows) == len(day_names(timetable))
    for r_idx in banner_rows:
        assert _is_blank_row(list(s_tt.iter_rows(min_row=r_idx - 1, max_row=r_idx - 1))[0])

    # 2. seating_detailed_xlsx: blank row before every Date banner (after row 1) and before every Building banner after a room table
    wb_sd = open_workbook(seating_detailed_xlsx(timetable, seating, inputs))
    plan_s = wb_sd["Seating Plan"]
    assert _is_blank_row(list(plan_s.iter_rows(min_row=2, max_row=2))[0])
    for r_idx in range(4, plan_s.max_row + 1):
        val = str(plan_s.cell(r_idx, 1).value or "")
        if "student seatings" in val and DATE_NAME.match(val[:10]):
            assert _is_blank_row(list(plan_s.iter_rows(min_row=r_idx - 1, max_row=r_idx - 1))[0])
        elif val.startswith("Floor ") and "· Room " in val:
            prev_val = str(plan_s.cell(r_idx - 1, 1).value or "")
            assert prev_val.startswith("Building ") or prev_val == "", f"Missing spacer before {val}"

    # 3. seating_room_schedule_xlsx: blank row after subtitle and before every day banner
    wb_rs = open_workbook(seating_room_schedule_xlsx(timetable, seating, inputs))
    s_rs = wb_rs["Room Schedule"]
    assert _is_blank_row(list(s_rs.iter_rows(min_row=3, max_row=3))[0])
    rs_banners = [
        r_idx for r_idx in range(4, s_rs.max_row + 1)
        if s_rs.cell(r_idx, 1).value and "room block(s)" in str(s_rs.cell(r_idx, 1).value)
    ]
    assert len(rs_banners) == len(day_names(timetable))
    for r_idx in rs_banners:
        assert _is_blank_row(list(s_rs.iter_rows(min_row=r_idx - 1, max_row=r_idx - 1))[0])


def test_seating_room_schedule_xlsx_columns_safety_and_sorting():
    from datetime import date, time
    from core.excel_export import seating_room_schedule_xlsx
    from core.models import Building, Course, ExamInputs, Room, SeatAssignment, Student, TimetableEntry

    day = date(2027, 1, 11)
    courses = [Course("C101", 90, section="BSCS-A", teacher_name="=Dr. Evil")]
    inputs = ExamInputs(
        buildings=[Building("B1", "Main Block", 2, True, True)],
        rooms=[Room("B1", "R102", 1, 3, 3), Room("B1", "R001", 0, 3, 3)],
        blocked=[],
        courses=courses,
        students=[Student("001", "Alice", False), Student("002", "Bob", False)],
        attendance={"C101": ["001", "002"]},
    )
    timetable = [TimetableEntry("C101", day, 0, time(9, 0), time(10, 30), 2, section="BSCS-A", teacher_name="=Dr. Evil")]
    seating = [
        SeatAssignment(day, time(9, 0), "C101", "B1", "R102", 1, 1, "002", "Bob"),
        SeatAssignment(day, time(9, 0), "C101", "B1", "R001", 2, 1, "001", "Alice"),
    ]

    wb = open_workbook(seating_room_schedule_xlsx(timetable, seating, inputs))
    check_no_flags(wb)
    assert wb.sheetnames == ["Room Schedule"]
    sheet = wb["Room Schedule"]
    expected_hdr = [
        "Start", "End", "Building", "Floor", "Room", "Course", "Section", "Teacher", "Seated", "Rows used",
    ]
    rows = [[cell.value for cell in row[:10]] for row in sheet.iter_rows()]
    assert expected_hdr in rows

    hdr_idx = rows.index(expected_hdr)
    first_data = rows[hdr_idx + 1]
    second_data = rows[hdr_idx + 2]
    assert first_data[:9] == ["09:00", "10:30", "B1 — Main Block", 0, "R001", "C101", "BSCS-A", "=Dr. Evil", 1]
    assert second_data[:9] == ["09:00", "10:30", "B1 — Main Block", 1, "R102", "C101", "BSCS-A", "=Dr. Evil", 1]
    # Formula-prefix safety on Teacher cell
    teacher_cell = sheet.cell(row=hdr_idx + 2, column=8)
    assert teacher_cell.data_type == "s" and teacher_cell.number_format == "@"
    # Genuine blank spacer row right after the day table
    assert _is_blank_row(list(sheet.iter_rows(min_row=hdr_idx + 4, max_row=hdr_idx + 4))[0])


def test_timetable_venue_allocations_and_pdf_visibility_rules(monkeypatch):
    from matplotlib.axes import Axes
    from cloud import jobs
    from core.excel_export import timetable_schedule_xlsx
    from core.generator import load_sample_data
    from core.pdf_export import seating_pdf, timetable_pdf
    from core.scheduler_backtracking import solve_mrv_fc as solve_tt
    from core.seating_backtracking import solve_mrv_fc as solve_se
    from core.validate_input import validate_timetable_upload

    inputs, settings = load_sample_data()
    settings.gap = 0
    settings.col_gap = 1
    tt_res = solve_tt(inputs, settings, time_limit_seconds=10)
    assert tt_res.outcome == "verified"

    allocs = jobs.compute_timetable_room_allocations(inputs, settings, tt_res.plan)
    assert allocs["verified"] is True
    assert allocs["rooms_used"] >= 1
    assert set(allocs["by_course"]) == {c.course_code for c in inputs.courses}
    sample_course = inputs.courses[0]
    info = allocs["by_course"][sample_course.course_code]
    assert info["section"] == sample_course.section == "BSCS-A"
    assert info["teacher_name"] == sample_course.teacher_name == "Dr. Nadia Khan"
    assert info["building_display"] and info["room_display"] and info["venue_short"]

    # Excel includes both Section & Teacher plus Building, Floor, Room(s) and round-trips cleanly
    xlsx_bytes = timetable_schedule_xlsx(tt_res.plan, inputs=inputs, allocations=allocs)
    wb = open_workbook(xlsx_bytes)
    check_no_flags(wb)
    all_vals = " ".join(str(v) for v in all_cell_values(wb))
    assert "BSCS-A" in all_vals
    assert "Dr. Nadia Khan" in all_vals
    assert info["room_display"] in all_vals

    parsed, errors = validate_timetable_upload(io.BytesIO(xlsx_bytes), "timetable_schedule.xlsx", None)
    assert errors == [] and len(parsed) == len(tt_res.plan)
    parsed_c1 = next(e for e in parsed if e.course_code == sample_course.course_code)
    assert parsed_c1.section == "BSCS-A"
    assert parsed_c1.teacher_name == "Dr. Nadia Khan"

    # Visual PDFs MUST show Section (and Venue in Timetable PDF) and OMIT Teacher names
    orig_text = Axes.text

    def capture(fn):
        texts = []
        def spy(self, x, y, s, *args, **kwargs):
            texts.append(str(s))
            return orig_text(self, x, y, s, *args, **kwargs)
        monkeypatch.setattr(Axes, "text", spy)
        pdf_bytes = fn()
        return pdf_bytes, "\n".join(texts)

    tt_pdf_bytes, tt_text = capture(
        lambda: timetable_pdf(tt_res.plan, inputs=inputs, allocations=allocs)
    )
    assert tt_pdf_bytes.startswith(b"%PDF-")
    assert "BSCS-A" in tt_text
    assert "Rooms assigned" in tt_text
    assert info["venue_short"] in tt_text or info["building_ids"][0] in tt_text
    for c in inputs.courses:
        assert c.teacher_name not in tt_text

    se_res = solve_se(inputs, tt_res.plan, gap=0, col_gap=1, time_limit_seconds=10)
    assert se_res.outcome == "verified"
    se_pdf_bytes, se_text = capture(lambda: seating_pdf(tt_res.plan, se_res.plan, inputs))
    assert se_pdf_bytes.startswith(b"%PDF-")
    assert "BSCS-A" in se_text
    for c in inputs.courses:
        assert c.teacher_name not in se_text


def test_courses_csv_backward_compatible_and_rejects_duplicate_code():
    from core.validate_input import validate_courses_table

    # Legacy 2-column CSV still works
    legacy, errs = validate_courses_table(io.BytesIO(b"course_code,duration_minutes\nC1,90\n"))
    assert errs == [] and len(legacy) == 1
    assert legacy[0].section == "" and legacy[0].teacher_name == ""

    # New 4-column CSV preserves section & teacher_name
    modern, errs2 = validate_courses_table(
        io.BytesIO(b"course_code,duration_minutes,section,teacher_name\nC1,90,BSCS-A,Dr. Nadia Khan\n")
    )
    assert errs2 == [] and len(modern) == 1
    assert modern[0].section == "BSCS-A" and modern[0].teacher_name == "Dr. Nadia Khan"

    # Duplicate course_code is still rejected
    dup, errs3 = validate_courses_table(
        io.BytesIO(b"course_code,duration_minutes,section,teacher_name\nC1,90,A,T1\nC1,90,B,T2\n")
    )
    assert dup is None and errs3
