"""Clash handling (T7) and the readiness checks of both tools.

T7 in plain words: when a timetable breaks a rule (an uploaded timetable, or one where
the user moved an exam by hand), we show each affected exam, the rule it breaks, and
EVERY (date, session) slot where that exam could go without breaking T2-T5. The user
picks a slot or skips the exam. Nothing is ever changed silently; after each change the
page simply calls find_clashes again (re-run all checks).

The checks reuse the bookkeeping helpers of core/scheduler_backtracking.py, so "a valid
slot" here means exactly what "a consistent slot" means to the solvers. A timetable with
no clashes is still sent to core/verifier.py before it is released.

No streamlit here (hard rule 2).
"""

import dataclasses
from datetime import datetime
from fractions import Fraction
from zoneinfo import ZoneInfo

from core.models import OUTCOME_PROVEN_INFEASIBLE, TimetableEntry
from core.scheduler_backtracking import (build_context, check_sessions_seatable, new_assignment,
                                         place, slot_is_consistent)
from core.sessions import (campus_capacity, exam_end, is_accessible_room, longest_duration,
                           session_start, sessions_per_day, time_to_minutes)


# ===========================================================================
# Small helpers
# ===========================================================================

def make_clash(course_code, rule, detail, valid_slots):
    """One clash dict as shown on the review screen (T7)."""
    return {"course_code": course_code, "rule": rule, "detail": detail,
            "valid_slots": list(valid_slots)}


def message(level, rule, text):
    """One readiness line: level is "error", "warning" or "ok"."""
    return {"level": level, "rule": rule, "message": text}


def hhmm(value):
    """datetime.time -> "HH:MM"."""
    return value.strftime("%H:%M")


MINUTES_PER_DAY = 24 * 60


def minutes_text(minutes):
    """Minutes after midnight -> "HH:MM", or "HH:MM the next day" past midnight.

    Used for computed end times of uploaded exams, which may run past midnight and so
    cannot be turned into a datetime.time (T2 reports them instead of crashing).
    """
    days, rest = divmod(int(minutes), MINUTES_PER_DAY)
    text = "%02d:%02d" % (rest // 60, rest % 60)
    if days == 1:
        return text + " the next day"
    if days > 1:
        return text + " (%d days later)" % days
    return text


def session_step(settings, inputs):
    """L + w: the minutes between two session starts (T2)."""
    return longest_duration(inputs.courses) + settings.wait_minutes


def entry_position(entry, settings, inputs):
    """Where an exam sits inside its day, measured in sessions.

    For an exam on the session grid this is simply its session index (0, 1, 2 ...).
    An uploaded exam may start off the grid (that is a T2 clash); we still need its
    position for T4, so we use the exact fraction (start - day start) / (L + w).
    "Positions differ by less than 2" then means the same as the verifier's "start times
    differ by less than 2 x (L + w)", for on-grid and off-grid exams alike.
    """
    step = session_step(settings, inputs)
    offset = time_to_minutes(entry.start) - time_to_minutes(settings.day_start)
    if step <= 0:
        return Fraction(offset)
    position = Fraction(offset, step)
    if position.denominator == 1:
        return int(position)
    return position


# ===========================================================================
# T7: find clashes
# ===========================================================================

def find_clashes(inputs, settings, timetable, skipped=()):
    """Check a timetable against T2-T5 and list every clash with its valid slots (T7).

    Inputs: ExamInputs, TimetableSettings, list of TimetableEntry, and the codes of the
    courses the user skipped (D15).
    Output: list of {"course_code", "rule", "detail", "valid_slots"}; an empty list
    means no clash. valid_slots lists every (date, session_index) where moving just
    this course (all others fixed) breaks no T2-T5 rule for it.
    """
    skipped = set(skipped)
    ctx = build_context(inputs, settings)
    known = set(ctx["courses"])
    found = []    # (course_code, rule, detail) before valid slots are added

    found += t2_problems(timetable, settings, inputs, ctx)
    found += t3_problems(timetable, known, skipped)
    found += t4_problems(timetable, settings, inputs, ctx)
    seating_cache = {}
    found += t5_problems(timetable, settings, inputs, ctx, seating_cache=seating_cache)

    clashes = []
    seen = set()
    slot_cache = {}
    for code, rule, detail in found:
        if (code, rule, detail) in seen:
            continue
        seen.add((code, rule, detail))
        if code not in slot_cache:
            slot_cache[code] = valid_slots_for(
                code, timetable, settings, inputs, ctx, seating_cache=seating_cache
            )
        clashes.append(make_clash(code, rule, detail, slot_cache[code]))
    clashes.sort(key=lambda c: (c["rule"], c["course_code"]))
    return clashes


def t2_problems(timetable, settings, inputs, ctx):
    """T2: exam date is an exam date, start is a session start, end = start + own
    duration (D9), and the exam finishes by the daily end time."""
    problems = []
    dates = set(settings.dates)
    starts = set()
    count = sessions_per_day(settings.day_start, settings.day_end,
                             longest_duration(inputs.courses), settings.wait_minutes)
    for index in range(count):
        starts.add(session_start(settings, inputs.courses, index))
    for entry in timetable:
        code = entry.course_code
        if code not in ctx["duration"]:
            continue          # unknown course: reported under T3
        if entry.date not in dates:
            problems.append((code, "T2", "%s is on %s, which is not one of the exam dates."
                             % (code, entry.date.isoformat())))
        if entry.start not in starts:
            allowed = ", ".join(hhmm(s) for s in sorted(starts)) or "none"
            problems.append((code, "T2", "%s starts at %s, which is not a session start "
                             "(allowed: %s)." % (code, hhmm(entry.start), allowed)))
        # Work in minutes after midnight, never through exam_end(): an uploaded exam
        # at 23:00 with a 60-minute course would "end" at 24:00, which is not a valid
        # clock time and would crash. Here it is simply reported as a T2 clash.
        duration = int(ctx["duration"][code])
        end_minutes = time_to_minutes(entry.start) + duration
        if time_to_minutes(entry.end) != end_minutes:
            problems.append((code, "T2", "%s ends at %s but should end at %s (start + its "
                             "own %d minutes)." % (code, hhmm(entry.end),
                                                   minutes_text(end_minutes), duration)))
        if (end_minutes > time_to_minutes(settings.day_end)
                or entry.end > settings.day_end):
            problems.append((code, "T2", "%s finishes after the daily end time %s%s."
                             % (code, hhmm(settings.day_end),
                                " (it would end after midnight)"
                                if end_minutes >= MINUTES_PER_DAY else "")))
    return problems


def t3_problems(timetable, known, skipped):
    """T3: each course has exactly one exam; no unknown course; a skipped course is
    absent and a course that is not skipped is present (D15)."""
    problems = []
    counts = {}
    for entry in timetable:
        counts[entry.course_code] = counts.get(entry.course_code, 0) + 1
    for code in sorted(counts):
        if code not in known:
            problems.append((code, "T3", "%s is not in the course list. Skip it to remove "
                             "it from the timetable." % code))
        elif code in skipped:
            problems.append((code, "T3", "%s was skipped but still appears in the "
                             "timetable." % code))
        elif counts[code] > 1:
            problems.append((code, "T3", "%s is scheduled %d times; a course has exactly "
                             "one exam time for all its students and sections."
                             % (code, counts[code])))
    for code in sorted(known):
        if code not in counts and code not in skipped:
            problems.append((code, "T3", "%s has no exam in the timetable. Pick a slot or "
                             "skip it." % code))
    return problems


def exams_of_students(timetable, settings, inputs, ctx):
    """{roll: list of (date, position, course)} for every exam in the timetable."""
    exams = {}
    for entry in timetable:
        position = entry_position(entry, settings, inputs)
        for roll in ctx["students_of"].get(entry.course_code, []):
            exams.setdefault(roll, []).append((entry.date, position, entry.course_code))
    return exams


def t4_problems(timetable, settings, inputs, ctx):
    """T4: no student has 3+ exams on one day, and two exams of one student on the same
    day are at least 2 sessions apart (D1). Every course involved is reported.

    Students with the same problem are grouped, so the user sees one line per problem,
    not one per student.
    """
    too_many = {}    # (date, courses) -> list of rolls
    too_close = {}   # (date, course a, course b) -> list of rolls
    exams = exams_of_students(timetable, settings, inputs, ctx)
    for roll in sorted(exams):
        per_day = {}
        for day, position, code in exams[roll]:
            per_day.setdefault(day, []).append((position, code))
        for day in sorted(per_day):
            items = sorted(per_day[day])
            if len(items) > 2:
                key = (day, tuple(sorted(code for _, code in items)))
                too_many.setdefault(key, []).append(roll)
            for i in range(len(items)):
                for j in range(i + 1, len(items)):
                    if abs(items[i][0] - items[j][0]) < 2:
                        key = (day, items[i][1], items[j][1])
                        too_close.setdefault(key, []).append(roll)
    problems = []
    for (day, codes), rolls in sorted(too_many.items()):
        detail = ("%d student(s) (%s) would sit %d exams on %s (%s); the limit is 2."
                  % (len(rolls), short_list(rolls), len(codes), day.isoformat(),
                     ", ".join(codes)))
        for code in codes:
            problems.append((code, "T4", detail))
    for (day, first, second), rolls in sorted(too_close.items()):
        detail = ("%d student(s) (%s) sit %s and %s on %s with no full session between "
                  "them." % (len(rolls), short_list(rolls), first, second, day.isoformat()))
        problems.append((first, "T4", detail))
        problems.append((second, "T4", detail))
    return problems


def short_list(rolls, limit=5):
    """Roll numbers as text, cut after `limit` so messages stay short."""
    text = ", ".join(rolls[:limit])
    if len(rolls) > limit:
        text += " and %d more" % (len(rolls) - limit)
    return text


def t5_problems(timetable, settings, inputs, ctx, seating_cache=None):
    """T5/T4: each session fits the campus under gap & max_courses_per_room, and passes
    the MRV seating solver. Every course of a session that does not fit is reported."""
    sessions = {}
    for entry in timetable:
        key = (entry.date, entry.start)
        sessions.setdefault(key, []).append(entry)
    max_c = max(1, ctx["max_courses_per_room"])
    problems = []
    for (day, start) in sorted(sessions):
        entries = sessions[(day, start)]
        codes = [e.course_code for e in entries]
        students = sum(ctx["size"].get(code, 0) for code in codes)
        flagged = sum(ctx["flagged"].get(code, 0) for code in codes)
        flagged_courses = sum(1 for code in set(codes) if ctx["flagged"].get(code, 0) > 0)
        label = "%s %s" % (day.isoformat(), hhmm(start))
        details = []
        if students > ctx["total_seats"]:
            details.append("The session %s has %d students but the campus has only %d "
                           "usable seats." % (label, students, ctx["total_seats"]))
        if flagged > ctx["accessible_seats"]:
            details.append("The session %s has %d students who need an accessible "
                           "ground-floor seat but only %d exist."
                           % (label, flagged, ctx["accessible_seats"]))
        if len(codes) > ctx["max_courses"]:
            details.append("The session %s has %d courses but the rooms can hold at most "
                           "%d." % (label, len(codes), ctx["max_courses"]))
        if flagged_courses > ctx["max_flagged_courses"]:
            details.append("The session %s has %d courses with students who need an "
                           "accessible ground-floor seat, but the %d accessible room(s) "
                           "hold at most %d courses (%d per room, D24)."
                           % (label, flagged_courses, ctx["max_flagged_courses"] // max_c,
                              ctx["max_flagged_courses"], max_c))
        if not details and all(code in ctx["duration"] for code in codes):
            known_entries = [
                dataclasses.replace(e, end=exam_end(e.start, ctx["duration"][e.course_code]))
                if time_to_minutes(e.start) + ctx["duration"][e.course_code] < MINUTES_PER_DAY
                else e
                for e in entries
            ]
            ok, outcome, err = check_sessions_seatable(
                known_entries, inputs, settings, per_session_limit=0.5, cache=seating_cache
            )
            if not ok and outcome == OUTCOME_PROVEN_INFEASIBLE and err is not None:
                details.append(err["detail"])
        for detail in details:
            for code in sorted(set(codes)):
                problems.append((code, "T5", detail))
    return problems


def valid_slots_for(course_code, timetable, settings, inputs, ctx, seating_cache=None):
    """T7: every (date, session_index) where `course_code` could go, with all other
    exams kept where they are and any duplicates of this course removed.

    A slot is valid when it breaks no T2-T5 rule for this course: it is a real session
    (T2, D9 end time is set when the move is applied), the course appears once (T3),
    and the solvers' consistency check + MRV seating check pass against the other exams.
    An unknown course has no valid slot; it can only be skipped.
    """
    if course_code not in ctx["duration"]:
        return []
    others = new_assignment()
    entries_by_slot = {}
    for entry in timetable:
        if entry.course_code == course_code:
            continue
        # Off-grid exams keep their exact (fractional) position, see entry_position.
        pos = entry_position(entry, settings, inputs)
        slot_key = (entry.date, pos)
        place(entry.course_code, slot_key, others, ctx)
        if entry.course_code in ctx["duration"]:
            entries_by_slot.setdefault(slot_key, []).append(entry)
    duration = int(ctx["duration"][course_code])
    valid = []
    for slot in ctx["slots"]:
        if not slot_is_consistent(course_code, slot, others, ctx):
            continue
        session_entries = list(entries_by_slot.get(slot, []))
        day, index = slot
        start = session_start(settings, inputs.courses, index)
        candidate_entry = TimetableEntry(
            course_code=course_code, date=day, session_index=index, start=start,
            end=exam_end(start, duration),
            student_count=ctx["size"].get(course_code, 0), pinned=False,
        )
        ok, outcome, _ = check_sessions_seatable(
            session_entries + [candidate_entry], inputs, settings,
            per_session_limit=0.5, cache=seating_cache,
        )
        if ok or outcome != OUTCOME_PROVEN_INFEASIBLE:
            valid.append(slot)
    return valid


# ===========================================================================
# T7: apply the user's choice
# ===========================================================================

def apply_choice(inputs, settings, timetable, skipped, course_code, choice):
    """Apply the user's answer to a clash (T7). Never changes anything silently and
    never mutates the inputs: it returns NEW lists of NEW entries.

    choice = (date, session_index): every entry of the course is replaced by one exam
             in that slot, start = session start, end = start + own duration (D9),
             pinned=True (the user placed it by hand, D14). The course is no longer
             skipped.
    choice = "skip": the course is removed from the timetable and added to the skipped
             list (D15).
    Output: (new_timetable, new_skipped).
    """
    new_skipped = [code for code in skipped]
    if choice == "skip":
        new_timetable = [dataclasses.replace(e) for e in timetable if e.course_code != course_code]
        if course_code not in new_skipped:
            new_skipped.append(course_code)
        return new_timetable, new_skipped

    day, index = choice
    # The choice comes from valid_slots_for, so it is a real session of the grid and
    # start + duration always fits before the daily end time. Check anyway, so a bad
    # index gives a clear message instead of an "hour must be in 0..23" error.
    count = sessions_per_day(settings.day_start, settings.day_end,
                             longest_duration(inputs.courses), settings.wait_minutes)
    if not 0 <= index < count:
        raise ValueError("Session %s does not exist; pick one of the listed valid slots."
                         % (index + 1,))
    durations = {course.course_code: course.duration_minutes for course in inputs.courses}
    start = session_start(settings, inputs.courses, index)
    moved = TimetableEntry(
        course_code=course_code, date=day, session_index=index, start=start,
        end=exam_end(start, durations[course_code]),
        student_count=len(set(inputs.attendance.get(course_code, []))), pinned=True)
    new_timetable = []
    placed = False
    for entry in timetable:
        if entry.course_code != course_code:
            new_timetable.append(dataclasses.replace(entry))
        elif not placed:
            new_timetable.append(moved)      # keep the course where it was in the list
            placed = True
    if not placed:
        new_timetable.append(moved)
    new_skipped = [code for code in new_skipped if code != course_code]
    return new_timetable, new_skipped


# ===========================================================================
# Scheduler step 5: readiness check
# ===========================================================================

def timetable_readiness(inputs, settings, timezone_name="Asia/Karachi"):
    """Scheduler step 5: plain-language checks before any solver runs."""
    items = []
    ctx = build_context(inputs, settings)
    per_day = sessions_per_day(settings.day_start, settings.day_end,
                               longest_duration(inputs.courses), settings.wait_minutes)
    n_dates = len(set(settings.dates))
    n_slots = len(ctx["slots"])
    seats = ctx["total_seats"]
    access = ctx["accessible_seats"]
    max_c = max(1, ctx["max_courses_per_room"])

    if settings.dates:
        today = datetime.now(ZoneInfo(timezone_name)).date()
        past_dates = sorted({d for d in settings.dates if d < today})
        if past_dates:
            items.append(message("warning", "T1", (
                "%d selected exam date(s) (%s) are in the past relative to %s."
                % (len(past_dates), ", ".join(d.isoformat() for d in past_dates[:3]),
                   today.isoformat()))))

    if per_day == 0:
        items.append(message("error", "T2", (
            "The day from %s to %s is too short for the longest exam (%d minutes). "
            "Make the day longer or the exam shorter."
            % (hhmm(settings.day_start), hhmm(settings.day_end),
               longest_duration(inputs.courses)))))
    if n_dates == 0:
        items.append(message("error", "T1", "No exam dates are chosen."))

    for code in ctx["courses"]:
        if ctx["size"][code] > seats:
            items.append(message("error", "T5", (
                "%s has %d students but the campus holds only %d per session. Add rooms "
                "or remove blocked seats." % (code, ctx["size"][code], seats))))
        elif seats and ctx["size"][code] > 0.9 * seats:
            items.append(message("warning", "T5", (
                "%s fills %d of the %d seats on its own; little room is left for other "
                "exams in its session." % (code, ctx["size"][code], seats))))
        if ctx["flagged"][code] > access:
            items.append(message("error", "T5", (
                "%s has %d students who need an accessible ground-floor seat but the "
                "campus has only %d such seats." % (code, ctx["flagged"][code], access))))

    total_students = sum(ctx["size"].values())
    if n_slots and total_students > n_slots * seats:
        items.append(message("error", "T5", (
            "All exams together need %d seats but %d sessions x %d seats give only %d. "
            "Add dates, rooms or a longer day." % (total_students, n_slots, seats,
                                                   n_slots * seats))))
    elif n_slots and total_students > 0.8 * n_slots * seats:
        items.append(message("warning", "T5", (
            "Capacity is tight: the exams use %d%% of all seats in all sessions."
            % round(100 * total_students / (n_slots * seats)))))
    if n_slots and len(ctx["courses"]) > n_slots * ctx["max_courses"]:
        items.append(message("error", "T5", (
            "There are %d courses but the sessions can hold at most %d (%d per room per "
            "session)." % (len(ctx["courses"]), n_slots * ctx["max_courses"], max_c))))
    items += flagged_course_messages(ctx, n_slots)

    items += student_load_messages(ctx, per_day, n_dates)

    if not any(item["level"] == "error" for item in items):
        items.insert(0, message("ok", "T1-T5", (
            "Ready: %d dates x %d sessions = %d slots for %d courses; each session can "
            "seat %d students (%d accessible)."
            % (n_dates, per_day, n_slots, len(ctx["courses"]), seats, access))))
    return items


def flagged_course_messages(ctx, n_slots):
    """T5/D24: flagged students sit only in accessible rooms (S6) and a room holds at
    most max_courses_per_room courses (S3)."""
    flagged_codes = [code for code in ctx["courses"] if ctx["flagged"][code] > 0]
    max_c = max(1, ctx["max_courses_per_room"])
    rooms = ctx["max_flagged_courses"] // max_c
    if flagged_codes and rooms == 0:
        return [message("error", "T5", (
            "%d course(s) (%s) have students who need an accessible ground-floor seat, "
            "but no room is accessible (floor 0 in a building with a ramp and medical "
            "help). Add such a room." % (len(flagged_codes), short_list(flagged_codes))))]
    limit = n_slots * ctx["max_flagged_courses"]
    if n_slots and len(flagged_codes) > limit:
        return [message("error", "T5", (
            "%d courses have students who need an accessible ground-floor seat, but %d "
            "sessions x %d accessible room(s) x %d courses hold at most %d (D24). Add "
            "accessible rooms, dates or a longer day."
            % (len(flagged_codes), n_slots, rooms, max_c, limit)))]
    return []


def student_load_messages(ctx, per_day, n_dates):
    """T4: a student can sit at most 2 exams a day, with a full session between them.

    So one day holds at most min(2, (sessions + 1) // 2) of a student's exams: with 1 or
    2 sessions a day only 1, with 3 or more sessions 2.
    """
    per_student_day = min(2, (per_day + 1) // 2)
    limit = per_student_day * n_dates
    count = {}
    for code in ctx["courses"]:
        for roll in ctx["students_of"][code]:
            count[roll] = count.get(roll, 0) + 1
    too_many = sorted(roll for roll in count if count[roll] > limit)
    at_limit = sorted(roll for roll in count if count[roll] == limit)
    items = []
    if per_day > 0 and too_many:
        items.append(message("error", "T4", (
            "%d student(s) (%s) take more exams than the dates allow (at most %d a day x "
            "%d dates = %d). Add exam dates." % (len(too_many), short_list(too_many),
                                                  per_student_day, n_dates, limit))))
    elif per_day > 0 and at_limit:
        items.append(message("warning", "T4", (
            "%d student(s) (%s) need every exam date at full load; the search may fail. "
            "Consider adding a date." % (len(at_limit), short_list(at_limit)))))
    return items


# ===========================================================================
# Seating step 5: readiness check (D19)
# ===========================================================================

def seating_readiness(
    inputs, timetable, gap=1, max_courses_per_room=2, col_gap=0, seating_layout="row_alternating"
):
    """Seating step 5: checks on the timetable and campus before seating (D19)."""
    items = []
    items += seating_t3_messages(inputs, timetable)
    items += seating_t4_messages(inputs, timetable)
    items += seating_overlap_messages(timetable)
    items += seating_capacity_messages(
        inputs,
        timetable,
        gap,
        max_courses_per_room,
        col_gap=col_gap,
        seating_layout=seating_layout,
    )
    if not any(item["level"] == "error" for item in items):
        sessions = set((e.date, e.start) for e in timetable)
        layout_label = (
            "alternating by columns"
            if seating_layout == "column_alternating"
            else "alternating by rows"
        )
        gap_text = (
            "an empty-row gap of %d, empty-column gap of %d (%s)" % (gap, col_gap, layout_label)
            if int(col_gap) > 0
            else "an empty-row gap of %d (%s)" % (gap, layout_label)
        )
        items.insert(0, message("ok", "S1-S7", (
            "Ready: %d exams in %d sessions fit the campus with %s."
            % (len(timetable), len(sessions), gap_text))))
    return items


def seating_t3_messages(inputs, timetable):
    """T3 in seating: a course twice, or a course without attendance."""
    items = []
    counts = {}
    for entry in timetable:
        counts[entry.course_code] = counts.get(entry.course_code, 0) + 1
    for code in sorted(counts):
        if counts[code] > 1:
            items.append(message("error", "T3", (
                "%s appears %d times in the timetable; each course has exactly one exam."
                % (code, counts[code]))))
        if not inputs.attendance.get(code):
            items.append(message("error", "T3", (
                "%s is in the timetable but has no attendance list, so nobody can be "
                "seated for it. Upload attendance_%s.csv." % (code, code))))
    return items


def seating_t4_messages(inputs, timetable):
    """T4 in seating (D19): same-session exams, overlapping exams, 3+ exams a day."""
    exams = {}
    for entry in timetable:
        for roll in set(inputs.attendance.get(entry.course_code, [])):
            exams.setdefault(roll, []).append(entry)
    same_session = {}
    overlapping = {}
    too_many = {}
    for roll in sorted(exams):
        mine = sorted(exams[roll], key=lambda e: (e.date, e.start, e.course_code))
        per_day = {}
        for entry in mine:
            per_day.setdefault(entry.date, []).append(entry.course_code)
        for day, codes in per_day.items():
            if len(codes) > 2:
                too_many.setdefault((day, tuple(sorted(codes))), []).append(roll)
        for i in range(len(mine)):
            for j in range(i + 1, len(mine)):
                a, b = mine[i], mine[j]
                if a.date != b.date:
                    continue
                if a.start == b.start:
                    same_session.setdefault((a.date, a.start, a.course_code, b.course_code),
                                            []).append(roll)
                elif a.start < b.end and b.start < a.end:
                    overlapping.setdefault((a.date, a.course_code, b.course_code),
                                           []).append(roll)
    items = []
    for (day, start, a, b), rolls in sorted(same_session.items()):
        items.append(message("error", "T4", (
            "%d student(s) (%s) are in both %s and %s in the same session (%s %s)."
            % (len(rolls), short_list(rolls), a, b, day.isoformat(), hhmm(start)))))
    for (day, a, b), rolls in sorted(overlapping.items()):
        items.append(message("error", "T4", (
            "%d student(s) (%s) have %s and %s at overlapping times on %s."
            % (len(rolls), short_list(rolls), a, b, day.isoformat()))))
    for (day, codes), rolls in sorted(too_many.items()):
        items.append(message("error", "T4", (
            "%d student(s) (%s) have %d exams on %s (%s); the limit is 2."
            % (len(rolls), short_list(rolls), len(codes), day.isoformat(), ", ".join(codes)))))
    return items


def seating_sessions(timetable):
    """{(date, start): {"end": latest end, "courses": list}} (S1: same date and start
    time form one session)."""
    sessions = {}
    for entry in timetable:
        key = (entry.date, entry.start)
        info = sessions.setdefault(key, {"end": entry.end, "courses": []})
        info["end"] = max(info["end"], entry.end)
        info["courses"].append(entry.course_code)
    return sessions


def seating_overlap_messages(timetable):
    """S1 (D19): two sessions on one date whose times overlap would need the same rooms
    at the same moment, so they are rejected."""
    sessions = seating_sessions(timetable)
    keys = sorted(sessions)
    items = []
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            (day_a, start_a), (day_b, start_b) = keys[i], keys[j]
            if day_a != day_b:
                continue
            if start_a < sessions[keys[j]]["end"] and start_b < sessions[keys[i]]["end"]:
                items.append(message("error", "S1", (
                    "On %s the session at %s (until %s) overlaps the session at %s; the "
                    "rooms would be double-booked." % (day_a.isoformat(), hhmm(start_a),
                                                       hhmm(sessions[keys[i]]["end"]),
                                                       hhmm(start_b)))))
    return items


def seating_capacity_messages(
    inputs, timetable, gap, max_courses_per_room=2, col_gap=0, seating_layout="row_alternating"
):
    """S2/S3/S6: each session must fit the campus with the chosen row/column gaps (D18)."""
    capacity = campus_capacity(
        inputs, gap=gap, col_gap=col_gap, seating_layout=seating_layout
    )
    accessible_rooms = sum(1 for room in inputs.rooms
                           if is_accessible_room(room, inputs.buildings))
    flagged_rolls = set(s.roll_no for s in inputs.students if s.requires_accessible_ground_floor)
    items = []
    sessions = seating_sessions(timetable)
    for (day, start) in sorted(sessions):
        codes = sessions[(day, start)]["courses"]
        students = 0
        flagged = 0
        flagged_codes = set()
        for code in codes:
            rolls = set(inputs.attendance.get(code, []))
            students += len(rolls)
            flagged += len(rolls & flagged_rolls)
            if rolls & flagged_rolls:
                flagged_codes.add(code)
        flagged_courses = len(flagged_codes)
        label = "%s %s" % (day.isoformat(), hhmm(start))
        if students > capacity["total_seats"]:
            items.append(message("error", "S2", (
                "Session %s has %d students but with an empty-row gap of %d the rooms "
                "hold only %d. Add rooms or lower the gap."
                % (label, students, gap, capacity["total_seats"]))))
        elif capacity["total_seats"] and students > 0.9 * capacity["total_seats"]:
            items.append(message("warning", "S2", (
                "Session %s uses %d of %d usable seats; seating will be tight."
                % (label, students, capacity["total_seats"]))))
        if flagged > capacity["accessible_seats"]:
            items.append(message("error", "S6", (
                "Session %s has %d students who need an accessible ground-floor seat but "
                "only %d such seats exist with this gap."
                % (label, flagged, capacity["accessible_seats"]))))
        if len(codes) > max_courses_per_room * capacity["room_count"]:
            items.append(message("error", "S3", (
                "Session %s has %d courses but %d rooms can hold at most %d (%d per room)."
                % (label, len(codes), capacity["room_count"],
                   max_courses_per_room * capacity["room_count"], max_courses_per_room))))
        if flagged_courses > max_courses_per_room * accessible_rooms:
            items.append(message("error", "S6", (
                "Session %s has %d courses with students who need an accessible "
                "ground-floor seat, but %d accessible room(s) can hold at most %d of them "
                "(%d courses per room, D24)."
                % (label, flagged_courses, accessible_rooms,
                   max_courses_per_room * accessible_rooms, max_courses_per_room))))
    return items


# ===========================================================================
# Automatic solver selection based on dataset & constraint conditions
# ===========================================================================

def recommend_timetable_method(inputs, settings, time_limit_seconds=60.0):
    """Pick the best timetable solver ('plain', 'mrv_fc', or 'ga') and explain why.

    Based on benchmark behaviour and CSP properties:
      - Tiny instances with zero soft-cost weights -> 'plain' (instant first solution).
      - Very large loose timetables (>60 courses, >=2.5x slot slack, >=20 s) -> 'ga'.
      - Standard, tight, or soft-cost-optimised schedules -> 'mrv_fc' (100% benchmark
        success up to 500+ students, branch-and-bound T5 optimization, and sound
        infeasibility detection).
    """
    ctx = build_context(inputs, settings)
    n_courses = len(ctx["courses"])
    n_students = len(inputs.students)
    n_slots = len(ctx["slots"])

    if n_courses <= 6 and n_students <= 40 and float(settings.alpha) == 0.0 and float(settings.beta) == 0.0:
        return (
            "plain",
            f"Small schedule ({n_courses} courses, {n_students} students) with zero penalty weights — plain backtracking finds a valid timetable immediately.",
        )
    if n_courses > 60 and float(time_limit_seconds) >= 20.0 and n_slots >= 2.5 * max(1, n_courses):
        return (
            "ga",
            f"Large, loosely constrained schedule ({n_courses} courses across {n_slots} slots) — Genetic Algorithm explores global layouts effectively within {int(time_limit_seconds)} s.",
        )
    return (
        "mrv_fc",
        f"Best fit for {n_courses} courses and {n_students} students — MRV + forward checking achieves 100% benchmark success, minimizes exam days/close exams (T5), and detects infeasibility.",
    )


def recommend_seating_method(
    inputs,
    timetable,
    gap=1,
    max_courses_per_room=2,
    time_limit_seconds=60.0,
    col_gap=0,
    seating_layout="row_alternating",
):
    """Pick the best seating solver ('mrv_fc' or 'ga') and explain why.

    Based on benchmark behaviour:
      - Medium-large campuses (100..500 students, >=8 rooms, <=85% peak utilisation, >=15 s)
        -> 'ga' (packs students into fewer rooms with higher seat utilisation).
      - University-scale (>500 students), tight capacities, small campuses, or short budgets
        -> 'mrv_fc' (fast exact solver with 100% success up to 2,000+ students).
    """
    capacity = campus_capacity(
        inputs, gap=gap, col_gap=col_gap, seating_layout=seating_layout
    )
    flagged_rolls = {s.roll_no for s in inputs.students if s.requires_accessible_ground_floor}
    sessions = seating_sessions(timetable)
    max_ratio = 0.0
    max_flag_ratio = 0.0
    for info in sessions.values():
        enrolled = set()
        for code in info["courses"]:
            enrolled.update(inputs.attendance.get(code, []))
        total_s = len(enrolled)
        flag_s = len(enrolled & flagged_rolls)
        if capacity["total_seats"] > 0:
            max_ratio = max(max_ratio, total_s / capacity["total_seats"])
        elif total_s > 0:
            max_ratio = 1.0
        if capacity["accessible_seats"] > 0:
            max_flag_ratio = max(max_flag_ratio, flag_s / capacity["accessible_seats"])
        elif flag_s > 0:
            max_flag_ratio = 1.0

    n_students = len(inputs.students)
    n_rooms = len(inputs.rooms)
    if (
        100 <= n_students <= 500
        and n_rooms >= 8
        and float(time_limit_seconds) >= 15.0
        and max_ratio <= 0.85
        and max_flag_ratio <= 0.85
    ):
        return (
            "ga",
            f"Medium-large campus ({n_students} students, {n_rooms} rooms, peak {max_ratio * 100:.0f}% full) — Genetic Algorithm packs students into fewer rooms with higher utilisation.",
        )
    return (
        "mrv_fc",
        f"Best fit for {n_students} students across {len(sessions)} session(s) — MRV + forward checking solves fast and handles tight, accessible, and university-scale campuses reliably.",
    )
