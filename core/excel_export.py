"""Excel and text output (SPEC: EXCEL OUTPUT, D8, D12, D15, D22).

Builds timetable.xlsx, timetable_schedule.xlsx, seating.xlsx, seating_detailed.xlsx,
room_schedule.xlsx, timetable.csv, and run_report.txt as bytes / text so the UI can
offer them as downloads. No streamlit here. Accessibility information is never written.
"""

import csv
import io
import re
from collections import defaultdict
from copy import copy

from openpyxl import Workbook
from openpyxl.cell.cell import Cell
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from core.models import format_time

BOLD = Font(bold=True)
FORMULA_PREFIXES = ("=", "+", "-", "@")
MAX_COL_WIDTH = 36
SPACER_ROW_HEIGHT = 12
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


def _next_row_index(sheet):
    """Return the next 1-based row index to write, respecting truly empty sheets."""
    cached = getattr(sheet, "_sep_next_row", None)
    if cached is not None:
        return cached
    if (
        sheet.max_row == 1
        and sheet.max_column == 1
        and sheet.cell(1, 1).value is None
        and sheet.row_dimensions[1].height is None
    ):
        return 1
    return sheet.max_row + 1


def _append_safe_row(sheet, values, bold=False):
    """Append a row using _set_cell_value so leading =/+/-/@ never become formulas."""
    row_idx = _next_row_index(sheet)
    for col_idx, value in enumerate(values, start=1):
        cell = sheet.cell(row=row_idx, column=col_idx)
        _set_cell_value(cell, value)
        if bold:
            cell.font = BOLD
    sheet._sep_next_row = row_idx + 1
    return row_idx


def _append_blank_spacer_row(sheet, height=SPACER_ROW_HEIGHT):
    """Insert a genuine empty spacer row that advances row tracking reliably.

    openpyxl's ``sheet.append([])`` does NOT advance ``max_row``, which causes the
    next banner row to overwrite the intended visual gap. Writing an explicit cell
    reference with value ``None`` and a fixed row height guarantees a clean blank row.
    """
    cached = getattr(sheet, "_sep_next_row", None)
    row_idx = cached if cached is not None else (sheet.max_row + 1)
    sheet.cell(row=row_idx, column=1, value=None)
    sheet.row_dimensions[row_idx].height = height
    sheet._sep_next_row = row_idx + 1
    return row_idx


def _build_data_row_styles(sheet, p):
    """Pre-register StyleArray templates once per workbook to avoid per-cell hashing."""
    styles = {}
    for is_left in (False, True):
        for is_zebra in (False, True):
            for is_text in (False, True):
                cell = Cell(sheet)
                cell.border = p["border"]
                cell.alignment = p["left"] if is_left else p["center"]
                if is_zebra:
                    cell.fill = p["zebra_fill"]
                if is_text:
                    cell.number_format = "@"
                styles[(is_left, is_zebra, is_text)] = copy(cell._style)
    return styles


def _append_styled_data_row(
    sheet, values, col_widths, style_table, left_cols, text_cols, is_zebra, height=19
):
    """Append a styled data row in O(cols) time using pre-registered StyleArrays."""
    row_idx = _next_row_index(sheet)
    for col_idx, val in enumerate(values, start=1):
        cell = sheet.cell(row=row_idx, column=col_idx)
        is_str = isinstance(val, str)
        cell.value = val
        if is_str:
            cell.data_type = "s"
        col_widths[col_idx - 1] = max(col_widths[col_idx - 1], len(str(val)) + 3)
        is_text = (col_idx in text_cols) or (is_str and val.startswith(FORMULA_PREFIXES))
        cell._style = copy(style_table[(col_idx in left_cols, is_zebra, is_text)])
    sheet.row_dimensions[row_idx].height = height
    sheet._sep_next_row = row_idx + 1
    return row_idx


def _style_sheet(sheet, header, widths):
    """Write a bold header row, freeze it and set capped column widths."""
    _append_safe_row(sheet, header, bold=True)
    sheet.freeze_panes = "A2"
    for idx, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)


def _bold_row(sheet, text):
    """Append a heading row in bold as an explicit string."""
    _append_safe_row(sheet, [str(text)], bold=True)


def _days(timetable):
    """Sorted list of dates that have an exam."""
    return sorted({entry.date for entry in timetable})


def _configure_print_landscape(sheet):
    """Set landscape print orientation fitted to 1 page wide."""
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0


def _natural_key(text):
    """Natural sort key that compares embedded numbers numerically."""
    parts = re.split(r"(\d+)", str(text).strip())
    return [(0, int(p)) if p.isdigit() else (1, p.casefold()) for p in parts]


def _course_meta_map(inputs=None, timetable=()):
    """Return {course_code: (section, teacher_name)} from inputs, falling back to timetable."""
    meta = {}
    for entry in timetable or ():
        code = str(entry.course_code)
        sec = str(getattr(entry, "section", "") or "").strip()
        teacher = str(getattr(entry, "teacher_name", "") or "").strip()
        if sec or teacher or code not in meta:
            meta[code] = (sec, teacher)
    if inputs is not None:
        for course in getattr(inputs, "courses", ()):
            code = str(course.course_code)
            prev_sec, prev_teacher = meta.get(code, ("", ""))
            sec = str(getattr(course, "section", "") or "").strip() or prev_sec
            teacher = str(getattr(course, "teacher_name", "") or "").strip() or prev_teacher
            meta[code] = (sec, teacher)
    return meta


def _build_end_time_map(timetable):
    """Build primary (date, start, course) and fallback (date, course) end-time maps.

    S1 merges overlapping exams under the earliest start time, so looking up by
    (date, seat.start, course) alone misses staggered courses; the fallback ensures
    every course displays its true end time.
    """
    exact = {}
    by_day_course = {}
    for entry in timetable or ():
        end_s = format_time(entry.end)
        exact[(entry.date, entry.start, str(entry.course_code))] = end_s
        by_day_course[(entry.date, str(entry.course_code))] = end_s
    return exact, by_day_course


def _lookup_end_time(exact_map, fallback_map, day, start_t, course_code, fallback_str):
    """Look up an exam's formatted end time with S1 fallback."""
    code = str(course_code)
    if (day, start_t, code) in exact_map:
        return exact_map[(day, start_t, code)]
    if (day, code) in fallback_map:
        return fallback_map[(day, code)]
    return fallback_str


def _summary_sheet(workbook, title, lines):
    """Fill the first sheet, named Summary, with a title and label/value rows."""
    sheet = workbook.active
    sheet.title = "Summary"
    _append_safe_row(sheet, [title])
    sheet["A1"].font = Font(bold=True, size=14)
    _append_blank_spacer_row(sheet)
    for line in lines:
        if line:
            _append_safe_row(sheet, list(line))
        else:
            _append_blank_spacer_row(sheet)
    sheet.column_dimensions["A"].width = 32
    sheet.column_dimensions["B"].width = 24
    return sheet


def _excel_palette():
    """Shared corporate navy/indigo/teal styling palette for all Excel exports."""
    thin_side = Side(style="thin", color="CBD5E1")
    return {
        "border": Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side),
        "title_fill": PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid"),
        "date_fill": PatternFill(start_color="0F766E", end_color="0F766E", fill_type="solid"),
        "building_fill": PatternFill(start_color="312E81", end_color="312E81", fill_type="solid"),
        "sub_fill": PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid"),
        "day_fill": PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid"),
        "hdr_fill": PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid"),
        "group_fill": PatternFill(start_color="EEF2FF", end_color="EEF2FF", fill_type="solid"),
        "zebra_fill": PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid"),
        "title_font": Font(bold=True, size=14, color="FFFFFF"),
        "day_title_font": Font(bold=True, size=12, color="FFFFFF"),
        "section_font": Font(bold=True, size=11, color="FFFFFF"),
        "building_font": Font(bold=True, size=11, color="FFFFFF"),
        "sub_font": Font(italic=True, size=10, color="312E81"),
        "day_font": Font(bold=True, size=11, color="312E81"),
        "hdr_font": Font(bold=True, color="FFFFFF"),
        "group_font": Font(bold=True, color="312E81"),
        "center": Alignment(horizontal="center", vertical="center"),
        "left": Alignment(horizontal="left", vertical="center"),
        "right": Alignment(horizontal="right", vertical="center"),
    }


def _display_optional(value):
    """Return stripped text or an em-dash placeholder for empty optional metadata."""
    text = str(value or "").strip()
    return text if text else "—"


def timetable_xlsx(timetable, skipped=(), inputs=None):
    """timetable.xlsx: one sheet per exam date (YYYY-MM-DD), rows grouped by session.

    Bold heading per session ("Session 1 - 09:00-11:00"), columns Session, Start, End,
    Course, Students, Section, Teacher. Skipped exams are excluded (SPEC: T6).
    """
    skipped_set = {str(c) for c in skipped}
    entries_all = [e for e in timetable if e.course_code not in skipped_set]
    meta_map = _course_meta_map(inputs, entries_all)
    workbook = Workbook()
    days = _days(entries_all)
    headers = ["Session", "Start", "End", "Course", "Students", "Section", "Teacher"]
    widths = [14, 10, 10, 18, 12, 14, 24]
    if not days:
        sheet = workbook.active
        sheet.title = "Empty"
        _style_sheet(sheet, headers, widths)
        return _to_bytes(workbook)

    for idx, day in enumerate(days):
        sheet = workbook.active if idx == 0 else workbook.create_sheet()
        sheet.title = day.isoformat()
        _style_sheet(sheet, headers, widths)
        day_entries = [e for e in entries_all if e.date == day]
        by_session = defaultdict(list)
        for entry in day_entries:
            by_session[(entry.session_index, entry.start)].append(entry)

        sorted_groups = sorted(
            by_session.items(), key=lambda item: (item[0][1], item[0][0])
        )
        for g_idx, ((sess_idx, start_time), entries) in enumerate(sorted_groups):
            session_num = sess_idx + 1 if sess_idx >= 0 else g_idx + 1
            session_end = max(e.end for e in entries)
            heading = "Session %d - %s-%s" % (
                session_num, format_time(start_time), format_time(session_end)
            )
            _bold_row(sheet, heading)
            for entry in sorted(entries, key=lambda e: e.course_code):
                sec, teacher = meta_map.get(str(entry.course_code), ("", ""))
                _append_safe_row(sheet, [
                    session_num,
                    format_time(entry.start),
                    format_time(entry.end),
                    str(entry.course_code),
                    int(entry.student_count),
                    _display_optional(sec),
                    _display_optional(teacher),
                ])
            if g_idx < len(sorted_groups) - 1:
                _append_blank_spacer_row(sheet)
        _append_blank_spacer_row(sheet)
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


def timetable_schedule_xlsx(timetable, skipped=(), inputs=None, allocations=None):
    """Unified single-sheet timetable Excel workbook broken cleanly by every exam day.

    Columns (11):
      Date, Session, Start, End, Course, Section, Teacher, Students, Building, Floor, Room(s)
    Includes a genuine blank spacer row after the subtitle and after every day table.
    """
    skipped_set = {str(c) for c in skipped}
    entries = [e for e in timetable if e.course_code not in skipped_set]
    meta_map = _course_meta_map(inputs, entries)
    by_course_alloc = (allocations or {}).get("by_course", {}) if isinstance(allocations, dict) else {}

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Schedule"
    p = _excel_palette()
    num_cols = 11
    last_col_letter = get_column_letter(num_cols)

    _append_safe_row(sheet, ["Smart Exam Planner — Timetable Schedule"])
    sheet.merge_cells(f"A1:{last_col_letter}1")
    sheet.row_dimensions[1].height = 28
    for col_idx in range(1, num_cols + 1):
        c = sheet.cell(row=1, column=col_idx)
        c.fill = p["title_fill"]
        c.font = p["title_font"]
        c.alignment = p["left"]

    _append_safe_row(sheet, ["Exam schedule grouped by day · Verified timetable with assigned venues"])
    sheet.merge_cells(f"A2:{last_col_letter}2")
    sheet.row_dimensions[2].height = 20
    for col_idx in range(1, num_cols + 1):
        c = sheet.cell(row=2, column=col_idx)
        c.fill = p["sub_fill"]
        c.font = p["sub_font"]
        c.alignment = p["left"]
    _append_blank_spacer_row(sheet)

    col_widths = [14, 9, 9, 9, 14, 14, 24, 10, 22, 10, 18]
    headers = [
        "Date",
        "Session",
        "Start",
        "End",
        "Course",
        "Section",
        "Teacher",
        "Students",
        "Building",
        "Floor",
        "Room(s)",
    ]
    days = sorted({e.date for e in entries})
    if not days:
        hdr_row = _append_safe_row(sheet, headers, bold=True)
        sheet.row_dimensions[hdr_row].height = 21
        for col_idx in range(1, num_cols + 1):
            c = sheet.cell(row=hdr_row, column=col_idx)
            c.fill = p["hdr_fill"]
            c.font = p["hdr_font"]
            c.border = p["border"]
            c.alignment = p["left"] if col_idx in (5, 7, 9, 11) else p["center"]
        for idx, width in enumerate(col_widths, start=1):
            sheet.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)
        sheet.freeze_panes = "A4"
        _configure_print_landscape(sheet)
        return _to_bytes(workbook)

    for day in days:
        day_entries = sorted(
            (e for e in entries if e.date == day),
            key=lambda e: (e.start, e.session_index, e.course_code),
        )
        # Consistent ordinal session numbering for uploaded timetables (session_index == -1)
        distinct_starts = sorted({e.start for e in day_entries})
        start_ordinal = {st: idx + 1 for idx, st in enumerate(distinct_starts)}

        total_students = sum(int(e.student_count) for e in day_entries)
        banner_text = (
            f"{day.isoformat()} ({day.strftime('%A')}) — "
            f"{len(day_entries)} exam(s) · {total_students} student seats"
        )
        banner_row = _append_safe_row(sheet, [banner_text], bold=True)
        sheet.merge_cells(start_row=banner_row, start_column=1, end_row=banner_row, end_column=num_cols)
        sheet.row_dimensions[banner_row].height = 22
        for col_idx in range(1, num_cols + 1):
            c = sheet.cell(row=banner_row, column=col_idx)
            c.fill = p["day_fill"]
            c.font = p["day_font"]
            c.border = p["border"]
            c.alignment = p["left"]

        hdr_row = _append_safe_row(sheet, headers, bold=True)
        sheet.row_dimensions[hdr_row].height = 21
        for col_idx in range(1, num_cols + 1):
            c = sheet.cell(row=hdr_row, column=col_idx)
            c.fill = p["hdr_fill"]
            c.font = p["hdr_font"]
            c.border = p["border"]
            c.alignment = p["left"] if col_idx in (5, 7, 9, 11) else p["center"]

        for row_i, entry in enumerate(day_entries):
            session_num = (
                int(entry.session_index) + 1
                if int(entry.session_index) >= 0
                else start_ordinal[entry.start]
            )
            sec, teacher = meta_map.get(str(entry.course_code), ("", ""))
            alloc = by_course_alloc.get(str(entry.course_code)) or {}
            b_disp = _display_optional(alloc.get("building_display"))
            f_disp = _display_optional(alloc.get("floor_display"))
            r_disp = _display_optional(alloc.get("room_display"))

            row_vals = [
                entry.date.isoformat(),
                session_num,
                format_time(entry.start),
                format_time(entry.end),
                str(entry.course_code),
                _display_optional(sec),
                _display_optional(teacher),
                int(entry.student_count),
                b_disp,
                f_disp,
                r_disp,
            ]
            r_idx = _append_safe_row(sheet, row_vals)
            sheet.row_dimensions[r_idx].height = 19
            row_fill = p["zebra_fill"] if row_i % 2 == 1 else None
            for col_idx, val in enumerate(row_vals, start=1):
                col_widths[col_idx - 1] = max(col_widths[col_idx - 1], len(str(val)) + 3)
                c = sheet.cell(row=r_idx, column=col_idx)
                c.border = p["border"]
                c.alignment = p["left"] if col_idx in (5, 7, 9, 11) else p["center"]
                if row_fill is not None:
                    c.fill = row_fill

        _append_blank_spacer_row(sheet)

    for idx, width in enumerate(col_widths, start=1):
        sheet.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)
    sheet.freeze_panes = "A4"
    _configure_print_landscape(sheet)
    return _to_bytes(workbook)


def seating_xlsx(timetable, seating):
    """seating.xlsx: styled Summary (KPIs, Daily Totals, Room Schedule), then one styled sheet per day."""
    workbook = Workbook()
    days = sorted(set(_days(timetable)) | {s.date for s in seating})
    p = _excel_palette()

    # Styled Summary sheet
    summary = workbook.active
    summary.title = "Summary"
    data_styles = _build_data_row_styles(summary, p)
    summary_col_widths = [18, 18, 10, 14, 16, 17, 16]

    _append_safe_row(summary, ["Smart Exam Planner — Seating Plan"])
    summary.merge_cells("A1:G1")
    summary.row_dimensions[1].height = 28
    for col_idx in range(1, 8):
        c = summary.cell(row=1, column=col_idx)
        c.fill = p["title_fill"]
        c.font = p["title_font"]
        c.alignment = p["left"]

    _append_safe_row(summary, ["Verified room & student seat allocations"])
    summary.merge_cells("A2:G2")
    summary.row_dimensions[2].height = 20
    for col_idx in range(1, 8):
        c = summary.cell(row=2, column=col_idx)
        c.fill = p["sub_fill"]
        c.font = p["sub_font"]
        c.alignment = p["left"]
    _append_blank_spacer_row(summary)

    summary_metrics = [
        ("Sessions", len({(s.date, s.start) for s in seating})),
        ("Rooms used", len({(s.building_id, s.room_id) for s in seating})),
        ("Exam days", len(days)),
        ("Total seatings", len(seating)),
    ]
    for idx, (lbl, val) in enumerate(summary_metrics):
        r = _append_safe_row(summary, [lbl, val])
        summary.row_dimensions[r].height = 20
        summary_col_widths[0] = max(summary_col_widths[0], len(str(lbl)) + 3)
        summary_col_widths[1] = max(summary_col_widths[1], len(str(val)) + 3)
        c1, c2 = summary.cell(row=r, column=1), summary.cell(row=r, column=2)
        c1.font = BOLD
        c1.alignment = p["left"]
        c2.alignment = p["right"]
        for c in (c1, c2):
            c.border = p["border"]
            if idx % 2 == 1:
                c.fill = p["zebra_fill"]

    _append_blank_spacer_row(summary)
    hdr_r = _append_safe_row(summary, ["Date", "Students seated"], bold=True)
    summary.row_dimensions[hdr_r].height = 21
    for col_idx in (1, 2):
        c = summary.cell(row=hdr_r, column=col_idx)
        c.fill = p["hdr_fill"]
        c.font = p["hdr_font"]
        c.border = p["border"]
        c.alignment = p["center"] if col_idx == 1 else p["right"]

    for idx, day in enumerate(days):
        count = sum(1 for s in seating if s.date == day)
        r = _append_safe_row(summary, [day.isoformat(), count])
        summary.row_dimensions[r].height = 19
        summary_col_widths[0] = max(summary_col_widths[0], len(day.isoformat()) + 3)
        summary_col_widths[1] = max(summary_col_widths[1], len(str(count)) + 3)
        c1, c2 = summary.cell(row=r, column=1), summary.cell(row=r, column=2)
        c1.alignment = p["center"]
        c2.alignment = p["right"]
        for c in (c1, c2):
            c.border = p["border"]
            if idx % 2 == 1:
                c.fill = p["zebra_fill"]

    # Styled Room Schedule table below Daily Totals
    _append_blank_spacer_row(summary)
    rs_title_row = _append_safe_row(summary, ["Room Schedule"], bold=True)
    summary.merge_cells(start_row=rs_title_row, start_column=1, end_row=rs_title_row, end_column=7)
    summary.row_dimensions[rs_title_row].height = 24
    for col_idx in range(1, 8):
        c = summary.cell(row=rs_title_row, column=col_idx)
        c.fill = p["title_fill"]
        c.font = p["section_font"]
        c.border = p["border"]
        c.alignment = p["left"]

    room_schedule_headers = ["Date", "Start", "End", "Room", "Course", "Students seated", "Rows used"]
    rs_hdr_row = _append_safe_row(summary, room_schedule_headers, bold=True)
    summary.row_dimensions[rs_hdr_row].height = 21
    for col_idx, hdr_text in enumerate(room_schedule_headers, start=1):
        summary_col_widths[col_idx - 1] = max(summary_col_widths[col_idx - 1], len(hdr_text) + 3)
        c = summary.cell(row=rs_hdr_row, column=col_idx)
        c.fill = p["hdr_fill"]
        c.font = p["hdr_font"]
        c.border = p["border"]
        c.alignment = p["left"] if col_idx in (4, 5, 7) else p["center"]

    exact_end, fallback_end = _build_end_time_map(timetable)
    room_groups = defaultdict(list)
    for seat in seating:
        room_groups[(seat.date, seat.start, seat.building_id, seat.room_id, seat.course_code)].append(seat)

    for day in days:
        day_keys = sorted(
            (k for k in room_groups if k[0] == day),
            key=lambda k: (k[1], _natural_key(k[2]), _natural_key(k[3]), _natural_key(k[4])),
        )
        if not day_keys:
            continue
        day_total = sum(len(room_groups[k]) for k in day_keys)
        banner_text = (
            f"{day.isoformat()} ({day.strftime('%A')}) — "
            f"{len(day_keys)} room-course block(s) · {day_total} student seatings"
        )
        day_row = _append_safe_row(summary, [banner_text], bold=True)
        summary.merge_cells(start_row=day_row, start_column=1, end_row=day_row, end_column=7)
        summary.row_dimensions[day_row].height = 20
        for col_idx in range(1, 8):
            c = summary.cell(row=day_row, column=col_idx)
            c.fill = p["group_fill"]
            c.font = p["group_font"]
            c.border = p["border"]
            c.alignment = p["left"]

        for idx, key in enumerate(day_keys):
            _, start_t, b_id, r_id, course = key
            grp = room_groups[key]
            start_s = format_time(start_t)
            end_s = _lookup_end_time(exact_end, fallback_end, day, start_t, course, start_s)
            room_s = f"{b_id}-{r_id}"
            rows_used = ", ".join(str(r) for r in sorted({int(s.row) for s in grp}))
            row_vals = [
                day.isoformat(),
                start_s,
                end_s,
                room_s,
                str(course),
                int(len(grp)),
                rows_used,
            ]
            r_idx = _append_safe_row(summary, row_vals)
            summary.row_dimensions[r_idx].height = 19
            for col_idx, val in enumerate(row_vals, start=1):
                summary_col_widths[col_idx - 1] = max(summary_col_widths[col_idx - 1], len(str(val)) + 3)
                c = summary.cell(row=r_idx, column=col_idx)
                c.border = p["border"]
                c.alignment = p["left"] if col_idx in (4, 5, 7) else p["center"]
                if idx % 2 == 1:
                    c.fill = p["zebra_fill"]
        _append_blank_spacer_row(summary)

    for idx, width in enumerate(summary_col_widths, start=1):
        summary.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)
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
            c.fill = p["hdr_fill"]
            c.font = p["hdr_font"]
            c.border = p["border"]
            c.alignment = p["left"] if col_idx in (2, 6) else p["center"]

        groups = defaultdict(list)
        for seat in seating:
            if seat.date == day:
                groups[(seat.start, seat.course_code)].append(seat)

        for (start, code), seats in sorted(groups.items()):
            grp_row = _append_safe_row(sheet, [f"{code} — {len(seats)} students"], bold=True)
            sheet.row_dimensions[grp_row].height = 20
            for col_idx in range(1, 7):
                c = sheet.cell(row=grp_row, column=col_idx)
                c.fill = p["group_fill"]
                c.font = p["group_font"]
                c.border = p["border"]
                c.alignment = p["left"]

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
                _append_styled_data_row(
                    sheet,
                    row_vals,
                    col_widths,
                    data_styles,
                    left_cols=(2, 6),
                    text_cols=(5,),
                    is_zebra=(idx % 2 == 1),
                )
            _append_blank_spacer_row(sheet)

        for idx, width in enumerate(col_widths, start=1):
            sheet.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)
        last_row = max(1, getattr(sheet, "_sep_next_row", 2) - 1)
        sheet.auto_filter.ref = f"A1:F{last_row}"
        _configure_print_landscape(sheet)

    return _to_bytes(workbook)


def seating_room_schedule_xlsx(timetable, seating, inputs=None):
    """Standalone Room Schedule Excel workbook mirroring the in-app Room schedule tab.

    Columns (10):
      Start, End, Building, Floor, Room, Course, Section, Teacher, Seated, Rows used
    Grouped by exam day with a genuine blank spacer row after every day table.
    """
    seats = list(seating)
    entries = list(timetable)
    meta_map = _course_meta_map(inputs, entries)
    exact_end, fallback_end = _build_end_time_map(entries)
    days = sorted(set(_days(entries)) | {s.date for s in seats})

    building_names = {}
    room_floors = {}
    if inputs is not None:
        for b in getattr(inputs, "buildings", ()):
            building_names[str(b.building_id)] = str(b.name).strip()
        for r in getattr(inputs, "rooms", ()):
            room_floors[(str(r.building_id), str(r.room_id))] = int(r.floor)

    def _floor_sort_key(b_id, r_id):
        fl = room_floors.get((str(b_id), str(r_id)))
        return (0, fl) if fl is not None else (1, 0)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Room Schedule"
    p = _excel_palette()
    num_cols = 10
    last_col_letter = get_column_letter(num_cols)

    _append_safe_row(sheet, ["Smart Exam Planner — Room Schedule"])
    sheet.merge_cells(f"A1:{last_col_letter}1")
    sheet.row_dimensions[1].height = 28
    for col_idx in range(1, num_cols + 1):
        c = sheet.cell(row=1, column=col_idx)
        c.fill = p["title_fill"]
        c.font = p["title_font"]
        c.alignment = p["left"]

    _append_safe_row(sheet, ["Room schedule grouped by exam day · Verified seating plan"])
    sheet.merge_cells(f"A2:{last_col_letter}2")
    sheet.row_dimensions[2].height = 20
    for col_idx in range(1, num_cols + 1):
        c = sheet.cell(row=2, column=col_idx)
        c.fill = p["sub_fill"]
        c.font = p["sub_font"]
        c.alignment = p["left"]
    _append_blank_spacer_row(sheet)

    headers = [
        "Start",
        "End",
        "Building",
        "Floor",
        "Room",
        "Course",
        "Section",
        "Teacher",
        "Seated",
        "Rows used",
    ]
    col_widths = [9, 9, 22, 9, 12, 12, 14, 24, 9, 18]

    def _write_header():
        hdr_row = _append_safe_row(sheet, headers, bold=True)
        sheet.row_dimensions[hdr_row].height = 21
        for col_idx in range(1, num_cols + 1):
            c = sheet.cell(row=hdr_row, column=col_idx)
            c.fill = p["hdr_fill"]
            c.font = p["hdr_font"]
            c.border = p["border"]
            c.alignment = p["left"] if col_idx in (3, 6, 8, 10) else p["center"]

    if not days or not seats:
        _write_header()
        for idx, width in enumerate(col_widths, start=1):
            sheet.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)
        sheet.freeze_panes = "A4"
        _configure_print_landscape(sheet)
        return _to_bytes(workbook)

    room_groups = defaultdict(list)
    for seat in seats:
        room_groups[
            (seat.date, seat.start, str(seat.building_id), str(seat.room_id), str(seat.course_code))
        ].append(seat)

    for day in days:
        day_keys = sorted(
            (k for k in room_groups if k[0] == day),
            key=lambda k: (
                k[1],
                _natural_key(k[2]),
                _floor_sort_key(k[2], k[3]),
                _natural_key(k[3]),
                _natural_key(k[4]),
            ),
        )
        if not day_keys:
            continue
        day_total = sum(len(room_groups[k]) for k in day_keys)
        banner_text = (
            f"{day.isoformat()} ({day.strftime('%A')}) — "
            f"{len(day_keys)} room block(s) · {day_total} student seatings"
        )
        banner_row = _append_safe_row(sheet, [banner_text], bold=True)
        sheet.merge_cells(start_row=banner_row, start_column=1, end_row=banner_row, end_column=num_cols)
        sheet.row_dimensions[banner_row].height = 22
        for col_idx in range(1, num_cols + 1):
            c = sheet.cell(row=banner_row, column=col_idx)
            c.fill = p["day_fill"]
            c.font = p["day_font"]
            c.border = p["border"]
            c.alignment = p["left"]

        _write_header()

        for row_i, key in enumerate(day_keys):
            _, start_t, b_id, r_id, course = key
            grp = room_groups[key]
            b_name = building_names.get(b_id, "")
            b_display = f"{b_id} — {b_name}" if b_name else b_id
            fl = room_floors.get((b_id, r_id))
            fl_display = int(fl) if fl is not None else "—"
            start_s = format_time(start_t)
            end_s = _lookup_end_time(exact_end, fallback_end, day, start_t, course, start_s)
            sec, teacher = meta_map.get(course, ("", ""))
            rows_used = ", ".join(str(r) for r in sorted({int(s.row) for s in grp}))

            row_vals = [
                start_s,
                end_s,
                b_display,
                fl_display,
                str(r_id),
                str(course),
                _display_optional(sec),
                _display_optional(teacher),
                int(len(grp)),
                rows_used,
            ]
            r_idx = _append_safe_row(sheet, row_vals)
            sheet.row_dimensions[r_idx].height = 19
            for col_idx, val in enumerate(row_vals, start=1):
                col_widths[col_idx - 1] = max(col_widths[col_idx - 1], len(str(val)) + 3)
                c = sheet.cell(row=r_idx, column=col_idx)
                c.border = p["border"]
                c.alignment = p["left"] if col_idx in (3, 6, 8, 10) else p["center"]
                if row_i % 2 == 1:
                    c.fill = p["zebra_fill"]

        _append_blank_spacer_row(sheet)

    for idx, width in enumerate(col_widths, start=1):
        sheet.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)
    sheet.freeze_panes = "A4"
    _configure_print_landscape(sheet)
    return _to_bytes(workbook)


def seating_detailed_xlsx(timetable, seating, inputs=None):
    """Detailed seating.xlsx separated by Date -> Building -> Floor -> Room.

    - Sheet 1 ('Seating Plan', active on open): full detailed student-name seating
      arrangement across all exam dates using 10 columns:
      Start, End, Course, Section, Teacher, Room, Row, Seat, Roll No, Name.
    - Sheets 2..N (one sheet per YYYY-MM-DD): per-day detailed student-name tables
      separated by Building -> Floor -> Room.
    - Last Sheet ('Summary'): Overview KPIs, Daily Totals, and Room Schedule sorted
      and grouped by Date -> Building -> Floor -> Room (11 columns including Section & Teacher).
    Every table block ends with a genuine blank spacer row.
    """
    seats = list(seating)
    entries = list(timetable)
    meta_map = _course_meta_map(inputs, entries)
    exact_end, fallback_end = _build_end_time_map(entries)
    workbook = Workbook()
    days = sorted(set(_days(entries)) | {s.date for s in seats})

    building_names = {}
    room_floors = {}
    if inputs is not None:
        for b in getattr(inputs, "buildings", ()):
            building_names[str(b.building_id)] = str(b.name).strip()
        for r in getattr(inputs, "rooms", ()):
            room_floors[(str(r.building_id), str(r.room_id))] = int(r.floor)

    def _floor_sort_key(b_id, r_id):
        fl = room_floors.get((str(b_id), str(r_id)))
        return (0, fl) if fl is not None else (1, 0)

    p = _excel_palette()
    detail_styles = _build_data_row_styles(workbook.active, p)
    detail_cols = 10
    detail_last_col = get_column_letter(detail_cols)
    detail_headers = [
        "Start",
        "End",
        "Course",
        "Section",
        "Teacher",
        "Room",
        "Row",
        "Seat",
        "Roll No",
        "Name",
    ]

    def _write_detail_header_row(sheet):
        hdr_row = _append_safe_row(sheet, detail_headers, bold=True)
        sheet.row_dimensions[hdr_row].height = 21
        for col_idx in range(1, detail_cols + 1):
            c = sheet.cell(row=hdr_row, column=col_idx)
            c.fill = p["hdr_fill"]
            c.font = p["hdr_font"]
            c.border = p["border"]
            c.alignment = p["left"] if col_idx in (5, 6, 10) else p["center"]

    def _write_day_blocks(sheet, day, day_seats, col_widths):
        by_building = defaultdict(list)
        for seat in day_seats:
            by_building[str(seat.building_id)].append(seat)

        for b_id in sorted(by_building, key=_natural_key):
            b_name = building_names.get(b_id, "")
            b_banner = f"Building {b_id} — {b_name}" if b_name else f"Building {b_id}"
            b_row = _append_safe_row(sheet, [b_banner], bold=True)
            sheet.merge_cells(start_row=b_row, start_column=1, end_row=b_row, end_column=detail_cols)
            sheet.row_dimensions[b_row].height = 22
            for col_idx in range(1, detail_cols + 1):
                c = sheet.cell(row=b_row, column=col_idx)
                c.fill = p["building_fill"]
                c.font = p["building_font"]
                c.border = p["border"]
                c.alignment = p["left"]

            by_room = defaultdict(list)
            for seat in by_building[b_id]:
                by_room[str(seat.room_id)].append(seat)

            sorted_room_ids = sorted(
                by_room,
                key=lambda rid: (_floor_sort_key(b_id, rid), _natural_key(rid)),
            )
            for r_id in sorted_room_ids:
                room_seats = sorted(
                    by_room[r_id],
                    key=lambda s: (
                        s.start,
                        int(s.row),
                        int(s.column),
                        _natural_key(s.roll_no),
                    ),
                )
                courses_str = ", ".join(
                    sorted({str(s.course_code) for s in room_seats}, key=_natural_key)
                )
                fl = room_floors.get((b_id, r_id))
                if inputs is not None and fl is not None:
                    sub_banner = (
                        f"Floor {fl} · Room {b_id}-{r_id} — "
                        f"{len(room_seats)} student(s) ({courses_str})"
                    )
                else:
                    sub_banner = (
                        f"Room {b_id}-{r_id} — "
                        f"{len(room_seats)} student(s) ({courses_str})"
                    )
                sub_row = _append_safe_row(sheet, [sub_banner], bold=True)
                sheet.merge_cells(
                    start_row=sub_row, start_column=1, end_row=sub_row, end_column=detail_cols
                )
                sheet.row_dimensions[sub_row].height = 20
                for col_idx in range(1, detail_cols + 1):
                    c = sheet.cell(row=sub_row, column=col_idx)
                    c.fill = p["group_fill"]
                    c.font = p["group_font"]
                    c.border = p["border"]
                    c.alignment = p["left"]

                _write_detail_header_row(sheet)

                for idx, seat in enumerate(room_seats):
                    start_s = format_time(seat.start)
                    end_s = _lookup_end_time(
                        exact_end, fallback_end, day, seat.start, seat.course_code, start_s
                    )
                    sec, teacher = meta_map.get(str(seat.course_code), ("", ""))
                    room_str = f"{seat.building_id}-{seat.room_id}"
                    row_vals = [
                        start_s,
                        end_s,
                        str(seat.course_code),
                        _display_optional(sec),
                        _display_optional(teacher),
                        room_str,
                        int(seat.row),
                        int(seat.column),
                        str(seat.roll_no),
                        str(seat.name),
                    ]
                    _append_styled_data_row(
                        sheet,
                        row_vals,
                        col_widths,
                        detail_styles,
                        left_cols=(5, 6, 10),
                        text_cols=(9,),
                        is_zebra=(idx % 2 == 1),
                    )

                _append_blank_spacer_row(sheet)

    # ------------------------------------------------------------------
    # Sheet 1 (active on open): Seating Plan — all dates with student names
    # ------------------------------------------------------------------
    plan_sheet = workbook.active
    plan_sheet.title = "Seating Plan"
    plan_col_widths = [9, 9, 12, 14, 24, 14, 7, 7, 14, 28]

    _append_safe_row(plan_sheet, ["Smart Exam Planner — Detailed Seating Plan"], bold=True)
    plan_sheet.merge_cells(f"A1:{detail_last_col}1")
    plan_sheet.row_dimensions[1].height = 28
    for col_idx in range(1, detail_cols + 1):
        c = plan_sheet.cell(row=1, column=col_idx)
        c.fill = p["title_fill"]
        c.font = p["title_font"]
        c.alignment = p["left"]
    _append_blank_spacer_row(plan_sheet)

    if not days or not seats:
        _write_detail_header_row(plan_sheet)
    else:
        for day in days:
            day_seats = [s for s in seats if s.date == day]
            date_banner = (
                f"{day.isoformat()} ({day.strftime('%A')}) — "
                f"{len(day_seats)} student seatings"
            )
            d_row = _append_safe_row(plan_sheet, [date_banner], bold=True)
            plan_sheet.merge_cells(
                start_row=d_row, start_column=1, end_row=d_row, end_column=detail_cols
            )
            plan_sheet.row_dimensions[d_row].height = 24
            for col_idx in range(1, detail_cols + 1):
                c = plan_sheet.cell(row=d_row, column=col_idx)
                c.fill = p["date_fill"]
                c.font = p["day_title_font"]
                c.border = p["border"]
                c.alignment = p["left"]

            if day_seats:
                _write_day_blocks(plan_sheet, day, day_seats, plan_col_widths)
            else:
                _append_blank_spacer_row(plan_sheet)

    for idx, width in enumerate(plan_col_widths, start=1):
        plan_sheet.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)
    plan_sheet.freeze_panes = "A2"
    _configure_print_landscape(plan_sheet)

    # ------------------------------------------------------------------
    # Sheets 2..N: One sheet per Date (YYYY-MM-DD), separated by Building -> Floor -> Room
    # ------------------------------------------------------------------
    for day in days:
        sheet = workbook.create_sheet(day.isoformat())
        col_widths = [9, 9, 12, 14, 24, 14, 7, 7, 14, 28]
        day_seats = [s for s in seats if s.date == day]

        title_text = (
            f"{day.isoformat()} ({day.strftime('%A')}) — "
            f"{len(day_seats)} student seat assignment(s)"
        )
        _append_safe_row(sheet, [title_text], bold=True)
        sheet.merge_cells(f"A1:{detail_last_col}1")
        sheet.row_dimensions[1].height = 24
        for col_idx in range(1, detail_cols + 1):
            c = sheet.cell(row=1, column=col_idx)
            c.fill = p["title_fill"]
            c.font = p["day_title_font"]
            c.alignment = p["left"]
        _append_blank_spacer_row(sheet)

        if not day_seats:
            _write_detail_header_row(sheet)
        else:
            _write_day_blocks(sheet, day, day_seats, col_widths)

        for idx, width in enumerate(col_widths, start=1):
            sheet.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)
        sheet.freeze_panes = "A2"
        _configure_print_landscape(sheet)

    # ------------------------------------------------------------------
    # Last Sheet: Summary (Overview KPIs, Daily Totals, Room Schedule)
    # ------------------------------------------------------------------
    summary = workbook.create_sheet("Summary")
    summary_cols = 11
    summary_last_col = get_column_letter(summary_cols)
    summary_col_widths = [16, 22, 9, 12, 9, 9, 12, 14, 24, 16, 16]

    _append_safe_row(summary, ["Smart Exam Planner — Detailed Seating Plan"])
    summary.merge_cells(f"A1:{summary_last_col}1")
    summary.row_dimensions[1].height = 28
    for col_idx in range(1, summary_cols + 1):
        c = summary.cell(row=1, column=col_idx)
        c.fill = p["title_fill"]
        c.font = p["title_font"]
        c.alignment = p["left"]

    _append_safe_row(summary, ["Verified seating plan organized by Date, Building, Floor, and Room"])
    summary.merge_cells(f"A2:{summary_last_col}2")
    summary.row_dimensions[2].height = 20
    for col_idx in range(1, summary_cols + 1):
        c = summary.cell(row=2, column=col_idx)
        c.fill = p["sub_fill"]
        c.font = p["sub_font"]
        c.alignment = p["left"]
    _append_blank_spacer_row(summary)

    summary_metrics = [
        ("Sessions", len({(s.date, s.start) for s in seats})),
        ("Buildings", len({s.building_id for s in seats})),
        ("Rooms used", len({(s.building_id, s.room_id) for s in seats})),
        ("Exam days", len(days)),
        ("Distinct students", len({s.roll_no for s in seats})),
        ("Total seatings", len(seats)),
    ]
    for idx, (lbl, val) in enumerate(summary_metrics):
        r = _append_safe_row(summary, [lbl, val])
        summary.row_dimensions[r].height = 20
        summary_col_widths[0] = max(summary_col_widths[0], len(str(lbl)) + 3)
        summary_col_widths[1] = max(summary_col_widths[1], len(str(val)) + 3)
        c1, c2 = summary.cell(row=r, column=1), summary.cell(row=r, column=2)
        c1.font = BOLD
        c1.alignment = p["left"]
        c2.alignment = p["right"]
        for c in (c1, c2):
            c.border = p["border"]
            if idx % 2 == 1:
                c.fill = p["zebra_fill"]

    _append_blank_spacer_row(summary)
    hdr_r = _append_safe_row(summary, ["Date", "Students seated"], bold=True)
    summary.row_dimensions[hdr_r].height = 21
    for col_idx in (1, 2):
        c = summary.cell(row=hdr_r, column=col_idx)
        c.fill = p["hdr_fill"]
        c.font = p["hdr_font"]
        c.border = p["border"]
        c.alignment = p["center"] if col_idx == 1 else p["right"]

    for idx, day in enumerate(days):
        count = sum(1 for s in seats if s.date == day)
        r = _append_safe_row(summary, [day.isoformat(), count])
        summary.row_dimensions[r].height = 19
        summary_col_widths[0] = max(summary_col_widths[0], len(day.isoformat()) + 3)
        summary_col_widths[1] = max(summary_col_widths[1], len(str(count)) + 3)
        c1, c2 = summary.cell(row=r, column=1), summary.cell(row=r, column=2)
        c1.alignment = p["center"]
        c2.alignment = p["right"]
        for c in (c1, c2):
            c.border = p["border"]
            if idx % 2 == 1:
                c.fill = p["zebra_fill"]

    # Room Schedule grouped & sorted by Date -> Building -> Floor -> Room
    _append_blank_spacer_row(summary)
    rs_title_row = _append_safe_row(summary, ["Room Schedule"], bold=True)
    summary.merge_cells(
        start_row=rs_title_row, start_column=1, end_row=rs_title_row, end_column=summary_cols
    )
    summary.row_dimensions[rs_title_row].height = 24
    for col_idx in range(1, summary_cols + 1):
        c = summary.cell(row=rs_title_row, column=col_idx)
        c.fill = p["title_fill"]
        c.font = p["section_font"]
        c.border = p["border"]
        c.alignment = p["left"]

    rs_headers = [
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
    rs_hdr_row = _append_safe_row(summary, rs_headers, bold=True)
    summary.row_dimensions[rs_hdr_row].height = 21
    for col_idx, hdr_text in enumerate(rs_headers, start=1):
        summary_col_widths[col_idx - 1] = max(summary_col_widths[col_idx - 1], len(hdr_text) + 3)
        c = summary.cell(row=rs_hdr_row, column=col_idx)
        c.fill = p["hdr_fill"]
        c.font = p["hdr_font"]
        c.border = p["border"]
        c.alignment = p["left"] if col_idx in (2, 4, 7, 9, 11) else p["center"]

    room_groups = defaultdict(list)
    for seat in seats:
        room_groups[
            (seat.date, seat.building_id, seat.room_id, seat.start, seat.course_code)
        ].append(seat)

    for day in days:
        day_keys = sorted(
            (k for k in room_groups if k[0] == day),
            key=lambda k: (
                _natural_key(k[1]),
                _floor_sort_key(k[1], k[2]),
                _natural_key(k[2]),
                k[3],
                _natural_key(k[4]),
            ),
        )
        if not day_keys:
            continue
        day_total = sum(len(room_groups[k]) for k in day_keys)
        banner_text = (
            f"{day.isoformat()} ({day.strftime('%A')}) — "
            f"{len(day_keys)} room-course block(s) · {day_total} student seatings"
        )
        day_row = _append_safe_row(summary, [banner_text], bold=True)
        summary.merge_cells(
            start_row=day_row, start_column=1, end_row=day_row, end_column=summary_cols
        )
        summary.row_dimensions[day_row].height = 20
        for col_idx in range(1, summary_cols + 1):
            c = summary.cell(row=day_row, column=col_idx)
            c.fill = p["group_fill"]
            c.font = p["group_font"]
            c.border = p["border"]
            c.alignment = p["left"]

        for idx, key in enumerate(day_keys):
            _, b_id, r_id, start_t, course = key
            grp = room_groups[key]
            b_name = building_names.get(str(b_id), "")
            b_display = f"{b_id} — {b_name}" if b_name else str(b_id)
            fl = room_floors.get((str(b_id), str(r_id)))
            fl_display = int(fl) if fl is not None else "—"
            start_s = format_time(start_t)
            end_s = _lookup_end_time(exact_end, fallback_end, day, start_t, course, start_s)
            sec, teacher = meta_map.get(str(course), ("", ""))
            room_s = f"{b_id}-{r_id}"
            rows_used = ", ".join(str(r) for r in sorted({int(s.row) for s in grp}))
            row_vals = [
                day.isoformat(),
                b_display,
                fl_display,
                room_s,
                start_s,
                end_s,
                str(course),
                _display_optional(sec),
                _display_optional(teacher),
                int(len(grp)),
                rows_used,
            ]
            r_idx = _append_safe_row(summary, row_vals)
            summary.row_dimensions[r_idx].height = 19
            for col_idx, val in enumerate(row_vals, start=1):
                summary_col_widths[col_idx - 1] = max(
                    summary_col_widths[col_idx - 1], len(str(val)) + 3
                )
                c = summary.cell(row=r_idx, column=col_idx)
                c.border = p["border"]
                c.alignment = p["left"] if col_idx in (2, 4, 7, 9, 11) else p["center"]
                if idx % 2 == 1:
                    c.fill = p["zebra_fill"]
        _append_blank_spacer_row(summary)

    for idx, width in enumerate(summary_col_widths, start=1):
        summary.column_dimensions[get_column_letter(idx)].width = min(width, MAX_COL_WIDTH)
    _configure_print_landscape(summary)

    workbook.active = 0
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
