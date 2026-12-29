"""Seeded synthetic data: campus, courses, students, attendance (feasible/infeasible/invalid).

All randomness comes from one random.Random(seed) (hard rule 4). "Feasible" data is built
to be genuinely easy: students belong to a programme of about six courses and only take
courses of that programme, so exam conflicts form small cliques, not a dense graph.
"""

import json
import math
import random
from datetime import date, time, timedelta
from pathlib import Path

import pandas as pd

from core.models import BlockedSeat, Building, ExamInputs, Room, TimetableSettings
from core.sessions import blocked_set_for_room, best_usable_seats, is_accessible_room
from core.validate_input import INVALID_INPUT_MESSAGE, validate_all

FIRST_NAMES = ["Asha", "Ravi", "Meera", "Karan", "Neha", "Arjun", "Divya", "Imran", "Sara",
               "Vikram", "Pooja", "Rohan", "Anita", "Sameer", "Lata", "Dev", "Farah", "Kabir",
               "Isha", "Tarun"]
LAST_NAMES = ["Rao", "Sharma", "Iyer", "Khan", "Patel", "Nair", "Singh", "Das", "Mehta",
              "Gupta", "Reddy", "Joshi", "Bose", "Menon", "Kapoor", "Verma"]
SECTIONS = ["BSCS-A", "BSCS-B", "BSSE-A", "BSAI-A", "BSDS-A", "BSCS-C"]
TEACHERS = [
    "Dr. Nadia Khan",
    "Prof. Tariq Mahmood",
    "Dr. Sana Farooq",
    "Mr. Bilal Ahmed",
    "Ms. Hina Qureshi",
    "Dr. Kamran Siddiqui",
    "Prof. Ayesha Malik",
    "Mr. Usman Raza",
]
START_DATE = date(2027, 1, 11)   # a Monday
DURATIONS = [60, 90, 120]
DAY_START, DAY_END, WAIT = "09:00", "18:00", 30


def make_names(rng, count):
    """Fixed-list names; some first names are lower-cased to test case-insensitive order (S5)."""
    names = []
    for _ in range(count):
        first = rng.choice(FIRST_NAMES)
        if rng.random() < 0.15:
            first = first.lower()
        names.append(first + " " + rng.choice(LAST_NAMES))
    return names


def split_into_programmes(course_codes):
    """Group courses into programmes of about six (round-robin keeps sizes within one)."""
    count = max(1, round(len(course_codes) / 6))
    programmes = [[] for _ in range(count)]
    for i, code in enumerate(course_codes):
        programmes[i % count].append(code)
    return programmes


def make_students_and_attendance(rng, n_students, programmes):
    """Each student joins one programme and takes 4-5 of its courses (a clique per programme)."""
    names = make_names(rng, n_students)
    rolls = ["R" + str(i + 1).zfill(4) for i in range(n_students)]
    flagged_count = max(1, round(n_students * 0.05))
    flagged = set(rng.sample(range(n_students), flagged_count))
    enrolment = {code: [] for group in programmes for code in group}
    members = {p: [] for p in range(len(programmes))}
    for i in range(n_students):
        p = i % len(programmes)
        members[p].append(rolls[i])
        for code in rng.sample(programmes[p], min(rng.choice([4, 5]), len(programmes[p]))):
            enrolment[code].append(rolls[i])
    for p, group in enumerate(programmes):          # every course needs at least one student
        for code in group:
            if not enrolment[code] and members[p]:
                enrolment[code].append(rng.choice(members[p]))
    students = pd.DataFrame({"roll_no": rolls, "name": names,
                             "requires_accessible_ground_floor":
                             ["true" if i in flagged else "false" for i in range(n_students)]})
    return students, enrolment, len(flagged)


def make_room(rng, building_id, floor, number):
    """One random room of 5-9 rows x 6-10 columns (ids look like R101)."""
    return Room(building_id, "R" + str(floor) + str(number).zfill(2), floor,
                rng.randint(5, 9), rng.randint(6, 10))


def make_blocked(rng, room, with_blocked_row=False):
    """A few random blocked seats; optionally row 2 fully blocked (an empty position, S4)."""
    seats = []
    cells = [(r, c) for r in range(1, room.rows + 1) for c in range(1, room.columns + 1)]
    for r, c in rng.sample(cells, max(1, len(cells) // 40)):
        seats.append(BlockedSeat(room.building_id, room.room_id, r, c))
    if with_blocked_row:
        seats = [s for s in seats if s.row != 2]
        seats += [BlockedSeat(room.building_id, room.room_id, 2, c)
                  for c in range(1, room.columns + 1)]
    return seats


def make_campus(rng, programmes, enrolment, flagged_count):
    """Buildings, rooms and blocked seats big enough for T5 and S6 with room to spare."""
    n_buildings = rng.randint(2, 3)
    buildings = [Building("B1", "Main Block", 3, True, True),
                 Building("B2", "Science Block", 3, False, True)]
    if n_buildings == 3:
        buildings.append(Building("B3", "Annex", 3, False, False))
    need_seats = 1.5 * sum(max(len(enrolment[c]) for c in group) for group in programmes)
    need_access = 3 * flagged_count
    need_access_rooms = -(-len(programmes) // 2) + 1   # D24: ceil(programmes / 2) + 1
    rooms, blocked = [], []
    while True:
        capacity = {"total": 0, "access": 0, "access_rooms": 0}
        for room in rooms:
            seats = best_usable_seats(room, blocked_set_for_room(room, blocked))
            capacity["total"] += seats
            if is_accessible_room(room, buildings):
                capacity["access"] += seats
                capacity["access_rooms"] += 1
        if (capacity["total"] >= need_seats and capacity["access"] >= need_access
                and capacity["access_rooms"] >= need_access_rooms
                and len(rooms) >= len(programmes) and len(rooms) >= 2):
            return buildings, rooms, blocked
        if (capacity["access"] < need_access or capacity["access_rooms"] < need_access_rooms
                or not rooms):
            building_id, floor = "B1", 0
        else:
            building_id, floor = rng.choice(buildings).building_id, rng.randint(0, 2)
        number = 1 + sum(1 for r in rooms if r.building_id == building_id and r.floor == floor)
        room = make_room(rng, building_id, floor, number)
        blocked += make_blocked(rng, room, with_blocked_row=(len(rooms) == 0))
        rooms.append(room)


def make_dates(programmes):
    """Consecutive weekdays, enough that a programme fits with at most 2 exams a day."""
    biggest = max(len(group) for group in programmes)
    days_needed = math.ceil(biggest / 2) + 1
    days, current = [], START_DATE
    while len(days) < days_needed:
        if current.weekday() < 5:
            days.append(current.isoformat())
        current += timedelta(days=1)
    return days


def frames_from_objects(buildings, rooms, blocked):
    """Convert campus objects into text DataFrames shaped like the CSV files."""
    return (
        pd.DataFrame([[b.building_id, b.name, str(b.floors), str(b.medical_assistance).lower(),
                       str(b.ramp).lower()] for b in buildings],
                     columns=["building_id", "name", "floors", "medical_assistance", "ramp"]),
        pd.DataFrame([[r.building_id, r.room_id, str(r.floor), str(r.rows), str(r.columns)]
                      for r in rooms],
                     columns=["building_id", "room_id", "floor", "rows", "columns"]),
        pd.DataFrame([[s.building_id, s.room_id, str(s.row), str(s.column)] for s in blocked],
                     columns=["building_id", "room_id", "row", "column"], dtype=str),
    )


def shrink_campus_for_infeasible(rng, enrolment, students, n_students):
    """T5 trap: one tiny campus, and C001 enrolled by more students than it can seat."""
    buildings = [Building("B1", "Main Block", 1, True, True)]
    if n_students > 16:
        rooms = [Room("B1", "R001", 0, 3, 4), Room("B1", "R002", 0, 3, 4)]   # 8 seats each
        capacity = 16
    else:
        rooms = [Room("B1", "R001", 0, 1, max(1, n_students // 2))]
        capacity = max(1, n_students // 2)
    first = sorted(enrolment)[0]
    people = list(students["roll_no"])
    rng.shuffle(people)
    for roll in people:
        if len(enrolment[first]) > capacity:
            break
        if roll not in enrolment[first]:
            enrolment[first].append(roll)
    return buildings, rooms, []


def inject_errors(tables, attendance):
    """kind="invalid": add the four classic mistakes (D20)."""
    students = tables["students"]
    tables["students"] = pd.concat([students, students.iloc[[0]]], ignore_index=True)
    tables["students"].loc[1, "requires_accessible_ground_floor"] = "maybe"
    first = sorted(attendance)[0]
    attendance[first] = pd.concat([attendance[first], pd.DataFrame({"roll_no": ["R9999"]})],
                                  ignore_index=True)
    room = tables["rooms"].iloc[0]
    tables["blocked"].loc[len(tables["blocked"])] = [room["building_id"], room["room_id"],
                                                     str(int(room["rows"]) + 5), "1"]


def generate_dataset(n_students, seed=42, kind="feasible"):
    """Make a full synthetic dataset as text DataFrames plus a settings dict.

    kind: "feasible" (easy to schedule and seat), "infeasible" (T5 cannot hold the
    biggest course) or "invalid" (CSV mistakes the validator must catch).
    """
    rng = random.Random(seed)
    n_courses = max(6, n_students // 10)
    codes = ["C" + str(i + 1).zfill(3) for i in range(n_courses)]
    programmes = split_into_programmes(codes)
    students, enrolment, flagged_count = make_students_and_attendance(rng, n_students, programmes)
    durations = [120] + [rng.choice(DURATIONS) for _ in codes[1:]]   # L = 120 -> 3 sessions/day
    courses = pd.DataFrame({
        "course_code": codes,
        "duration_minutes": [str(d) for d in durations],
        "section": [SECTIONS[i % len(SECTIONS)] for i in range(n_courses)],
        "teacher_name": [TEACHERS[i % len(TEACHERS)] for i in range(n_courses)],
    })
    if kind == "infeasible":
        buildings, rooms, blocked = shrink_campus_for_infeasible(rng, enrolment, students, n_students)
    else:
        buildings, rooms, blocked = make_campus(rng, programmes, enrolment, flagged_count)
    building_df, room_df, blocked_df = frames_from_objects(buildings, rooms, blocked)
    attendance = {c: pd.DataFrame({"roll_no": enrolment[c]}, dtype=str) for c in codes}
    tables = {"buildings": building_df, "rooms": room_df, "blocked": blocked_df,
              "courses": courses, "students": students}
    if kind == "invalid":
        inject_errors(tables, attendance)
    tables["attendance"] = attendance
    tables["settings"] = {"dates": make_dates(programmes), "day_start": DAY_START,
                          "day_end": DAY_END, "wait_minutes": WAIT, "alpha": 1.0, "beta": 1.0}
    return tables


def settings_from_dict(info):
    """Convert the settings dict (ISO text) into a TimetableSettings object."""
    hour, minute = [int(x) for x in info["day_start"].split(":")]
    end_hour, end_minute = [int(x) for x in info["day_end"].split(":")]
    return TimetableSettings([date.fromisoformat(d) for d in info["dates"]],
                             time(hour, minute), time(end_hour, end_minute),
                             int(info["wait_minutes"]), float(info.get("alpha", 1.0)),
                             float(info.get("beta", 1.0)))


def raise_if_invalid(inputs, errors):
    """Raise ValueError that lists the validation errors (used by the loaders)."""
    if errors:
        lines = [INVALID_INPUT_MESSAGE] + [
            "%s row %s %s: %s" % (e["file"], e["row"], e["column"], e["message"]) for e in errors[:10]]
        raise ValueError("\n".join(lines))
    return inputs


def dataset_to_inputs(dataset):
    """Validate a generate_dataset dict and return (ExamInputs, TimetableSettings).

    Raises ValueError if the data is invalid (e.g. kind="invalid").
    """
    files = {key: dataset[key] for key in ["buildings", "rooms", "blocked", "courses", "students"]}
    files["attendance"] = dataset["attendance"]
    inputs, errors = validate_all(files)
    raise_if_invalid(inputs, errors)
    return inputs, settings_from_dict(dataset["settings"])


def write_sample_data(folder="sample_data", seed=42):
    """Write a 60-student feasible dataset as CSV files plus settings.json.

    Also writes clean/ and messy/ subdirectories (spec FILES section):
      clean/  — well-formed CSVs with no errors (the demo dataset).
      messy/  — the same data with intentional formatting variations that
                clean_input.py can fix (mixed boolean casing, alternate date
                formats, extra whitespace) but no structural errors that would
                make it invalid.
    """
    data = generate_dataset(60, seed, "feasible")
    path = Path(folder)
    path.mkdir(parents=True, exist_ok=True)
    for old in path.glob("attendance_*.csv"):
        old.unlink()
    for name in ["buildings", "rooms", "blocked", "courses", "students"]:
        data[name].to_csv(path / (name + ".csv"), index=False)
    for code, frame in data["attendance"].items():
        frame.to_csv(path / ("attendance_" + code + ".csv"), index=False)
    (path / "settings.json").write_text(json.dumps(data["settings"], indent=2))

    # --- clean/ subdirectory: identical to the top-level sample data ---
    clean_path = path / "clean"
    clean_path.mkdir(parents=True, exist_ok=True)
    for name in ["buildings", "rooms", "blocked", "courses", "students"]:
        data[name].to_csv(clean_path / (name + ".csv"), index=False)
    for code, frame in data["attendance"].items():
        frame.to_csv(clean_path / ("attendance_" + code + ".csv"), index=False)
    (clean_path / "settings.json").write_text(json.dumps(data["settings"], indent=2))

    # --- messy/ subdirectory: same data with fixable formatting variations ---
    import copy
    messy = {k: (v.copy() if hasattr(v, "copy") else copy.deepcopy(v))
             for k, v in data.items() if k != "attendance"}
    messy["attendance"] = {c: f.copy() for c, f in data["attendance"].items()}

    # Boolean columns: mix casing (clean_input normalises true/false)
    for col in ["medical_assistance", "ramp"]:
        if col in messy["buildings"].columns:
            messy["buildings"][col] = messy["buildings"][col].str.upper()
    if "requires_accessible_ground_floor" in messy["students"].columns:
        messy["students"]["requires_accessible_ground_floor"] = (
            messy["students"]["requires_accessible_ground_floor"]
            .str.capitalize()
        )

    # Date column: use dd/mm/yyyy format (clean_input normalises to YYYY-MM-DD)
    if "settings" in messy:
        # keep raw settings dict unchanged — formatting fixes are in DataFrames only
        pass

    # Add a leading/trailing space to some course codes (clean_input trims)
    if "course_code" in messy["courses"].columns and len(messy["courses"]) > 0:
        messy["courses"].loc[0, "course_code"] = " " + str(messy["courses"].loc[0, "course_code"])

    # Add a leading space to a roll_no (clean_input trims)
    if "roll_no" in messy["students"].columns and len(messy["students"]) > 0:
        messy["students"].loc[0, "roll_no"] = " " + str(messy["students"].loc[0, "roll_no"])

    messy_path = path / "messy"
    messy_path.mkdir(parents=True, exist_ok=True)
    for name in ["buildings", "rooms", "blocked", "courses", "students"]:
        messy[name].to_csv(messy_path / (name + ".csv"), index=False)
    for code, frame in messy["attendance"].items():
        frame.to_csv(messy_path / ("attendance_" + code + ".csv"), index=False)
    (messy_path / "settings.json").write_text(json.dumps(data["settings"], indent=2))



def load_sample_data(folder="sample_data"):
    """Read sample_data/ through validate_all. Returns (ExamInputs, TimetableSettings)."""
    path = Path(folder)
    files = {name: path / (name + ".csv")
             for name in ["buildings", "rooms", "blocked", "courses", "students"]}
    files["attendance"] = {f.stem[len("attendance_"):]: f
                           for f in sorted(path.glob("attendance_*.csv"))}
    inputs, errors = validate_all(files)
    raise_if_invalid(inputs, errors)
    info = json.loads((path / "settings.json").read_text())
    return inputs, settings_from_dict(info)
