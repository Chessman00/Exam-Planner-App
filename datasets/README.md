# Datasets (1,500–2,000 Students)

Ready-to-upload, realistic university-scale CSV datasets formatted strictly for Smart Exam Planner's schema (`buildings.csv`, `rooms.csv`, `blocked.csv`, `courses.csv`, `students.csv`, `attendance_<course_code>.csv`, and `settings.json`).

Every dataset has been verified end-to-end with:
- `0` formatting fixes needed (`clean_all`)
- `0` validation errors (`validate_all`)
- `0` blocking readiness errors (`timetable_readiness`)
- `outcome = "verified"` and `0` verifier violations for both **Timetable Scheduler** (`solve_mrv_fc` + `verify_timetable`) and **Seating Arrangement** (`solve_mrv_fc` + `verify_seating` at `gap=1`, `max_courses_per_room=2`)

---

## Dataset Summary

| Folder | Students | Flagged (Accessible) | Courses | Enrolments | Buildings / Rooms | Blocked Seats | Usable Seats (`gap=1`) | Accessible Seats (`gap=1`) | Exam Window | Verified Timetable (`MRV+FC`) | Verified Seating (`MRV+FC`) | Size |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|---:|
| `university_1500/` | 1,500 | 68 (4.5%) | 18 (347–396 / course) | 6,776 | 3 / 22 | 72 | 1,452 | 469 | 5 weekdays (`2027-01-11`–`2027-01-15`, `09:00`–`18:00`, 30m wait) | `5.79 s` (3 exam days) | `0.79 s` (20 rooms used) | 142.8 KB |
| `university_1800_cross_electives/` | 1,800 | 81 (4.5%) | 20 (18 core + 2 cross-programme electives, 385–462 / course) | 8,119 | 4 / 26 | 84 | 1,736 | 591 | 6 weekdays (`2027-01-11`–`2027-01-18`, `09:00`–`18:00`, 30m wait) | `8.15 s` (4 exam days) | `0.84 s` (21 rooms used) | 171.1 KB |
| `university_2000/` | 2,000 | 90 (4.5%) | 24 (357–394 / course) | 9,014 | 4 / 30 | 101 | 2,042 | 592 | 6 weekdays (`2027-01-11`–`2027-01-18`, `09:00`–`18:00`, 30m wait) | `7.68 s` (4 exam days) | `1.81 s` (25 rooms used) | 190.3 KB |

Total size of all three datasets combined: **504.2 KB**.

### What each dataset includes
- **`university_1500/`** (seed `1500`): 500 BSCS, 500 BSSE, and 500 BSAI students taking 4–5 courses from their 6-course programme (`CS101`–`CS302`, `SE101`–`SE302`, `AI101`–`AI302`). Includes a fully blocked row (`B1/H001`, row 2) to exercise rule S4 row-gap skipping.
- **`university_1800_cross_electives/`** (seed `1800`): 600 BSCS, 600 BSSE, and 600 BSAI students taking 4 core courses plus two cross-programme university electives (`HUM101` Professional Ethics and `MGT201` Engineering Management) with ~25% of students from all three programmes enrolled in each elective, creating a denser cross-programme conflict graph.
- **`university_2000/`** (seed `2000`): 500 BSCS, 500 BSSE, 500 BSAI, and 500 BSDS students taking 4–5 courses from 24 courses (`CS/SE/AI/DS 101–302`) across 4 buildings (2 fully accessible, 1 ramp-only, 1 neither) and 30 lecture halls.

---

## How to Upload in Smart Exam Planner

### Timetable Scheduler
1. **Step 1 (Exam dates):** Choose the dates listed in that dataset's `settings.json`.
2. **Step 2 (Daily window & wait):** Enter `day_start`, `day_end`, `wait_minutes` (default `09:00`, `18:00`, `30`).
3. **Step 3 (Courses):** Upload `courses.csv`.
4. **Step 4 (Students, attendance & campus):** Upload `students.csv`, all `attendance_*.csv` files, `buildings.csv`, `rooms.csv`, and `blocked.csv`.
5. **Step 5–7:** Review readiness, click **Generate** (`MRV + FC` recommended for these sizes), and inspect/download the verified timetable or click **Send to Seating**.

### Seating Arrangement
If running standalone instead of using **Send to Seating**:
1. **Step 1 (Timetable):** Upload a verified timetable `.csv` or `.xlsx` matching the dataset's courses.
2. **Step 2 (Campus):** Upload `buildings.csv`, `rooms.csv`, and `blocked.csv`.
3. **Step 3 (Students & attendance):** Upload `students.csv` and all `attendance_*.csv` files.
4. **Step 4–7:** Keep `gap = 1` and `max_courses_per_room = 2` to match the verified reference table above (note: the web UI defaults to `gap = 0` and `col_gap = 1`), click **Generate all sessions**, and download the verified Excel/PDF seat maps.

---

## Standard Academic Benchmark References

If you also want to reference published exam timetabling benchmarks in your report or viva, the closest university-scale public datasets are:

- **Carter / Toronto Benchmarks (`.crs` / `.stu`)**
  - `hec-s-92`: 2,823 students, 81 exams, 18 timeslots (conflict density 0.42)
  - `lse-f-91`: 2,726 students, 381 exams, 18 timeslots (conflict density 0.06)
  - `ute-s-92`: 2,749 students, 184 exams, 10 timeslots (conflict density 0.08)
  - `ear-f-83`: 1,125 students, 190 exams, 24 timeslots (conflict density 0.27)
- **ITC 2007 Track 1 (Capacitated Examination Timetabling)** — models room capacities and student conflicts across real university exam periods.

**Why custom-formatted CSV datasets are included here:** Public `.stu`/`.crs` benchmarks only provide integer student/exam IDs and 1D room capacities — they do not include student names (required for S5 A–Z seating order), 2D `rows × columns` room grids, blocked seats (S2/S4), or building ground-floor ramp/medical-assistance accessibility flags (S6). The three folders here match Smart Exam Planner's full schema directly with zero manual conversion.
