"""Independent verifier for timetables (T2-T5) and seating plans (S2-S6).

Why this module exists (spec section VERIFIER, CLAUDE.md hard rule 1):
every plan a solver produces is checked here before it is shown or exported. To be a
real second opinion, this file shares NO code with the solvers. It imports only the
standard library, never anything from core/, and recomputes every number (session
times, room capacities, usable seats, accessible rooms) from the raw inputs itself.

Inputs are plain dictionaries (decision D23):
  raw_inputs  {"buildings", "rooms", "blocked", "courses", "students", "attendance",
               "settings"}  - settings is None for a seating-only run.
  timetable   [{"course_code", "date" "YYYY-MM-DD", "start" "HH:MM", "end" "HH:MM"}]
  seating     [{"date", "start", "course_code", "building_id", "room_id",
                "row", "column", "roll_no", "name"}]

Output: a list of violation dicts
  {"rule": "T4", "session": "2027-01-11 09:00" or "", "room": "B1-R101" or "",
   "detail": "plain words"}
An empty list means the plan is verified.

The file is a list of small check functions, one per rule idea, so each rule can be
pointed at on its own in the viva.
"""

import math
from datetime import date, timedelta


# ===========================================================================
# Small shared helpers
# ===========================================================================

def make_violation(rule, session, room, detail, check_id=None, location=None):
    """Build one violation dict with both legacy keys and SPEC check_id/location/message."""
    loc = location if location is not None else (
        f"{session} {room}".strip() if session and room else (room or session)
    )
    return {
        "check_id": check_id or rule,
        "rule": rule,
        "location": loc,
        "message": detail,
        "session": session,
        "room": room,
        "detail": detail,
    }


def time_to_minutes(text):
    """Turn "HH:MM" into minutes after midnight. Raises ValueError on bad text."""
    parts = str(text).strip().split(":")
    if len(parts) != 2:
        raise ValueError("time must look like HH:MM: " + str(text))
    hours = int(parts[0])
    minutes = int(parts[1])
    if hours < 0 or hours > 23 or minutes < 0 or minutes > 59:
        raise ValueError("time out of range: " + str(text))
    return hours * 60 + minutes


def minutes_to_time(total):
    """Turn minutes after midnight into "HH:MM" text (used in messages and labels)."""
    return "%02d:%02d" % (total // 60, total % 60)


def clean_date(text):
    """Check a "YYYY-MM-DD" date and return it as text. Raises ValueError on bad text."""
    return date.fromisoformat(str(text).strip()).isoformat()


def to_bool(value):
    """Read a flag that may be a real bool or the text "true"/"false"."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() == "true"


def session_label(date_text, start_minutes):
    """The text used for the "session" key of a violation, e.g. "2027-01-11 09:00"."""
    return date_text + " " + minutes_to_time(start_minutes)


def room_label(room_key):
    """The text used for the "room" key of a violation, e.g. "B1-R101"."""
    return room_key[0] + "-" + room_key[1]


# ===========================================================================
# Campus helpers (recomputed here on purpose, not imported from core/sessions.py)
# ===========================================================================

def read_rooms(raw_inputs):
    """Return {(building_id, room_id): {"floor", "rows", "columns"}} with int values."""
    rooms = {}
    for room in raw_inputs.get("rooms", []):
        key = (str(room["building_id"]), str(room["room_id"]))
        rooms[key] = {"floor": int(room["floor"]), "rows": int(room["rows"]),
                      "columns": int(room["columns"])}
    return rooms


def read_blocked(raw_inputs):
    """Return {(building_id, room_id): set of (row, column)} for blocked seats (S2)."""
    blocked = {}
    for seat in raw_inputs.get("blocked", []):
        key = (str(seat["building_id"]), str(seat["room_id"]))
        blocked.setdefault(key, set()).add((int(seat["row"]), int(seat["column"])))
    return blocked


def read_students(raw_inputs):
    """Return {roll_no: {"name", "flagged"}} from the students input.

    roll_no stays text (hard rule 6) so "001" and "1" are different students.
    """
    students = {}
    for student in raw_inputs.get("students", []):
        students[str(student["roll_no"])] = {
            "name": str(student["name"]),
            "flagged": to_bool(student["requires_accessible_ground_floor"]),
        }
    return students


def read_attendance(raw_inputs):
    """Return {course_code: list of roll_no text} from the attendance input."""
    attendance = {}
    for code, rolls in raw_inputs.get("attendance", {}).items():
        attendance[str(code)] = [str(roll) for roll in rolls]
    return attendance


def read_durations(raw_inputs):
    """Return {course_code: duration in minutes} from the courses input."""
    durations = {}
    for course in raw_inputs.get("courses", []):
        durations[str(course["course_code"])] = int(course["duration_minutes"])
    return durations


def accessible_room_keys(raw_inputs, rooms):
    """Return the set of rooms a flagged student may use (S6).

    A room is accessible only if it is on floor 0 AND its building has BOTH a ramp and
    medical assistance. Either one alone is not enough.
    """
    good_buildings = set()
    for building in raw_inputs.get("buildings", []):
        if to_bool(building["ramp"]) and to_bool(building["medical_assistance"]):
            good_buildings.add(str(building["building_id"]))
    accessible = set()
    for key, room in rooms.items():
        if room["floor"] == 0 and key[0] in good_buildings:
            accessible.add(key)
    return accessible


def allowed_columns(room, blocked_seats, col_gap=0):
    """Return allowed 1-based column numbers for `room` under empty-column gap `col_gap`."""
    if int(col_gap) <= 0:
        return list(range(1, room["columns"] + 1))
    non_blocked = [
        column
        for column in range(1, room["columns"] + 1)
        if any((row, column) not in blocked_seats for row in range(1, room["rows"] + 1))
    ]
    return non_blocked[:: int(col_gap) + 1]


def usable_columns(room, blocked_seats, row, col_gap=0):
    """Return the column numbers of one row that are not blocked, left to right (S2, S5)."""
    columns = []
    for column in allowed_columns(room, blocked_seats, col_gap=col_gap):
        if (row, column) not in blocked_seats:
            columns.append(column)
    return columns


def allowed_rows(room, blocked_seats, gap=0):
    """Return allowed 1-based row numbers for `room` under empty-row gap `gap`."""
    if int(gap) <= 0:
        return list(range(1, room["rows"] + 1))
    non_blocked = [
        row
        for row in range(1, room["rows"] + 1)
        if any((row, col) not in blocked_seats for col in range(1, room["columns"] + 1))
    ]
    return non_blocked[:: int(gap) + 1]


def usable_rows(room, blocked_seats, column, gap=0):
    """Return the row numbers of one column that are not blocked, front to back (S2, S5)."""
    rows = []
    for row in allowed_rows(room, blocked_seats, gap=gap):
        if (row, column) not in blocked_seats:
            rows.append(row)
    return rows


def best_usable_seats(room, blocked_seats, gap, col_gap=0, seating_layout="row_alternating"):
    """Largest number of students one room can hold under the row and column rules (S3/S4, D4).

    For `row_alternating`:
      When `gap == 0`, every usable row in the room may be occupied (fully blocked rows
      are simply skipped). When `gap > 0`, occupied rows are start, start + (gap + 1),
      start + 2(gap + 1), ... stopping before any row with 0 usable seats.
    For `column_alternating`:
      Symmetric transpose across columns using `col_gap` as the primary step and `gap`
      as the secondary row gap.
    """
    if seating_layout == "column_alternating":
        if int(col_gap) == 0:
            return sum(
                len(usable_rows(room, blocked_seats, col, gap=gap))
                for col in range(1, room["columns"] + 1)
            )
        best = 0
        for start_col in range(1, room["columns"] + 1):
            total = 0
            col = start_col
            while col <= room["columns"]:
                seats_in_col = len(usable_rows(room, blocked_seats, col, gap=gap))
                if seats_in_col == 0:
                    break
                total += seats_in_col
                col += int(col_gap) + 1
            best = max(best, total)
        return best
    if int(gap) == 0:
        return sum(
            len(usable_columns(room, blocked_seats, row, col_gap=col_gap))
            for row in range(1, room["rows"] + 1)
        )
    best = 0
    for start_row in range(1, room["rows"] + 1):
        total = 0
        row = start_row
        while row <= room["rows"]:
            seats_in_row = len(usable_columns(room, blocked_seats, row, col_gap=col_gap))
            if seats_in_row == 0:
                break   # S4: a row with 0 usable seats cannot be an occupied row
            total += seats_in_row
            row += gap + 1
        best = max(best, total)
    return best


# ===========================================================================
# TIMETABLE (T2-T5)
# ===========================================================================

def read_settings(raw_inputs):
    """Return the timetable settings as numbers, or None when there are none.

    Output: {"dates": set of text, "day_start": min, "day_end": min, "wait": min,
             "alpha": float, "beta": float, "gap": int, "max_courses_per_room": int}.
    """
    settings = raw_inputs.get("settings")
    if settings is None:
        return None
    return {
        "dates": set(clean_date(d) for d in settings["dates"]),
        "day_start": time_to_minutes(settings["day_start"]),
        "day_end": time_to_minutes(settings["day_end"]),
        "wait": int(settings["wait_minutes"]),
        "alpha": float(settings.get("alpha", 1.0)),
        "beta": float(settings.get("beta", 1.0)),
        "gap": int(settings.get("gap", 1)),
        "col_gap": int(settings.get("col_gap", 0)),
        "max_courses_per_room": int(settings.get("max_courses_per_room", 2)),
        "seating_layout": str(settings.get("seating_layout", "row_alternating")),
    }


def allowed_session_starts(settings, longest):
    """T2: the start time (minutes) of every session in one day.

    L = longest exam, w = waiting period.
    Sessions per day = floor((end - start + w) / (L + w)); session k starts at
    start + k * (L + w). This count already guarantees the last session (length L)
    ends by the daily end time.
    """
    step = longest + settings["wait"]
    if step <= 0:
        return []
    count = (settings["day_end"] - settings["day_start"] + settings["wait"]) // step
    starts = []
    for k in range(max(count, 0)):
        starts.append(settings["day_start"] + k * step)
    return starts


def read_timetable_rows(timetable, rule):
    """Turn timetable dicts into clean rows; unreadable rows become violations.

    Inputs: the timetable dicts and the rule code to blame for bad text.
    Output: (rows, violations); each row is {"course", "date", "start", "end", "label"}.
    """
    rows = []
    violations = []
    for entry in timetable:
        code = str(entry.get("course_code", ""))
        try:
            day = clean_date(entry["date"])
            start = time_to_minutes(entry["start"])
            end = time_to_minutes(entry["end"])
        except (KeyError, ValueError) as error:
            violations.append(make_violation(
                rule, "", "", "Exam %s has an unreadable date or time (%s)." % (code, error),
                check_id="VT1", location=code))
            continue
        rows.append({"course": code, "date": day, "start": start, "end": end,
                     "label": session_label(day, start)})
    return rows, violations


def check_t2_session_times(rows, settings, durations):
    """T1/VT1 & T2/VT2: every exam is on an exam date, starts at a real session start,
    ends at start + its own duration (D9) and finishes by the daily end time."""
    violations = []
    if settings is None or not durations:
        return violations   # without settings there are no session times to compare
    if settings["day_end"] <= settings["day_start"]:
        violations.append(make_violation("T2", "", "", (
            "Daily end time (%s) must be after daily start time (%s)."
            % (minutes_to_time(settings["day_end"]), minutes_to_time(settings["day_start"]))),
            check_id="VT1", location="settings"))
        return violations
    longest = max(durations.values())
    starts = allowed_session_starts(settings, longest)
    allowed_text = ", ".join(minutes_to_time(s) for s in starts) or "none"
    for row in rows:
        code = row["course"]
        if code not in durations:
            continue   # unknown course: reported under VT2/T3
        if row["date"] not in settings["dates"]:
            violations.append(make_violation("T2", row["label"], "", (
                "Exam %s is on %s, which is not one of the exam dates."
                % (code, row["date"])), check_id="VT2", location=code))
        if row["start"] not in starts:
            violations.append(make_violation("T2", row["label"], "", (
                "Exam %s starts at %s, which is not a session start (allowed: %s)."
                % (code, minutes_to_time(row["start"]), allowed_text)),
                check_id="VT1", location=code))
        # D9: an exam ends after its OWN duration, not after the longest one.
        expected_end = row["start"] + durations[code]
        if row["end"] != expected_end:
            violations.append(make_violation("T2", row["label"], "", (
                "Exam %s ends at %s but should end at %s (start + %d minutes)."
                % (code, minutes_to_time(row["end"]), minutes_to_time(expected_end),
                   durations[code])), check_id="VT1", location=code))
        if expected_end > settings["day_end"] or row["end"] > settings["day_end"]:
            violations.append(make_violation("T2", row["label"], "", (
                "Exam %s finishes after the daily end time %s."
                % (code, minutes_to_time(settings["day_end"]))),
                check_id="VT1", location=code))
    return violations


def check_t3_one_exam_per_course(rows, durations, skipped):
    """T2/VT2: every course has exactly one exam; a skipped course has none (D15);
    the timetable holds no course that is not in the course list."""
    violations = []
    counts = {}
    for row in rows:
        counts[row["course"]] = counts.get(row["course"], 0) + 1
        if row["course"] not in durations:
            violations.append(make_violation("T3", row["label"], "", (
                "Exam %s is not in the course list." % row["course"]),
                check_id="VT2", location=row["course"]))
    for code in sorted(durations):
        found = counts.get(code, 0)
        if code in skipped:
            if found > 0:
                violations.append(make_violation("T3", "", "", (
                    "Course %s was skipped but still appears in the timetable." % code),
                    check_id="VT2", location=code))
        elif found == 0:
            violations.append(make_violation("T3", "", "", (
                "Course %s has no exam in the timetable." % code),
                check_id="VT2", location=code))
        elif found > 1:
            # D10: sections share one exam, so two slots for one course is a clash.
            violations.append(make_violation("T3", "", "", (
                "Course %s is scheduled %d times; it must have exactly one exam time."
                % (code, found)), check_id="VT2", location=code))
    return violations


def exams_per_student(rows, attendance):
    """Return {roll_no: list of timetable rows the student sits}, from attendance."""
    exams = {}
    for row in rows:
        for roll in attendance.get(row["course"], []):
            exams.setdefault(roll, []).append(row)
    return exams


def check_t4_daily_limit(student_exams):
    """T4: a student sits at most 2 exams on one day."""
    violations = []
    for roll in sorted(student_exams):
        per_day = {}
        for row in student_exams[roll]:
            per_day.setdefault(row["date"], []).append(row["course"])
        for day in sorted(per_day):
            if len(per_day[day]) > 2:
                violations.append(make_violation("T4", "", "", (
                    "Student %s has %d exams on %s (%s); the limit is 2."
                    % (roll, len(per_day[day]), day, ", ".join(sorted(per_day[day])))),
                    check_id="VT3", location=f"{roll} @ {day}"))
    return violations


def check_t4_session_gap(student_exams, settings, durations):
    """T4: two exams of one student on the same day need a full session between them.

    With settings (D1): session indices must differ by at least 2. Session k starts at
    start + k(L + w), so "indices differ by >= 2" is the same as "start times differ by
    >= 2(L + w)". Comparing start times also works for an exam whose start is off the
    session grid (that exam is already a T2 violation).
    Without settings we only know the times, so we reject exams whose times overlap.
    """
    violations = []
    if settings is not None and durations:
        min_distance = 2 * (max(durations.values()) + settings["wait"])
    else:
        min_distance = None
    for roll in sorted(student_exams):
        exams = sorted(student_exams[roll], key=lambda r: (r["date"], r["start"]))
        for i in range(len(exams)):
            for j in range(i + 1, len(exams)):
                first, second = exams[i], exams[j]
                if first["date"] != second["date"]:
                    continue
                if min_distance is not None:
                    too_close = second["start"] - first["start"] < min_distance
                else:
                    too_close = second["start"] < first["end"]
                if too_close:
                    violations.append(make_violation("T4", second["label"], "", (
                        "Student %s has %s at %s and %s at %s on %s with no full "
                        "session between them."
                        % (roll, first["course"], minutes_to_time(first["start"]),
                           second["course"], minutes_to_time(second["start"]),
                           first["date"])), check_id="VT3", location=f"{roll} @ {first['date']}"))
    return violations


def check_t5_capacity(
    rows,
    raw_inputs,
    attendance,
    students,
    gap=1,
    max_courses_per_room=2,
    col_gap=0,
    seating_layout="row_alternating",
):
    """T4/VT4: each session must fit the campus under the seating row and column rules.

    For every session (same date and start):
      - enrolment <= sum over rooms of the best usable seats (under gap, col_gap, layout),
      - flagged students <= the same kind of seats in accessible rooms only (S6),
      - number of courses <= max_courses_per_room x number of rooms (S3).
    The flagged-course limit is checked in check_t5_flagged_courses.
    """
    violations = []
    rooms = read_rooms(raw_inputs)
    blocked = read_blocked(raw_inputs)
    accessible = accessible_room_keys(raw_inputs, rooms)
    total_seats = 0
    accessible_seats = 0
    for key, room in rooms.items():
        seats = best_usable_seats(
            room,
            blocked.get(key, set()),
            gap,
            col_gap=col_gap,
            seating_layout=seating_layout,
        )
        total_seats += seats
        if key in accessible:
            accessible_seats += seats

    sessions = {}
    for row in rows:
        sessions.setdefault((row["date"], row["start"]), []).append(row["course"])

    for (day, start) in sorted(sessions):
        courses = sessions[(day, start)]
        label = session_label(day, start)
        enrolment = 0
        flagged = 0
        for code in courses:
            for roll in attendance.get(code, []):
                enrolment += 1
                if roll in students and students[roll]["flagged"]:
                    flagged += 1
        if enrolment > total_seats:
            violations.append(make_violation("T5", label, "", (
                "This session has %d students but the campus has only %d usable seats "
                "under the row rules." % (enrolment, total_seats)),
                check_id="VT4", location=label))
        if flagged > accessible_seats:
            violations.append(make_violation("T5", label, "", (
                "This session has %d students who need an accessible ground-floor seat "
                "but only %d such seats exist." % (flagged, accessible_seats)),
                check_id="VT4", location=label))
        if len(courses) > max_courses_per_room * len(rooms):
            violations.append(make_violation("T5", label, "", (
                "This session has %d courses but %d rooms can hold at most %d courses."
                % (len(courses), len(rooms), max_courses_per_room * len(rooms))),
                check_id="VT4", location=label))
    return violations


def check_t5_flagged_courses(rows, raw_inputs, attendance, students, max_courses_per_room=2):
    """T4/VT4: flagged courses per session must fit the accessible rooms."""
    violations = []
    rooms = read_rooms(raw_inputs)
    accessible_count = len(accessible_room_keys(raw_inputs, rooms))

    sessions = {}
    for row in rows:
        sessions.setdefault((row["date"], row["start"]), []).append(row["course"])

    for (day, start) in sorted(sessions):
        flagged_courses = set()
        for code in sessions[(day, start)]:
            for roll in attendance.get(code, []):
                if roll in students and students[roll]["flagged"]:
                    flagged_courses.add(code)
                    break   # one flagged student is enough to mark the course
        if len(flagged_courses) > max_courses_per_room * accessible_count:
            label = session_label(day, start)
            violations.append(make_violation("T5", label, "", (
                "This session has %d courses with students who need an accessible "
                "ground-floor seat, but %d accessible rooms can hold at most %d courses "
                "(%s)." % (len(flagged_courses), accessible_count,
                           max_courses_per_room * accessible_count,
                           ", ".join(sorted(flagged_courses)))),
                check_id="VT4", location=label))
    return violations


def compute_timetable_soft_cost(rows, settings, attendance):
    """T5/VT5: alpha * (distinct dates with >=1 exam) + beta * (distinct students with
    >=2 exams on one date OR exams within ceil(beta) calendar days when beta > 0)."""
    distinct_dates = len({row["date"] for row in rows})
    student_dates = {}
    for row in rows:
        for roll in set(attendance.get(row["course"], [])):
            student_dates.setdefault(roll, []).append(row["date"])
    beta = float(settings["beta"])
    rest_window = 0 if beta <= 0.0 else max(1, math.ceil(beta))
    affected_students = 0
    if rest_window > 0:
        for date_list in student_dates.values():
            if len(date_list) > len(set(date_list)):
                affected_students += 1
                continue
            parsed = sorted(date.fromisoformat(d) for d in set(date_list))
            for i in range(len(parsed) - 1):
                if (parsed[i + 1] - parsed[i]).days <= rest_window:
                    affected_students += 1
                    break
    return settings["alpha"] * distinct_dates + beta * affected_students


def verify_timetable(raw_inputs, timetable, skipped=(), reported_cost=None):
    """Check a timetable against VT1-VT5, recomputed from the raw inputs.

    Inputs: raw_inputs (plain dicts), timetable (list of dicts), skipped (course codes
    the user chose to skip, D15), reported_cost (optional float from solver stats for VT5).
    Output: list of violation dicts; empty means verified.
    """
    skipped = set(str(code) for code in skipped)
    try:
        settings = read_settings(raw_inputs)
    except (KeyError, ValueError, TypeError) as error:
        return [make_violation("T2", "", "", "Invalid timetable settings (%s)." % error,
                               check_id="VT1", location="settings")]
    durations = read_durations(raw_inputs)
    attendance = read_attendance(raw_inputs)
    students = read_students(raw_inputs)

    rows, violations = read_timetable_rows(timetable, "T2")
    violations += check_t2_session_times(rows, settings, durations)
    violations += check_t3_one_exam_per_course(rows, durations, skipped)
    student_exams = exams_per_student(rows, attendance)
    violations += check_t4_daily_limit(student_exams)
    violations += check_t4_session_gap(student_exams, settings, durations)
    gap = settings["gap"] if settings is not None else 1
    col_gap = settings["col_gap"] if settings is not None else 0
    max_courses = settings["max_courses_per_room"] if settings is not None else 2
    seating_layout = settings["seating_layout"] if settings is not None else "row_alternating"
    violations += check_t5_capacity(rows, raw_inputs, attendance, students,
                                    gap=gap, max_courses_per_room=max_courses,
                                    col_gap=col_gap, seating_layout=seating_layout)
    violations += check_t5_flagged_courses(rows, raw_inputs, attendance, students,
                                           max_courses_per_room=max_courses)
    if reported_cost is not None and settings is not None:
        recomputed = compute_timetable_soft_cost(rows, settings, attendance)
        if abs(recomputed - float(reported_cost)) > 1e-6:
            violations.append(make_violation("T5", "", "", (
                "Reported soft cost %.6g does not match recomputed T5 cost %.6g."
                % (float(reported_cost), recomputed)),
                check_id="VT5", location="soft_cost"))
    return violations


# ===========================================================================
# SEATING (S2-S6)
# ===========================================================================

def read_seating_rows(seating):
    """Turn seating dicts into clean rows; unreadable rows become S2 violations.

    Output: (rows, violations); each row is {"label", "date", "start", "course",
    "room", (building_id, room_id), "row", "column", "roll", "name"}.
    """
    rows = []
    violations = []
    for seat in seating:
        try:
            day = clean_date(seat["date"])
            start = time_to_minutes(seat["start"])
            row_number = int(seat["row"])
            column_number = int(seat["column"])
        except (KeyError, ValueError, TypeError) as error:
            violations.append(make_violation("S2", "", "", (
                "A seat for student %s has an unreadable date, time, row or column (%s)."
                % (seat.get("roll_no", "?"), error))))
            continue
        rows.append({
            "label": session_label(day, start), "date": day, "start": start,
            "course": str(seat["course_code"]),
            "room": (str(seat["building_id"]), str(seat["room_id"])),
            "row": row_number, "column": column_number,
            "roll": str(seat["roll_no"]), "name": str(seat.get("name", "")),
        })
    return rows, violations


def group_by(rows, key_function):
    """Return {key: list of rows} using key_function(row) as the key."""
    groups = {}
    for row in rows:
        groups.setdefault(key_function(row), []).append(row)
    return groups


def effective_exam_end(exam, durations=None):
    """Return exam end time in minutes, falling back to course duration when end <= start."""
    if exam["end"] > exam["start"]:
        return exam["end"]
    if durations and exam["course"] in durations:
        return exam["start"] + int(durations[exam["course"]])
    return exam["end"]


def resolve_s1_sessions(exam_rows, durations=None):
    """S1: map each (date, start, course) to its overlapping-window session start.

    Two exams on the same date belong to the same S1 session if their [start, end)
    windows overlap directly or via a chain of overlaps; the session's start time is
    the earliest exam start in that merged component.
    """
    by_date = {}
    for exam in exam_rows:
        eff_end = effective_exam_end(exam, durations)
        by_date.setdefault(exam["date"], []).append(
            (exam["start"], eff_end, exam["course"])
        )
    s1_starts = {}
    for day, items in by_date.items():
        items.sort(key=lambda item: (item[0], item[1], item[2]))
        cur_start, cur_end, first_course = items[0]
        s1_starts[(day, cur_start, first_course)] = cur_start
        for start, eff_end, course in items[1:]:
            if start < cur_end:
                cur_end = max(cur_end, eff_end)
            else:
                cur_start = start
                cur_end = eff_end
            s1_starts[(day, start, course)] = cur_start
    return s1_starts


def check_s2_coverage(exam_rows, seat_rows, attendance, s1_starts=None):
    """S2: every registered student of every timetabled exam is seated exactly once for
    that exam, nobody unregistered is seated, and no seat row belongs to an exam that is
    not in the timetable."""
    violations = []
    seated = group_by(seat_rows, lambda r: (r["date"], r["start"], r["course"]))
    timetabled = set()
    for exam in exam_rows:
        expected_start = (
            s1_starts.get((exam["date"], exam["start"], exam["course"]), exam["start"])
            if s1_starts is not None
            else exam["start"]
        )
        expected_label = session_label(exam["date"], expected_start)
        key = (exam["date"], expected_start, exam["course"])
        timetabled.add(key)
        registered = attendance.get(exam["course"], [])
        registered_set = set(registered)
        counts = {}
        for seat in seated.get(key, []):
            counts[seat["roll"]] = counts.get(seat["roll"], 0) + 1
        for roll in registered:
            if counts.get(roll, 0) == 0:
                violations.append(make_violation("S2", expected_label, "", (
                    "Student %s is registered for %s but has no seat."
                    % (roll, exam["course"]))))
            elif counts[roll] > 1:
                violations.append(make_violation("S2", expected_label, "", (
                    "Student %s has %d seats for %s; exactly one is allowed."
                    % (roll, counts[roll], exam["course"]))))
        for roll in sorted(counts):
            if roll not in registered_set:
                violations.append(make_violation("S2", expected_label, "", (
                    "Student %s is seated for %s but is not registered for it."
                    % (roll, exam["course"]))))
    for key in sorted(seated):
        if key not in timetabled:
            first = seated[key][0]
            violations.append(make_violation("S2", first["label"], room_label(first["room"]), (
                "%d seats are given for %s at this time, but the timetable has no such exam."
                % (len(seated[key]), key[2]))))
    return violations


def check_s2_one_seat_per_session(seat_rows):
    """S2: a student is not seated twice in one session (e.g. for two courses at once)."""
    violations = []
    sessions = group_by(seat_rows, lambda r: r["label"])
    for label in sorted(sessions):
        courses_per_student = {}
        for seat in sessions[label]:
            courses_per_student.setdefault(seat["roll"], set()).add(seat["course"])
        for roll in sorted(courses_per_student):
            courses = courses_per_student[roll]
            if len(courses) > 1:
                violations.append(make_violation("S2", label, "", (
                    "Student %s is seated for %d courses in the same session (%s)."
                    % (roll, len(courses), ", ".join(sorted(courses))))))
    return violations


def check_s2_seats_exist_and_free(seat_rows, rooms, blocked):
    """S2: each seat is inside a real room, is not blocked, and is not shared by two
    students in the same session."""
    violations = []
    for seat in seat_rows:
        room = rooms.get(seat["room"])
        where = room_label(seat["room"])
        if room is None:
            violations.append(make_violation("S2", seat["label"], where, (
                "Student %s is seated in a room that does not exist." % seat["roll"])))
            continue
        if not (1 <= seat["row"] <= room["rows"] and 1 <= seat["column"] <= room["columns"]):
            violations.append(make_violation("S2", seat["label"], where, (
                "Student %s is at row %d, column %d, which is outside the room (%d x %d)."
                % (seat["roll"], seat["row"], seat["column"], room["rows"],
                   room["columns"]))))
        if (seat["row"], seat["column"]) in blocked.get(seat["room"], set()):
            violations.append(make_violation("S2", seat["label"], where, (
                "Student %s is at row %d, column %d, which is a blocked seat."
                % (seat["roll"], seat["row"], seat["column"]))))
    by_seat = group_by(seat_rows, lambda r: (r["label"], r["room"], r["row"], r["column"]))
    for key in sorted(by_seat):
        if len(by_seat[key]) > 1:
            rolls = ", ".join(sorted(s["roll"] for s in by_seat[key]))
            violations.append(make_violation("S2", key[0], room_label(key[1]), (
                "Row %d, column %d is shared by students %s." % (key[2], key[3], rolls))))
    return violations


def check_s2_names_match(seat_rows, students):
    """S2: every seated roll number is a known student and the printed name is the
    student's real name (a wrong name on the seating sheet would mislead invigilators)."""
    violations = []
    for seat in seat_rows:
        student = students.get(seat["roll"])
        where = room_label(seat["room"])
        if student is None:
            violations.append(make_violation("S2", seat["label"], where, (
                "Roll number %s is seated but is not in the students list." % seat["roll"])))
        elif student["name"].strip() != seat["name"].strip():
            violations.append(make_violation("S2", seat["label"], where, (
                "Student %s is listed as '%s' but the students file says '%s'."
                % (seat["roll"], seat["name"], student["name"]))))
    return violations


def session_end_times(exam_rows, durations=None):
    """Return {(date, start): end} where end is the latest end of the session's exams."""
    ends = {}
    for exam in exam_rows:
        key = (exam["date"], exam["start"])
        eff_end = effective_exam_end(exam, durations)
        ends[key] = max(ends.get(key, eff_end), eff_end)
    return ends


def check_s2_room_not_double_booked(seat_rows, exam_rows, durations=None):
    """S2: a room is not used by two different sessions whose times overlap on one date
    (two groups of students would need the same seats at the same moment)."""
    violations = []
    ends = session_end_times(exam_rows, durations)
    rooms_per_session = {}
    for seat in seat_rows:
        key = (seat["date"], seat["start"])
        if key in ends:
            rooms_per_session.setdefault(key, set()).add(seat["room"])
    sessions = sorted(rooms_per_session)
    for i in range(len(sessions)):
        for j in range(i + 1, len(sessions)):
            first, second = sessions[i], sessions[j]
            if first[0] != second[0]:
                continue
            overlap = first[1] < ends[second] and second[1] < ends[first]
            if not overlap:
                continue
            shared = rooms_per_session[first] & rooms_per_session[second]
            for room in sorted(shared):
                violations.append(make_violation(
                    "S2", session_label(second[0], second[1]), room_label(room), (
                        "This room is also used by the session at %s, and the two "
                        "sessions overlap in time." % session_label(first[0], first[1]))))
    return violations


def check_s3_courses_and_rows(label, room, seats, max_courses_per_room=2):
    """S3: in one room and session, at most max_courses_per_room courses; each occupied
    row holds exactly one course; with two courses the occupied rows alternate A-B-A-B."""
    violations = []
    where = room_label(room)
    courses = sorted(set(s["course"] for s in seats))
    if len(courses) > max_courses_per_room:
        violations.append(make_violation("S3", label, where, (
            "This room holds %d courses (%s); the limit is %d."
            % (len(courses), ", ".join(courses), max_courses_per_room))))
    courses_per_row = {}
    for seat in seats:
        courses_per_row.setdefault(seat["row"], set()).add(seat["course"])
    for row in sorted(courses_per_row):
        if len(courses_per_row[row]) > 1:
            violations.append(make_violation("S3", label, where, (
                "Row %d mixes courses %s; each row must hold one course."
                % (row, ", ".join(sorted(courses_per_row[row]))))))
    if len(courses) == 2:
        # With two courses, neighbouring occupied rows (in row order) must belong to
        # different courses, so no student sits right behind someone with the same paper.
        rows = sorted(courses_per_row)
        for i in range(len(rows) - 1):
            here, there = courses_per_row[rows[i]], courses_per_row[rows[i + 1]]
            if len(here) == 1 and here == there:
                violations.append(make_violation("S3", label, where, (
                    "Rows %d and %d both hold %s; with two courses the rows must "
                    "alternate A-B-A-B." % (rows[i], rows[i + 1], next(iter(here))))))
    return violations


def check_s4_row_gaps(label, room, seats, gap, room_obj=None, blocked_seats=None, col_gap=0):
    """S4: consecutive occupied rows are exactly gap + 1 apart (gap empty rows between).

    When `gap == 0`, skipping intermediate rows that have 0 usable seats (100% blocked)
    is permitted so seating can always begin at the front row. Skipping an unblocked
    row still produces an S4 violation.
    """
    violations = []
    rows = sorted(set(s["row"] for s in seats))
    blocked_set = blocked_seats or set()
    for i in range(len(rows) - 1):
        distance = rows[i + 1] - rows[i]
        if distance != gap + 1:
            if int(gap) == 0 and distance > 1 and room_obj is not None:
                all_blocked = all(
                    len(usable_columns(room_obj, blocked_set, r, col_gap=col_gap)) == 0
                    for r in range(rows[i] + 1, rows[i + 1])
                )
                if all_blocked:
                    continue
            violations.append(make_violation("S4", label, room_label(room), (
                "Occupied rows %d and %d have %d empty row(s) between them; exactly %d "
                "is required." % (rows[i], rows[i + 1], distance - 1, gap))))
    return violations


def check_s4_col_gaps(label, room_key, seats, room, blocked_seats, col_gap):
    """S4/V6: when col_gap > 0, consecutive occupied columns in a room must have at least
    col_gap non-fully-blocked empty columns strictly between them."""
    violations = []
    if int(col_gap) <= 0 or room is None:
        return violations
    occupied_cols = sorted(set(s["column"] for s in seats))
    if len(occupied_cols) < 2:
        return violations
    non_fully_blocked = {
        column
        for column in range(1, room["columns"] + 1)
        if any((row, column) not in blocked_seats for row in range(1, room["rows"] + 1))
    }
    for i in range(len(occupied_cols) - 1):
        left_col, right_col = occupied_cols[i], occupied_cols[i + 1]
        empty_between = sum(
            1 for col in range(left_col + 1, right_col) if col in non_fully_blocked
        )
        if empty_between < int(col_gap):
            violations.append(make_violation(
                "S4",
                label,
                room_label(room_key),
                (
                    "Occupied columns %d and %d have %d empty column(s) between them; "
                    "at least %d empty column(s) must sit between occupied columns."
                    % (left_col, right_col, empty_between, int(col_gap))
                ),
                check_id="V6",
            ))
    return violations


def name_order_key(roll, students, fallback_name):
    """S5 sort key: (name ignoring case, roll_no). Uses the students file name (D22)."""
    student = students.get(roll)
    name = student["name"] if student is not None else fallback_name
    return (name.casefold(), roll)


def check_s5_order_and_fill(
    label, room_key, course, seats, room, blocked_seats, students, col_gap=0
):
    """S5: inside one room and course, students are in name order A-Z (case-insensitive,
    ties by roll_no) filling front to back, left to right, skipping blocked seats.

    Two checks:
      1. Reading the seats in (row, column) order gives the students in name order.
      2. The seats used are exactly the first k usable seats of the course's rows, so
         there is no empty usable seat before the last student (no holes).
    """
    violations = []
    where = room_label(room_key)
    seats = sorted(seats, key=lambda s: (s["row"], s["column"]))
    actual_order = [s["roll"] for s in seats]
    expected_order = sorted(actual_order,
                            key=lambda roll: name_order_key(roll, students, roll))
    if actual_order != expected_order:
        for position in range(len(actual_order)):
            if actual_order[position] != expected_order[position]:
                seat = seats[position]
                violations.append(make_violation("S5", label, where, (
                    "Course %s is not in name order: row %d, column %d holds %s but "
                    "should hold %s." % (course, seat["row"], seat["column"],
                                         actual_order[position], expected_order[position]))))
                break   # one message per block is enough to locate the problem
    if room is None:
        return violations   # unknown room is already an S2 violation
    course_rows = sorted(set(s["row"] for s in seats))
    usable_in_order = []
    for row in course_rows:
        for column in usable_columns(room, blocked_seats, row, col_gap=col_gap):
            usable_in_order.append((row, column))
    expected_seats = usable_in_order[:len(seats)]
    actual_seats = [(s["row"], s["column"]) for s in seats]
    if actual_seats != expected_seats:
        violations.append(make_violation("S5", label, where, (
            "Course %s leaves an empty usable seat before its last student; seats must "
            "fill front to back, left to right." % course)))
    return violations


def check_s3_courses_and_columns(label, room, seats, max_courses_per_room=2):
    """S3 (column-alternating): in one room and session, at most max_courses_per_room
    courses; each occupied column holds exactly one course; with two courses the
    occupied columns alternate A-B-A-B."""
    violations = []
    where = room_label(room)
    courses = sorted(set(s["course"] for s in seats))
    if len(courses) > max_courses_per_room:
        violations.append(make_violation("S3", label, where, (
            "This room holds %d courses (%s); the limit is %d."
            % (len(courses), ", ".join(courses), max_courses_per_room))))
    courses_per_col = {}
    for seat in seats:
        courses_per_col.setdefault(seat["column"], set()).add(seat["course"])
    for col in sorted(courses_per_col):
        if len(courses_per_col[col]) > 1:
            violations.append(make_violation("S3", label, where, (
                "Column %d mixes courses %s; each column must hold one course."
                % (col, ", ".join(sorted(courses_per_col[col]))))))
    if len(courses) == 2:
        cols = sorted(courses_per_col)
        for i in range(len(cols) - 1):
            here, there = courses_per_col[cols[i]], courses_per_col[cols[i + 1]]
            if len(here) == 1 and here == there:
                violations.append(make_violation("S3", label, where, (
                    "Columns %d and %d both hold %s; with two courses the columns must "
                    "alternate A-B-A-B." % (cols[i], cols[i + 1], next(iter(here))))))
    return violations


def check_s4_col_gaps_primary(label, room, seats, col_gap, room_obj=None, blocked_seats=None, gap=0):
    """S4 (column-alternating): consecutive occupied columns are exactly col_gap + 1 apart.

    When `col_gap == 0`, skipping intermediate columns with 0 usable seats under `gap`
    (100% blocked) is permitted.
    """
    violations = []
    cols = sorted(set(s["column"] for s in seats))
    blocked_set = blocked_seats or set()
    for i in range(len(cols) - 1):
        distance = cols[i + 1] - cols[i]
        if distance != int(col_gap) + 1:
            if int(col_gap) == 0 and distance > 1 and room_obj is not None:
                all_blocked = all(
                    len(usable_rows(room_obj, blocked_set, c, gap=gap)) == 0
                    for c in range(cols[i] + 1, cols[i + 1])
                )
                if all_blocked:
                    continue
            violations.append(make_violation("S4", label, room_label(room), (
                "Occupied columns %d and %d have %d empty column(s) between them; "
                "exactly %d is required." % (cols[i], cols[i + 1], distance - 1, int(col_gap)))))
    return violations


def check_s4_row_gaps_secondary(label, room_key, seats, room, blocked_seats, gap):
    """S4 (column-alternating secondary): when gap > 0, consecutive occupied rows in a room
    must have at least gap non-fully-blocked empty rows strictly between them."""
    violations = []
    if int(gap) <= 0 or room is None:
        return violations
    occupied_rows = sorted(set(s["row"] for s in seats))
    if len(occupied_rows) < 2:
        return violations
    non_fully_blocked = {
        row
        for row in range(1, room["rows"] + 1)
        if any((row, col) not in blocked_seats for col in range(1, room["columns"] + 1))
    }
    for i in range(len(occupied_rows) - 1):
        top_row, bot_row = occupied_rows[i], occupied_rows[i + 1]
        empty_between = sum(
            1 for row in range(top_row + 1, bot_row) if row in non_fully_blocked
        )
        if empty_between < int(gap):
            violations.append(make_violation(
                "S4",
                label,
                room_label(room_key),
                (
                    "Occupied rows %d and %d have %d empty row(s) between them; "
                    "at least %d empty row(s) must sit between occupied rows."
                    % (top_row, bot_row, empty_between, int(gap))
                ),
            ))
    return violations


def check_s5_order_and_fill_columns(
    label, room_key, course, seats, room, blocked_seats, students, gap=0
):
    """S5 (column-alternating): inside one room and course, students are in name order A-Z
    (case-insensitive, ties by roll_no) filling left to right by column, front to back
    within each column, skipping blocked seats."""
    violations = []
    where = room_label(room_key)
    seats = sorted(seats, key=lambda s: (s["column"], s["row"]))
    actual_order = [s["roll"] for s in seats]
    expected_order = sorted(actual_order,
                            key=lambda roll: name_order_key(roll, students, roll))
    if actual_order != expected_order:
        for position in range(len(actual_order)):
            if actual_order[position] != expected_order[position]:
                seat = seats[position]
                violations.append(make_violation("S5", label, where, (
                    "Course %s is not in name order: row %d, column %d holds %s but "
                    "should hold %s." % (course, seat["row"], seat["column"],
                                         actual_order[position], expected_order[position]))))
                break
    if room is None:
        return violations
    course_cols = sorted(set(s["column"] for s in seats))
    usable_in_order = []
    for col in course_cols:
        for row in usable_rows(room, blocked_seats, col, gap=gap):
            usable_in_order.append((row, col))
    expected_seats = usable_in_order[:len(seats)]
    actual_seats = [(s["row"], s["column"]) for s in seats]
    if actual_seats != expected_seats:
        violations.append(make_violation("S5", label, where, (
            "Course %s leaves an empty usable seat before its last student; seats must "
            "fill column by column, front to back." % course)))
    return violations


def check_s6_accessibility(seat_rows, students, accessible):
    """S6: a flagged student sits only in an accessible room (floor 0, building with a
    ramp and medical assistance)."""
    violations = []
    for seat in seat_rows:
        student = students.get(seat["roll"])
        if student is not None and student["flagged"] and seat["room"] not in accessible:
            violations.append(make_violation("S6", seat["label"], room_label(seat["room"]), (
                "Student %s needs an accessible ground-floor seat, but this room is not "
                "on floor 0 of a building with both a ramp and medical assistance."
                % seat["roll"])))
    return violations


def verify_seating(
    raw_inputs,
    timetable,
    seating,
    gap=1,
    max_courses_per_room=2,
    col_gap=0,
    seating_layout="row_alternating",
):
    """Check a seating plan against S2-S6, recomputed from the raw inputs.

    Inputs: raw_inputs (plain dicts; settings may be None), timetable (list of dicts),
    seating (list of dicts), gap (empty rows between occupied rows, S4),
    max_courses_per_room (S3, default 2 — the verifier uses it only for S3 checks),
    col_gap (minimum empty columns between occupied columns, S4/V6, default 0),
    seating_layout ("row_alternating" or "column_alternating", default "row_alternating").
    Sessions come from the timetable via S1 overlapping-window union.
    Timetable rules (T2-T5) are not re-checked here; verify_timetable does that.
    Output: list of violation dicts; empty means verified.
    """
    rooms = read_rooms(raw_inputs)
    blocked = read_blocked(raw_inputs)
    students = read_students(raw_inputs)
    attendance = read_attendance(raw_inputs)
    durations = read_durations(raw_inputs)
    accessible = accessible_room_keys(raw_inputs, rooms)

    exam_rows, violations = read_timetable_rows(timetable, "S2")
    seat_rows, seat_violations = read_seating_rows(seating)
    violations += seat_violations

    s1_starts = resolve_s1_sessions(exam_rows, durations)
    violations += check_s2_coverage(exam_rows, seat_rows, attendance, s1_starts=s1_starts)
    violations += check_s2_one_seat_per_session(seat_rows)
    violations += check_s2_seats_exist_and_free(seat_rows, rooms, blocked)
    violations += check_s2_names_match(seat_rows, students)
    violations += check_s2_room_not_double_booked(seat_rows, exam_rows, durations=durations)

    # S3, S4 and S5 look at one room in one session at a time.
    by_room = group_by(seat_rows, lambda r: (r["label"], r["room"]))
    for (label, room_key) in sorted(by_room):
        seats = by_room[(label, room_key)]
        room_obj = rooms.get(room_key)
        room_blocked = blocked.get(room_key, set())
        if seating_layout == "column_alternating":
            violations += check_s3_courses_and_columns(label, room_key, seats, max_courses_per_room)
            violations += check_s4_col_gaps_primary(
                label, room_key, seats, col_gap,
                room_obj=room_obj, blocked_seats=room_blocked, gap=gap,
            )
            violations += check_s4_row_gaps_secondary(label, room_key, seats, room_obj, room_blocked, gap)
            by_course = group_by(seats, lambda r: r["course"])
            for course in sorted(by_course):
                violations += check_s5_order_and_fill_columns(
                    label, room_key, course, by_course[course], room_obj,
                    room_blocked, students, gap=gap)
        else:
            violations += check_s3_courses_and_rows(label, room_key, seats, max_courses_per_room)
            violations += check_s4_row_gaps(
                label, room_key, seats, gap,
                room_obj=room_obj, blocked_seats=room_blocked, col_gap=col_gap,
            )
            violations += check_s4_col_gaps(label, room_key, seats, room_obj, room_blocked, col_gap)
            by_course = group_by(seats, lambda r: r["course"])
            for course in sorted(by_course):
                violations += check_s5_order_and_fill(
                    label, room_key, course, by_course[course], room_obj,
                    room_blocked, students, col_gap=col_gap)

    violations += check_s6_accessibility(seat_rows, students, accessible)
    return violations
