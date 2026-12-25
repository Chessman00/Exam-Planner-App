"""Pure CSV formatting cleaner run before validation (SPEC: CLEANING).

Each fix is a small pure function returning (new_dataframe, changes) without
modifying the input DataFrame. Only formatting is changed — never meaning:
  - trim leading/trailing spaces (roll_no is only trimmed)
  - drop completely empty rows
  - drop exact-duplicate rows (leaving conflicting duplicates for validation)
  - uppercase course_code values
  - normalize booleans from true/false, yes/no, y/n, 1/0 (any case)
  - parse dates and times from explicit lists of accepted formats
  - deduplicate identical blocked seats in blocked.csv

Every change is recorded as:
  {"file": file_name, "row": row_number, "column": column_name, "old": old, "new": new}
"""

from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd

BOOLEAN_TRUE = {"true", "yes", "y", "1"}
BOOLEAN_FALSE = {"false", "no", "n", "0"}

DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%Y/%m/%d",
    "%d %b %Y",
    "%d %B %Y",
)

TIME_FORMATS = (
    "%H:%M",
    "%H:%M:%S",
    "%I:%M %p",
    "%I:%M%p",
    "%H.%M",
)

BOOLEAN_COLUMNS_BY_KIND = {
    "buildings": ("medical_assistance", "ramp"),
    "students": ("requires_accessible_ground_floor",),
}

DATE_COLUMNS_BY_KIND = {
    "timetable": ("date",),
}

TIME_COLUMNS_BY_KIND = {
    "timetable": ("start_time", "start", "end"),
}


def make_change(
    file_name: str, row: int | str, column: str, old: str, new: str
) -> dict[str, Any]:
    """Build one formatting-change record."""
    return {
        "file": file_name,
        "row": row,
        "column": column,
        "old": old,
        "new": new,
    }


def _to_text_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Copy a DataFrame and convert NaN/None to empty string while preserving text."""
    out = frame.copy()
    out.columns = [str(col) for col in out.columns]
    for col in out.columns:
        out[col] = [("" if pd.isna(val) else str(val)) for val in out[col]]
    return out.reset_index(drop=True)


def read_csv_raw(source: Any, file_name: str) -> tuple[Optional[pd.DataFrame], Optional[str]]:
    """Read a CSV source as text using UTF-8 or UTF-8-BOM.

    Returns (DataFrame, None) on success or (None, clear_error_message) on failure.
    """
    if isinstance(source, pd.DataFrame):
        return _to_text_frame(source), None
    try:
        if hasattr(source, "seek"):
            source.seek(0)
        raw_bytes = source.read() if hasattr(source, "read") else Path(source).read_bytes()
        if isinstance(raw_bytes, str):
            text = raw_bytes
        else:
            text = raw_bytes.decode("utf-8")
        if text.startswith("\ufeff"):
            text = text[1:]
        import io

        if not text.strip():
            return None, f"{file_name}: The file is empty."
        frame = pd.read_csv(
            io.StringIO(text),
            dtype=str,
            keep_default_na=False,
            index_col=False,
        )
        return _to_text_frame(frame), None
    except UnicodeDecodeError:
        return (
            None,
            f"{file_name}: Unsupported text encoding. Save the file as UTF-8 or UTF-8 CSV.",
        )
    except (OSError, pd.errors.EmptyDataError, pd.errors.ParserError) as err:
        return (
            None,
            f"{file_name}: Could not read CSV ({str(err)[:80]}). Check comma delimiters and quotes.",
        )


def trim_whitespace(
    frame: pd.DataFrame, file_name: str
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Trim leading and trailing whitespace in headers and cells.

    Note: roll_no is ONLY trimmed here and never case-folded or altered further.
    """
    out = _to_text_frame(frame)
    changes: list[dict[str, Any]] = []
    new_columns = []
    for col in out.columns:
        cleaned_col = col.lstrip("\ufeff").strip()
        if cleaned_col != col:
            changes.append(make_change(file_name, 1, cleaned_col, col, cleaned_col))
        new_columns.append(cleaned_col)
    out.columns = new_columns

    for col in out.columns:
        updated = []
        for idx, val in enumerate(out[col]):
            trimmed = val.strip()
            if trimmed != val:
                changes.append(make_change(file_name, idx + 2, col, val, trimmed))
            updated.append(trimmed)
        out[col] = updated
    return out, changes


def drop_empty_rows(
    frame: pd.DataFrame, file_name: str
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Remove rows where every cell is blank."""
    out = _to_text_frame(frame)
    changes: list[dict[str, Any]] = []
    keep_indices = []
    for idx, row in out.iterrows():
        if all(str(val).strip() == "" for val in row.values):
            changes.append(make_change(file_name, idx + 2, "*", "<empty row>", "<dropped>"))
        else:
            keep_indices.append(idx)
    return out.loc[keep_indices].reset_index(drop=True), changes


def drop_exact_duplicates(
    frame: pd.DataFrame, file_name: str
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Drop rows that are 100% identical across all columns.

    Conflicting duplicates (same key, different values) are kept so validate_input catches them.
    """
    out = _to_text_frame(frame)
    changes: list[dict[str, Any]] = []
    seen: set[tuple[str, ...]] = set()
    keep_indices = []
    for idx, row in out.iterrows():
        key = tuple(str(val) for val in row.values)
        if key in seen:
            changes.append(
                make_change(file_name, idx + 2, "*", ", ".join(key), "<dropped duplicate>")
            )
        else:
            seen.add(key)
            keep_indices.append(idx)
    return out.loc[keep_indices].reset_index(drop=True), changes


def uppercase_course_codes(
    frame: pd.DataFrame, file_name: str
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Uppercase course_code values without touching any other column (such as roll_no)."""
    out = _to_text_frame(frame)
    if "course_code" not in out.columns:
        return out, []
    changes: list[dict[str, Any]] = []
    updated = []
    for idx, val in enumerate(out["course_code"]):
        upper = val.upper()
        if upper != val:
            changes.append(make_change(file_name, idx + 2, "course_code", val, upper))
        updated.append(upper)
    out["course_code"] = updated
    return out, changes


def normalize_booleans(
    frame: pd.DataFrame, file_name: str, columns: tuple[str, ...]
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Normalize true/false, yes/no, y/n, 1/0 (any case) into 'true'/'false'.

    Unrecognized values are left unchanged so validate_input reports them cleanly.
    """
    out = _to_text_frame(frame)
    changes: list[dict[str, Any]] = []
    for col in columns:
        if col not in out.columns:
            continue
        updated = []
        for idx, val in enumerate(out[col]):
            lowered = val.strip().lower()
            if lowered in BOOLEAN_TRUE:
                norm = "true"
            elif lowered in BOOLEAN_FALSE:
                norm = "false"
            else:
                norm = val
            if norm != val:
                changes.append(make_change(file_name, idx + 2, col, val, norm))
            updated.append(norm)
        out[col] = updated
    return out, changes


def _parse_date_formats(text: str) -> Optional[str]:
    """Try explicit date formats and return YYYY-MM-DD, or None if none match."""
    cleaned = text.strip()
    if not cleaned:
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def normalize_dates(
    frame: pd.DataFrame, file_name: str, columns: tuple[str, ...]
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Parse dates from accepted formats into YYYY-MM-DD."""
    out = _to_text_frame(frame)
    changes: list[dict[str, Any]] = []
    for col in columns:
        if col not in out.columns:
            continue
        updated = []
        for idx, val in enumerate(out[col]):
            parsed = _parse_date_formats(val)
            if parsed is not None and parsed != val:
                changes.append(make_change(file_name, idx + 2, col, val, parsed))
                updated.append(parsed)
            else:
                updated.append(val)
        out[col] = updated
    return out, changes


def _parse_time_formats(text: str) -> Optional[str]:
    """Try explicit time formats and return 24-hour HH:MM, or None if none match."""
    cleaned = " ".join(text.strip().upper().split())
    if not cleaned:
        return None
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(cleaned, fmt).strftime("%H:%M")
        except ValueError:
            continue
    return None


def normalize_times(
    frame: pd.DataFrame, file_name: str, columns: tuple[str, ...]
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Parse times from accepted formats into 24-hour HH:MM."""
    out = _to_text_frame(frame)
    changes: list[dict[str, Any]] = []
    for col in columns:
        if col not in out.columns:
            continue
        updated = []
        for idx, val in enumerate(out[col]):
            parsed = _parse_time_formats(val)
            if parsed is not None and parsed != val:
                changes.append(make_change(file_name, idx + 2, col, val, parsed))
                updated.append(parsed)
            else:
                updated.append(val)
        out[col] = updated
    return out, changes


def dedupe_blocked_seats(
    frame: pd.DataFrame, file_name: str
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Deduplicate repeated (building_id, room_id, row, column) rows in blocked.csv."""
    out = _to_text_frame(frame)
    required = ("building_id", "room_id", "row", "column")
    if not all(col in out.columns for col in required):
        return out, []
    changes: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()
    keep_indices = []
    for idx, rec in out.iterrows():
        key = (
            rec["building_id"].strip(),
            rec["room_id"].strip(),
            rec["row"].strip(),
            rec["column"].strip(),
        )
        if key in seen:
            changes.append(
                make_change(
                    file_name,
                    idx + 2,
                    "row,column",
                    f"{key[0]}/{key[1]} ({key[2]},{key[3]})",
                    "<dropped duplicate blocked seat>",
                )
            )
        else:
            seen.add(key)
            keep_indices.append(idx)
    return out.loc[keep_indices].reset_index(drop=True), changes


def clean_table(
    frame: pd.DataFrame, file_name: str, file_kind: str
) -> tuple[pd.DataFrame, list[dict[str, Any]]]:
    """Apply all relevant pure cleaning functions to one DataFrame."""
    all_changes: list[dict[str, Any]] = []
    current, changes = trim_whitespace(frame, file_name)
    all_changes.extend(changes)

    current, changes = drop_empty_rows(current, file_name)
    all_changes.extend(changes)

    if file_kind in ("courses", "timetable"):
        current, changes = uppercase_course_codes(current, file_name)
        all_changes.extend(changes)

    bool_cols = BOOLEAN_COLUMNS_BY_KIND.get(file_kind, ())
    if bool_cols:
        current, changes = normalize_booleans(current, file_name, bool_cols)
        all_changes.extend(changes)

    date_cols = DATE_COLUMNS_BY_KIND.get(file_kind, ())
    if date_cols:
        current, changes = normalize_dates(current, file_name, date_cols)
        all_changes.extend(changes)

    time_cols = TIME_COLUMNS_BY_KIND.get(file_kind, ())
    if time_cols:
        current, changes = normalize_times(current, file_name, time_cols)
        all_changes.extend(changes)

    current, changes = drop_exact_duplicates(current, file_name)
    all_changes.extend(changes)

    if file_kind == "blocked":
        current, changes = dedupe_blocked_seats(current, file_name)
        all_changes.extend(changes)

    return current, all_changes


def clean_all(
    tables: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run clean_table across a bundle of uploaded DataFrames without mutating originals.

    Expects keys among: buildings, rooms, blocked, courses, students, timetable,
    and optional attendance: dict[course_code, DataFrame].
    Returns (cleaned_tables, all_changes).
    """
    cleaned: dict[str, Any] = {}
    all_changes: list[dict[str, Any]] = []
    for key in ("buildings", "rooms", "blocked", "courses", "students", "timetable"):
        if key in tables and tables[key] is not None:
            df = tables[key]
            file_name = f"{key}.csv"
            cleaned_df, changes = clean_table(df, file_name, key)
            cleaned[key] = cleaned_df
            all_changes.extend(changes)

    if "attendance" in tables and tables["attendance"] is not None:
        cleaned_att: dict[str, pd.DataFrame] = {}
        for code, df in tables["attendance"].items():
            clean_code = str(code).strip().upper()
            file_name = f"attendance_{clean_code}.csv"
            cleaned_df, changes = clean_table(df, file_name, "attendance")
            cleaned_att[clean_code] = cleaned_df
            all_changes.extend(changes)
        cleaned["attendance"] = cleaned_att

    return cleaned, all_changes
