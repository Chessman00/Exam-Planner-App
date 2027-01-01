"""Seating solvers using backtracking (SPEC: ALGORITHMS, S1-S7).

Two deterministic CSP solvers share core/decoder.py:
  - solve_plain:  variables = (session, room) in S5 room order; fixed value order;
                  no look-ahead (checks S2/S6 completeness at leaf).
  - solve_mrv_fc: MRV (fewest feasible values, ties -> scarcest room capacity)
                  plus forward checking (drops/prunes values that leave any
                  course or flagged group short of usable seats).

Every session is solved under one shared time limit (S7). Only plans accepted by
core/verifier.py are returned.
"""

import time as clock
from typing import Any

from core.decoder import (
    allocate_room_value,
    build_room_domain,
    build_seating_context,
    decode_session,
    group_sessions,
    materialise_session,
)
from core.models import (
    OUTCOME_PROVEN_INFEASIBLE,
    OUTCOME_SEARCH_LIMIT,
    OUTCOME_VERIFIED,
    ExamInputs,
    SolverResult,
    TimetableEntry,
    seating_to_dicts,
    timetable_to_dicts,
    to_raw_inputs,
)
from core.verifier import verify_seating


def _reason(rule: str, session_label: str, detail: str) -> dict[str, Any]:
    """Build one failure-reason dict naming the rule and failing session (S7)."""
    return {
        "check_id": rule,
        "rule": rule,
        "session": session_label,
        "room": "",
        "row": None,
        "seat": None,
        "roll_no": "",
        "message": detail,
        "detail": detail,
    }


def _session_precheck(session: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any] | None:
    """Sound infeasibility check before search for one session (S2, S6)."""
    active = session["active_courses"]
    if not active:
        return None
    total_students = sum(
        len(ctx["flagged_of"][c]) + len(ctx["regular_of"][c]) for c in active
    )
    total_flagged = sum(len(ctx["flagged_of"][c]) for c in active)
    total_seats = sum(r["best_seats"] for r in ctx["rooms"])
    access_seats = sum(r["best_seats"] for r in ctx["rooms"] if r["accessible"])
    label = session["label"]

    if total_students > total_seats:
        return _reason(
            "S2",
            label,
            f"Session {label} has {total_students} students but the campus has only "
            f"{total_seats} usable seats under gap {ctx['gap']}.",
        )
    if total_flagged > access_seats:
        return _reason(
            "S6",
            label,
            f"Session {label} has {total_flagged} flagged students but accessible "
            f"ground-floor rooms hold only {access_seats}.",
        )
    max_c = ctx["max_courses_per_room"]
    access_rooms = sum(1 for r in ctx["rooms"] if r["accessible"] and r["best_seats"] > 0)
    flagged_courses = sum(1 for c in active if len(ctx["flagged_of"][c]) > 0)
    max_flagged_slots = sum(
        min(max_c, max(r["best_positions"].keys(), default=0))
        for r in ctx["rooms"]
        if r["accessible"] and r["best_seats"] > 0
    )
    if flagged_courses > max_flagged_slots:
        return _reason(
            "S6",
            label,
            f"Session {label} has {flagged_courses} courses with flagged students, "
            f"exceeding accessible room course capacity ({access_rooms} accessible rooms).",
        )
    return None


def _out_of_time(run: dict[str, Any]) -> bool:
    """Check shared wall-clock deadline."""
    if clock.perf_counter() >= run["deadline"]:
        run["stopped"] = True
    return run["stopped"]


def _plain_search(
    room_idx: int,
    room_values: list[tuple[str, ...]],
    domains: list[list[tuple[str, ...]]],
    active: list[str],
    ctx: dict[str, Any],
    run: dict[str, Any],
) -> bool:
    """Plain backtracking over rooms in fixed S5 order, fixed value order."""
    run["nodes"] += 1
    if _out_of_time(run):
        return False
    if room_idx == len(ctx["rooms"]):
        decoded = decode_session(room_values, active, ctx)
        return decoded["unseated_total"] == 0 and decoded["unseated_flagged"] == 0

    for value in domains[room_idx]:
        room_values[room_idx] = value
        if _plain_search(room_idx + 1, room_values, domains, active, ctx, run):
            return True
        if run["stopped"]:
            return False
    return False


def _mrv_feasible_values(
    room_info: dict[str, Any],
    domain: list[tuple[str, ...]],
    rem_flagged: dict[str, int],
    rem_regular: dict[str, int],
) -> list[tuple[int, tuple[str, ...], dict[str, Any]]]:
    """Filter room values that seat >= 1 student (plus empty ()), sorted most-seated first."""
    options: list[tuple[int, tuple[str, ...], dict[str, Any]]] = []
    for value in domain:
        if not value:
            options.append((0, value, {"rows": [], "taken": {}, "seated": 0, "pattern_seats": 0}))
            continue
        alloc = allocate_room_value(room_info, value, rem_flagged, rem_regular)
        if alloc["seated"] > 0:
            options.append((-alloc["seated"], value, alloc))
    options.sort(key=lambda item: (item[0], len(item[1]), item[1]))
    return options


def _forward_check_ok(
    unassigned: list[int],
    domains: list[list[tuple[str, ...]]],
    rem_flagged: dict[str, int],
    rem_regular: dict[str, int],
    ctx: dict[str, Any],
) -> bool:
    """Drop infeasible capacity branches early: total, accessible, and per-course checks."""
    need_total = sum(rem_flagged.values()) + sum(rem_regular.values())
    if need_total == 0:
        return True
    need_flagged = sum(rem_flagged.values())

    cap_total = 0
    cap_access = 0
    course_cap: dict[str, int] = {c: 0 for c in rem_regular}
    course_access_cap: dict[str, int] = {c: 0 for c in rem_flagged}

    for r_idx in unassigned:
        room_info = ctx["rooms"][r_idx]
        best_here = 0
        possible_courses: set[str] = set()
        for value in domains[r_idx]:
            if not value:
                continue
            alloc = allocate_room_value(room_info, value, rem_flagged, rem_regular)
            if alloc["seated"] > 0:
                possible_courses.update(alloc["taken"].keys())
                if alloc["seated"] > best_here:
                    best_here = alloc["seated"]
        if best_here == 0:
            continue
        cap_total += best_here
        if room_info["accessible"]:
            cap_access += best_here
        for c in possible_courses:
            course_cap[c] += best_here
            if room_info["accessible"]:
                course_access_cap[c] += best_here

    if cap_total < need_total or cap_access < need_flagged:
        return False
    for c in rem_regular:
        if course_cap[c] < rem_regular[c] + rem_flagged[c]:
            return False
        if course_access_cap[c] < rem_flagged[c]:
            return False
    return True


def _mrv_search(
    unassigned: set[int],
    room_values: list[tuple[str, ...]],
    domains: list[list[tuple[str, ...]]],
    rem_flagged: dict[str, int],
    rem_regular: dict[str, int],
    ctx: dict[str, Any],
    run: dict[str, Any],
) -> bool:
    """MRV (fewest feasible values, tie -> scarcest capacity) + forward checking."""
    run["nodes"] += 1
    if _out_of_time(run):
        return False

    if sum(rem_flagged.values()) + sum(rem_regular.values()) == 0:
        for r_idx in unassigned:
            room_values[r_idx] = ()
        decoded = decode_session(room_values, list(rem_regular.keys()), ctx)
        return decoded["unseated_total"] == 0 and decoded["unseated_flagged"] == 0
    if not unassigned:
        return False

    if not _forward_check_ok(sorted(unassigned), domains, rem_flagged, rem_regular, ctx):
        return False

    # MRV variable selection: fewest feasible options, ties -> smallest best_seats, then index
    best_room = -1
    best_options: list[tuple[int, tuple[str, ...], dict[str, Any]]] = []
    best_key: tuple[int, int, int] | None = None
    for r_idx in sorted(unassigned):
        room_info = ctx["rooms"][r_idx]
        opts = _mrv_feasible_values(room_info, domains[r_idx], rem_flagged, rem_regular)
        if not opts:
            return False
        key = (len(opts), room_info["best_seats"], r_idx)
        if best_key is None or key < best_key:
            best_key = key
            best_room = r_idx
            best_options = opts

    unassigned.remove(best_room)
    for _, value, alloc in best_options:
        room_values[best_room] = value
        for c, (tf, tr) in alloc["taken"].items():
            rem_flagged[c] -= tf
            rem_regular[c] -= tr

        if _mrv_search(unassigned, room_values, domains, rem_flagged, rem_regular, ctx, run):
            return True

        for c, (tf, tr) in alloc["taken"].items():
            rem_flagged[c] += tf
            rem_regular[c] += tr
        if run["stopped"]:
            break

    unassigned.add(best_room)
    return False


def _solve_with_mode(
    inputs: ExamInputs,
    timetable: list[TimetableEntry],
    gap: int,
    max_courses_per_room: int,
    time_limit_seconds: float,
    mode: str,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> SolverResult:
    """Solve all sessions in one run using either 'plain' or 'mrv_fc'."""
    started = clock.perf_counter()
    run = {
        "deadline": started + max(0.0, float(time_limit_seconds)),
        "nodes": 0,
        "stopped": False,
    }
    if _out_of_time(run):
        return SolverResult(
            OUTCOME_SEARCH_LIMIT,
            mode,
            None,
            [_reason("time limit", "", "The time limit expired before search began.")],
            clock.perf_counter() - started,
            {"nodes": 0, "sessions": 0},
        )

    ctx = build_seating_context(
        inputs,
        gap=gap,
        max_courses_per_room=max_courses_per_room,
        col_gap=col_gap,
        seating_layout=seating_layout,
    )
    sessions = group_sessions(timetable, ctx)
    all_seats = []
    rooms_used_total = 0

    for session in sessions:
        active = session["active_courses"]
        if not active:
            continue
        pre_err = _session_precheck(session, ctx)
        if pre_err is not None:
            return SolverResult(
                OUTCOME_PROVEN_INFEASIBLE,
                mode,
                None,
                [pre_err],
                clock.perf_counter() - started,
                {"nodes": run["nodes"], "sessions": len(sessions)},
            )

        domains = [
            build_room_domain(room_info, active, ctx) for room_info in ctx["rooms"]
        ]
        room_values: list[tuple[str, ...]] = [() for _ in ctx["rooms"]]
        if mode == "plain":
            ok = _plain_search(0, room_values, domains, active, ctx, run)
        else:
            rem_flagged = {c: len(ctx["flagged_of"][c]) for c in active}
            rem_regular = {c: len(ctx["regular_of"][c]) for c in active}
            ok = _mrv_search(
                set(range(len(ctx["rooms"]))),
                room_values,
                domains,
                rem_flagged,
                rem_regular,
                ctx,
                run,
            )

        if not ok:
            duration = clock.perf_counter() - started
            if run["stopped"]:
                return SolverResult(
                    OUTCOME_SEARCH_LIMIT,
                    mode,
                    None,
                    [
                        _reason(
                            "time limit",
                            session["label"],
                            f"Time limit reached while seating session {session['label']}.",
                        )
                    ],
                    duration,
                    {"nodes": run["nodes"], "sessions": len(sessions)},
                )
            return SolverResult(
                OUTCOME_PROVEN_INFEASIBLE,
                mode,
                None,
                [
                    _reason(
                        "S2/S6",
                        session["label"],
                        f"No valid seating exists for session {session['label']} under current room and gap rules.",
                    )
                ],
                duration,
                {"nodes": run["nodes"], "sessions": len(sessions)},
            )

        decoded = decode_session(room_values, active, ctx)
        rooms_used_total += decoded["rooms_used"]
        all_seats.extend(materialise_session(session, decoded["allocations"], ctx))

    # Independent verification across all sessions (S7)
    raw = to_raw_inputs(inputs)
    violations = verify_seating(
        raw,
        timetable_to_dicts(timetable),
        seating_to_dicts(all_seats),
        gap=gap,
        max_courses_per_room=max_courses_per_room,
        col_gap=col_gap,
        seating_layout=seating_layout,
    )
    duration = clock.perf_counter() - started
    stats = {
        "nodes": run["nodes"],
        "sessions": len(sessions),
        "rooms_used": rooms_used_total,
        "seats_assigned": len(all_seats),
    }
    if violations:
        return SolverResult(OUTCOME_SEARCH_LIMIT, mode, None, violations, duration, stats)
    return SolverResult(OUTCOME_VERIFIED, mode, all_seats, [], duration, stats)


def solve_plain(
    inputs: ExamInputs,
    timetable: list[TimetableEntry],
    gap: int = 1,
    max_courses_per_room: int = 2,
    time_limit_seconds: float = 60,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> SolverResult:
    """Plain backtracking seating solver (variables = (session, room) in room order)."""
    return _solve_with_mode(
        inputs,
        timetable,
        gap,
        max_courses_per_room,
        time_limit_seconds,
        "plain",
        col_gap=col_gap,
        seating_layout=seating_layout,
    )


def solve_mrv_fc(
    inputs: ExamInputs,
    timetable: list[TimetableEntry],
    gap: int = 1,
    max_courses_per_room: int = 2,
    time_limit_seconds: float = 60,
    col_gap: int = 0,
    seating_layout: str = "row_alternating",
) -> SolverResult:
    """MRV + forward checking seating solver (S1-S7)."""
    return _solve_with_mode(
        inputs,
        timetable,
        gap,
        max_courses_per_room,
        time_limit_seconds,
        "mrv_fc",
        col_gap=col_gap,
        seating_layout=seating_layout,
    )
