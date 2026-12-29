"""PDF visual report export for verified timetables and seating plans (zero streamlit/cloud imports).

Generates crisp multi-page visual vector PDFs:
  - Timetable PDF: KPI overview and Okabe-Ito color-coded Calendar grid.
  - Seating PDF: printable Room seat maps (one page per session and room).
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

    if subtitle:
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
    else:
        ax.text(
            MARGIN_X + 0.018,
            0.931,
            title,
            fontsize=14.5,
            fontweight="bold",
            color="#FFFFFF",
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


def _blend_with_white(hex_color: str, factor: float = 0.85) -> str:
    """Blend a #RRGGBB hex color toward white by ``factor`` (0 = original, 1 = white)."""
    cleaned = str(hex_color).strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    if len(cleaned) != 6:
        return "#F8FAFC"
    r = int(cleaned[0:2], 16)
    g = int(cleaned[2:4], 16)
    b = int(cleaned[4:6], 16)
    f = max(0.0, min(1.0, float(factor)))
    nr = int(round(r + (255 - r) * f))
    ng = int(round(g + (255 - g) * f))
    nb = int(round(b + (255 - b) * f))
    return f"#{nr:02X}{ng:02X}{nb:02X}"


def _draw_kpi_strip(ax: Any, items: list[tuple[str, str]], top_y: float = 0.870) -> float:
    """Draw equal-width KPI cards with top accent stripes and return y below the strip."""
    count = max(1, len(items))
    gap = 0.015
    card_w = (CONTENT_W - gap * (count - 1)) / count
    card_h = 0.074
    bottom_y = top_y - card_h

    for idx, (label, val) in enumerate(items):
        x0 = MARGIN_X + idx * (card_w + gap)
        accent = "#4F46E5" if idx % 2 == 0 else "#0F766E"
        box = FancyBboxPatch(
            (x0, bottom_y),
            card_w,
            card_h,
            boxstyle="round,pad=0,rounding_size=0.009",
            facecolor="#FFFFFF",
            edgecolor="#E2E8F0",
            linewidth=0.95,
            transform=ax.transAxes,
            zorder=2,
        )
        ax.add_patch(box)
        ax.add_patch(
            FancyBboxPatch(
                (x0 + 0.001, top_y - 0.0055),
                card_w - 0.002,
                0.0055,
                boxstyle="round,pad=0,rounding_size=0.003",
                facecolor=accent,
                edgecolor="none",
                transform=ax.transAxes,
                zorder=3,
            )
        )
        ax.text(
            x0 + 0.014,
            top_y - 0.025,
            label,
            fontsize=7.6,
            fontweight="bold",
            color="#64748B",
            va="center",
            ha="left",
            transform=ax.transAxes,
            zorder=4,
        )
        ax.text(
            x0 + 0.014,
            bottom_y + 0.024,
            val,
            fontsize=13.5,
            fontweight="bold",
            color="#0F172A",
            va="center",
            ha="left",
            transform=ax.transAxes,
            zorder=4,
        )
    return bottom_y - 0.024


def _draw_calendar_grid_chunk(
    pdf: PdfPages,
    entries: list[TimetableEntry],
    dates_chunk: list[Any],
    sessions: list[tuple[int, str]],
    colors: dict[str, dict[str, Any]],
    subtitle: str,
    kpis: Optional[list[tuple[str, str]]],
    page_num: int,
    section_by_course: Optional[dict[str, str]] = None,
    venue_by_course: Optional[dict[str, str]] = None,
) -> None:
    """Render one page containing the visual Calendar grid for up to DATES_PER_GRID dates.

    Shows Course, optional Section, student count, and optional venue (Building/Floor/Room).
    Teacher names are intentionally omitted from visual diagrams to keep layouts crisp.
    """
    sec_map = section_by_course or {}
    venue_map = venue_by_course or {}
    has_venues = any(bool(venue_map.get(e.course_code)) for e in entries)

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
    sess_col_w = min(0.145, CONTENT_W * 0.19)
    date_col_w = (CONTENT_W - sess_col_w) / max(1, len(dates_chunk))

    grid_bottom = 0.085
    avail_h = max(0.20, grid_top - grid_bottom)
    header_h = min(0.062, avail_h * 0.18)
    row_h = min(0.20 if has_venues else 0.16, (avail_h - header_h) / max(1, len(sessions)))
    total_h = header_h + len(sessions) * row_h
    y_grid_bot = grid_top - total_h

    col_xs = [MARGIN_X]
    for i in range(len(dates_chunk)):
        col_xs.append(MARGIN_X + sess_col_w + i * date_col_w)
    col_ws = [sess_col_w] + [date_col_w] * len(dates_chunk)

    # Outer rounded frame around the entire calendar grid
    ax.add_patch(
        FancyBboxPatch(
            (MARGIN_X, y_grid_bot),
            CONTENT_W,
            total_h,
            boxstyle="round,pad=0,rounding_size=0.008",
            facecolor="#FFFFFF",
            edgecolor="#CBD5E1",
            linewidth=1.0,
            transform=ax.transAxes,
            zorder=1,
        )
    )

    # Header strip with subtle indigo bottom accent line
    ax.add_patch(
        FancyBboxPatch(
            (MARGIN_X, grid_top - header_h),
            CONTENT_W,
            header_h,
            boxstyle="round,pad=0,rounding_size=0.006",
            facecolor="#0F172A",
            edgecolor="none",
            transform=ax.transAxes,
            zorder=2,
        )
    )
    ax.add_patch(
        plt.Rectangle(
            (MARGIN_X, grid_top - header_h),
            CONTENT_W,
            0.0028,
            facecolor="#6366F1",
            edgecolor="none",
            transform=ax.transAxes,
            zorder=3,
        )
    )

    # Subtle alternating row bands
    for r_idx in range(len(sessions)):
        y_top = grid_top - header_h - r_idx * row_h
        y_bot = y_top - row_h
        row_bg = "#FFFFFF" if r_idx % 2 == 0 else "#F8FAFC"
        ax.add_patch(
            plt.Rectangle(
                (MARGIN_X + 0.001, y_bot + 0.001),
                CONTENT_W - 0.002,
                row_h - 0.001,
                facecolor=row_bg,
                edgecolor="none",
                transform=ax.transAxes,
                zorder=1.5,
            )
        )
        # Slightly cooler tint on session column
        ax.add_patch(
            plt.Rectangle(
                (MARGIN_X + 0.001, y_bot + 0.001),
                sess_col_w - 0.001,
                row_h - 0.001,
                facecolor="#F1F5F9" if r_idx % 2 == 1 else "#F8FAFC",
                edgecolor="none",
                transform=ax.transAxes,
                zorder=1.6,
            )
        )

    # Header labels (two-line styling for dates)
    ax.text(
        col_xs[0] + col_ws[0] / 2,
        grid_top - header_h / 2,
        "Session",
        fontsize=8.8,
        fontweight="bold",
        color="#FFFFFF",
        va="center",
        ha="center",
        transform=ax.transAxes,
        zorder=4,
    )
    for d_idx, day in enumerate(dates_chunk):
        c_idx = d_idx + 1
        cx = col_xs[c_idx] + col_ws[c_idx] / 2
        ax.text(
            cx,
            grid_top - header_h * 0.36,
            day.isoformat(),
            fontsize=8.8,
            fontweight="bold",
            color="#FFFFFF",
            va="center",
            ha="center",
            transform=ax.transAxes,
            zorder=4,
        )
        ax.text(
            cx,
            grid_top - header_h * 0.72,
            f"({day.strftime('%a')})",
            fontsize=7.5,
            color="#CBD5E1",
            va="center",
            ha="center",
            transform=ax.transAxes,
            zorder=4,
        )

    for r_idx, (sess_idx, start_str) in enumerate(sessions):
        y_top = grid_top - header_h - r_idx * row_h
        y_bot = y_top - row_h
        sess_label = f"S{sess_idx + 1} · {start_str}" if sess_idx >= 0 else start_str

        # Styled session pill
        pill_w = min(col_ws[0] - 0.018, 0.112)
        pill_h = min(0.044, row_h * 0.56)
        pill_x = col_xs[0] + (col_ws[0] - pill_w) / 2
        pill_y = y_bot + (row_h - pill_h) / 2
        ax.add_patch(
            FancyBboxPatch(
                (pill_x, pill_y),
                pill_w,
                pill_h,
                boxstyle="round,pad=0,rounding_size=0.008",
                facecolor="#EEF2FF",
                edgecolor="#C7D2FE",
                linewidth=0.85,
                transform=ax.transAxes,
                zorder=3,
            )
        )
        ax.text(
            col_xs[0] + col_ws[0] / 2,
            y_bot + row_h / 2,
            sess_label,
            fontsize=8.4,
            fontweight="bold",
            color="#312E81",
            va="center",
            ha="center",
            transform=ax.transAxes,
            zorder=4,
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
                    fontsize=9.5,
                    color="#94A3B8",
                    va="center",
                    ha="center",
                    transform=ax.transAxes,
                    zorder=3,
                )
                continue

            n_chips = len(matching)
            pad_x = 0.0085
            pad_y = 0.0065
            chip_w = col_ws[c_idx] - 2 * pad_x
            max_chip_h = 0.072 if has_venues else 0.044
            chip_h = max(0.020, min(max_chip_h, (row_h - pad_y * (n_chips + 1)) / max(1, n_chips)))
            total_chips_h = n_chips * chip_h + (n_chips - 1) * pad_y
            start_chip_y = y_bot + (row_h + total_chips_h) / 2 - chip_h

            for m_idx, entry in enumerate(matching):
                cx0 = col_xs[c_idx] + pad_x
                cy = start_chip_y - m_idx * (chip_h + pad_y)
                palette = colors[entry.course_code]
                base_bg = palette["bg"]
                soft_bg = _blend_with_white(base_bg, 0.86)
                soft_border = _blend_with_white(base_bg, 0.45)

                # Soft-tinted exam card
                chip = FancyBboxPatch(
                    (cx0, cy),
                    chip_w,
                    chip_h,
                    boxstyle="round,pad=0,rounding_size=0.007",
                    facecolor=soft_bg,
                    edgecolor=soft_border,
                    linewidth=0.85,
                    linestyle="--" if "dashed" in palette["border"] else "-",
                    transform=ax.transAxes,
                    zorder=3,
                )
                ax.add_patch(chip)

                # Left Okabe-Ito color accent bar
                bar_w = min(0.0055, chip_w * 0.04)
                ax.add_patch(
                    FancyBboxPatch(
                        (cx0 + 0.0005, cy + 0.0015),
                        bar_w,
                        max(0.004, chip_h - 0.003),
                        boxstyle="round,pad=0,rounding_size=0.002",
                        facecolor=base_bg,
                        edgecolor="none",
                        transform=ax.transAxes,
                        zorder=4,
                    )
                )

                sec_val = str(sec_map.get(entry.course_code) or getattr(entry, "section", "") or "").strip()
                venue_txt = str(venue_map.get(entry.course_code) or "").strip()
                title_txt = f"{entry.course_code} ({sec_val})" if sec_val else entry.course_code
                count_txt = str(int(entry.student_count))

                inner_left = cx0 + bar_w + 0.0075
                badge_w = min(0.032, chip_w * 0.22)
                badge_h = min(0.022, chip_h * 0.42 if venue_txt and chip_h >= 0.032 else chip_h * 0.68)
                badge_x = cx0 + chip_w - badge_w - 0.006

                if venue_txt and chip_h >= 0.032:
                    top_line_y = cy + chip_h * 0.66
                    bot_line_y = cy + chip_h * 0.30
                    if len(venue_txt) > 30:
                        venue_txt = venue_txt[:29] + "…"
                    ax.text(
                        inner_left,
                        top_line_y,
                        title_txt,
                        fontsize=7.6 if n_chips <= 2 else 6.5,
                        fontweight="bold",
                        color="#0F172A",
                        va="center",
                        ha="left",
                        transform=ax.transAxes,
                        zorder=5,
                    )
                    # Student count pill
                    ax.add_patch(
                        FancyBboxPatch(
                            (badge_x, top_line_y - badge_h / 2),
                            badge_w,
                            badge_h,
                            boxstyle="round,pad=0,rounding_size=0.005",
                            facecolor=base_bg,
                            edgecolor="none",
                            transform=ax.transAxes,
                            zorder=4,
                        )
                    )
                    ax.text(
                        badge_x + badge_w / 2,
                        top_line_y,
                        count_txt,
                        fontsize=6.8 if n_chips <= 2 else 5.8,
                        fontweight="bold",
                        color=palette["fg"],
                        va="center",
                        ha="center",
                        transform=ax.transAxes,
                        zorder=5,
                    )
                    ax.text(
                        inner_left,
                        bot_line_y,
                        venue_txt,
                        fontsize=6.4 if n_chips <= 2 else 5.5,
                        color="#475569",
                        va="center",
                        ha="left",
                        transform=ax.transAxes,
                        zorder=5,
                    )
                else:
                    mid_y = cy + chip_h / 2
                    ax.text(
                        inner_left,
                        mid_y,
                        title_txt,
                        fontsize=7.6 if n_chips <= 2 else 6.4,
                        fontweight="bold",
                        color="#0F172A",
                        va="center",
                        ha="left",
                        transform=ax.transAxes,
                        zorder=5,
                    )
                    ax.add_patch(
                        FancyBboxPatch(
                            (badge_x, mid_y - badge_h / 2),
                            badge_w,
                            badge_h,
                            boxstyle="round,pad=0,rounding_size=0.005",
                            facecolor=base_bg,
                            edgecolor="none",
                            transform=ax.transAxes,
                            zorder=4,
                        )
                    )
                    ax.text(
                        badge_x + badge_w / 2,
                        mid_y,
                        count_txt,
                        fontsize=6.7 if n_chips <= 2 else 5.6,
                        fontweight="bold",
                        color=palette["fg"],
                        va="center",
                        ha="center",
                        transform=ax.transAxes,
                        zorder=5,
                    )

    # Soft inner divider lines
    for r_idx in range(1, len(sessions)):
        y_line = grid_top - header_h - r_idx * row_h
        ax.plot(
            [MARGIN_X, MARGIN_X + CONTENT_W],
            [y_line, y_line],
            color="#E2E8F0",
            linewidth=0.8,
            transform=ax.transAxes,
            zorder=2.5,
        )
    for x_line in col_xs[1:]:
        ax.plot(
            [x_line, x_line],
            [y_grid_bot, grid_top - header_h],
            color="#E2E8F0",
            linewidth=0.8,
            transform=ax.transAxes,
            zorder=2.5,
        )

    # Compact Course Color Key strip below the grid when vertical space permits
    if y_grid_bot >= 0.13:
        chunk_dates = set(dates_chunk)
        key_codes = sorted({e.course_code for e in entries if e.date in chunk_dates})
        if key_codes:
            strip_top = min(y_grid_bot - 0.025, 0.165)
            strip_h = 0.056
            strip_bot = max(0.062, strip_top - strip_h)
            ax.add_patch(
                FancyBboxPatch(
                    (MARGIN_X, strip_bot),
                    CONTENT_W,
                    strip_top - strip_bot,
                    boxstyle="round,pad=0,rounding_size=0.007",
                    facecolor="#F8FAFC",
                    edgecolor="#E2E8F0",
                    linewidth=0.8,
                    transform=ax.transAxes,
                    zorder=2,
                )
            )
            ax.text(
                MARGIN_X + 0.014,
                (strip_top + strip_bot) / 2,
                "Color key",
                fontsize=7.6,
                fontweight="bold",
                color="#475569",
                va="center",
                ha="left",
                transform=ax.transAxes,
                zorder=3,
            )
            max_items = 10
            shown_codes = key_codes[:max_items]
            start_x = MARGIN_X + 0.095
            avail_w = CONTENT_W - 0.11
            slot_w = avail_w / max(1, min(len(shown_codes), 6))
            per_row = max(1, min(6, len(shown_codes)))
            n_rows_key = (len(shown_codes) + per_row - 1) // per_row
            for idx, code in enumerate(shown_codes):
                r_k = idx // per_row
                c_k = idx % per_row
                kx = start_x + c_k * slot_w
                if n_rows_key == 1:
                    ky = (strip_top + strip_bot) / 2
                else:
                    ky = strip_top - 0.016 - r_k * ((strip_top - strip_bot - 0.032) / max(1, n_rows_key - 1))
                pal = colors[code]
                ax.add_patch(
                    FancyBboxPatch(
                        (kx, ky - 0.006),
                        0.010,
                        0.012,
                        boxstyle="round,pad=0,rounding_size=0.002",
                        facecolor=pal["bg"],
                        edgecolor="none",
                        transform=ax.transAxes,
                        zorder=3,
                    )
                )
                sec_val = str(sec_map.get(code) or "").strip()
                k_label = f"{code} ({sec_val})" if sec_val else code
                if len(k_label) > 18:
                    k_label = k_label[:17] + "…"
                ax.text(
                    kx + 0.014,
                    ky,
                    k_label,
                    fontsize=7.0,
                    fontweight="bold",
                    color="#1E293B",
                    va="center",
                    ha="left",
                    transform=ax.transAxes,
                    zorder=3,
                )
            if len(key_codes) > max_items:
                ax.text(
                    MARGIN_X + CONTENT_W - 0.012,
                    strip_bot + 0.012,
                    f"+{len(key_codes) - max_items} more",
                    fontsize=6.5,
                    color="#64748B",
                    va="center",
                    ha="right",
                    transform=ax.transAxes,
                    zorder=3,
                )

    pdf.savefig(fig)
    plt.close(fig)


def timetable_pdf(
    timetable: Iterable[TimetableEntry],
    skipped: Iterable[str] = (),
    method: str = "",  # kept for signature compatibility; omitted from visual header
    duration_seconds: Optional[float] = None,  # kept for compatibility; omitted from visual header
    inputs: Optional[ExamInputs] = None,
    allocations: Optional[dict[str, Any]] = None,
) -> bytes:
    """Render a multi-page visual PDF of the KPI overview and Okabe-Ito Calendar grid."""
    del method, duration_seconds
    entries = list(timetable)
    skipped_list = [str(s) for s in skipped]
    buffer = io.BytesIO()

    section_by_course: dict[str, str] = {}
    for e in entries:
        sec = str(getattr(e, "section", "") or "").strip()
        if sec:
            section_by_course[e.course_code] = sec
    if inputs is not None:
        for c in getattr(inputs, "courses", ()):
            sec = str(getattr(c, "section", "") or "").strip()
            if sec:
                section_by_course[c.course_code] = sec

    venue_by_course: dict[str, str] = {}
    rooms_used = 0
    if isinstance(allocations, dict):
        by_course = allocations.get("by_course") or {}
        for code, info in by_course.items():
            if isinstance(info, dict):
                v_short = str(info.get("venue_short") or info.get("room_display") or "").strip()
                if v_short:
                    venue_by_course[str(code)] = v_short
        rooms_used = int(allocations.get("rooms_used") or 0)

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
        kpis = [
            ("Exam days", str(len(dates))),
            ("Exams scheduled", str(len(entries))),
            ("Total exam seats", str(total_seats)),
        ]
        if rooms_used > 0:
            kpis.append(("Rooms assigned", str(rooms_used)))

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
                section_by_course=section_by_course,
                venue_by_course=venue_by_course,
            )
            page_num += 1

    return buffer.getvalue()


def _natural_key(text: Any) -> list[tuple[int, Any]]:
    """Natural sort key that compares embedded numbers numerically."""
    parts = re.split(r"(\d+)", str(text).strip())
    return [(0, int(p)) if p.isdigit() else (1, p.casefold()) for p in parts]


def _draw_room_seat_map_page(
    pdf: PdfPages,
    day: Any,
    start_str: str,
    end_str: str,
    room_obj: Any,
    building_name: str,
    sess_seats: list[SeatAssignment],
    blocked_pos: set[tuple[int, int]],
    colors: dict[str, dict[str, Any]],
    subtitle: str,
    page_num: int,
    section_by_course: Optional[dict[str, str]] = None,
) -> None:
    """Render one crisp printable room seat map page with FRONT bar, Okabe-Ito seats, and legend.

    Shows Section alongside Course when available; Teacher names are intentionally omitted.
    """
    sec_map = section_by_course or {}
    fig = plt.figure(figsize=(PAGE_WIDTH, PAGE_HEIGHT))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.axis("off")

    b_id = str(room_obj.building_id)
    r_id = str(room_obj.room_id)
    floor_num = int(room_obj.floor)
    b_name = str(building_name or "").strip()
    building_display = f"{b_id} ({b_name})" if b_name else b_id
    rows = max(1, int(room_obj.rows))
    cols = max(1, int(room_obj.columns))
    cap = rows * cols
    courses_in_room = ", ".join(
        f"{code} ({sec_map[code]})" if sec_map.get(code) else code
        for code in sorted({s.course_code for s in sess_seats}, key=_natural_key)
    )

    _draw_page_header(
        ax,
        f"Building {building_display} · Floor {floor_num} · Room {r_id}",
        subtitle,
        f"Building {b_id} · Floor {floor_num} · Room {r_id} · Page {page_num}",
    )

    # Concise non-redundant session & occupancy info strip (Building/Floor/Room already in header title)
    info_strip = FancyBboxPatch(
        (MARGIN_X, 0.854),
        CONTENT_W,
        0.029,
        boxstyle="round,pad=0,rounding_size=0.006",
        facecolor="#F8FAFC",
        edgecolor="#CBD5E1",
        linewidth=0.8,
        transform=ax.transAxes,
    )
    ax.add_patch(info_strip)
    info_text = (
        f"Date: {day.isoformat()} · Session: {start_str}–{end_str} · "
        f"Occupancy: {len(sess_seats)} / {cap} · Courses: {courses_in_room}"
    )
    ax.text(
        MARGIN_X + 0.012,
        0.8685,
        info_text,
        fontsize=9.0 if len(info_text) <= 110 else 8.0,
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
    for code, palette in colors.items():
        sec_val = str(sec_map.get(code) or "").strip()
        legend_txt = f"{palette['legend_label']} ({sec_val})" if sec_val else palette["legend_label"]
        item_w = min(0.22, 0.045 + 0.007 * len(legend_txt))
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
            legend_txt,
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
    """Render a multi-page visual PDF containing only printable Room Seat Map pages."""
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

        sessions = sorted({(s.date, s.start) for s in seats})

        end_by_exam = {(e.date, e.start, e.course_code): e.end for e in entries}
        end_by_day_course = {(e.date, e.course_code): e.end for e in entries}
        section_by_course: dict[str, str] = {}
        for e in entries:
            sec = str(getattr(e, "section", "") or "").strip()
            if sec:
                section_by_course[e.course_code] = sec
        for c in getattr(inputs, "courses", ()):
            sec = str(getattr(c, "section", "") or "").strip()
            if sec:
                section_by_course[c.course_code] = sec

        building_names = {b.building_id: str(b.name).strip() for b in inputs.buildings}
        room_lookup = {(r.building_id, r.room_id): r for r in inputs.rooms}
        blocked_by_room: dict[tuple[str, str], set[tuple[int, int]]] = defaultdict(set)
        for b in inputs.blocked:
            blocked_by_room[(b.building_id, b.room_id)].add((b.row, b.column))

        by_sess_room: dict[tuple[Any, Any, str, str], list[SeatAssignment]] = defaultdict(list)
        for s in seats:
            by_sess_room[(s.date, s.start, s.building_id, s.room_id)].append(s)

        page_num = 1
        for day, start_t in sessions:
            sess_courses = sorted({s.course_code for s in seats if s.date == day and s.start == start_t})
            colors = theme.course_color_map(sess_courses)
            sess_rooms = [
                (k[2], k[3])
                for k in by_sess_room
                if k[0] == day and k[1] == start_t and (k[2], k[3]) in room_lookup
            ]
            sess_rooms.sort(
                key=lambda br: (
                    _natural_key(br[0]),
                    int(room_lookup[br].floor),
                    _natural_key(br[1]),
                )
            )
            for b_id, r_id in sess_rooms:
                room_obj = room_lookup[(b_id, r_id)]
                room_seats = by_sess_room[(day, start_t, b_id, r_id)]
                room_ends = []
                for s in room_seats:
                    if (day, start_t, s.course_code) in end_by_exam:
                        room_ends.append(end_by_exam[(day, start_t, s.course_code)])
                    elif (day, s.course_code) in end_by_day_course:
                        room_ends.append(end_by_day_course[(day, s.course_code)])
                end_str = format_time(max(room_ends)) if room_ends else format_time(start_t)
                _draw_room_seat_map_page(
                    pdf=pdf,
                    day=day,
                    start_str=format_time(start_t),
                    end_str=end_str,
                    room_obj=room_obj,
                    building_name=building_names.get(b_id, ""),
                    sess_seats=room_seats,
                    blocked_pos=blocked_by_room.get((b_id, r_id), set()),
                    colors=colors,
                    subtitle="",
                    page_num=page_num,
                    section_by_course=section_by_course,
                )
                page_num += 1

    return buffer.getvalue()
