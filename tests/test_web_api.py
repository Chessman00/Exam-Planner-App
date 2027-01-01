"""End-to-end HTTP API & static asset tests for the HTML/CSS/JS web app."""

from __future__ import annotations

import io
import json
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import openpyxl
import pytest
import uvicorn

from cloud import jobs
from cloud.config import load_config
from cloud.worker import stop_global_worker
from web.api import create_app

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _multipart_body(
    fields: dict[str, str],
    files: list[tuple[str, str, bytes, str]],
) -> tuple[bytes, str]:
    boundary = f"----WebKitFormBoundary{uuid.uuid4().hex}"
    chunks: list[bytes] = []
    for key, val in fields.items():
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{val}\r\n"
            ).encode("utf-8")
        )
    for field_name, filename, data, ctype in files:
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
                f"Content-Type: {ctype}\r\n\r\n"
            ).encode("utf-8")
            + data
            + b"\r\n"
        )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


@pytest.fixture()
def live_server(tmp_path):
    stop_global_worker()
    jobs.reset_services_for_tests()
    cfg = load_config(
        env={
            "MODE": "local",
            "TIMEZONE": "Asia/Karachi",
            "DB_PATH": str(tmp_path / "web_test.db"),
            "RUNS_DIR": str(tmp_path / "runs"),
            "LOG_DIR": str(tmp_path / "logs"),
            "WORKER_ENABLED": "true",
            "WORKER_HEARTBEAT_SECONDS": "1.0",
            "STALE_HEARTBEAT_SECONDS": "120",
            "JOB_TIMEOUT_SECONDS": "60",
            "MAX_ATTEMPTS": "3",
            "MAX_UPLOAD_MB": "1",
        },
        env_file=tmp_path / "missing.env",
    )
    app = create_app(config=cfg, start_worker=True)
    port = _free_port()
    uv_cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(uv_cfg)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    break
        except Exception:
            time.sleep(0.05)

    yield base_url, cfg

    server.should_exit = True
    thread.join(timeout=5.0)
    stop_global_worker()
    jobs.reset_services_for_tests()


def _http_req(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, dict[str, str], bytes]:
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=20.0) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as err:
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()


def _http_json(
    url: str,
    method: str = "GET",
    payload: dict | None = None,
    session_id: str = "sess_test_123456",
) -> tuple[int, dict]:
    headers = {"X-Session-Id": session_id}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode("utf-8")
    status, _hdrs, raw = _http_req(url, method=method, body=body, headers=headers)
    return status, json.loads(raw.decode("utf-8"))


def _wait_job(
    base_url: str,
    run_id: str,
    timeout: float = 20.0,
    session_id: str = "sess_test_123456",
) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, data = _http_json(f"{base_url}/api/jobs/{run_id}", session_id=session_id)
        assert status == 200
        job = data["job"]
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.1)
    raise TimeoutError(f"Job {run_id} did not finish within {timeout}s")


def test_static_assets_and_bootstrap(live_server):
    base_url, _cfg = live_server

    status, hdrs, html_bytes = _http_req(f"{base_url}/")
    assert status == 200
    assert hdrs.get("x-content-type-options") == "nosniff"
    assert hdrs.get("x-frame-options") == "SAMEORIGIN"
    assert "no-cache" in (hdrs.get("cache-control") or "")
    html_text = html_bytes.decode("utf-8")
    assert "Smart Exam Planner" in html_text
    assert 'id="status-bar"' in html_text and "hidden" in html_text
    assert "status-mode-pill" not in html_text
    assert "https://" not in html_text and "http://" not in html_text

    for path in (
        "/static/css/styles.css",
        "/static/js/main.js",
        "/static/js/ui.js",
        "/static/js/timetable.js",
        "/static/js/seating.js",
        "/assets/fonts/SourceSans3-Regular.woff2",
    ):
        st, asset_hdrs, data = _http_req(f"{base_url}{path}")
        assert st == 200 and len(data) > 100
        if path.startswith("/static/"):
            assert "no-cache" in (asset_hdrs.get("cache-control") or "")
        if path == "/static/js/ui.js":
            js_txt = data.decode("utf-8")
            assert "export function shortMethodInfo" in js_txt
            assert "kpi-value-text" in js_txt
            assert "kpi-sub" in js_txt
        if path == "/static/js/timetable.js":
            js_txt = data.decode("utf-8")
            assert 'data-fmt="schedule_xlsx"' in js_txt
            assert 'data-fmt="pdf"' in js_txt
            assert 'data-fmt="xlsx"' not in js_txt
            assert 'data-fmt="csv"' not in js_txt
            assert "<th>Moved</th>" not in js_txt
            assert "review-split" not in js_txt
            assert 'data-tt-tab="schedule"' in js_txt
            assert 'data-tt-tab="rooms"' in js_txt
            assert "tt-sched-day-select" in js_txt
            assert "tt-alloc-day-select" in js_txt
            assert "table-scroll-bounded" in js_txt
            assert "shortMethodInfo" in js_txt
        if path == "/static/css/styles.css":
            css_txt = data.decode("utf-8")
            assert ".dropzone-grid-2" in css_txt
            assert ".dropzone-grid-2 > .dz-field" in css_txt
            assert ".kpi-value-text" in css_txt
            assert ".kpi-sub" in css_txt
            assert "align-items: stretch" in css_txt
            assert "flex: 1 1 auto" in css_txt
            assert ".table-scroll-bounded" in css_txt
            assert ".day-filter-bar" in css_txt
            assert "position: sticky" in css_txt
        if path == "/static/js/seating.js":
            js_txt = data.decode("utf-8")
            assert 'id="se-preview-building"' in js_txt
            assert 'id="se-preview-floor"' in js_txt
            assert 'id="se-preview-room"' in js_txt
            assert "filter-grid-4" in js_txt
            assert "room-meta-strip" in js_txt
            assert 'data-fmt="room_schedule_xlsx"' in js_txt
            assert "se._lastHandoff !== handoff" in js_txt
            assert "se.timetable !== handoff" not in js_txt
            assert "se._lastHandoff = store.handoffTimetable || null" in js_txt
            assert "dropzone-grid-2" in js_txt
            assert "se-ss-day-select" in js_txt
            assert "se-rs-day-select" in js_txt
            assert "se-ss-search" in js_txt
            assert "table-scroll-bounded" in js_txt
            assert "shortMethodInfo" in js_txt

    st, boot = _http_json(f"{base_url}/api/bootstrap")
    assert st == 200
    assert boot["guide"]["app_name"] == "Smart Exam Planner"
    assert len(boot["guide"]["timetable_steps"]) == 7
    assert len(boot["guide"]["seating_steps"]) == 7

    st, _hdrs, tpl = _http_req(f"{base_url}/api/templates/courses.csv")
    assert st == 200
    assert b"course_code,duration_minutes" in tpl


def test_messy_csv_cleaning_confirmation_and_upload_limit(live_server):
    base_url, _cfg = live_server
    messy_dir = ROOT / "sample_data" / "messy"
    courses_csv = (messy_dir / "courses.csv").read_bytes()

    # Validate courses via CSV upload
    body, ctype = _multipart_body({}, [("file", "courses.csv", courses_csv, "text/csv")])
    st, _h, raw = _http_req(
        f"{base_url}/api/timetable/validate-courses",
        method="POST",
        body=body,
        headers={"Content-Type": ctype},
    )
    assert st == 200
    c_res = json.loads(raw.decode("utf-8"))
    assert c_res["valid"] is True
    courses = c_res["courses"]

    # Upload messy students/campus/attendance -> must prompt confirmation first
    files = [
        ("students", "students.csv", (messy_dir / "students.csv").read_bytes(), "text/csv"),
        ("buildings", "buildings.csv", (messy_dir / "buildings.csv").read_bytes(), "text/csv"),
        ("rooms", "rooms.csv", (messy_dir / "rooms.csv").read_bytes(), "text/csv"),
        ("blocked", "blocked.csv", (messy_dir / "blocked.csv").read_bytes(), "text/csv"),
    ]
    for p in sorted(messy_dir.glob("attendance_*.csv")):
        files.append(("attendance", p.name, p.read_bytes(), "text/csv"))

    body2, ctype2 = _multipart_body({"courses_json": json.dumps(courses)}, files)
    st, _h, raw2 = _http_req(
        f"{base_url}/api/timetable/upload-data",
        method="POST",
        body=body2,
        headers={"Content-Type": ctype2},
    )
    assert st == 200
    up_res = json.loads(raw2.decode("utf-8"))
    assert up_res["needs_clean_confirm"] is True
    assert len(up_res["changes"]) > 0

    # Confirm cleaned data -> returns valid ExamInputs
    st, conf_res = _http_json(
        f"{base_url}/api/timetable/confirm-cleaned",
        method="POST",
        payload={
            "cleaned_tables": up_res["cleaned_tables"],
            "courses": courses,
            "name_errors": up_res["name_errors"],
        },
    )
    assert st == 200
    assert conf_res["valid"] is True
    assert conf_res["summary"]["students"] > 0

    # Oversized upload (> 1 MB configured for test) rejected with 413
    oversized = b"roll_no,name,requires_accessible_ground_floor\n" + (b"R1,Test,false\n" * 100000)
    body3, ctype3 = _multipart_body(
        {"courses_json": json.dumps(courses)},
        [("students", "students.csv", oversized, "text/csv")],
    )
    st3, _h3, _r3 = _http_req(
        f"{base_url}/api/timetable/upload-data",
        method="POST",
        body=body3,
        headers={"Content-Type": ctype3},
    )
    assert st3 == 413


def test_end_to_end_timetable_and_seating_jobs_edits_and_exports(live_server):
    base_url, _cfg = live_server

    # 1. Load sample data
    st, sample = _http_json(f"{base_url}/api/sample")
    assert st == 200
    inputs = sample["inputs"]
    settings = sample["settings"]
    assert settings["gap"] == 0
    assert settings["col_gap"] == 1
    assert sample["session_preview"]["per_day"] >= 1
    assert isinstance(sample.get("sample_timetable"), list)
    assert len(sample["sample_timetable"]) == len(inputs["courses"])
    assert len(sample["sample_timetable"]) > 0

    # 2. Readiness + Submit Timetable job under session A
    st, ready = _http_json(
        f"{base_url}/api/timetable/readiness",
        method="POST",
        payload={"inputs": inputs, "settings": settings},
    )
    assert st == 200
    assert ready["recommendation"]["method"] in ("plain", "mrv_fc", "ga")

    st, sub = _http_json(
        f"{base_url}/api/timetable/submit",
        method="POST",
        payload={"inputs": inputs, "settings": settings, "method": "auto", "time_limit_seconds": 15, "seed": 42},
        session_id="session_alpha_1111",
    )
    assert st == 200
    tt_run_id = sub["run_id"]
    tt_job = _wait_job(base_url, tt_run_id)
    assert tt_job["outcome"] == "success"

    # Restore run
    st, restored = _http_json(f"{base_url}/api/runs/{tt_run_id}/restore")
    assert st == 200
    assert restored["evaluated"]["verified"] is True
    timetable = restored["evaluated"]["timetable"]
    assert restored["evaluated"]["rooms_used"] >= 1
    assert len(restored["evaluated"]["room_allocations"]) >= 1
    assert all(e.get("section") and e.get("teacher_name") for e in timetable)
    assert all(e.get("building_display") and e.get("room_display") for e in timetable)

    # Verified exports succeed + schedule_xlsx is directly re-uploadable to Seating
    exports = {}
    for fmt, magic in (("xlsx", b"PK"), ("schedule_xlsx", b"PK"), ("pdf", b"%PDF"), ("csv", b"course_code,date")):
        exp_st, _h, blob = _http_req(
            f"{base_url}/api/timetable/export/{fmt}",
            method="POST",
            body=json.dumps(
                {
                    "inputs": inputs,
                    "settings": settings,
                    "timetable": timetable,
                    "skipped": [],
                    "method": tt_job["method"],
                    "duration_seconds": tt_job["duration_seconds"],
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        assert exp_st == 200
        assert blob.startswith(magic)
        exports[fmt] = blob

    up_body, up_ctype = _multipart_body(
        {}, [("file", "timetable_schedule.xlsx", exports["schedule_xlsx"], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")]
    )
    up_st, _h, up_raw = _http_req(
        f"{base_url}/api/seating/validate-timetable",
        method="POST",
        body=up_body,
        headers={"Content-Type": up_ctype},
    )
    assert up_st == 200
    up_res = json.loads(up_raw.decode("utf-8"))
    assert up_res["valid"] is True
    assert len(up_res["timetable"]) == len(timetable)

    # Skipping a course removes it -> verified=True only when skipped, but dropping an exam without skipping fails export!
    broken_tt = timetable[:-1]
    bad_st, _h, _raw = _http_req(
        f"{base_url}/api/timetable/export/xlsx",
        method="POST",
        body=json.dumps(
            {
                "inputs": inputs,
                "settings": settings,
                "timetable": broken_tt,
                "skipped": [],
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    assert bad_st == 400

    # 3. Seating readiness + Submit Seating job under session B (gap=0, col_gap=1)
    campus = {"buildings": inputs["buildings"], "rooms": inputs["rooms"], "blocked": inputs["blocked"]}
    people = {"students": inputs["students"], "attendance": inputs["attendance"]}
    st, se_ready = _http_json(
        f"{base_url}/api/seating/readiness",
        method="POST",
        payload={
            "timetable": timetable,
            "campus": campus,
            "people": people,
            "gap": settings["gap"],
            "col_gap": settings["col_gap"],
            "max_courses_per_room": 2,
            "source": "handoff",
        },
    )
    assert st == 200
    assert se_ready["blocked"] is False

    st, se_sub = _http_json(
        f"{base_url}/api/seating/submit",
        method="POST",
        payload={
            "inputs": se_ready["inputs"],
            "run_timetable": se_ready["run_timetable"],
            "method": "auto",
            "gap": settings["gap"],
            "col_gap": settings["col_gap"],
            "max_courses_per_room": 2,
            "time_limit_seconds": 15,
            "seed": 42,
        },
        session_id="session_beta_2222",
    )
    assert st == 200
    se_run_id = se_sub["run_id"]
    se_job = _wait_job(base_url, se_run_id)
    assert se_job["outcome"] == "success"

    st, se_restored = _http_json(f"{base_url}/api/runs/{se_run_id}/restore")
    assert st == 200
    assert se_restored["evaluated"]["verified"] is True
    assignments = se_restored["evaluated"]["assignments"]

    # Every room in every session must respect col_gap=1 (c_{i+1} - c_i >= 2)
    by_sess_room: dict[tuple[str, str, str, str], set[int]] = {}
    for a in assignments:
        key = (a["date"], a["start"], a["building_id"], a["room_id"])
        by_sess_room.setdefault(key, set()).add(int(a["column"]))
    assert by_sess_room
    for cols in by_sess_room.values():
        sorted_cols = sorted(cols)
        for c1, c2 in zip(sorted_cols, sorted_cols[1:]):
            assert c2 - c1 >= 2

    # Evaluate returns building_name on room_options and buildings metadata
    st_ev, eval_ok = _http_json(
        f"{base_url}/api/seating/evaluate",
        method="POST",
        payload={
            "inputs": se_ready["inputs"],
            "run_timetable": se_ready["run_timetable"],
            "assignments": assignments,
            "gap": settings["gap"],
            "col_gap": settings["col_gap"],
            "max_courses_per_room": 2,
        },
    )
    assert st_ev == 200
    assert eval_ok["verified"] is True
    assert isinstance(eval_ok.get("buildings"), list)
    assert len(eval_ok["buildings"]) == len(inputs["buildings"])
    for b in eval_ok["buildings"]:
        assert {"building_id", "name", "floors"} <= set(b.keys())
    assert len(eval_ok["room_options"]) == len(inputs["rooms"])
    for rm in eval_ok["room_options"]:
        assert rm.get("building_name")

    # Verified seating exports succeed (room_schedule_xlsx + detailed Building/Floor/Room xlsx + pdf)
    for fmt, magic in (("room_schedule_xlsx", b"PK"), ("xlsx", b"PK"), ("pdf", b"%PDF")):
        exp_st, _h, blob = _http_req(
            f"{base_url}/api/seating/export/{fmt}",
            method="POST",
            body=json.dumps(
                {
                    "inputs": se_ready["inputs"],
                    "run_timetable": se_ready["run_timetable"],
                    "assignments": assignments,
                    "gap": settings["gap"],
                    "col_gap": settings["col_gap"],
                    "max_courses_per_room": 2,
                    "method": se_job["method"],
                    "duration_seconds": se_job["duration_seconds"],
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        assert exp_st == 200
        assert blob.startswith(magic)
        if fmt == "room_schedule_xlsx":
            wb_rs = openpyxl.load_workbook(io.BytesIO(blob), data_only=True)
            assert wb_rs.sheetnames == ["Room Schedule"]
            rs_rows = [
                [c for c in row[:10]]
                for row in wb_rs["Room Schedule"].iter_rows(values_only=True)
            ]
            assert [
                "Start", "End", "Building", "Floor", "Room",
                "Course", "Section", "Teacher", "Seated", "Rows used",
            ] in rs_rows
        if fmt == "xlsx":
            wb = openpyxl.load_workbook(io.BytesIO(blob), data_only=True)
            assert "Summary" in wb.sheetnames
            assert len(wb.sheetnames) >= 2
            summary_rows = [
                [c for c in row if c is not None]
                for row in wb["Summary"].iter_rows(values_only=True)
            ]
            assert any(
                {"Date", "Building", "Floor", "Room", "Start", "End", "Course", "Section", "Teacher"}.issubset(set(r))
                for r in summary_rows
            )
            day_sheet = wb[wb.sheetnames[1]]
            day_rows = [
                [c for c in row[:10]]
                for row in day_sheet.iter_rows(values_only=True)
            ]
            assert [
                "Start",
                "End",
                "Course",
                "Section",
                "Teacher",
                "Room",
                "Row",
                "Seat",
                "Roll No",
                "Name",
            ] in day_rows
            first_col_texts = [str(r[0]) for r in day_rows if r and r[0] is not None]
            assert any(t.startswith("Building ") for t in first_col_texts)
            assert any("Floor " in t and "Room " in t for t in first_col_texts)

    # Corrupt a seat -> evaluation flags violation and export is blocked (400)
    bad_assignments = [dict(a) for a in assignments]
    bad_assignments[0]["column"] = 99
    st, eval_bad = _http_json(
        f"{base_url}/api/seating/evaluate",
        method="POST",
        payload={
            "inputs": se_ready["inputs"],
            "run_timetable": se_ready["run_timetable"],
            "assignments": bad_assignments,
            "gap": settings["gap"],
            "col_gap": settings["col_gap"],
            "max_courses_per_room": 2,
        },
    )
    assert st == 200
    assert eval_bad["verified"] is False
    assert len(eval_bad["violations"]) > 0

    bad_se_st, _h, _raw = _http_req(
        f"{base_url}/api/seating/export/xlsx",
        method="POST",
        body=json.dumps(
            {
                "inputs": se_ready["inputs"],
                "run_timetable": se_ready["run_timetable"],
                "assignments": bad_assignments,
                "gap": settings["gap"],
                "col_gap": settings["col_gap"],
                "max_courses_per_room": 2,
            }
        ).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    assert bad_se_st == 400

    # 4. Session isolation in Run History
    st, runs_a = _http_json(
        f"{base_url}/api/runs?scope=mine",
        session_id="session_alpha_1111",
    )
    assert st == 200
    assert [r["run_id"] for r in runs_a["runs"]] == [tt_run_id]

    st, runs_b = _http_json(
        f"{base_url}/api/runs?scope=mine",
        session_id="session_beta_2222",
    )
    assert st == 200
    assert [r["run_id"] for r in runs_b["runs"]] == [se_run_id]

    st, runs_all = _http_json(f"{base_url}/api/runs?scope=all")
    assert st == 200
    assert len(runs_all["runs"]) == 2


def test_sample_data_works_directly_in_seating(live_server):
    base_url, _cfg = live_server

    st, sample = _http_json(f"{base_url}/api/sample")
    assert st == 200
    sample_tt = sample.get("sample_timetable")
    assert isinstance(sample_tt, list) and len(sample_tt) > 0
    inputs = sample["inputs"]
    settings = sample["settings"]
    assert settings["gap"] == 0
    assert settings["col_gap"] == 1
    assert len(sample_tt) == len(inputs["courses"])

    # Repeated call uses the process-wide cache and returns the same timetable
    st2, sample2 = _http_json(f"{base_url}/api/sample")
    assert st2 == 200
    assert sample2["sample_timetable"] == sample_tt

    campus = {
        "buildings": inputs["buildings"],
        "rooms": inputs["rooms"],
        "blocked": inputs["blocked"],
    }
    people = {
        "students": inputs["students"],
        "attendance": inputs["attendance"],
    }
    st_r, se_ready = _http_json(
        f"{base_url}/api/seating/readiness",
        method="POST",
        payload={
            "timetable": sample_tt,
            "campus": campus,
            "people": people,
            "gap": settings["gap"],
            "col_gap": settings["col_gap"],
            "max_courses_per_room": settings["max_courses_per_room"],
            "source": "handoff",
        },
    )
    assert st_r == 200
    assert se_ready["blocked"] is False

    st_s, se_sub = _http_json(
        f"{base_url}/api/seating/submit",
        method="POST",
        payload={
            "inputs": se_ready["inputs"],
            "run_timetable": se_ready["run_timetable"],
            "method": "auto",
            "gap": settings["gap"],
            "col_gap": settings["col_gap"],
            "max_courses_per_room": settings["max_courses_per_room"],
            "time_limit_seconds": 15,
            "seed": 42,
        },
        session_id="sample_seating_sess_01",
    )
    assert st_s == 200
    se_run_id = se_sub["run_id"]
    se_job = _wait_job(base_url, se_run_id)
    assert se_job["outcome"] == "success"

    st_res, restored = _http_json(
        f"{base_url}/api/runs/{se_run_id}/restore",
        session_id="sample_seating_sess_01",
    )
    assert st_res == 200
    assert restored["evaluated"]["verified"] is True

    by_sess_room: dict[tuple[str, str, str, str], set[int]] = {}
    for a in restored["evaluated"]["assignments"]:
        key = (a["date"], a["start"], a["building_id"], a["room_id"])
        by_sess_room.setdefault(key, set()).add(int(a["column"]))
    assert by_sess_room
    for cols in by_sess_room.values():
        sorted_cols = sorted(cols)
        for c1, c2 in zip(sorted_cols, sorted_cols[1:]):
            assert c2 - c1 >= 2


def test_col_gap_validation_rejects_less_than_one(live_server):
    base_url, _cfg = live_server

    st, sample = _http_json(f"{base_url}/api/sample")
    assert st == 200
    inputs = sample["inputs"]
    settings = sample["settings"]
    sample_tt = sample["sample_timetable"]
    assert settings["gap"] == 0
    assert settings["col_gap"] == 1

    bad_settings = {**settings, "col_gap": 0}
    for endpoint, payload in (
        ("/api/timetable/readiness", {"inputs": inputs, "settings": bad_settings}),
        ("/api/timetable/submit", {"inputs": inputs, "settings": bad_settings, "method": "auto"}),
        ("/api/timetable/evaluate", {"inputs": inputs, "settings": bad_settings, "timetable": sample_tt, "skipped": []}),
        (
            "/api/timetable/move",
            {
                "inputs": inputs,
                "settings": bad_settings,
                "timetable": sample_tt,
                "skipped": [],
                "course_code": sample_tt[0]["course_code"],
                "choice": "skip",
            },
        ),
        ("/api/timetable/export/xlsx", {"inputs": inputs, "settings": bad_settings, "timetable": sample_tt, "skipped": []}),
    ):
        err_st, err_body = _http_json(f"{base_url}{endpoint}", method="POST", payload=payload)
        assert err_st == 400, f"Expected 400 on {endpoint}, got {err_st}"
        assert "Column gap" in err_body.get("error", "")

    # check-upload also rejects col_gap < 1
    csv_bytes = "\n".join(
        ["course_code,date,start_time"]
        + [f"{e['course_code']},{e['date']},{e['start']}" for e in sample_tt]
    ).encode("utf-8")
    up_body, up_ctype = _multipart_body(
        {"inputs_json": json.dumps(inputs), "settings_json": json.dumps(bad_settings)},
        [("file", "tt.csv", csv_bytes, "text/csv")],
    )
    st_cu, _h, raw_cu = _http_req(
        f"{base_url}/api/timetable/check-upload",
        method="POST",
        body=up_body,
        headers={"Content-Type": up_ctype},
    )
    assert st_cu == 400
    assert "Column gap" in json.loads(raw_cu.decode("utf-8")).get("error", "")

    # Seating endpoints reject col_gap=0 and col_gap=6
    campus = {"buildings": inputs["buildings"], "rooms": inputs["rooms"], "blocked": inputs["blocked"]}
    people = {"students": inputs["students"], "attendance": inputs["attendance"]}
    for bad_cg in (0, 6):
        st_sr, body_sr = _http_json(
            f"{base_url}/api/seating/readiness",
            method="POST",
            payload={
                "timetable": sample_tt,
                "campus": campus,
                "people": people,
                "gap": 0,
                "col_gap": bad_cg,
                "max_courses_per_room": 2,
                "source": "handoff",
            },
        )
        assert st_sr == 400
        assert "Column gap" in body_sr.get("error", "")

    for endpoint, payload in (
        (
            "/api/seating/submit",
            {
                "inputs": inputs,
                "run_timetable": sample_tt,
                "method": "auto",
                "gap": 0,
                "col_gap": 0,
                "max_courses_per_room": 2,
            },
        ),
        (
            "/api/seating/evaluate",
            {
                "inputs": inputs,
                "run_timetable": sample_tt,
                "assignments": [],
                "gap": 0,
                "col_gap": 0,
                "max_courses_per_room": 2,
            },
        ),
        (
            "/api/seating/export/xlsx",
            {
                "inputs": inputs,
                "run_timetable": sample_tt,
                "assignments": [],
                "gap": 0,
                "col_gap": 0,
                "max_courses_per_room": 2,
            },
        ),
    ):
        err_st, err_body = _http_json(f"{base_url}{endpoint}", method="POST", payload=payload)
        assert err_st == 400, f"Expected 400 on {endpoint}, got {err_st}"
        assert "Column gap" in err_body.get("error", "")


def test_timetable_clash_upload_move_and_public_demo_isolation(tmp_path, monkeypatch):
    monkeypatch.setenv("PUBLIC_DEMO", "true")
    stop_global_worker()
    jobs.reset_services_for_tests()
    cfg = load_config(
        env={
            "MODE": "local",
            "TIMEZONE": "Asia/Karachi",
            "DB_PATH": str(tmp_path / "pub_test.db"),
            "RUNS_DIR": str(tmp_path / "runs"),
            "LOG_DIR": str(tmp_path / "logs"),
            "WORKER_ENABLED": "true",
            "WORKER_HEARTBEAT_SECONDS": "1.0",
            "STALE_HEARTBEAT_SECONDS": "120",
            "JOB_TIMEOUT_SECONDS": "60",
            "MAX_ATTEMPTS": "3",
        },
        env_file=tmp_path / "missing.env",
    )
    app = create_app(config=cfg, start_worker=True)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{base_url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    break
        except Exception:
            time.sleep(0.05)

    try:
        st, sample = _http_json(f"{base_url}/api/sample")
        assert st == 200
        inputs, settings = sample["inputs"], sample["settings"]

        # Submit job under owner session
        st, sub = _http_json(
            f"{base_url}/api/timetable/submit",
            method="POST",
            payload={"inputs": inputs, "settings": settings, "method": "mrv_fc", "time_limit_seconds": 15, "seed": 42},
            session_id="owner_session_001",
        )
        assert st == 200
        run_id = sub["run_id"]
        _wait_job(base_url, run_id, session_id="owner_session_001")

        # In PUBLIC_DEMO=true, GET /api/jobs/{run_id} enforces session ownership
        st_job_other, _ = _http_json(
            f"{base_url}/api/jobs/{run_id}", session_id="stranger_session_002"
        )
        assert st_job_other == 404
        st_job_owner, job_owner_body = _http_json(
            f"{base_url}/api/jobs/{run_id}", session_id="owner_session_001"
        )
        assert st_job_owner == 200
        assert job_owner_body["job"]["run_id"] == run_id

        # In PUBLIC_DEMO=true, other visitors cannot restore, list, or operate via run_id on owner's run
        st_other, _ = _http_json(f"{base_url}/api/runs/{run_id}/restore", session_id="stranger_session_002")
        assert st_other == 404
        st_list, runs_other = _http_json(f"{base_url}/api/runs?scope=all", session_id="stranger_session_002")
        assert st_list == 200
        assert runs_other["runs"] == []
        for ep, body_extra in (
            ("/api/timetable/evaluate", {"run_id": run_id}),
            ("/api/timetable/move", {"run_id": run_id, "course_code": inputs["courses"][0]["course_code"], "choice": "skip"}),
            ("/api/timetable/export/xlsx", {"run_id": run_id}),
        ):
            st_unowned, _ = _http_json(
                f"{base_url}{ep}",
                method="POST",
                payload=body_extra,
                session_id="stranger_session_002",
            )
            assert st_unowned == 404, f"Expected 404 for unowned run_id on {ep}, got {st_unowned}"

        # Also check seating run_id ownership in PUBLIC_DEMO=true
        campus = {"buildings": inputs["buildings"], "rooms": inputs["rooms"], "blocked": inputs["blocked"]}
        people = {"students": inputs["students"], "attendance": inputs["attendance"]}
        st_sr, se_ready = _http_json(
            f"{base_url}/api/seating/readiness",
            method="POST",
            payload={
                "timetable": sample["sample_timetable"],
                "campus": campus,
                "people": people,
                "gap": 0,
                "col_gap": 1,
                "max_courses_per_room": 2,
                "source": "handoff",
            },
            session_id="owner_session_001",
        )
        assert st_sr == 200
        st_ss, se_sub = _http_json(
            f"{base_url}/api/seating/submit",
            method="POST",
            payload={
                "inputs": se_ready["inputs"],
                "run_timetable": se_ready["run_timetable"],
                "method": "mrv_fc",
                "gap": 0,
                "col_gap": 1,
                "max_courses_per_room": 2,
                "time_limit_seconds": 15,
            },
            session_id="owner_session_001",
        )
        assert st_ss == 200
        se_run_id = se_sub["run_id"]
        _wait_job(base_url, se_run_id, session_id="owner_session_001")
        for ep in ("/api/seating/evaluate", "/api/seating/export/xlsx"):
            st_unowned_se, _ = _http_json(
                f"{base_url}{ep}",
                method="POST",
                payload={"run_id": se_run_id},
                session_id="stranger_session_002",
            )
            assert st_unowned_se == 404, f"Expected 404 for unowned seating run_id on {ep}"

        # Owner can restore and move an exam (pinned=True)
        st_own, restored = _http_json(f"{base_url}/api/runs/{run_id}/restore", session_id="owner_session_001")
        assert st_own == 200
        tt = restored["evaluated"]["timetable"]

        # Upload a clashing timetable (put all courses on same date & 09:00 -> T4/T5 clashes)
        bad_csv = "\n".join(
            ["course_code,date,start_time"]
            + [f"{c['course_code']},{settings['dates'][0]},{settings['day_start']}" for c in inputs["courses"]]
        ).encode("utf-8")
        body, ctype = _multipart_body(
            {"inputs_json": json.dumps(inputs), "settings_json": json.dumps(settings)},
            [("file", "bad_tt.csv", bad_csv, "text/csv")],
        )
        st_chk, _h, raw_chk = _http_req(
            f"{base_url}/api/timetable/check-upload",
            method="POST",
            body=body,
            headers={"Content-Type": ctype},
        )
        assert st_chk == 200
        chk = json.loads(raw_chk.decode("utf-8"))
        assert chk["valid"] is True
        assert chk["verified"] is False
        assert len(chk["clashes"]) > 0

        # Skip one clashing course -> returns updated timetable with skipped populated
        first_course = tt[0]["course_code"]
        st_mv, mv = _http_json(
            f"{base_url}/api/timetable/move",
            method="POST",
            payload={
                "inputs": inputs,
                "settings": settings,
                "timetable": tt,
                "skipped": [],
                "course_code": first_course,
                "choice": "skip",
            },
        )
        assert st_mv == 200
        assert first_course in mv["skipped"]
    finally:
        server.should_exit = True
        thread.join(timeout=5.0)
        stop_global_worker()
        jobs.reset_services_for_tests()


def test_timetable_preference_bounds_validation(live_server):
    base_url, _cfg = live_server
    st, sample = _http_json(f"{base_url}/api/sample")
    assert st == 200
    inputs, settings = sample["inputs"], sample["settings"]

    # Reject invalid alpha (must be whole level 0..5)
    for bad_alpha in (-1, 6, 1.5, 2.2):
        err_st, err_body = _http_json(
            f"{base_url}/api/timetable/readiness",
            method="POST",
            payload={"inputs": inputs, "settings": {**settings, "alpha": bad_alpha}},
        )
        assert err_st == 400, f"alpha={bad_alpha} should be rejected"
        assert "0 and 5" in err_body.get("error", "")

    # Reject invalid beta (must be 0..3 in 0.5-day increments)
    for bad_beta in (-0.5, 3.5, 0.25, 1.3):
        err_st, err_body = _http_json(
            f"{base_url}/api/timetable/readiness",
            method="POST",
            payload={"inputs": inputs, "settings": {**settings, "beta": bad_beta}},
        )
        assert err_st == 400, f"beta={bad_beta} should be rejected"
        assert "0.5" in err_body.get("error", "")

    # Accept valid boundary values
    for ok_alpha, ok_beta in ((0, 0), (5, 3), (3, 1.5), (1, 0.5), (2, 2.5)):
        ok_st, _ok_body = _http_json(
            f"{base_url}/api/timetable/readiness",
            method="POST",
            payload={"inputs": inputs, "settings": {**settings, "alpha": ok_alpha, "beta": ok_beta}},
        )
        assert ok_st == 200, f"alpha={ok_alpha}, beta={ok_beta} should be accepted"


def test_time_limit_validation_and_timeout_cap(live_server):
    base_url, cfg = live_server
    st, sample = _http_json(f"{base_url}/api/sample")
    assert st == 200
    inputs = sample["inputs"]
    settings = sample["settings"]
    sample_tt = sample["sample_timetable"]
    campus = {"buildings": inputs["buildings"], "rooms": inputs["rooms"], "blocked": inputs["blocked"]}
    people = {"students": inputs["students"], "attendance": inputs["attendance"]}

    bad_limits = [0, -1, -0.5, "nan", "inf", "-inf", "abc", None, True, False]
    for bad in bad_limits:
        for ep, payload in (
            ("/api/timetable/readiness", {"inputs": inputs, "settings": settings, "time_limit_seconds": bad}),
            ("/api/timetable/submit", {"inputs": inputs, "settings": settings, "method": "mrv_fc", "time_limit_seconds": bad}),
            (
                "/api/seating/readiness",
                {
                    "timetable": sample_tt,
                    "campus": campus,
                    "people": people,
                    "gap": 0,
                    "col_gap": 1,
                    "max_courses_per_room": 2,
                    "source": "handoff",
                    "time_limit_seconds": bad,
                },
            ),
            (
                "/api/seating/submit",
                {
                    "inputs": inputs,
                    "run_timetable": sample_tt,
                    "method": "mrv_fc",
                    "gap": 0,
                    "col_gap": 1,
                    "max_courses_per_room": 2,
                    "time_limit_seconds": bad,
                },
            ),
        ):
            err_st, err_body = _http_json(f"{base_url}{ep}", method="POST", payload=payload)
            assert err_st == 400, f"Expected 400 for time_limit_seconds={bad!r} on {ep}, got {err_st}"
            assert "Time limit" in err_body.get("error", "")

    # Raw JSON NaN and Infinity tokens are also rejected with 400
    for raw_token in ("NaN", "Infinity", "-Infinity"):
        raw_body = (
            '{"inputs":'
            + json.dumps(inputs)
            + ',"settings":'
            + json.dumps(settings)
            + f',"method":"mrv_fc","time_limit_seconds":{raw_token}}}'
        ).encode("utf-8")
        st_raw, _h, resp_raw = _http_req(
            f"{base_url}/api/timetable/submit",
            method="POST",
            body=raw_body,
            headers={"Content-Type": "application/json"},
        )
        assert st_raw == 400, f"Expected 400 for raw JSON {raw_token}"
        assert "Time limit" in json.loads(resp_raw.decode("utf-8")).get("error", "")

    # Excessive time_limit_seconds is capped to cfg.job_timeout_seconds (60.0 in live_server)
    st_tt, tt_sub = _http_json(
        f"{base_url}/api/timetable/submit",
        method="POST",
        payload={
            "inputs": inputs,
            "settings": settings,
            "method": "mrv_fc",
            "time_limit_seconds": 99999,
            "seed": 42,
        },
    )
    assert st_tt == 200
    tt_run_id = tt_sub["run_id"]
    _wait_job(base_url, tt_run_id)
    st_tt_res, tt_restored = _http_json(f"{base_url}/api/runs/{tt_run_id}/restore")
    assert st_tt_res == 200
    assert tt_restored["payload"]["time_limit_seconds"] == float(cfg.job_timeout_seconds)

    st_se_r, se_ready = _http_json(
        f"{base_url}/api/seating/readiness",
        method="POST",
        payload={
            "timetable": sample_tt,
            "campus": campus,
            "people": people,
            "gap": 0,
            "col_gap": 1,
            "max_courses_per_room": 2,
            "source": "handoff",
            "time_limit_seconds": 99999,
        },
    )
    assert st_se_r == 200
    st_se, se_sub = _http_json(
        f"{base_url}/api/seating/submit",
        method="POST",
        payload={
            "inputs": se_ready["inputs"],
            "run_timetable": se_ready["run_timetable"],
            "method": "mrv_fc",
            "gap": 0,
            "col_gap": 1,
            "max_courses_per_room": 2,
            "time_limit_seconds": 99999,
            "seed": 42,
        },
    )
    assert st_se == 200
    se_run_id = se_sub["run_id"]
    _wait_job(base_url, se_run_id)
    st_se_res, se_restored = _http_json(f"{base_url}/api/runs/{se_run_id}/restore")
    assert st_se_res == 200
    assert se_restored["payload"]["time_limit_seconds"] == float(cfg.job_timeout_seconds)


def test_restored_legacy_col_gap_zero_evaluates_and_exports(live_server):
    base_url, _cfg = live_server
    st, sample = _http_json(f"{base_url}/api/sample")
    assert st == 200
    inputs_obj = jobs.deserialize_inputs(sample["inputs"])
    settings_zero = jobs.deserialize_settings({**sample["settings"], "col_gap": 0})
    sample_tt_obj = jobs.deserialize_timetable(sample["sample_timetable"])

    # Submit a legacy/CLI seating run with col_gap=0 directly via jobs layer
    se_run_id = jobs.submit_seating_job(
        inputs=inputs_obj,
        timetable=sample_tt_obj,
        method="mrv_fc",
        gap=0,
        col_gap=0,
        max_courses_per_room=2,
        time_limit_seconds=15.0,
    )
    se_job = _wait_job(base_url, se_run_id)
    assert se_job["outcome"] == "success"

    # Restore preserves true col_gap=0 and verifies cleanly
    st_res, restored = _http_json(f"{base_url}/api/runs/{se_run_id}/restore")
    assert st_res == 200
    assert restored["payload"]["col_gap"] == 0
    assert restored["evaluated"]["verified"] is True

    # Evaluate and export via run_id (both omitted col_gap and explicit col_gap=0) succeed cleanly
    st_ev1, ev1 = _http_json(
        f"{base_url}/api/seating/evaluate",
        method="POST",
        payload={"run_id": se_run_id},
    )
    assert st_ev1 == 200
    assert ev1["verified"] is True

    st_ev2, ev2 = _http_json(
        f"{base_url}/api/seating/evaluate",
        method="POST",
        payload={"run_id": se_run_id, "col_gap": 0},
    )
    assert st_ev2 == 200
    assert ev2["verified"] is True

    exp_st, _h, blob = _http_req(
        f"{base_url}/api/seating/export/xlsx",
        method="POST",
        body=json.dumps({"run_id": se_run_id}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    assert exp_st == 200
    assert blob.startswith(b"PK")

    # Legacy timetable run with col_gap=0 also restores, evaluates, and exports cleanly
    tt_run_id = jobs.submit_timetable_job(
        inputs=inputs_obj,
        settings=settings_zero,
        method="mrv_fc",
        time_limit_seconds=15.0,
    )
    tt_job = _wait_job(base_url, tt_run_id)
    assert tt_job["outcome"] == "success"

    st_tt_ev, tt_ev = _http_json(
        f"{base_url}/api/timetable/evaluate",
        method="POST",
        payload={"run_id": tt_run_id},
    )
    assert st_tt_ev == 200
    assert tt_ev["verified"] is True

    tt_exp_st, _h, tt_blob = _http_req(
        f"{base_url}/api/timetable/export/xlsx",
        method="POST",
        body=json.dumps({"run_id": tt_run_id}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    assert tt_exp_st == 200
    assert tt_blob.startswith(b"PK")


def test_stateful_run_id_evaluate_move_and_export(live_server):
    base_url, _cfg = live_server
    st, sample = _http_json(f"{base_url}/api/sample")
    assert st == 200
    inputs = sample["inputs"]
    settings = sample["settings"]

    # 1. Timetable run_id-backed evaluate / move / export (omitting inputs/settings/timetable)
    st_sub, tt_sub = _http_json(
        f"{base_url}/api/timetable/submit",
        method="POST",
        payload={
            "inputs": inputs,
            "settings": settings,
            "method": "mrv_fc",
            "time_limit_seconds": 15,
            "seed": 42,
        },
    )
    assert st_sub == 200
    tt_run_id = tt_sub["run_id"]
    tt_job = _wait_job(base_url, tt_run_id)
    assert tt_job["outcome"] == "success"

    st_ev, tt_ev = _http_json(
        f"{base_url}/api/timetable/evaluate",
        method="POST",
        payload={"run_id": tt_run_id},
    )
    assert st_ev == 200
    assert tt_ev["verified"] is True
    assert tt_ev["rooms_used"] >= 1
    first_course = tt_ev["timetable"][0]["course_code"]

    st_mv, tt_mv = _http_json(
        f"{base_url}/api/timetable/move",
        method="POST",
        payload={"run_id": tt_run_id, "course_code": first_course, "choice": "skip"},
    )
    assert st_mv == 200
    assert first_course in tt_mv["skipped"]

    for fmt, magic in (("xlsx", b"PK"), ("schedule_xlsx", b"PK"), ("pdf", b"%PDF")):
        exp_st, _h, blob = _http_req(
            f"{base_url}/api/timetable/export/{fmt}",
            method="POST",
            body=json.dumps({"run_id": tt_run_id}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        assert exp_st == 200
        assert blob.startswith(magic)

    # 2. Seating run_id-backed evaluate / export (omitting inputs/run_timetable/assignments)
    campus = {"buildings": inputs["buildings"], "rooms": inputs["rooms"], "blocked": inputs["blocked"]}
    people = {"students": inputs["students"], "attendance": inputs["attendance"]}
    st_sr, se_ready = _http_json(
        f"{base_url}/api/seating/readiness",
        method="POST",
        payload={
            "timetable": tt_ev["timetable"],
            "campus": campus,
            "people": people,
            "gap": settings["gap"],
            "col_gap": settings["col_gap"],
            "max_courses_per_room": 2,
            "source": "handoff",
        },
    )
    assert st_sr == 200

    st_ss, se_sub = _http_json(
        f"{base_url}/api/seating/submit",
        method="POST",
        payload={
            "inputs": se_ready["inputs"],
            "run_timetable": se_ready["run_timetable"],
            "method": "mrv_fc",
            "gap": settings["gap"],
            "col_gap": settings["col_gap"],
            "max_courses_per_room": 2,
            "time_limit_seconds": 15,
        },
    )
    assert st_ss == 200
    se_run_id = se_sub["run_id"]
    se_job = _wait_job(base_url, se_run_id)
    assert se_job["outcome"] == "success"

    st_sev, se_ev = _http_json(
        f"{base_url}/api/seating/evaluate",
        method="POST",
        payload={"run_id": se_run_id},
    )
    assert st_sev == 200
    assert se_ev["verified"] is True
    assert len(se_ev["assignments"]) > 0

    # Overriding assignments with a corrupted seat while still omitting inputs/run_timetable
    bad_seats = [dict(a) for a in se_ev["assignments"]]
    bad_seats[0]["column"] = 99
    st_sbad, se_bad = _http_json(
        f"{base_url}/api/seating/evaluate",
        method="POST",
        payload={"run_id": se_run_id, "assignments": bad_seats},
    )
    assert st_sbad == 200
    assert se_bad["verified"] is False
    assert len(se_bad["violations"]) > 0

    for fmt, magic in (("xlsx", b"PK"), ("room_schedule_xlsx", b"PK"), ("pdf", b"%PDF")):
        exp_st, _h, blob = _http_req(
            f"{base_url}/api/seating/export/{fmt}",
            method="POST",
            body=json.dumps({"run_id": se_run_id}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        assert exp_st == 200
        assert blob.startswith(magic)

    # Error handling: missing run_id -> 404, mismatched tool -> 400
    st_404, _ = _http_json(
        f"{base_url}/api/seating/evaluate",
        method="POST",
        payload={"run_id": "st_does_not_exist"},
    )
    assert st_404 == 404
    st_400, _ = _http_json(
        f"{base_url}/api/seating/evaluate",
        method="POST",
        payload={"run_id": tt_run_id},
    )
    assert st_400 == 400


def test_web_session_store_postgres_conn_factory():
    import sqlite3
    from web.session_store import WebSessionStore

    backing = sqlite3.connect(":memory:")
    stats = {"connects": 0, "commits": 0, "closes": 0, "queries": []}

    class _FakePgCursor:
        def __init__(self) -> None:
            self._cur = backing.cursor()

        def execute(self, sql: str, params=None) -> None:
            stats["queries"].append(sql)
            # Translate PostgreSQL %s placeholders to SQLite ?
            sql_sqlite = sql.replace("%s", "?").replace("EXCLUDED.", "excluded.")
            if params is None:
                self._cur.execute(sql_sqlite)
            else:
                self._cur.execute(sql_sqlite, params)

        def fetchall(self):
            return self._cur.fetchall()

        def fetchone(self):
            return self._cur.fetchone()

        def close(self) -> None:
            self._cur.close()

    class _FakePgConn:
        def cursor(self) -> _FakePgCursor:
            return _FakePgCursor()

        def commit(self) -> None:
            stats["commits"] += 1
            backing.commit()

        def rollback(self) -> None:
            backing.rollback()

        def close(self) -> None:
            stats["closes"] += 1

    def _factory() -> _FakePgConn:
        stats["connects"] += 1
        return _FakePgConn()

    store = WebSessionStore(
        db_url="postgresql://user:pass@localhost:5432/examplanner",
        conn_factory=_factory,
    )
    assert store._use_postgres is True
    assert stats["connects"] == 1
    assert stats["commits"] == 1
    assert stats["closes"] == 1

    # Bind runs across two sessions
    store.bind_run("tt_run_1", "session_alpha_1111")
    store.bind_run("st_run_2", "session_alpha_1111")
    store.bind_run("tt_run_3", "session_beta_2222")
    # Invalid session_id is ignored
    store.bind_run("tt_run_bad", "bad")

    assert store.list_session_run_ids("session_alpha_1111") == {"tt_run_1", "st_run_2"}
    assert store.list_session_run_ids("session_beta_2222") == {"tt_run_3"}
    assert store.list_session_run_ids("invalid") == set()

    assert store.owns_run("tt_run_1", "session_alpha_1111") is True
    assert store.owns_run("tt_run_1", "session_beta_2222") is False
    assert store.owns_run("tt_run_1", None) is False
    # Unbound legacy run is accessible
    assert store.owns_run("legacy_cli_run", "session_beta_2222") is True

    # Upsert updates owner cleanly
    store.bind_run("tt_run_1", "session_beta_2222")
    assert store.owns_run("tt_run_1", "session_beta_2222") is True
    assert store.owns_run("tt_run_1", "session_alpha_1111") is False

    # Verify PostgreSQL %s parameter style was used on parameterized queries
    param_queries = [q for q in stats["queries"] if "INSERT" in q or "SELECT" in q]
    assert param_queries and all("%s" in q for q in param_queries)
    assert stats["connects"] == stats["closes"]
    backing.close()


def test_create_app_cloud_mode_wires_postgres_session_store_and_layer_boundary(
    monkeypatch, tmp_path
):
    from types import SimpleNamespace
    import web.api as web_api

    captured: dict = {}

    class _SpySessionStore:
        def __init__(self, db_path=None, *, db_url=None, conn_factory=None) -> None:
            captured["db_path"] = db_path
            captured["db_url"] = db_url
            captured["conn_factory"] = conn_factory

    monkeypatch.setattr(web_api, "WebSessionStore", _SpySessionStore)
    fake_cfg = SimpleNamespace(
        mode="cloud",
        cloud_db_url="postgresql://exam:secret@rds.example.com:5432/examdb",
        db_path=tmp_path / "unused.db",
        max_upload_mb=10,
        timezone="Asia/Karachi",
        job_timeout_seconds=600.0,
    )
    app = web_api.create_app(services={"config": fake_cfg}, start_worker=False)
    assert app is not None
    assert captured["db_path"] is None
    assert captured["db_url"] == "postgresql://exam:secret@rds.example.com:5432/examdb"

    # Layer boundary check: web/api.py must not directly import core.scheduler_backtracking
    api_source = (ROOT / "web" / "api.py").read_text(encoding="utf-8")
    assert "core.scheduler_backtracking" not in api_source

    # Verify _get_cached_sample_timetable delegates to jobs.solve_sample_timetable when present
    called: list[float] = []
    inputs, settings = jobs.load_sample_data()

    def _fake_solve_sample(_inputs, _settings, time_limit_seconds: float = 10.0):
        called.append(time_limit_seconds)
        return []

    monkeypatch.setattr(web_api, "_SAMPLE_TIMETABLE_CACHE", None)
    monkeypatch.setattr(jobs, "solve_sample_timetable", _fake_solve_sample, raising=False)
    result = web_api._get_cached_sample_timetable(inputs, settings)
    assert result == []
    assert called == [10.0]
    monkeypatch.setattr(web_api, "_SAMPLE_TIMETABLE_CACHE", None)


def test_column_alternating_end_to_end_and_validation(live_server):
    base_url, _cfg = live_server
    st, sample = _http_json(f"{base_url}/api/sample")
    assert st == 200
    inputs = sample["inputs"]
    campus = {"buildings": inputs["buildings"], "rooms": inputs["rooms"], "blocked": inputs["blocked"]}
    people = {"students": inputs["students"], "attendance": inputs["attendance"]}

    # Invalid seating_layout is rejected with 400
    bad_st, bad_body = _http_json(
        f"{base_url}/api/seating/readiness",
        method="POST",
        payload={
            "timetable": sample["sample_timetable"],
            "campus": campus,
            "people": people,
            "gap": 1,
            "col_gap": 0,
            "seating_layout": "diagonal",
            "source": "handoff",
        },
    )
    assert bad_st == 400
    assert "seating layout" in bad_body.get("error", "").lower()

    # column_alternating allows col_gap=0 with gap=1 through readiness -> submit -> restore -> evaluate -> export
    st_r, se_ready = _http_json(
        f"{base_url}/api/seating/readiness",
        method="POST",
        payload={
            "timetable": sample["sample_timetable"],
            "campus": campus,
            "people": people,
            "gap": 1,
            "col_gap": 0,
            "max_courses_per_room": 2,
            "seating_layout": "column_alternating",
            "source": "handoff",
        },
    )
    assert st_r == 200
    assert se_ready["seating_layout"] == "column_alternating"

    st_sub, se_sub = _http_json(
        f"{base_url}/api/seating/submit",
        method="POST",
        payload={
            "inputs": se_ready["inputs"],
            "run_timetable": se_ready["run_timetable"],
            "method": "mrv_fc",
            "gap": 1,
            "col_gap": 0,
            "max_courses_per_room": 2,
            "seating_layout": "column_alternating",
            "time_limit_seconds": 15,
            "seed": 42,
        },
    )
    assert st_sub == 200
    se_run_id = se_sub["run_id"]
    se_job = _wait_job(base_url, se_run_id)
    assert se_job["outcome"] == "success"

    st_res, restored = _http_json(f"{base_url}/api/runs/{se_run_id}/restore")
    assert st_res == 200
    assert restored["payload"]["seating_layout"] == "column_alternating"
    assert restored["payload"]["col_gap"] == 0
    assert restored["evaluated"]["verified"] is True

    # Every column in every (session, room) holds exactly 1 course
    by_col: dict[tuple[str, str, str, str, int], set[str]] = {}
    for a in restored["evaluated"]["assignments"]:
        key = (a["date"], a["start"], a["building_id"], a["room_id"], a["column"])
        by_col.setdefault(key, set()).add(a["course_code"])
    assert all(len(cs) == 1 for cs in by_col.values())

    # Evaluate and export via run_id (xlsx + pdf) both succeed
    st_ev, ev = _http_json(
        f"{base_url}/api/seating/evaluate",
        method="POST",
        payload={"run_id": se_run_id},
    )
    assert st_ev == 200
    assert ev["verified"] is True

    for fmt, magic in (("xlsx", b"PK"), ("pdf", b"%PDF")):
        exp_st, _hdrs, blob = _http_req(
            f"{base_url}/api/seating/export/{fmt}",
            method="POST",
            body=json.dumps({"run_id": se_run_id}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        assert exp_st == 200
        assert blob.startswith(magic)
