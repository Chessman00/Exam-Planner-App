"""Pure design tokens, contrast helpers, CSS, and inline-SVG/HTML builders.

NO ``streamlit`` import, NO ``cloud`` import, and NO file I/O live here so this
module stays pure constants and string functions.
The web frontend mirrors these tokens in ``web/static/css/styles.css``.
"""

from __future__ import annotations

import html
from typing import Any, Iterable, Optional

# ---------------------------------------------------------------------------
# Palette tokens (WCAG AA >= 4.5:1 in both light and dark modes)
# ---------------------------------------------------------------------------

# 5-hue semantic palette kept under the name THEME for easy inspection/tests.
THEME: dict[str, str] = {
    "primary": "#1E3A5F",  # Prussian / Oxford ink
    "accent": "#7C2D36",   # archival oxblood
    "success": "#1E5631",  # forest slate
    "warning": "#8A4B08",  # muted brass / ochre
    "danger": "#991B1B",   # archival vermilion
}

LIGHT_PALETTE: dict[str, str] = {
    **THEME,
    "bg": "#F6F3EC",
    "card": "#FFFDF9",
    "text": "#1B1917",
    "muted": "#575046",
    "border": "#D5CEC0",
    "soft_surface": "#ECE7DC",
}

DARK_PALETTE: dict[str, str] = {
    "primary": "#8EB1D9",
    "accent": "#E08B93",
    "success": "#7CC490",
    "warning": "#E3B25C",
    "danger": "#EC8888",
    "bg": "#141311",
    "card": "#1E1C19",
    "text": "#F2EDE4",
    "muted": "#C2B9AA",
    "border": "#3B362F",
    "soft_surface": "#272420",
}

# Okabe-Ito colour-blind-safe palette shared between the app seat map and Excel.
OKABE_ITO: tuple[str, ...] = (
    "#E69F00",  # orange
    "#56B4E9",  # sky blue
    "#009E73",  # bluish green
    "#F0E442",  # yellow
    "#0072B2",  # blue
    "#D55E00",  # vermillion
    "#CC79A7",  # reddish purple
    "#999999",  # grey
)

FONT_STACK = "'Source Sans 3', system-ui, -apple-system, 'Segoe UI', sans-serif"
FONT_DISPLAY_STACK = "'Newsreader', 'Source Serif 4', 'Iowan Old Style', 'Palatino Linotype', 'Book Antiqua', Georgia, Cambria, 'Times New Roman', serif"
FONT_MONO_STACK = "'Cascadia Mono', 'SFMono-Regular', 'Liberation Mono', ui-monospace, Consolas, Menlo, monospace"


# ---------------------------------------------------------------------------
# WCAG contrast helpers
# ---------------------------------------------------------------------------

def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) == 3:
        cleaned = "".join(ch * 2 for ch in cleaned)
    return int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)


def _linear_channel(channel: int) -> float:
    s = channel / 255.0
    if s <= 0.03928:
        return s / 12.92
    return ((s + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG 2.1 relative luminance for a ``#RRGGBB`` colour."""
    r, g, b = _hex_to_rgb(hex_color)
    return 0.2126 * _linear_channel(r) + 0.7152 * _linear_channel(g) + 0.0722 * _linear_channel(b)


def contrast_ratio(foreground: str, background: str) -> float:
    """Return the WCAG contrast ratio (1.0 .. 21.0) between two hex colours."""
    l1 = relative_luminance(foreground)
    l2 = relative_luminance(background)
    lighter, darker = (l1, l2) if l1 >= l2 else (l2, l1)
    return (lighter + 0.05) / (darker + 0.05)


def contrast_text_color(bg_hex: str) -> str:
    """Return ``#000000`` or ``#FFFFFF``, whichever gives stronger contrast on ``bg_hex``."""
    return "#000000" if contrast_ratio("#000000", bg_hex) >= contrast_ratio("#FFFFFF", bg_hex) else "#FFFFFF"


def course_color_map(course_codes: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Assign Okabe-Ito colours to courses in sorted order.

    When more than 8 courses appear in one session, the palette cycles and repeats
    receive ``border=True`` plus a legend suffix ``" (2)"``, ``" (3)"``, etc.
    """
    unique = sorted({str(c) for c in course_codes})
    mapping: dict[str, dict[str, Any]] = {}
    for idx, code in enumerate(unique):
        color = OKABE_ITO[idx % len(OKABE_ITO)]
        cycle = (idx // len(OKABE_ITO)) + 1
        suffix = f" ({cycle})" if cycle > 1 else ""
        mapping[code] = {
            "bg": color,
            "fg": contrast_text_color(color),
            "repeat": cycle > 1,
            "border": "2px solid #1B1917" if cycle > 1 else "1px solid rgba(27,25,23,0.22)",
            "legend_label": f"{code}{suffix}",
        }
    return mapping


# ---------------------------------------------------------------------------
# Base CSS (supports light/dark via prefers-color-scheme and Streamlit theme)
# ---------------------------------------------------------------------------

def build_css(font_face_css: str = "") -> str:
    """Return the complete ``<style>`` block for Smart Exam Planner."""
    return f"""
<style>
{font_face_css}

:root {{
  --sep-primary: {LIGHT_PALETTE['primary']};
  --sep-accent: {LIGHT_PALETTE['accent']};
  --sep-success: {LIGHT_PALETTE['success']};
  --sep-warning: {LIGHT_PALETTE['warning']};
  --sep-danger: {LIGHT_PALETTE['danger']};
  --sep-bg: {LIGHT_PALETTE['bg']};
  --sep-card: {LIGHT_PALETTE['card']};
  --sep-text: {LIGHT_PALETTE['text']};
  --sep-muted: {LIGHT_PALETTE['muted']};
  --sep-border: {LIGHT_PALETTE['border']};
  --sep-surface: {LIGHT_PALETTE['soft_surface']};
  --sep-shadow: 0 1px 3px rgba(27, 25, 23, 0.06);
  --sep-radius: 6px;
  --sep-font: {FONT_STACK};
  --sep-font-display: {FONT_DISPLAY_STACK};
  --sep-font-mono: {FONT_MONO_STACK};
}}

/* Dark palette activates explicitly via [data-theme="dark"] or .sep-dark */
:root[data-theme="dark"],
body.sep-dark,
[data-theme="dark"] {{
  --sep-primary: {DARK_PALETTE['primary']};
  --sep-accent: {DARK_PALETTE['accent']};
  --sep-success: {DARK_PALETTE['success']};
  --sep-warning: {DARK_PALETTE['warning']};
  --sep-danger: {DARK_PALETTE['danger']};
  --sep-bg: {DARK_PALETTE['bg']};
  --sep-card: {DARK_PALETTE['card']};
  --sep-text: {DARK_PALETTE['text']};
  --sep-muted: {DARK_PALETTE['muted']};
  --sep-border: {DARK_PALETTE['border']};
  --sep-surface: {DARK_PALETTE['soft_surface']};
  --sep-shadow: none;
}}

/* Box sizing so padding never triggers horizontal overflow at 400 px */
*, *::before, *::after {{ box-sizing: border-box; }}

/* Hide Streamlit footer and deploy menu only — never hide the sidebar toggle */
footer {{ visibility: hidden; height: 0; }}
.stDeployButton, [data-testid="stAppDeployButton"] {{ display: none !important; }}

html, body, [class*="css"] {{
  font-family: var(--sep-font);
  line-height: 1.5;
}}

.block-container {{
  max-width: 1200px;
  padding: 1.5rem 1.5rem 3rem 1.5rem;
  margin: 0 auto;
}}

h1 {{ font-size: 2rem; line-height: 1.25; color: var(--sep-text); }}
h2 {{ font-size: 1.5rem; line-height: 1.3; color: var(--sep-text); }}
h3 {{ font-size: 1.125rem; line-height: 1.35; color: var(--sep-text); }}

/* Top status bar on every page */
.sep-status-bar {{
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
  align-items: center;
  justify-content: space-between;
  padding: 8px 16px;
  margin-bottom: 16px;
  background: var(--sep-card);
  border: 1px solid var(--sep-border);
  border-radius: var(--sep-radius);
  box-shadow: var(--sep-shadow);
  font-size: 0.875rem;
  color: var(--sep-muted);
}}
.sep-status-group {{ display: flex; flex-wrap: wrap; gap: 12px; align-items: center; }}
.sep-pill {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 0.8125rem;
  font-weight: 600;
  border: 1px solid var(--sep-border);
  background: var(--sep-surface);
  color: var(--sep-text);
}}
.sep-pill-ok {{ border-color: var(--sep-success); color: var(--sep-success); background: transparent; }}
.sep-pill-warn {{ border-color: var(--sep-warning); color: var(--sep-warning); background: transparent; }}
.sep-pill-danger {{ border-color: var(--sep-danger); color: var(--sep-danger); background: transparent; }}

/* Hero banner */
.sep-hero {{
  display: flex;
  flex-wrap: wrap;
  gap: 24px;
  align-items: center;
  justify-content: space-between;
  background: var(--sep-primary);
  color: #FFFFFF;
  padding: 32px;
  border-radius: var(--sep-radius);
  border-top: 3px solid var(--sep-accent);
  margin-bottom: 24px;
  box-shadow: var(--sep-shadow);
}}
.sep-hero-text {{ flex: 1 1 260px; min-width: 0; }}
.sep-hero h1 {{ color: #FFFFFF; margin: 0 0 8px 0; font-size: 2rem; }}
.sep-hero p {{ color: rgba(255,255,255,0.95); margin: 0; font-size: 1.05rem; max-width: 560px; }}
.sep-hero-svg {{ flex: 0 1 220px; max-width: 220px; width: 100%; }}
.sep-hero-svg svg {{ width: 100%; height: auto; display: block; }}

/* Tool cards */
.sep-tool-card {{
  background: var(--sep-card);
  border: 1px solid var(--sep-border);
  border-radius: var(--sep-radius);
  padding: 20px;
  box-shadow: var(--sep-shadow);
  transition: transform 180ms ease, box-shadow 180ms ease, border-color 180ms ease;
  margin-bottom: 8px;
}}
.sep-tool-card:hover {{
  transform: translateY(-2px);
  border-color: var(--sep-primary);
}}
.sep-tool-card h3 {{ margin: 8px 0 4px 0; }}
.sep-tool-card p {{ margin: 0; color: var(--sep-muted); font-size: 0.9375rem; }}

/* Connected 3-step How It Works strip */
.sep-how-strip {{
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
  margin: 16px 0 24px 0;
}}
.sep-how-item {{
  background: var(--sep-card);
  color: var(--sep-text);
  border: 1px solid var(--sep-border);
  border-radius: var(--sep-radius);
  padding: 16px;
}}
.sep-how-num {{
  display: inline-flex;
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--sep-primary);
  color: #FFFFFF;
  font-weight: 700;
  font-size: 0.875rem;
  align-items: center;
  justify-content: center;
  margin-bottom: 8px;
}}

/* Stepper */
.stepper {{
  display: flex;
  flex-wrap: nowrap;
  align-items: flex-start;
  justify-content: space-between;
  gap: 4px;
  margin: 8px 0 4px 0;
  overflow-x: auto;
  padding-bottom: 4px;
}}
.stepper .step {{
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  flex: 1 1 84px;
  min-width: 68px;
}}
.stepper .step:not(:last-child)::after {{
  content: "";
  position: absolute;
  top: 16px;
  left: 50%;
  width: 100%;
  height: 2px;
  background: var(--sep-border);
  z-index: 0;
}}
.stepper .step-done:not(:last-child)::after {{
  background: var(--sep-success);
}}
.stepper .circle {{
  position: relative;
  z-index: 1;
  width: 34px;
  height: 34px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 700;
  font-size: 0.875rem;
  border: 2px solid var(--sep-border);
  color: var(--sep-muted);
  background: var(--sep-card);
  transition: background-color 180ms ease, border-color 180ms ease;
}}
.stepper .label {{
  font-size: 0.75rem;
  text-align: center;
  margin-top: 4px;
  color: var(--sep-muted);
}}
.stepper .state-text {{
  font-size: 0.6875rem;
  color: var(--sep-muted);
}}
.stepper .step-done .circle {{ background: #1E5631; border-color: #1E5631; color: #FFFFFF; }}
.stepper .step-done .label {{ color: var(--sep-success); font-weight: 600; }}
.stepper .step-current .circle {{
  background: #1E3A5F;
  border-color: #1E3A5F;
  color: #FFFFFF;
  box-shadow: 0 0 0 3px rgba(30, 58, 95, 0.22);
}}
.stepper .step-current .label {{ color: var(--sep-primary); font-weight: 700; }}
.step-count {{ color: var(--sep-muted); font-size: 0.875rem; margin-bottom: 12px; }}

/* Badges (icon + text, never colour alone) */
.badge {{
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 0.75rem;
  font-weight: 700;
  margin-right: 6px;
}}
.badge-hard {{ background: #991B1B; color: #FFFFFF; }}
.badge-soft {{ background: #8A4B08; color: #FFFFFF; }}
.badge-info {{ background: #1E3A5F; color: #FFFFFF; }}
.badge-ok {{ background: #1E5631; color: #FFFFFF; }}
.issue-line {{ margin: 6px 0; font-size: 0.9375rem; }}

/* Sidebar active link */
.nav-current {{
  background: #1E3A5F;
  color: #FFFFFF;
  border-radius: 4px;
  padding: 8px 12px;
  font-weight: 700;
  margin: 4px 0;
  font-size: 0.9375rem;
}}

/* KPI cards */
.sep-kpi-grid {{
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
  margin: 12px 0 16px 0;
}}
.sep-kpi {{
  background: var(--sep-card);
  border: 1px solid var(--sep-border);
  border-radius: var(--sep-radius);
  padding: 16px;
  box-shadow: var(--sep-shadow);
}}
.sep-kpi-label {{ font-size: 0.75rem; color: var(--sep-muted); text-transform: uppercase; letter-spacing: 0.04em; }}
.sep-kpi-value {{ font-size: 1.375rem; font-weight: 700; color: var(--sep-text); margin-top: 4px; }}

/* Timetable calendar grid */
.sep-scroll-x {{ overflow-x: auto; max-width: 100%; border-radius: var(--sep-radius); }}
.sep-cal-table {{
  width: 100%;
  border-collapse: collapse;
  background: var(--sep-card);
  border: 1px solid var(--sep-border);
  font-size: 0.875rem;
}}
.sep-cal-table th, .sep-cal-table td {{
  border: 1px solid var(--sep-border);
  padding: 8px;
  vertical-align: top;
  text-align: left;
  color: var(--sep-text);
}}
.sep-cal-table th {{ background: var(--sep-surface); color: var(--sep-text); font-weight: 700; }}
.sep-chip {{
  display: inline-block;
  padding: 4px 10px;
  border-radius: 6px;
  margin: 2px 4px 2px 0;
  font-size: 0.8125rem;
  font-weight: 600;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.08);
}}

/* Refined day-break banner for daily tables */
.sep-day-banner {{
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
  padding: 10px 14px;
  margin: 2px 0 10px 0;
  background: var(--sep-surface);
  color: var(--sep-text);
  border: 1px solid var(--sep-border);
  border-left: 4px solid var(--sep-primary);
  border-radius: 8px;
}}
.sep-day-title {{
  font-size: 0.95rem;
  font-weight: 700;
  color: var(--sep-text);
}}
.sep-day-meta {{
  font-size: 0.8125rem;
  color: var(--sep-muted);
  display: inline-flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}}
.sep-slot-strip {{
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 4px 0 12px 0;
}}
.sep-slot-pill {{
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 0.75rem;
  font-weight: 600;
  background: var(--sep-surface);
  color: var(--sep-text);
  border: 1px solid var(--sep-border);
}}

/* Seating HTML/CSS room map */
.sep-room-map {{
  background: var(--sep-card);
  color: var(--sep-text);
  border: 1px solid var(--sep-border);
  border-radius: var(--sep-radius);
  padding: 18px;
  margin: 12px 0;
  box-shadow: var(--sep-shadow);
  overflow-x: auto;
}}
.sep-front-bar {{
  background: var(--sep-surface);
  border: 1px dashed var(--sep-border);
  color: var(--sep-muted);
  text-align: center;
  font-size: 0.75rem;
  font-weight: 700;
  letter-spacing: 0.12em;
  padding: 4px 8px;
  border-radius: 6px;
  margin-bottom: 12px;
}}
.sep-seat-table {{ border-collapse: separate; border-spacing: 6px; margin: 0 auto; }}
.sep-seat-row-label {{ font-size: 0.75rem; font-weight: 700; color: var(--sep-muted); padding-right: 4px; }}
.sep-seat-cell {{
  min-width: 68px;
  height: 36px;
  padding: 2px 6px;
  border-radius: 6px;
  text-align: center;
  font-size: 0.75rem;
  font-weight: 600;
  vertical-align: middle;
  white-space: nowrap;
}}
.sep-seat-blocked {{
  background: repeating-linear-gradient(
    -45deg,
    #CFC8B9,
    #CFC8B9 4px,
    #E3DDD0 4px,
    #E3DDD0 8px
  );
  color: #1B1917;
  border: 1px solid #9A9182;
}}
.sep-seat-empty {{
  background: var(--sep-surface);
  color: var(--sep-muted);
  border: 1px dashed var(--sep-border);
  opacity: 0.6;
}}
.sep-legend {{ display: flex; flex-wrap: wrap; gap: 8px 16px; margin-top: 12px; font-size: 0.8125rem; }}
.sep-legend-item {{ display: inline-flex; align-items: center; gap: 6px; color: var(--sep-text); }}
.sep-swatch {{ display: inline-block; width: 14px; height: 14px; border-radius: 4px; }}

/* Empty state card */
.sep-empty-state {{
  display: flex;
  flex-direction: column;
  align-items: center;
  text-align: center;
  padding: 24px 16px;
  background: var(--sep-card);
  border: 1px dashed var(--sep-border);
  border-radius: var(--sep-radius);
  margin: 12px 0;
  gap: 8px;
}}

/* Responsive breakpoints: 400, 768, 1366, 1920+ */
@media (max-width: 768px) {{
  .block-container {{ padding: 1rem 0.75rem 2rem 0.75rem; }}
  .sep-hero {{ padding: 20px; gap: 16px; }}
  .sep-hero h1 {{ font-size: 1.5rem; }}
  .sep-hero-svg {{ max-width: 180px; }}
  .sep-how-strip {{ grid-template-columns: 1fr; }}
  .sep-status-bar {{ padding: 8px 12px; font-size: 0.8125rem; }}
  .stepper .label, .stepper .state-text {{ display: none; }}
  .stepper .step {{ flex: 1 1 0; min-width: 0; }}
  .stepper .circle {{ width: 30px; height: 30px; font-size: 0.8125rem; }}
}}

@media (max-width: 600px) {{
  .stepper {{ overflow-x: visible; gap: 2px; }}
  .stepper .step {{ flex: 1 1 0; min-width: 0; }}
  .stepper .circle {{ width: 28px; height: 28px; font-size: 0.75rem; }}
  .sep-kpi-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .sep-status-bar {{ word-break: break-word; }}
}}

@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{
    transition-duration: 0.01ms !important;
    animation-duration: 0.01ms !important;
  }}
}}
</style>
"""


CSS = build_css()


# ---------------------------------------------------------------------------
# Pure HTML / inline-SVG builders (zero streamlit imports, safe escaping)
# ---------------------------------------------------------------------------

def hero_svg() -> str:
    """Editorial architectural SVG combining a schedule ledger and room seat plan."""
    return (
        '<svg viewBox="0 0 240 148" width="240" height="148" role="img" '
        'aria-label="Exam schedule ledger and room seating grid illustration" '
        'xmlns="http://www.w3.org/2000/svg">'
        '<rect x="6" y="10" width="106" height="124" rx="3" fill="rgba(255,253,249,0.06)" '
        'stroke="rgba(255,253,249,0.55)" stroke-width="1.25"/>'
        '<line x1="6" y1="30" x2="112" y2="30" stroke="rgba(255,253,249,0.45)" stroke-width="1"/>'
        '<text x="16" y="24" font-size="8" font-weight="600" letter-spacing="1.2" '
        'fill="rgba(255,253,249,0.88)" font-family="monospace">SCHEDULE</text>'
        '<line x1="41" y1="30" x2="41" y2="134" stroke="rgba(255,253,249,0.18)" stroke-width="1"/>'
        '<line x1="76" y1="30" x2="76" y2="134" stroke="rgba(255,253,249,0.18)" stroke-width="1"/>'
        '<line x1="6" y1="62" x2="112" y2="62" stroke="rgba(255,253,249,0.18)" stroke-width="1"/>'
        '<line x1="6" y1="94" x2="112" y2="94" stroke="rgba(255,253,249,0.18)" stroke-width="1"/>'
        '<rect x="13" y="38" width="21" height="16" rx="1.5" fill="#E69F00"/>'
        '<rect x="48" y="38" width="21" height="16" rx="1.5" fill="#56B4E9"/>'
        '<rect x="83" y="38" width="21" height="16" rx="1.5" fill="rgba(255,253,249,0.14)" stroke="rgba(255,253,249,0.3)" stroke-width="0.75"/>'
        '<rect x="13" y="70" width="21" height="16" rx="1.5" fill="rgba(255,253,249,0.14)" stroke="rgba(255,253,249,0.3)" stroke-width="0.75"/>'
        '<rect x="48" y="70" width="21" height="16" rx="1.5" fill="#009E73"/>'
        '<rect x="83" y="70" width="21" height="16" rx="1.5" fill="#F0E442"/>'
        '<rect x="13" y="104" width="56" height="16" rx="1.5" fill="rgba(255,253,249,0.22)" stroke="rgba(255,253,249,0.45)" stroke-width="0.75"/>'
        '<rect x="83" y="104" width="21" height="16" rx="1.5" fill="#CC79A7"/>'
        '<rect x="128" y="10" width="106" height="124" rx="3" fill="rgba(255,253,249,0.06)" '
        'stroke="rgba(255,253,249,0.55)" stroke-width="1.25"/>'
        '<line x1="128" y1="30" x2="234" y2="30" stroke="rgba(255,253,249,0.45)" stroke-width="1"/>'
        '<text x="181" y="24" text-anchor="middle" font-size="8" font-weight="600" letter-spacing="1.4" '
        'fill="rgba(255,253,249,0.88)" font-family="monospace">HALL FRONT</text>'
        '<rect x="139" y="42" width="22" height="16" rx="1.5" fill="#E69F00"/>'
        '<rect x="170" y="42" width="22" height="16" rx="1.5" fill="#E69F00"/>'
        '<rect x="201" y="42" width="22" height="16" rx="1.5" fill="rgba(255,253,249,0.14)" stroke="rgba(255,253,249,0.35)" stroke-dasharray="2 2"/>'
        '<line x1="139" y1="76" x2="223" y2="76" stroke="rgba(255,253,249,0.35)" stroke-width="1" stroke-dasharray="4 3"/>'
        '<text x="181" y="88" text-anchor="middle" font-size="7" letter-spacing="1.2" '
        'fill="rgba(255,253,249,0.65)" font-family="monospace">EMPTY ROW GAP</text>'
        '<rect x="139" y="102" width="22" height="16" rx="1.5" fill="#56B4E9"/>'
        '<rect x="170" y="102" width="22" height="16" rx="1.5" fill="#56B4E9"/>'
        '<rect x="201" y="102" width="22" height="16" rx="1.5" fill="#56B4E9"/>'
        '</svg>'
    )


def empty_state_svg() -> str:
    """Small monochrome architectural SVG shown inside empty states and errors."""
    return (
        '<svg viewBox="0 0 80 64" width="80" height="64" role="img" '
        'aria-label="No data loaded yet" xmlns="http://www.w3.org/2000/svg">'
        '<rect x="12" y="8" width="56" height="48" rx="3" fill="none" '
        'stroke="#787166" stroke-width="1.5" stroke-dasharray="4 3"/>'
        '<line x1="12" y1="20" x2="68" y2="20" stroke="#787166" stroke-width="1.25"/>'
        '<line x1="24" y1="31" x2="56" y2="31" stroke="#787166" stroke-width="1.5" stroke-linecap="round"/>'
        '<line x1="24" y1="41" x2="46" y2="41" stroke="#787166" stroke-width="1.5" stroke-linecap="round"/>'
        '<rect x="50" y="38" width="8" height="8" rx="1" fill="#7C2D36"/>'
        '</svg>'
    )


def build_hero_html(title: str, subtitle: str) -> str:
    """Return HTML for the gradient hero banner with inline SVG."""
    return (
        '<div class="sep-hero">'
        f'<div class="sep-hero-text"><h1>{html.escape(title)}</h1>'
        f'<p>{html.escape(subtitle)}</p></div>'
        f'<div class="sep-hero-svg">{hero_svg()}</div>'
        '</div>'
    )


def build_status_bar_html(
    mode: str,
    worker_status: str,
    worker_healthy: bool,
    current_run_id: Optional[str] = None,
) -> str:
    """Return HTML for the persistent status bar (mode, worker health, run_id)."""
    icon = "&#10003;" if worker_healthy else "&#9888;"
    pill_class = "sep-pill-ok" if worker_healthy else "sep-pill-danger"
    run_label = html.escape(current_run_id) if current_run_id else "None"
    return (
        '<div class="sep-status-bar" role="status" aria-live="polite">'
        '<div class="sep-status-group">'
        f'<span class="sep-pill">Mode: {html.escape(mode.upper())}</span>'
        f'<span class="sep-pill {pill_class}">{icon} Worker: {html.escape(worker_status)}</span>'
        '</div>'
        f'<div class="sep-status-group"><span>Current run: <strong>{run_label}</strong></span></div>'
        '</div>'
    )


def build_stepper_html(current_step: int, steps: list[str]) -> str:
    """Return HTML for the connected 1..N stepper with icon, class, and text label."""
    pieces = ['<div class="stepper" role="list">']
    for number, label in enumerate(steps, start=1):
        if number < current_step:
            state_cls, symbol, state_text = "step-done", "&#10003;", "Done"
        elif number == current_step:
            state_cls, symbol, state_text = "step-current", str(number), "Current"
        else:
            state_cls, symbol, state_text = "step-todo", str(number), "Upcoming"
        pieces.append(
            f'<div class="step {state_cls}" role="listitem">'
            f'<div class="circle" aria-label="Step {number} {state_text}">{symbol}</div>'
            f'<div class="label">{html.escape(str(label))}</div>'
            f'<div class="state-text">{state_text}</div>'
            '</div>'
        )
    pieces.append("</div>")
    pieces.append(f'<div class="step-count">Step {current_step} of {len(steps)}</div>')
    return "".join(pieces)


def severity_badge(kind: str, rule_code: str) -> str:
    """HTML pill with icon + rule code + text label (never colour alone)."""
    if kind not in ("hard", "soft", "info", "ok"):
        kind = "info"
    meta = {
        "hard": ("&#9940;", "Error"),
        "soft": ("&#9888;", "Warning"),
        "info": ("&#8505;", "Info"),
        "ok": ("&#10003;", "OK"),
    }
    icon, label = meta[kind]
    return (
        f'<span class="badge badge-{kind}" title="{label} rule">'
        f'{icon} {html.escape(str(rule_code))} {label}</span>'
    )


def build_kpi_cards_html(items: list[tuple[str, str]]) -> str:
    """Return HTML grid of KPI cards for (label, value) tuples."""
    cards = [
        f'<div class="sep-kpi"><div class="sep-kpi-label">{html.escape(label)}</div>'
        f'<div class="sep-kpi-value">{html.escape(str(value))}</div></div>'
        for label, value in items
    ]
    return f'<div class="sep-kpi-grid">{"".join(cards)}</div>'


def build_calendar_grid_html(entries: list[Any], colors: Optional[dict[str, dict[str, Any]]] = None) -> str:
    """Return HTML calendar-style grid (dates × sessions) of Okabe-Ito course chips."""
    if not entries:
        return ""
    palette = colors or course_color_map(e.course_code for e in entries)
    dates = sorted({e.date for e in entries})
    sessions = sorted({(e.session_index, e.start.strftime("%H:%M")) for e in entries})

    head_cells = ["<th>Session</th>"] + [f"<th>{html.escape(d.isoformat())}</th>" for d in dates]
    rows_html = []
    for sess_idx, start_str in sessions:
        label = f"S{sess_idx + 1} · {start_str}" if sess_idx >= 0 else start_str
        cells = [f"<td><strong>{html.escape(label)}</strong></td>"]
        for day in dates:
            matching = sorted(
                (e for e in entries if e.date == day and e.session_index == sess_idx and e.start.strftime("%H:%M") == start_str),
                key=lambda x: x.course_code,
            )
            chips = []
            for e in matching:
                c = palette[e.course_code]
                chips.append(
                    f'<span class="sep-chip" style="background:{c["bg"]};color:{c["fg"]};border:{c["border"]};" '
                    f'title="{html.escape(e.course_code)} ({e.student_count} students)">'
                    f'{html.escape(e.course_code)}</span>'
                )
            cells.append(f'<td>{"".join(chips) if chips else "&mdash;"}</td>')
        rows_html.append(f'<tr>{"".join(cells)}</tr>')

    return (
        '<div class="sep-scroll-x">'
        '<table class="sep-cal-table">'
        f'<thead><tr>{"".join(head_cells)}</tr></thead>'
        f'<tbody>{"".join(rows_html)}</tbody>'
        '</table></div>'
    )


def build_room_seat_map_html(
    room_rows: int,
    room_cols: int,
    seats_by_pos: dict[tuple[int, int], Any],
    blocked_positions: set[tuple[int, int]],
    colors: dict[str, dict[str, Any]],
    heading: str = "",
) -> str:
    """Return HTML/CSS seat map for one room in one session (FRONT bar, legend, tooltips)."""
    col_head = ['<th></th>'] + [f'<th class="sep-seat-row-label">C{c}</th>' for c in range(1, room_cols + 1)]
    body_rows = []
    for r in range(1, room_rows + 1):
        row_has_student = any((r, c) in seats_by_pos for c in range(1, room_cols + 1))
        cells = [f'<td class="sep-seat-row-label">R{r}</td>']
        for c in range(1, room_cols + 1):
            if (r, c) in blocked_positions:
                cells.append(
                    f'<td class="sep-seat-cell sep-seat-blocked" title="R{r} C{c}: Blocked seat">X</td>'
                )
            elif (r, c) in seats_by_pos:
                seat = seats_by_pos[(r, c)]
                style_info = colors.get(
                    seat.course_code,
                    {"bg": OKABE_ITO[0], "fg": contrast_text_color(OKABE_ITO[0]), "border": "1px solid #1B1917"},
                )
                tip = f"R{r} C{c}: {seat.roll_no} ({seat.course_code})"
                cells.append(
                    f'<td class="sep-seat-cell" '
                    f'style="background:{style_info["bg"]};color:{style_info["fg"]};border:{style_info["border"]};" '
                    f'title="{html.escape(tip)}">{html.escape(str(seat.roll_no))}</td>'
                )
            else:
                label = "—" if row_has_student else "empty"
                cells.append(
                    f'<td class="sep-seat-cell sep-seat-empty" title="R{r} C{c}: Empty">{label}</td>'
                )
        body_rows.append(f'<tr>{"".join(cells)}</tr>')

    legend_items = []
    for code, info in colors.items():
        legend_items.append(
            '<span class="sep-legend-item">'
            f'<span class="sep-swatch" style="background:{info["bg"]};border:{info["border"]};"></span>'
            f'{html.escape(info["legend_label"])}</span>'
        )
    legend_items.append(
        '<span class="sep-legend-item">'
        '<span class="sep-swatch sep-seat-blocked"></span>Blocked (X)</span>'
    )
    legend_items.append(
        '<span class="sep-legend-item">'
        '<span class="sep-swatch sep-seat-empty"></span>Empty row / unused</span>'
    )
    title_html = f'<div style="font-weight:700;margin-bottom:8px;">{html.escape(heading)}</div>' if heading else ""
    return (
        '<div class="sep-room-map">'
        f'{title_html}'
        '<div class="sep-front-bar">FRONT</div>'
        '<table class="sep-seat-table">'
        f'<thead><tr>{"".join(col_head)}</tr></thead>'
        f'<tbody>{"".join(body_rows)}</tbody>'
        '</table>'
        f'<div class="sep-legend">{"".join(legend_items)}</div>'
        '</div>'
    )


def build_day_banner_html(
    day_title: str,
    meta_text: str,
    badge_html: str = "",
) -> str:
    """Return a refined HTML day-break banner with weekday title, counts, and status badge."""
    return (
        '<div class="sep-day-banner">'
        f'<div class="sep-day-title">{html.escape(day_title)}</div>'
        f'<div class="sep-day-meta"><span>{html.escape(meta_text)}</span>{badge_html}</div>'
        '</div>'
    )
