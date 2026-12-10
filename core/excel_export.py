"""Excel and text output (SPEC: EXCEL OUTPUT, D8, D12, D15, D22).

Builds timetable.xlsx, seating.xlsx and run_report.txt as bytes / text so the UI can
offer them as downloads. No streamlit here. Accessibility information is never written.
"""

import io
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Font

from core.models import format_time

BOLD = Font(bold=True)
METHOD_NAMES = {
    "plain": "Plain backtracking",
    "mrv_fc": "Backtracking with MRV + forward checking",
    "ga": "Genetic algorithm",
}
OUTCOME_TEXT = {
    "verified": "Verified plan",
    "invalid_input": "Invalid input — no search was run",
    "proven_infeasible": "Proven infeasible — the full search found no valid plan",
    "search_limit": "Search limit reached — no verified plan found in time",
}


def human_method_name(method):
    """Plain-language solver name for the UI and run report."""
    return METHOD_NAMES.get(method, str(method))


def human_outcome(outcome):
    """Plain-language outcome text (OUTCOMES section)."""
    return OUTCOME_TEXT.get(outcome, str(outcome))


def _to_bytes(workbook):
    """Save a workbook into bytes."""
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _style_sheet(sheet, header, widths):
    """Write a bold header row, freeze it and set column widths (EXCEL OUTPUT)."""
    sheet.append(header)
    for cell in sheet[1]:
        cell.font = BOLD
    sheet.freeze_panes = "A2"
    for letter, width in zip("ABCDEFGH", widths):
        sheet.column_dimensions[letter].width = width


def _bold_row(sheet, text):
    """Append a course heading row in bold."""
    sheet.append([text])
    sheet.cell(row=sheet.max_row, column=1).font = BOLD


def _days(timetable):
    """Sorted list of dates that have an exam."""
    return sorted({entry.date for entry in timetable})


def _summary_sheet(workbook, title, lines):
    """Fill the first sheet, named Summary, with a title and label/value rows."""
    sheet = workbook.active
    sheet.title = "Summary"
    sheet.append([title])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet.append([])
    for line in lines:
        sheet.append(list(line))
    sheet.column_dimensions["A"].width = 32
    sheet.column_dimensions["B"].width = 24
    return sheet


def timetable_xlsx(timetable, skipped):
    """timetable.xlsx: Summary, then one sheet per day grouped by course (EXCEL OUTPUT)."""
    workbook = Workbook()
    days = _days(timetable)
    lines = [("Number of exams", len(timetable)), ("Exam days", len(days)), []]
    lines.append(("Date", "Exams"))
    for day in days:
        lines.append((day.isoformat(), sum(1 for e in timetable if e.date == day)))
    if skipped:
        lines.append([])
        lines.append(("Skipped exams", ", ".join(skipped)))
    _summary_sheet(workbook, "Exam timetable", lines)

    for day in days:
        sheet = workbook.create_sheet(day.isoformat())
        _style_sheet(sheet, ["Session", "Start", "End", "Course", "Students"],
                     [12, 10, 10, 16, 12])
        entries = sorted((e for e in timetable if e.date == day),
                         key=lambda e: (e.start, e.course_code))
        for entry in entries:
            _bold_row(sheet, entry.course_code)
            sheet.append([entry.session_index + 1, format_time(entry.start),
                          format_time(entry.end), entry.course_code, entry.student_count])
    return _to_bytes(workbook)


def seating_xlsx(timetable, seating):
    """seating.xlsx: Summary, then one sheet per day grouped by course (EXCEL OUTPUT)."""
    workbook = Workbook()
    days = sorted(set(_days(timetable)) | {s.date for s in seating})
    lines = [("Sessions", len({(s.date, s.start) for s in seating})),
             ("Rooms used", len({(s.building_id, s.room_id) for s in seating})),
             ("Exam days", len(days)), [], ("Date", "Students seated")]
    for day in days:
        lines.append((day.isoformat(), sum(1 for s in seating if s.date == day)))
    _summary_sheet(workbook, "Seating plan", lines)

    for day in days:
        sheet = workbook.create_sheet(day.isoformat())
        _style_sheet(sheet, ["Session", "Room", "Row", "Seat", "Roll No", "Name"],
                     [12, 14, 8, 8, 14, 28])
        groups = defaultdict(list)
        for seat in seating:
            if seat.date == day:
                groups[(seat.start, seat.course_code)].append(seat)
        for (start, code), seats in sorted(groups.items()):
            _bold_row(sheet, "%s — %d students" % (code, len(seats)))
            seats.sort(key=lambda s: (s.building_id, s.room_id, s.row, s.column))
            for seat in seats:
                sheet.append([format_time(start), seat.building_id + "-" + seat.room_id,
                              seat.row, seat.column, str(seat.roll_no), seat.name])
                roll_cell = sheet.cell(row=sheet.max_row, column=5)
                roll_cell.number_format = "@"  # keep leading zeros (hard rule 6)
    return _to_bytes(workbook)


def _reason_text(item):
    """Plain text for one violation or failure reason (dict, string or other)."""
    if isinstance(item, dict):
        detail = str(item.get("detail") or item.get("message") or "").strip()
        session = str(item.get("session") or "").strip()
        rule = str(item.get("rule") or "").strip()
        text = (session + ": " if session and detail else session) + detail
        if not text:
            text = ", ".join(str(v) for v in item.values() if v)
        return (rule + " - " if rule else "") + text
    return str(item)


def _is_verifier_violation(item):
    """True when the item is a verifier violation (a dict with a rule code)."""
    return isinstance(item, dict) and bool(item.get("rule"))


def run_report_txt(result, tool, clash_count=0, clashes_fixed=0, skipped=()):
    """run_report.txt: method, outcome, duration, clashes, skipped exams (D15), verification."""
    violations = list(result.violations or [])
    lines = [
        "Smart Exam Planner - run report",
        "Tool: " + tool,
        "Method: " + human_method_name(result.method),
        "Outcome: %s (%s)" % (human_outcome(result.outcome), result.outcome),
        "Duration: %.2f seconds" % result.duration_seconds,
        "Clashes found: %d" % clash_count,
        "Clashes fixed: %d" % clashes_fixed,
    ]
    if skipped:
        lines.append("Skipped exams: " + ", ".join(str(c) for c in skipped))
    if result.outcome == "verified":
        lines.append("Verification: passed (0 violations)")
    elif violations and all(_is_verifier_violation(v) for v in violations):
        lines.append("Verification: %d violation(s)" % len(violations))
        for item in violations[:5]:
            lines.append("  - " + _reason_text(item))
    elif violations:
        lines.append("Reason(s):")
        for item in violations[:5]:
            lines.append("  - " + _reason_text(item))
    else:
        lines.append("Verification: not passed (no plan was released)")
    if result.stats:
        lines.append("Key stats:")
        for key, value in result.stats.items():
            lines.append("  %s: %s" % (key, value))
    return "\n".join(lines) + "\n"
