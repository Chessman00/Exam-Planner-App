"""Excel and text output (SPEC: EXCEL OUTPUT, D8, D12, D15, D22).

Builds timetable.xlsx, seating.xlsx and run_report.txt as bytes / text so the UI can
offer them as downloads. No streamlit here. Accessibility information is never written.
"""

import csv
import io
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Font

from core.models import format_time

BOLD = Font(bold=True)
FORMULA_PREFIXES = ("=", "+", "-", "@")
MAX_COL_WIDTH = 36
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
    "not_verified": "Not verified — clashes remain",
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


def _set_cell_value(cell, value):
    """Assign value safely; force explicit string type on formula-prefixed text."""
    if isinstance(value, str):
        cell.value = value
        cell.data_type = "s"
        if value.startswith(FORMULA_PREFIXES):
            cell.number_format = "@"
    else:
        cell.value = value


def _append_safe_row(sheet, values, bold=False):
    """Append a row using _set_cell_value so leading =/+/-/@ never become formulas."""
    row_idx = sheet.max_row + 1 if not (sheet.max_row == 1 and sheet.cell(1, 1).value is None and sheet.max_column == 1) else 1
    for col_idx, value in enumerate(values, start=1):
        cell = sheet.cell(row=row_idx, column=col_idx)
        _set_cell_value(cell, value)
        if bold:
            cell.font = BOLD


def _style_sheet(sheet, header, widths):
    """Write a bold header row, freeze it and set capped column widths."""
    _append_safe_row(sheet, header, bold=True)
    sheet.freeze_panes = "A2"
    for idx, width in enumerate(widths, start=1):
        letter = chr(ord("A") + idx - 1)
        sheet.column_dimensions[letter].width = min(width, MAX_COL_WIDTH)


def _bold_row(sheet, text):
    """Append a heading row in bold as an explicit string."""
    _append_safe_row(sheet, [str(text)], bold=True)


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


def timetable_xlsx(timetable, skipped=()):
    """timetable.xlsx: one sheet per exam date (YYYY-MM-DD), rows grouped by session.

    Bold heading per session ("Session 1 - 09:00-11:00"), columns Session, Start, End,
    Course, Students. Skipped exams are not included in any exported file (SPEC: T6).
    """
    workbook = Workbook()
    days = _days(timetable)
    if not days:
        sheet = workbook.active
        sheet.title = "Empty"
        _style_sheet(sheet, ["Session", "Start", "End", "Course", "Students"],
                     [14, 10, 10, 18, 12])
        return _to_bytes(workbook)

    for idx, day in enumerate(days):
        sheet = workbook.active if idx == 0 else workbook.create_sheet()
        sheet.title = day.isoformat()
        _style_sheet(sheet, ["Session", "Start", "End", "Course", "Students"],
                     [14, 10, 10, 18, 12])
        day_entries = [e for e in timetable if e.date == day]
        by_session = defaultdict(list)
        for entry in day_entries:
            by_session[(entry.session_index, entry.start)].append(entry)

        ordinal = 0
        for (sess_idx, start_time), entries in sorted(
            by_session.items(), key=lambda item: (item[0][1], item[0][0])
        ):
            ordinal += 1
            session_num = sess_idx + 1 if sess_idx >= 0 else ordinal
            session_end = max(e.end for e in entries)
            heading = "Session %d - %s-%s" % (
                session_num, format_time(start_time), format_time(session_end)
            )
            _bold_row(sheet, heading)
            for entry in sorted(entries, key=lambda e: e.course_code):
                _append_safe_row(sheet, [
                    session_num,
                    format_time(entry.start),
                    format_time(entry.end),
                    str(entry.course_code),
                    int(entry.student_count),
                ])
    return _to_bytes(workbook)


def timetable_csv(timetable):
    """timetable.csv: columns course_code, date, start_time only (no student/skipped data)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["course_code", "date", "start_time"])
    for entry in sorted(timetable, key=lambda e: (e.date, e.start, e.course_code)):
        writer.writerow([
            str(entry.course_code),
            entry.date.isoformat(),
            format_time(entry.start),
        ])
    return buffer.getvalue().encode("utf-8")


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
    else:
        lines.append("Verification: NOT verified — no plan was released")
        if violations:
            lines.append("Reason(s):")
            for item in violations[:5]:
                lines.append("  - " + _reason_text(item))
    if result.stats:
        lines.append("Key stats:")
        for key, value in result.stats.items():
            lines.append("  %s: %s" % (key, value))
    return "\n".join(lines) + "\n"
