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


def test_timetable_schedule_xlsx_single_sheet_day_broken(plans):
    from datetime import date, time
    from core.excel_export import timetable_schedule_xlsx
    from core.models import TimetableEntry

    timetable = plans[0].plan
    wb = load_workbook(io.BytesIO(timetable_schedule_xlsx(timetable, skipped=[])))
    assert wb.sheetnames == ["Schedule"]
    sheet = wb["Schedule"]
    text = " ".join(str(v) for v in all_cell_values_of(sheet))
    for entry in timetable:
        assert entry.date.isoformat() in text
        assert entry.course_code in text
    assert "Date" in text and "Moved by you" in text

    # Formula-injection prefixes in course_code are still stored safely as text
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


def test_pdf_reports_omit_method_and_solve_time(plans, monkeypatch):
    from matplotlib.axes import Axes
    from core.pdf_export import seating_pdf, timetable_pdf

    recorded: list[str] = []
    orig_text = Axes.text

    def spy_text(self, x, y, s, *args, **kwargs):
        recorded.append(str(s))
        return orig_text(self, x, y, s, *args, **kwargs)

    monkeypatch.setattr(Axes, "text", spy_text)

    tt, seats, inputs = plans[0].plan, plans[1].plan, plans[2]
    tt_pdf = timetable_pdf(tt, method="MRV + forward checking", duration_seconds=1.23)
    se_pdf = seating_pdf(tt, seats, inputs, method="MRV + forward checking", duration_seconds=1.23)
    assert tt_pdf.startswith(b"%PDF-")
    assert se_pdf.startswith(b"%PDF-")

    joined = "\n".join(recorded)
    assert "Method:" not in joined
    assert "Solve time:" not in joined
    assert "Backtracking" not in joined
