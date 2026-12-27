"""Excel and text output (SPEC: EXCEL OUTPUT, D8, D12, D15, D22).

Builds timetable.xlsx, seating.xlsx and run_report.txt as bytes / text so the UI can
offer them as downloads. No streamlit here. Accessibility information is never written.
"""

import csv
import io
from collections import defaultdict

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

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
    _append_safe_row(sheet, [title])
    sheet["A1"].font = Font(bold=True, size=14)
    sheet.append([])
    for line in lines:
        if line:
            _append_safe_row(sheet, list(line))
        else:
            sheet.append([])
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


def _configure_print_landscape(sheet):
    """Set landscape print orientation fitted to 1 page wide."""
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0


def timetable_schedule_xlsx(timetable, skipped=()):
    """Unified single-sheet timetable Excel workbook broken cleanly by every changing day.

    Mirrors the in-app Schedule table layout:
      - Day banner row: 'YYYY-MM-DD (Weekday) — N exam(s) · M student seats'
      - Columns: Date, Session, Start, End, Course, Students, Moved by you
      - Blank visual break row between days
    """
    skipped_set = {str(c) for c in skipped}
    entries = [e for e in timetable if e.course_code not in skipped_set]
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Schedule"

    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    title_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    sub_fill = PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid")
    day_fill = PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid")
    hdr_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
    moved_fill = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")

    title_font = Font(bold=True, size=14, color="FFFFFF")
    sub_font = Font(italic=True, size=10, color="312E81")
    day_font = Font(bold=True, size=11, color="312E81")
    hdr_font = Font(bold=True, color="FFFFFF")
    center = Alignment(horizontal="center", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center")

    _append_safe_row(sheet, ["Smart Exam Planner — Timetable Schedule"])
    sheet.merge_cells("A1:G1")
    sheet.row_dimensions[1].height = 28
    for col_idx in range(1, 8):
        c = sheet.cell(row=1, column=col_idx)
        c.fill = title_fill
        c.font = title_font
        c.alignment = left_align

    _append_safe_row(sheet, ["Exam schedule grouped by day · Verified timetable"])
    sheet.merge_cells("A2:G2")
    sheet.row_dimensions[2].height = 20
    for col_idx in range(1, 8):
        c = sheet.cell(row=2, column=col_idx)
        c.fill = sub_fill
        c.font = sub_font
        c.alignment = left_align
    sheet.append([])

    col_widths = [14, 10, 10, 10, 18, 12, 15]
    headers = ["Date", "Session", "Start", "End", "Course", "Students", "Moved by you"]
    days = sorted({e.date for e in entries})
    if not days:
        _append_safe_row(sheet, headers, bold=True)
        for idx, width in enumerate(col_widths, start=1):
            sheet.column_dimensions[chr(ord("A") + idx - 1)].width = min(width, MAX_COL_WIDTH)
        _configure_print_landscape(sheet)
        return _to_bytes(workbook)

    for day in days:
        day_entries = sorted(
            (e for e in entries if e.date == day),
            key=lambda e: (e.start, e.session_index, e.course_code),
        )
        total_students = sum(int(e.student_count) for e in day_entries)
        banner_text = (
            f"{day.isoformat()} ({day.strftime('%A')}) — "
            f"{len(day_entries)} exam(s) · {total_students} student seats"
        )
        _append_safe_row(sheet, [banner_text], bold=True)
        banner_row = sheet.max_row
        sheet.merge_cells(start_row=banner_row, start_column=1, end_row=banner_row, end_column=7)
        sheet.row_dimensions[banner_row].height = 22
        for col_idx in range(1, 8):
            c = sheet.cell(row=banner_row, column=col_idx)
            c.fill = day_fill
            c.font = day_font
            c.border = cell_border
            c.alignment = left_align

        _append_safe_row(sheet, headers, bold=True)
        hdr_row = sheet.max_row
        sheet.row_dimensions[hdr_row].height = 21
        for col_idx in range(1, 8):
            c = sheet.cell(row=hdr_row, column=col_idx)
            c.fill = hdr_fill
            c.font = hdr_font
            c.border = cell_border
            c.alignment = center

        for row_i, entry in enumerate(day_entries):
            session_num = entry.session_index + 1 if entry.session_index >= 0 else row_i + 1
            row_vals = [
                entry.date.isoformat(),
                int(session_num),
                format_time(entry.start),
                format_time(entry.end),
                str(entry.course_code),
                int(entry.student_count),
                "Yes" if entry.pinned else "No",
            ]
            _append_safe_row(sheet, row_vals)
            r_idx = sheet.max_row
            sheet.row_dimensions[r_idx].height = 19
            row_fill = moved_fill if entry.pinned else (zebra_fill if row_i % 2 == 1 else None)
            for col_idx, val in enumerate(row_vals, start=1):
                col_widths[col_idx - 1] = max(col_widths[col_idx - 1], len(str(val)) + 3)
                c = sheet.cell(row=r_idx, column=col_idx)
                c.border = cell_border
                c.alignment = left_align if col_idx == 5 else center
                if row_fill is not None:
                    c.fill = row_fill

        sheet.append([])

    for idx, width in enumerate(col_widths, start=1):
        sheet.column_dimensions[chr(ord("A") + idx - 1)].width = min(width, MAX_COL_WIDTH)
    sheet.freeze_panes = "A4"
    _configure_print_landscape(sheet)
    return _to_bytes(workbook)


def seating_xlsx(timetable, seating):
    """seating.xlsx: styled Summary, then one styled sheet per day grouped by course."""
    workbook = Workbook()
    days = sorted(set(_days(timetable)) | {s.date for s in seating})

    thin_side = Side(style="thin", color="CBD5E1")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)
    title_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    sub_fill = PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid")
    hdr_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    group_fill = PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid")
    zebra_fill = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")

    title_font = Font(bold=True, size=14, color="FFFFFF")
    sub_font = Font(italic=True, size=10, color="312E81")
    hdr_font = Font(bold=True, color="FFFFFF")
    group_font = Font(bold=True, color="312E81")
    center = Alignment(horizontal="center", vertical="center")
    left_align = Alignment(horizontal="left", vertical="center")
    right_align = Alignment(horizontal="right", vertical="center")

    # Styled Summary sheet
    summary = workbook.active
    summary.title = "Summary"
    _append_safe_row(summary, ["Smart Exam Planner — Seating Plan"])
    summary.merge_cells("A1:B1")
    summary.row_dimensions[1].height = 28
    for col_idx in (1, 2):
        c = summary.cell(row=1, column=col_idx)
        c.fill = title_fill
        c.font = title_font
        c.alignment = left_align

    _append_safe_row(summary, ["Verified room & student seat allocations"])
    summary.merge_cells("A2:B2")
    summary.row_dimensions[2].height = 20
    for col_idx in (1, 2):
        c = summary.cell(row=2, column=col_idx)
        c.fill = sub_fill
        c.font = sub_font
        c.alignment = left_align
    summary.append([])

    summary_metrics = [
        ("Sessions", len({(s.date, s.start) for s in seating})),
        ("Rooms used", len({(s.building_id, s.room_id) for s in seating})),
        ("Exam days", len(days)),
        ("Total seatings", len(seating)),
    ]
    for idx, (lbl, val) in enumerate(summary_metrics):
        _append_safe_row(summary, [lbl, val])
        r = summary.max_row
        summary.row_dimensions[r].height = 20
        c1, c2 = summary.cell(row=r, column=1), summary.cell(row=r, column=2)
        c1.font = BOLD
        c1.alignment = left_align
        c2.alignment = right_align
        for c in (c1, c2):
            c.border = cell_border
            if idx % 2 == 1:
                c.fill = zebra_fill

    summary.append([])
    _append_safe_row(summary, ["Date", "Students seated"], bold=True)
    hdr_r = summary.max_row
    summary.row_dimensions[hdr_r].height = 21
    for col_idx in (1, 2):
        c = summary.cell(row=hdr_r, column=col_idx)
        c.fill = hdr_fill
        c.font = hdr_font
        c.border = cell_border
        c.alignment = center if col_idx == 1 else right_align

    for idx, day in enumerate(days):
        count = sum(1 for s in seating if s.date == day)
        _append_safe_row(summary, [day.isoformat(), count])
        r = summary.max_row
        summary.row_dimensions[r].height = 19
        c1, c2 = summary.cell(row=r, column=1), summary.cell(row=r, column=2)
        c1.alignment = center
        c2.alignment = right_align
        for c in (c1, c2):
            c.border = cell_border
            if idx % 2 == 1:
                c.fill = zebra_fill

    summary.column_dimensions["A"].width = 30
    summary.column_dimensions["B"].width = 22
    _configure_print_landscape(summary)

    # Styled per-day sheets
    day_headers = ["Session", "Room", "Row", "Seat", "Roll No", "Name"]
    for day in days:
        sheet = workbook.create_sheet(day.isoformat())
        col_widths = [12, 14, 8, 8, 14, 28]
        _append_safe_row(sheet, day_headers, bold=True)
        sheet.freeze_panes = "A2"
        sheet.row_dimensions[1].height = 22
        for col_idx in range(1, 7):
            c = sheet.cell(row=1, column=col_idx)
            c.fill = hdr_fill
            c.font = hdr_font
            c.border = cell_border
            c.alignment = left_align if col_idx in (2, 6) else center

        groups = defaultdict(list)
        for seat in seating:
            if seat.date == day:
                groups[(seat.start, seat.course_code)].append(seat)

        for (start, code), seats in sorted(groups.items()):
            _append_safe_row(sheet, [f"{code} — {len(seats)} students"], bold=True)
            grp_row = sheet.max_row
            sheet.row_dimensions[grp_row].height = 20
            for col_idx in range(1, 7):
                c = sheet.cell(row=grp_row, column=col_idx)
                c.fill = group_fill
                c.font = group_font
                c.border = cell_border
                c.alignment = left_align

            seats.sort(key=lambda s: (s.building_id, s.room_id, s.row, s.column))
            for idx, seat in enumerate(seats):
                room_str = f"{seat.building_id}-{seat.room_id}"
                row_vals = [
                    format_time(start),
                    room_str,
                    seat.row,
                    seat.column,
                    str(seat.roll_no),
                    str(seat.name),
                ]
                _append_safe_row(sheet, row_vals)
                r_idx = sheet.max_row
                sheet.row_dimensions[r_idx].height = 19
                for col_idx, val in enumerate(row_vals, start=1):
                    col_widths[col_idx - 1] = max(col_widths[col_idx - 1], len(str(val)) + 3)
                    c = sheet.cell(row=r_idx, column=col_idx)
                    c.border = cell_border
                    c.alignment = left_align if col_idx in (2, 6) else center
                    if idx % 2 == 1:
                        c.fill = zebra_fill
                roll_cell = sheet.cell(row=r_idx, column=5)
                roll_cell.data_type = "s"
                roll_cell.number_format = "@"  # keep leading zeros (hard rule 6)

        for idx, width in enumerate(col_widths, start=1):
            sheet.column_dimensions[chr(ord("A") + idx - 1)].width = min(width, MAX_COL_WIDTH)
        sheet.auto_filter.ref = f"A1:F{sheet.max_row}"
        _configure_print_landscape(sheet)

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
