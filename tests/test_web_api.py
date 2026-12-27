"""End-to-end HTTP API & static asset tests for the HTML/CSS/JS web app."""

from __future__ import annotations

import json
import socket
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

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


def _wait_job(base_url: str, run_id: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        status, data = _http_json(f"{base_url}/api/jobs/{run_id}")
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
    html_text = html_bytes.decode("utf-8")
    assert "Smart Exam Planner" in html_text
    assert 'id="status-bar"' in html_text and "hidden" in html_text
    assert "status-mode-pill" not in html_text
    assert "https://" not in html_text and "http://" not in html_text

    for path in (
        "/static/css/styles.css",
        "/static/js/main.js",
        "/static/js/timetable.js",
        "/static/js/seating.js",
        "/assets/fonts/SourceSans3-Regular.woff2",
    ):
        st, _h, data = _http_req(f"{base_url}{path}")
        assert st == 200 and len(data) > 100
        if path == "/static/js/timetable.js":
            js_txt = data.decode("utf-8")
            assert 'data-fmt="schedule_xlsx"' in js_txt
            assert 'data-fmt="pdf"' in js_txt
            assert 'data-fmt="xlsx"' not in js_txt
            assert 'data-fmt="csv"' not in js_txt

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
    assert sample["session_preview"]["per_day"] >= 1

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

    # 3. Seating readiness + Submit Seating job under session B
    campus = {"buildings": inputs["buildings"], "rooms": inputs["rooms"], "blocked": inputs["blocked"]}
    people = {"students": inputs["students"], "attendance": inputs["attendance"]}
    st, se_ready = _http_json(
        f"{base_url}/api/seating/readiness",
        method="POST",
        payload={
            "timetable": timetable,
            "campus": campus,
            "people": people,
            "gap": 1,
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
            "gap": 1,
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

    # Verified seating exports succeed
    for fmt, magic in (("xlsx", b"PK"), ("pdf", b"%PDF")):
        exp_st, _h, blob = _http_req(
            f"{base_url}/api/seating/export/{fmt}",
            method="POST",
            body=json.dumps(
                {
                    "inputs": se_ready["inputs"],
                    "run_timetable": se_ready["run_timetable"],
                    "assignments": assignments,
                    "gap": 1,
                    "max_courses_per_room": 2,
                    "method": se_job["method"],
                    "duration_seconds": se_job["duration_seconds"],
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        assert exp_st == 200
        assert blob.startswith(magic)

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
            "gap": 1,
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
                "gap": 1,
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
        _wait_job(base_url, run_id)

        # In PUBLIC_DEMO=true, other visitors cannot restore or list owner's run
        st_other, _ = _http_json(f"{base_url}/api/runs/{run_id}/restore", session_id="stranger_session_002")
        assert st_other == 404
        st_list, runs_other = _http_json(f"{base_url}/api/runs?scope=all", session_id="stranger_session_002")
        assert st_list == 200
        assert runs_other["runs"] == []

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
