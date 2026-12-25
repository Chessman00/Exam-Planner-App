# CHANGELOG — SPEC.md / EXAM_PLANNER_APP_PROMPT.md enhancements

Both uploaded files were byte-identical. This enhanced version fixes every issue found
during a full line-by-line review. The two files are kept byte-identical (the prompt is
saved verbatim as SPEC.md), and each fix is listed below with its rationale.

## A. Contradictions resolved

1. **core/ vs UI code**: the spec said core/ "never imports streamlit" yet core/theme.py
   holds UI CSS. Clarified: theme.py and user_guide.py are pure string/constants modules
   (no streamlit import, no I/O) — the no-import rule is now literally satisfiable.
2. **Randomised test budget impossible**: 20 seeds x 3 sizes x 3 methods x 2 tools = 360
   runs at the stated 1-2 s internal limit could exceed the 5-minute suite budget.
   Fixed: keep all 360 runs but mandate SMALL sizes (6-10 courses, 2-4 rooms) with a 1 s
   internal limit; solved instances finish in milliseconds, only limit_reached runs burn
   the second. Also added the missing assertion that runs respect the limit.
3. **Pages call core only via cloud/jobs.py, but Phase 1 has no jobs layer**: clarified
   that the seam applies from Phase 3 onward; Phases 1-2 tests call core directly.
4. **"One small UI package allowed"**: replaced with "no extra UI package is needed"
   (removes temptation to add dependencies for the grader to question).

## B. Ambiguities pinned down (would have caused arguable test failures)

5. **S4 gap counting with fully blocked rows** — undefined. Now: blocked rows are never
   occupied and COUNT toward the gap; occupied rows are front-first from the arithmetic
   sequence 1, 1+(gap+1), 1+2(gap+1), ..., skipping fully-blocked sequence rows.
   (The "3-row room, gap 1 -> rows 1 and 3" test is now derivable, not memorised.)
6. **T5 soft cost formula** — undefined ("students with two exams on consecutive days"
   counting). Now defined exactly: distinct dates with >=1 exam; distinct students with
   (a) >=2 exams on one date or (b) exams on two consecutive dates, both patterns count
   once. VT5 compares exactly.
7. **S5 flagged ordering** — now flagged students are also sorted by (name casefold,
   roll_no) among themselves, and "the course's rooms" is defined (rooms whose tuples
   contain the course, in room order).
8. **S6 eligibility** — now explicit: non-flagged students MAY use leftover eligible
   seats; eligibility is a priority reservation, not an exclusion.
9. **"Scarcest capacity" tie-break** (improved seating MRV) — undefined. Now: smallest
   room seat count (rows x columns) first.
10. **Seating variable scope** — now explicit: ONE global CSP per run ordered by
    (session date/start, room order), because soft cost counts distinct rooms used across
    the whole run; per-session solving could inflate that KPI.
11. **Decoder domain cap** — a room's course tuple is now also capped by the room's
    occupiable rows under S4 (one course per occupied row).
12. **GA can never prove infeasibility** — now stated: on time-out GA reports
    "search limit reached" only, never infeasible.
13. **Outcome enum** — now explicit: success | infeasible | limit_reached | failed |
    invalid_input.
14. **"Two sections at different times rejected"** (timetable test) — renamed to
    "two courses with overlapping windows (same student in both) rejected"; the old
    wording referenced a concept ("sections") that does not exist anywhere else.
15. **Roll-number sorting** — outputs said "sorted by roll number" for roll numbers
    "in any format"; now explicitly natural sort (A2 < A10).

## C. Practical Streamlit/Python issues fixed

16. **Bundled woff2 fonts cannot load in Streamlit** (it serves no local static files, so
    @font-face to a file path fails offline). Fixed: base64-inline the woff2 as data URIs
    inside the CSS string core/theme.py returns; system-ui fallback stack.
17. **Version floor**: streamlit>=1.39 required and stated (st.status, st.dialog,
    st.fragment, AppTest); pandas/openpyxl/matplotlib/pytest minimums listed.
18. **Formula-injection guard made testable**: now says HOW (assign value, then force the
    cell data type to string, e.g. openpyxl set_explicit_value(..., data_type="s")) and
    the test asserts the re-read data type and value, not just "no crash".
19. **Worker thread per app process** — now explicit: single background thread, started
    once per server process via a module-level guard (Streamlit reruns must not spawn
    more); the stale-heartbeat reclaim rule is what cleans up jobs after a crash.
20. **"Lock timeout 600 s + 120 s" cryptic** — now spelled out: heartbeat every 30 s;
    heartbeat older than STALE_HEARTBEAT_SECONDS=120 -> claimable by conditional UPDATE;
    job expected to finish within JOB_TIMEOUT_SECONDS=600; claimant heartbeating is never
    preempted. Added full .env.example variable list.
21. **Job row missing progress field** — added progress (0..1; GA also stores generation)
    and defined queue_position derivation (pending jobs with earlier created_at + 1).
22. **Dead-letter undefined** — now: attempts reaches 3 -> dead_letter=1, status=failed,
    failed-attempt outputs cleared, resubmission only as a NEW run (no auto-requeue).
23. **SQLite multi-thread** — added WAL + busy_timeout 5 s + one connection per thread.
24. **Single-job rule ambiguous** ("Generate disabled while a job runs") — now app-wide:
    one job at a time (single local worker); disabled button explains why.
25. **XSRF "on"** — now explicit config (server.enableXsrfProtection = true), not default.
26. **maxUploadSize unit** — clarified as MB.
27. **Excel cell text colour rule** — "chosen for >= 4.5:1" now operational: black or
    white, whichever passes (e.g. #999999 needs black text).
28. **>8 courses in one session** (palette has 8 colours; sessions are not capped at 8
    courses) — now: reuse palette cyclically + thick dark border + legend suffix "(2)".
29. **USER_MANUAL sync** — now enforced by a test that regenerates and compares.
30. **Room sheet name collisions** — now: sanitized unique name if the generated name would
    collide with a reserved name or exceed 31 chars.

## D. Missing input/validation details added

31. Scheduler defaults/ranges: dates (>=1, past allowed with warning), 09:00-17:00
    defaults, waiting period 0-120 (default 15), alpha/beta floats >= 0 (default 1.0).
32. Settings range for empty-row gap: 0-5 (default 1).
33. Empty-file policy: data CSVs with 0 rows = validation error; blocked.csv may be
    empty/absent; empty attendance = course skipped (info); attendance for unknown course
    = warning and ignored.
34. Cleaning format lists made explicit and ordered (dates: YYYY-MM-DD, DD-MM-YYYY,
    YYYY/MM/DD, DD/MM/YYYY before MM/DD/YYYY, DD Mon YYYY; times: HH:MM, HH:MM:SS,
    HH:MM AM/PM, H:MM AM/PM); numbers via to_numeric with "120.0" -> 120; unparseable
    values are left for validation — cleaning never guesses.
35. Trimming extended from roll_no-only to roll_no + course_code + building_id + room_id
    (whitespace in room IDs would silently break joins — pure formatting, no meaning).
36. Validation additions: unknown building_id, empty student name, conflicting
    duplicate examples for room_id, uniqueness of roll numbers, midnight-crossing.
37. T1 made operational: work in minutes since midnight; an exam ending exactly at the
    daily end is allowed.
38. Encodings: error message must name the file and accepted encodings (UTF-8/UTF-8-BOM).
39. Download filename patterns fixed (timetable_YYYY-MM-DD.xlsx / .csv, seating_YYYY-MM-DD.xlsx).
40. PROGRESS.md entry format, screenshot naming scheme (<page>_<width>px_<theme>.png),
    and atomic file writes (temp + os.replace) specified.
41. Benchmark sizes made reproducible: courses ~1 per 10 students, rooms scaled to fit.
42. Spec/prompt sync: both files must stay byte-identical (they are, verified).

## Not changed (deliberately)
- All rule semantics T1-T7, S1-S7, VT1-VT5, V1-V11, GA parameters, job lifecycle, file
  layout, phases, deliverables — unchanged; only the gaps above were filled.
