"""PDF visual report export for verified timetables and seating plans (zero streamlit/cloud imports).

Generates crisp multi-page vector PDFs:
  - Timetable PDF: KPI overview, Okabe-Ito color-coded Calendar grid, and day-broken Schedule table.
  - Seating PDF: KPI overview, day-broken Room schedule, printable Room seat maps, and Student seats roster.
"""

from __future__ import annotations

import io
import re
from collections import defaultdict
from typing import Any, Iterable, Optional

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.backends.backend_pdf import PdfPages  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

from core import theme  # noqa: E402
from core.models import ExamInputs, SeatAssignment, TimetableEntry, format_time  # noqa: E402

PAGE_WIDTH = 11.69  # A4 landscape inches
PAGE_HEIGHT = 8.27
DATES_PER_GRID = 7
MARGIN_X = 0.035
CONTENT_W = 0.93


def _draw_page_header(
    ax: Any,
    title: str,
    subtitle: str,
    footer: str,
) -> None:
    """Render consistent sleek top header bar and clean bottom footer on [0, 1]^2."""
    header_box = FancyBboxPatch(
        (MARGIN_X, 0.895),
        CONTENT_W,
        0.072,
        boxstyle="round,pad=0,rounding_size=0.010",
        facecolor="#1E293B",
        edgecolor="none",
        transform=ax.transAxes,
    )
    ax.add_patch(header_box)

    # Crisp indigo-teal bottom accent bar
    ax.add_patch(
        plt.Rectangle(
            (MARGIN_X, 0.891),
            CONTENT_W * 0.55,
            0.004,
            facecolor="#4F46E5",
            edgecolor="none",
            transform=ax.transAxes,
        )
    )
    ax.add_patch(
        plt.Rectangle(
            (MARGIN_X + CONTENT_W * 0.55, 0.891),
            CONTENT_W * 0.45,
            0.004,
            facecolor="#0F766E",
            edgecolor="none",
            transform=ax.transAxes,
        )
    )

    ax.text(
        MARGIN_X + 0.018,
        0.941,
        title,
        fontsize=14.5,
        fontweight="bold",
        color="#FFFFFF",
        va="center",
        ha="left",
        transform=ax.transAxes,
    )
    ax.text(
        MARGIN_X + 0.018,
        0.911,
        subtitle,
        fontsize=9.0,
        color="#CBD5E1",
        va="center",
        ha="left",
        transform=ax.transAxes,
    )

    # Footer divider + aligned labels
    ax.plot(
        [MARGIN_X, MARGIN_X + CONTENT_W],
        [0.044, 0.044],
        color="#CBD5E1",
        linewidth=0.7,
        transform=ax.transAxes,
    )
    ax.text(
        MARGIN_X,
        0.025,
        "Smart Exam Planner",
        fontsize=8,
        color="#64748B",
        va="center",
        ha="left",
        transform=ax.transAxes,
    )
    ax.text(
        MARGIN_X + CONTENT_W,
        0.025,
        footer,
        fontsize=8,
        color="#64748B",
        va="center",
        ha="right",
        transform=ax.transAxes,
    )


def _draw_kpi_strip(ax: Any, items: list[tuple[str, str]], top_y: float = 0.870) -> float:
    """Draw equal-width KPI cards with top accent stripes and return y below the strip."""
    count = max(1, len(items))
    gap = 0.014
    card_w = (CONTENT_W - gap * (count - 1)) / count
    card_h = 0.072
    bottom_y = top_y - card_h

    for idx, (label, val) in enumerate(items):
        x0 = MARGIN_X + idx * (card_w + gap)
        box = FancyBboxPatch(
            (x0, bottom_y),
            card_w,
            card_h,
            boxstyle="round,pad=0,rounding_size=0.008",
            facecolor="#F8FAFC",
            edgecolor="#CBD5E1",
            linewidth=0.9,
            transform=ax.transAxes,
        )
        ax.add_patch(box)
        ax.add_patch(
            plt.Rectangle(
                (x0, top_y - 0.004),
                card_w,
                0.004,
                facecolor="#4F46E5" if idx % 2 == 0 else "#0F766E",
                edgecolor="none",
                transform=ax.transAxes,
            )
        )
        ax.text(
            x0 + 0.012,
            top_y - 0.024,
            label,
            fontsize=8.0,
            fontweight="bold",
            color="#475569",
            va="center",
            ha="left",
            transform=ax.transAxes,
        )
        ax.text(
            x0 + 0.012,
            bottom_y + 0.023,
            val,
            fontsize=12.0,
            fontweight="bold",
            color="#0F172A",
            va="center",
            ha="left",
            transform=ax.transAxes,
        )
    return bottom_y - 0.022


def _draw_calendar_grid_chunk(
    pdf: PdfPages,
    entries: list[TimetableEntry],
    dates_chunk: list[Any],
    sessions: list[tuple[int, str]],
    colors: dict[str, dict[str, Any]],
    subtitle: str,
    kpis: Optional[list[tuple[str, str]]],
    page_num: int,
) -> None:
    """Render one page containing the visual Calendar grid for up to DATES_PER_GRID dates."""
    fig = plt.figure(figsize=(PAGE_WIDTH, PAGE_HEIGHT))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")
    _draw_page_header(
        ax,
        "Exam Timetable — Overview & Calendar Grid",
        subtitle,
        f"Calendar grid · Page {page_num}",
    )

    grid_top = _draw_kpi_strip(ax, kpis) if kpis else 0.865
    ax.text(
        MARGIN_X,
        grid_top,
        "Calendar grid",
        fontsize=11.5,
        fontweight="bold",
        color="#0F172A",
        va="top",
        ha="left",
        transform=ax.transAxes,
    )
    grid_top -= 0.028

    n_cols = 1 + len(dates_chunk)
    sess_col_w = min(0.14, CONTENT_W * 0.20)
    date_col_w = (CONTENT_W - sess_col_w) / max(1, len(dates_chunk))

    grid_bottom = 0.065
    avail_h = max(0.20, grid_top - grid_bottom)
    header_h = min(0.056, avail_h * 0.16)
    row_h = min(0.135, (avail_h - header_h) / max(1, len(sessions)))
    total_h = header_h + len(sessions) * row_h

    col_xs = [MARGIN_X]
    for i in range(len(dates_chunk)):
        col_xs.append(MARGIN_X + sess_col_w + i * date_col_w)
    col_ws = [sess_col_w] + [date_col_w] * len(dates_chunk)
    headers = ["Session"] + [f"{d.isoformat()}\n({d.strftime('%a')})" for d in dates_chunk]

    # Header & session-column background strips (low artist count)
    ax.add_patch(
        plt.Rectangle(
            (MARGIN_X, grid_top - header_h),
            CONTENT_W,
            header_h,
            facecolor="#0F172A",
            edgecolor="none",
            transform=ax.transAxes,
        )
    )
    ax.add_patch(
        plt.Rectangle(
            (MARGIN_X, grid_top - total_h),
            sess_col_w,
            len(sessions) * row_h,
            facecolor="#F8FAFC",
            edgecolor="none",
            transform=ax.transAxes,
        )
    )

    for c_idx in range(n_cols):
        ax.text(
            col_xs[c_idx] + col_ws[c_idx] / 2,
            grid_top - header_h / 2,
            headers[c_idx],
            fontsize=8.6,
            fontweight="bold",
            color="#FFFFFF",
            va="center",
            ha="center",
            transform=ax.transAxes,
        )

    for r_idx, (sess_idx, start_str) in enumerate(sessions):
        y_top = grid_top - header_h - r_idx * row_h
        y_bot = y_top - row_h
        sess_label = f"S{sess_idx + 1} · {start_str}" if sess_idx >= 0 else start_str
        ax.text(
            col_xs[0] + col_ws[0] / 2,
            y_bot + row_h / 2,
            sess_label,
            fontsize=8.6,
            fontweight="bold",
            color="#0F172A",
            va="center",
            ha="center",
            transform=ax.transAxes,
        )

        for d_idx, day in enumerate(dates_chunk):
            c_idx = d_idx + 1
            matching = sorted(
                (
                    e
                    for e in entries
                    if e.date == day
                    and e.session_index == sess_idx
                    and format_time(e.start) == start_str
                ),
                key=lambda x: x.course_code,
            )
            if not matching:
                ax.text(
                    col_xs[c_idx] + col_ws[c_idx] / 2,
                    y_bot + row_h / 2,
                    "—",
                    fontsize=9,
                    color="#94A3B8",
                    va="center",
                    ha="center",
                    transform=ax.transAxes,
                )
                continue

            n_chips = len(matching)
            pad_x = 0.008
            pad_y = 0.006
            chip_w = col_ws[c_idx] - 2 * pad_x
            chip_h = min(0.036, (row_h - pad_y * (n_chips + 1)) / max(1, n_chips))
            total_chips_h = n_chips * chip_h + (n_chips - 1) * pad_y
            start_chip_y = y_bot + (row_h + total_chips_h) / 2 - chip_h

            for m_idx, entry in enumerate(matching):
                cy = start_chip_y - m_idx * (chip_h + pad_y)
                palette = colors[entry.course_code]
                chip = FancyBboxPatch(
                    (col_xs[c_idx] + pad_x, cy),
                    chip_w,
                    chip_h,
                    boxstyle="round,pad=0,rounding_size=0.007",
                    facecolor=palette["bg"],
                    edgecolor="#0F172A" if "dashed" not in palette["border"] else "#475569",
                    linewidth=0.75,
                    linestyle="--" if "dashed" in palette["border"] else "-",
                    transform=ax.transAxes,
                )
                ax.add_patch(chip)
                chip_txt = f"{entry.course_code} ({int(entry.student_count)})"
                ax.text(
                    col_xs[c_idx] + col_ws[c_idx] / 2,
                    cy + chip_h / 2,
                    chip_txt,
                    fontsize=7.8 if n_chips <= 2 else 6.8,
                    fontweight="bold",
                    color=palette["fg"],
                    va="center",
                    ha="center",
                    transform=ax.transAxes,
                )

    # Lightweight grid lines
    y_grid_bot = grid_top - total_h
    for r_idx in range(len(sessions) + 1):
        y_line = grid_top - header_h - r_idx * row_h
        ax.plot([MARGIN_X, MARGIN_X + CONTENT_W], [y_line, y_line], color="#CBD5E1", linewidth=0.8, transform=ax.transAxes)
    for x_line in col_xs + [MARGIN_X + CONTENT_W]:
        ax.plot([x_line, x_line], [y_grid_bot, grid_top], color="#CBD5E1", linewidth=0.8, transform=ax.transAxes)

    pdf.savefig(fig)
    plt.close(fig)


def _draw_grouped_daily_tables(
    pdf: PdfPages,
    page_title: str,
    subtitle: str,
    footer_prefix: str,
    cols: list[str],
    col_widths: list[float],
    col_aligns: list[str],
    day_sections: list[tuple[Any, str, list[tuple[list[str], str]]]],
    start_page_num: int,
    kpis: Optional[list[tuple[str, str]]] = None,
) -> int:
    """Render flush-aligned day-broken tables using lightweight row strips + grid lines."""
    row_h = 0.028
    header_h = 0.031
    day_banner_h = 0.035
    bottom_limit = 0.062

    # Normalize col_widths to exact CONTENT_W so banners and tables align flush
    w_sum = sum(col_widths)
    norm_widths = [w * CONTENT_W / w_sum for w in col_widths]

    page_num = start_page_num
    fig = plt.figure(figsize=(PAGE_WIDTH, PAGE_HEIGHT))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")
    _draw_page_header(
        ax,
        page_title,
        subtitle,
        f"{footer_prefix} · Page {page_num}",
    )
    cursor_y = _draw_kpi_strip(ax, kpis) if kpis else 0.865

    def _draw_header_row(y_pos: float) -> float:
        ax.add_patch(
            plt.Rectangle(
                (MARGIN_X, y_pos - header_h),
                CONTENT_W,
                header_h,
                facecolor="#0F172A",
                edgecolor="none",
                transform=ax.transAxes,
            )
        )
        x = MARGIN_X
        for col_name, w, align in zip(cols, norm_widths, col_aligns):
            tx = x + 0.009 if align == "left" else x + w / 2
            ax.text(
                tx,
                y_pos - header_h / 2,
                col_name,
                fontsize=8.5,
                fontweight="bold",
                color="#FFFFFF",
                va="center",
                ha=align,
                transform=ax.transAxes,
            )
            x += w
        return y_pos - header_h

    def _stroke_table_grid(top_y: float, bot_y: float, row_count: int) -> None:
        # Outer box + horizontal row lines + column dividers
        x = MARGIN_X
        for _w in norm_widths[:-1]:
            x += _w
            ax.plot([x, x], [bot_y, top_y], color="#CBD5E1", linewidth=0.65, transform=ax.transAxes)
        for r_i in range(row_count + 1):
            y_l = top_y - header_h - r_i * row_h
            ax.plot([MARGIN_X, MARGIN_X + CONTENT_W], [y_l, y_l], color="#CBD5E1", linewidth=0.65, transform=ax.transAxes)
        ax.plot([MARGIN_X, MARGIN_X], [bot_y, top_y], color="#94A3B8", linewidth=0.8, transform=ax.transAxes)
        ax.plot([MARGIN_X + CONTENT_W, MARGIN_X + CONTENT_W], [bot_y, top_y], color="#94A3B8", linewidth=0.8, transform=ax.transAxes)

    def _new_page() -> float:
        nonlocal fig, ax, page_num
        pdf.savefig(fig)
        plt.close(fig)
        page_num += 1
        fig = plt.figure(figsize=(PAGE_WIDTH, PAGE_HEIGHT))
        ax = fig.add_axes([0, 0, 1, 1])
        ax.axis("off")
        _draw_page_header(
            ax,
            f"{page_title} (continued)",
            subtitle,
            f"{footer_prefix} · Page {page_num}",
        )
        return 0.865

    for _day, banner_text, row_specs in day_sections:
        needed_h = day_banner_h + header_h + min(len(row_specs), 4) * row_h + 0.020
        if cursor_y - needed_h < bottom_limit and cursor_y < 0.82:
            cursor_y = _new_page()

        # Flush day banner (pad=0, exact MARGIN_X and CONTENT_W)
        banner = FancyBboxPatch(
            (MARGIN_X, cursor_y - day_banner_h),
            CONTENT_W,
            day_banner_h,
            boxstyle="round,pad=0,rounding_size=0.006",
            facecolor="#EEF2FF",
            edgecolor="#C7D2FE",
            linewidth=0.9,
            transform=ax.transAxes,
        )
        ax.add_patch(banner)
        ax.add_patch(
            plt.Rectangle(
                (MARGIN_X, cursor_y - day_banner_h),
                0.005,
                day_banner_h,
                facecolor="#4F46E5",
                edgecolor="none",
                transform=ax.transAxes,
            )
        )
        ax.text(
            MARGIN_X + 0.015,
            cursor_y - day_banner_h / 2,
            banner_text,
            fontsize=9.6,
            fontweight="bold",
            color="#312E81",
            va="center",
            ha="left",
            transform=ax.transAxes,
        )
        cursor_y -= day_banner_h + 0.005

        block_top = cursor_y
        cursor_y = _draw_header_row(cursor_y)
        rows_on_page = 0

        for values, bg in row_specs:
            if cursor_y - row_h < bottom_limit:
                _stroke_table_grid(block_top, cursor_y, rows_on_page)
                cursor_y = _new_page()
                block_top = cursor_y
                cursor_y = _draw_header_row(cursor_y)
                rows_on_page = 0

            if bg != "#FFFFFF":
                ax.add_patch(
                    plt.Rectangle(
                        (MARGIN_X, cursor_y - row_h),
                        CONTENT_W,
                        row_h,
                        facecolor=bg,
                        edgecolor="none",
                        transform=ax.transAxes,
                    )
                )

            x = MARGIN_X
            for val, w, align in zip(values, norm_widths, col_aligns):
                tx = x + 0.009 if align == "left" else x + w / 2
                ax.text(
                    tx,
                    cursor_y - row_h / 2,
                    val,
                    fontsize=8.2,
                    color="#0F172A",
                    va="center",
                    ha=align,
                    transform=ax.transAxes,
                )
                x += w
            cursor_y -= row_h
            rows_on_page += 1

        _stroke_table_grid(block_top, cursor_y, rows_on_page)
        cursor_y -= 0.020

    pdf.savefig(fig)
    plt.close(fig)
    return page_num + 1


def _draw_daily_tables(
    pdf: PdfPages,
    entries: list[TimetableEntry],
    subtitle: str,
    start_page_num: int,
) -> int:
    """Render the timetable Schedule table broken clearly by every changing day."""
    by_day: dict[Any, list[TimetableEntry]] = defaultdict(list)
    for entry in entries:
        by_day[entry.date].append(entry)

    sections = []
    for day in sorted(by_day):
        day_entries = sorted(
            by_day[day], key=lambda e: (e.start, e.session_index, e.course_code)
        )
        total_students = sum(int(e.student_count) for e in day_entries)
        banner_text = (
            f"{day.isoformat()} ({day.strftime('%A')}) — "
            f"{len(day_entries)} exam(s) · {total_students} student seats"
        )
        rows = []
        for idx, entry in enumerate(day_entries):
            bg = "#FEF3C7" if entry.pinned else ("#FFFFFF" if idx % 2 == 0 else "#F8FAFC")
            rows.append(
                (
                    [
                        str(entry.session_index + 1 if entry.session_index >= 0 else idx + 1),
                        format_time(entry.start),
                        format_time(entry.end),
                        str(entry.course_code),
                        str(int(entry.student_count)),
                        "Yes" if entry.pinned else "No",
                    ],
                    bg,
                )
            )
        sections.append((day, banner_text, rows))

    return _draw_grouped_daily_tables(
        pdf=pdf,
        page_title="Daily Schedule Breakdown",
        subtitle=subtitle,
        footer_prefix="Daily schedule",
        cols=["Session", "Start", "End", "Course", "Students", "Moved by you"],
        col_widths=[0.10, 0.11, 0.11, 0.33, 0.12, 0.16],
        col_aligns=["center", "center", "center", "left", "center", "center"],
        day_sections=sections,
        start_page_num=start_page_num,
    )


def timetable_pdf(
    timetable: Iterable[TimetableEntry],
    skipped: Iterable[str] = (),
    method: str = "",  # kept for signature compatibility; omitted from visual header
    duration_seconds: Optional[float] = None,  # kept for compatibility; omitted from visual header
) -> bytes:
    """Render a multi-page PDF visual report of the Calendar grid and day-broken Schedule table."""
    del method, duration_seconds
    entries = list(timetable)
    skipped_list = [str(s) for s in skipped]
    buffer = io.BytesIO()

    with PdfPages(buffer) as pdf:
        if not entries:
            fig = plt.figure(figsize=(PAGE_WIDTH, PAGE_HEIGHT))
            ax = fig.add_axes([0, 0, 1, 1])
            ax.axis("off")
            _draw_page_header(
                ax,
                "Exam Timetable",
                "No scheduled exams",
                "Page 1",
            )
            ax.text(
                0.5,
                0.5,
                "No exams are currently scheduled in this timetable.",
                fontsize=12,
                color="#475569",
                ha="center",
                va="center",
                transform=ax.transAxes,
            )
            pdf.savefig(fig)
            plt.close(fig)
            return buffer.getvalue()

        dates = sorted({e.date for e in entries})
        sessions = sorted({(e.session_index, format_time(e.start)) for e in entries})
        colors = theme.course_color_map(e.course_code for e in entries)
        skip_part = f" · Skipped: {', '.join(skipped_list)}" if skipped_list else ""
        subtitle = (
            f"{dates[0].isoformat()} to {dates[-1].isoformat()} · "
            f"{len(entries)} exam(s) · Verified schedule{skip_part}"
        )

        total_seats = sum(int(e.student_count) for e in entries)
        moved_count = sum(1 for e in entries if e.pinned)
        kpis = [
            ("Exam days", str(len(dates))),
            ("Exams scheduled", str(len(entries))),
            ("Total exam seats", str(total_seats)),
            ("Edited manually", str(moved_count)),
        ]

        page_num = 1
        for offset in range(0, len(dates), DATES_PER_GRID):
            chunk = dates[offset : offset + DATES_PER_GRID]
            _draw_calendar_grid_chunk(
                pdf,
                entries,
                chunk,
                sessions,
                colors,
                subtitle,
                kpis if offset == 0 else None,
                page_num,
            )
            page_num += 1

        _draw_daily_tables(pdf, entries, subtitle, page_num)

    return buffer.getvalue()


def _natural_roll_key(roll_no: str) -> list[Any]:
    parts = re.split(r"(\d+)", str(roll_no).strip())
    return [int(p) if p.isdigit() else p.casefold() for p in parts]


def _draw_room_seat_map_page(
    pdf: PdfPages,
    day: Any,
    start_str: str,
    room_obj: Any,
    sess_seats: list[SeatAssignment],
    blocked_pos: set[tuple[int, int]],
    colors: dict[str, dict[str, Any]],
    subtitle: str,
    page_num: int,
) -> None:
    """Render one crisp printable room seat map page with FRONT bar, Okabe-Ito seats, and legend."""
    fig = plt.figure(figsize=(PAGE_WIDTH, PAGE_HEIGHT))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")

    room_label = f"{room_obj.building_id}-{room_obj.room_id}"
    rows = max(1, int(room_obj.rows))
    cols = max(1, int(room_obj.columns))
    cap = rows * cols
    courses_in_room = ", ".join(sorted({s.course_code for s in sess_seats}))

    _draw_page_header(
        ax,
        f"Room Seat Map — {room_label} ({day.isoformat()} · {start_str})",
        subtitle,
        f"Room seat map · Page {page_num}",
    )

    # Compact room summary strip
    ax.text(
        MARGIN_X,
        0.868,
        f"Floor {room_obj.floor} · {len(sess_seats)} / {cap} seats occupied · Courses: {courses_in_room}",
        fontsize=9.5,
        fontweight="bold",
        color="#334155",
        va="center",
        ha="left",
        transform=ax.transAxes,
    )

    left = 0.05
    total_w = 0.90
    front_y = 0.805
    front_h = 0.038
    front_box = FancyBboxPatch(
        (left, front_y),
        total_w,
        front_h,
        boxstyle="round,pad=0,rounding_size=0.008",
        facecolor="#F1F5F9",
        edgecolor="#94A3B8",
        linewidth=1.0,
        linestyle="--",
        transform=ax.transAxes,
    )
    ax.add_patch(front_box)
    ax.text(
        0.5,
        front_y + front_h / 2,
        "FRONT OF ROOM",
        fontsize=9.5,
        fontweight="bold",
        color="#475569",
        va="center",
        ha="center",
        transform=ax.transAxes,
    )

    seats_by_pos = {(s.row, s.column): s for s in sess_seats}
    grid_top = 0.782
    grid_bot = 0.145
    row_lbl_w = 0.045
    col_hdr_h = 0.034
    cell_gap_x = 0.006
    cell_gap_y = 0.008
    cell_w = min(0.11, (total_w - row_lbl_w - cell_gap_x * max(0, cols - 1)) / cols)
    cell_h = min(0.085, (grid_top - grid_bot - col_hdr_h - cell_gap_y * max(0, rows - 1)) / rows)
    used_w = row_lbl_w + cols * cell_w + max(0, cols - 1) * cell_gap_x
    x_start = left + (total_w - used_w) / 2.0

    for c in range(1, cols + 1):
        cx = x_start + row_lbl_w + (c - 1) * (cell_w + cell_gap_x)
        ax.text(
            cx + cell_w / 2,
            grid_top - col_hdr_h / 2,
            f"C{c}",
            fontsize=8.5,
            fontweight="bold",
            color="#475569",
            va="center",
            ha="center",
            transform=ax.transAxes,
        )

    for r in range(1, rows + 1):
        cy = grid_top - col_hdr_h - r * cell_h - (r - 1) * cell_gap_y
        row_has_student = any((r, c) in seats_by_pos for c in range(1, cols + 1))
        ax.text(
            x_start + row_lbl_w / 2,
            cy + cell_h / 2,
            f"R{r}",
            fontsize=8.8,
            fontweight="bold",
            color="#475569",
            va="center",
            ha="center",
            transform=ax.transAxes,
        )
        for c in range(1, cols + 1):
            cx = x_start + row_lbl_w + (c - 1) * (cell_w + cell_gap_x)
            if (r, c) in blocked_pos:
                patch = FancyBboxPatch(
                    (cx, cy),
                    cell_w,
                    cell_h,
                    boxstyle="round,pad=0,rounding_size=0.006",
                    facecolor="#E2E8F0",
                    edgecolor="#94A3B8",
                    linewidth=0.9,
                    hatch="///",
                    transform=ax.transAxes,
                )
                ax.add_patch(patch)
                ax.text(
                    cx + cell_w / 2,
                    cy + cell_h / 2,
                    "X",
                    fontsize=9,
                    fontweight="bold",
                    color="#0F172A",
                    va="center",
                    ha="center",
                    transform=ax.transAxes,
                )
            elif (r, c) in seats_by_pos:
                seat = seats_by_pos[(r, c)]
                palette = colors[seat.course_code]
                patch = FancyBboxPatch(
                    (cx, cy),
                    cell_w,
                    cell_h,
                    boxstyle="round,pad=0,rounding_size=0.006",
                    facecolor=palette["bg"],
                    edgecolor="#0F172A" if "dashed" not in palette["border"] else "#475569",
                    linewidth=0.9,
                    linestyle="--" if "dashed" in palette["border"] else "-",
                    transform=ax.transAxes,
                )
                ax.add_patch(patch)
                label = f"{seat.roll_no}\n{seat.course_code}"
                ax.text(
                    cx + cell_w / 2,
                    cy + cell_h / 2,
                    label,
                    fontsize=7.2 if cols <= 8 else 6.2,
                    fontweight="bold",
                    color=palette["fg"],
                    va="center",
                    ha="center",
                    transform=ax.transAxes,
                )
            else:
                patch = FancyBboxPatch(
                    (cx, cy),
                    cell_w,
                    cell_h,
                    boxstyle="round,pad=0,rounding_size=0.006",
                    facecolor="#F8FAFC",
                    edgecolor="#CBD5E1",
                    linewidth=0.8,
                    linestyle="--",
                    transform=ax.transAxes,
                )
                ax.add_patch(patch)
                ax.text(
                    cx + cell_w / 2,
                    cy + cell_h / 2,
                    "—" if row_has_student else "empty",
                    fontsize=7.5,
                    color="#94A3B8",
                    va="center",
                    ha="center",
                    transform=ax.transAxes,
                )

    # Legend strip (cleanly wrapped across up to 2 rows if needed)
    legend_y = 0.082
    lx = left
    for _code, palette in colors.items():
        item_w = min(0.18, 0.045 + 0.007 * len(palette["legend_label"]))
        if lx + item_w > 0.95:
            lx = left
            legend_y -= 0.032
        sw = FancyBboxPatch(
            (lx, legend_y),
            0.016,
            0.022,
            boxstyle="round,pad=0,rounding_size=0.003",
            facecolor=palette["bg"],
            edgecolor="#0F172A",
            linewidth=0.7,
            transform=ax.transAxes,
        )
        ax.add_patch(sw)
        ax.text(
            lx + 0.022,
            legend_y + 0.011,
            palette["legend_label"],
            fontsize=8.2,
            color="#0F172A",
            va="center",
            ha="left",
            transform=ax.transAxes,
        )
        lx += item_w

    for label_txt, fc, hatch in (("Blocked (X)", "#E2E8F0", "///"), ("Empty / gap", "#F8FAFC", "")):
        if lx + 0.14 > 0.95:
            lx = left
            legend_y -= 0.032
        sw = FancyBboxPatch(
            (lx, legend_y),
            0.016,
            0.022,
            boxstyle="round,pad=0,rounding_size=0.003",
            facecolor=fc,
            edgecolor="#94A3B8",
            linewidth=0.7,
            hatch=hatch,
            transform=ax.transAxes,
        )
        ax.add_patch(sw)
        ax.text(
            lx + 0.022,
            legend_y + 0.011,
            label_txt,
            fontsize=8.2,
            color="#475569",
            va="center",
            ha="left",
            transform=ax.transAxes,
        )
        lx += 0.14

    pdf.savefig(fig)
    plt.close(fig)


def seating_pdf(
    timetable: Iterable[TimetableEntry],
    seating: Iterable[SeatAssignment],
    inputs: ExamInputs,
    method: str = "",  # kept for signature compatibility; omitted from visual header
    duration_seconds: Optional[float] = None,  # kept for compatibility; omitted from visual header
) -> bytes:
    """Render a multi-page PDF visual report for Seating Arrangement."""
    del method, duration_seconds
    entries = list(timetable)
    seats = list(seating)
    buffer = io.BytesIO()

    with PdfPages(buffer) as pdf:
        if not seats:
            fig = plt.figure(figsize=(PAGE_WIDTH, PAGE_HEIGHT))
            ax = fig.add_axes([0, 0, 1, 1])
            ax.axis("off")
            _draw_page_header(
                ax,
                "Exam Seating Plan",
                "No seating assignments",
                "Page 1",
            )
            ax.text(
                0.5,
                0.5,
                "No seat assignments are present in this plan.",
                fontsize=12,
                color="#475569",
                ha="center",
                va="center",
                transform=ax.transAxes,
            )
            pdf.savefig(fig)
            plt.close(fig)
            return buffer.getvalue()

        dates = sorted({s.date for s in seats})
        sessions = sorted({(s.date, s.start) for s in seats})
        rooms_used = sorted({(s.building_id, s.room_id) for s in seats})
        subtitle = (
            f"{dates[0].isoformat()} to {dates[-1].isoformat()} · "
            f"{len(rooms_used)} room(s) · {len(seats)} seatings · Verified plan"
        )

        kpis = [
            ("Sessions", str(len(sessions))),
            ("Rooms used", str(len(rooms_used))),
            ("Distinct students", str(len({s.roll_no for s in seats}))),
            ("Total seatings", str(len(seats))),
        ]

        end_by_exam = {(e.date, e.start, e.course_code): format_time(e.end) for e in entries}
        room_lookup = {(r.building_id, r.room_id): r for r in inputs.rooms}
        blocked_by_room: dict[tuple[str, str], set[tuple[int, int]]] = defaultdict(set)
        for b in inputs.blocked:
            blocked_by_room[(b.building_id, b.room_id)].add((b.row, b.column))

        # 1. Day-broken Room schedule
        room_groups: dict[tuple[Any, str, str, str, str], list[SeatAssignment]] = defaultdict(list)
        for s in seats:
            room_groups[(s.date, format_time(s.start), s.building_id, s.room_id, s.course_code)].append(s)

        room_sections = []
        for day in dates:
            day_keys = sorted(k for k in room_groups if k[0] == day)
            day_total = sum(len(room_groups[k]) for k in day_keys)
            banner_text = (
                f"{day.isoformat()} ({day.strftime('%A')}) — "
                f"{len(day_keys)} room-course block(s) · {day_total} student seatings"
            )
            rows = []
            for idx, key in enumerate(day_keys):
                _, start_s, b_id, r_id, course = key
                grp = room_groups[key]
                rows_used = ", ".join(str(r) for r in sorted({s.row for s in grp}))
                end_s = end_by_exam.get((day, grp[0].start, course), start_s)
                bg = "#FFFFFF" if idx % 2 == 0 else "#F8FAFC"
                rows.append(
                    (
                        [start_s, end_s, f"{b_id}-{r_id}", course, str(len(grp)), rows_used],
                        bg,
                    )
                )
            room_sections.append((day, banner_text, rows))

        page_num = _draw_grouped_daily_tables(
            pdf=pdf,
            page_title="Exam Seating Plan — Room Schedule",
            subtitle=subtitle,
            footer_prefix="Room schedule",
            cols=["Start", "End", "Room", "Course", "Seated", "Rows used"],
            col_widths=[0.11, 0.11, 0.17, 0.22, 0.10, 0.22],
            col_aligns=["center", "center", "left", "left", "center", "left"],
            day_sections=room_sections,
            start_page_num=1,
            kpis=kpis,
        )

        # 2. Room seat map pages
        by_sess_room: dict[tuple[Any, Any, str, str], list[SeatAssignment]] = defaultdict(list)
        for s in seats:
            by_sess_room[(s.date, s.start, s.building_id, s.room_id)].append(s)

        for day, start_t in sessions:
            sess_courses = sorted({s.course_code for s in seats if s.date == day and s.start == start_t})
            colors = theme.course_color_map(sess_courses)
            for b_id, r_id in sorted(
                {(k[2], k[3]) for k in by_sess_room if k[0] == day and k[1] == start_t}
            ):
                room_obj = room_lookup.get((b_id, r_id))
                if room_obj is None:
                    continue
                _draw_room_seat_map_page(
                    pdf=pdf,
                    day=day,
                    start_str=format_time(start_t),
                    room_obj=room_obj,
                    sess_seats=by_sess_room[(day, start_t, b_id, r_id)],
                    blocked_pos=blocked_by_room.get((b_id, r_id), set()),
                    colors=colors,
                    subtitle=subtitle,
                    page_num=page_num,
                )
                page_num += 1

        # 3. Day-broken Student seats roster (no accessibility flags)
        student_sections = []
        for day in dates:
            day_seats = sorted(
                (s for s in seats if s.date == day),
                key=lambda s: (_natural_roll_key(s.roll_no), s.start, s.course_code),
            )
            banner_text = (
                f"{day.isoformat()} ({day.strftime('%A')}) — "
                f"{len(day_seats)} student seat assignment(s)"
            )
            rows = []
            for idx, s in enumerate(day_seats):
                start_s = format_time(s.start)
                end_s = end_by_exam.get((day, s.start, s.course_code), start_s)
                bg = "#FFFFFF" if idx % 2 == 0 else "#F8FAFC"
                rows.append(
                    (
                        [
                            start_s,
                            end_s,
                            str(s.course_code),
                            f"{s.building_id}-{s.room_id}",
                            str(int(s.row)),
                            str(int(s.column)),
                            str(s.roll_no),
                            str(s.name),
                        ],
                        bg,
                    )
                )
            student_sections.append((day, banner_text, rows))

        _draw_grouped_daily_tables(
            pdf=pdf,
            page_title="Daily Student Seats Roster",
            subtitle=subtitle,
            footer_prefix="Student seats",
            cols=["Start", "End", "Course", "Room", "Row", "Seat", "Roll No", "Name"],
            col_widths=[0.08, 0.08, 0.12, 0.14, 0.07, 0.07, 0.13, 0.24],
            col_aligns=["center", "center", "left", "left", "center", "center", "center", "left"],
            day_sections=student_sections,
            start_page_num=page_num,
        )

    return buffer.getvalue()
