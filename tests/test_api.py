"""API endpoints against a temporary data dir. Skipped where FastAPI isn't installed."""

import json
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from sentinel.api import main  # noqa: E402
from sentinel.events.sink import EventSink  # noqa: E402
from sentinel.rules.base import new_event_id  # noqa: E402
from sentinel.types import Event  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    cfg = tmp_path / "cameras.yaml"
    cfg.write_text(
        f"engine:\n  data_dir: {tmp_path}\n  db_path: {tmp_path / 'events.db'}\n"
        "cameras:\n  - camera_id: cam1\n    source: rtsp://x/cam1\n"
    )
    (tmp_path / "health.json").write_text(json.dumps(
        {"children": {"api": {"state": "RUNNING"}, "camera:cam1": {"state": "RUNNING", "pid": 9}}}))
    (tmp_path / "status").mkdir()
    (tmp_path / "status" / "cam1.json").write_text(json.dumps(
        {"camera_id": "cam1", "state": "RUNNING", "fps": 7.8, "last_frame_time": time.time(),
         "reconnects": 0, "events": 2, "updated_at": time.time()}))
    sink = EventSink(str(tmp_path / "events.db"), str(tmp_path / "spool"))
    for ts, etype in ((100.0, "loitering"), (200.0, "line_crossing")):
        sink.write(Event(new_event_id(ts), "cam1", etype, 1, "person", ts, "r", 0.9, (1.0, 2.0, 3.0, 4.0)))
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    monkeypatch.setattr(main, "CONFIG_PATH", str(cfg))
    return TestClient(main.app)


def test_health_includes_camera_stream_state(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["cameras"]["cam1"]["fps"] == 7.8


def test_camera_health(client):
    body = client.get("/health/cam1").json()
    assert body["process"]["pid"] == 9 and body["stream"]["state"] == "RUNNING"
    assert client.get("/health/nope").status_code == 404


def test_events_filters(client):
    assert client.get("/events").json()["count"] == 2
    body = client.get("/events", params={"event_type": "loitering"}).json()
    assert body["count"] == 1 and body["events"][0]["event_type"] == "loitering"
    assert client.get("/events", params={"start": "150"}).json()["count"] == 1
    assert client.get("/events", params={"event_type": "teleport"}).status_code == 422


def test_single_event_and_missing_snapshot(client):
    eid = client.get("/events").json()["events"][0]["event_id"]
    assert client.get(f"/events/{eid}").json()["event_id"] == eid
    assert client.get(f"/events/{eid}/snapshot").status_code == 404  # no snapshot written in this test


# ---- camera add / remove through a fake Orchestrator ---------------------------
import queue as _queue  # noqa: E402
import threading as _threading  # noqa: E402


@pytest.fixture()
def control():
    cmd_q, resp_q = _queue.Queue(), _queue.Queue()
    seen = []

    def fake_orchestrator():
        while True:
            cmd = cmd_q.get()
            if cmd is None:
                return
            seen.append(cmd)
            if cmd["op"] == "add_camera":
                if cmd["camera"]["camera_id"] == "cam1":
                    resp_q.put({"id": cmd["id"], "ok": False, "code": 409, "error": "exists"})
                else:
                    resp_q.put({"id": cmd["id"], "ok": True, "code": 201, "camera": cmd["camera"]})
            elif cmd["op"] == "remove_camera":
                ok = cmd["camera_id"] == "cam1"
                resp_q.put({"id": cmd["id"], "ok": ok, "code": 200 if ok else 404, "error": "unknown"})

    t = _threading.Thread(target=fake_orchestrator, daemon=True)
    t.start()
    main.set_control(cmd_q, resp_q)
    yield seen
    cmd_q.put(None)
    main.set_control(None, None)


def test_add_camera(client, control):
    body = {"camera_id": "cam3", "source": "rtsp://x/cam3",
            "rules": [{"id": "door", "type": "line_crossing", "line": [[0, 1], [5, 1]]}]}
    r = client.post("/cameras", json=body)
    assert r.status_code == 201 and r.json()["added"] == "cam3"
    assert control[-1]["op"] == "add_camera"


def test_add_camera_validation_and_conflict(client, control):
    assert client.post("/cameras", json={"camera_id": "bad id!", "source": "x"}).status_code == 422
    assert client.post("/cameras", json={"camera_id": "cam1", "source": "x"}).status_code == 409


def test_remove_camera(client, control):
    assert client.delete("/cameras/cam1").json() == {"removed": "cam1"}
    assert client.delete("/cameras/nope").status_code == 404


def test_camera_commands_without_orchestrator_are_503(client):
    main.set_control(None, None)
    assert client.delete("/cameras/cam1").status_code == 503


def test_clip_not_ready_is_404(client):
    eid = client.get("/events").json()["events"][0]["event_id"]
    r = client.get(f"/events/{eid}/clip")
    assert r.status_code == 404 and "clip_status" in r.json()["detail"]


def test_dashboard_and_live_endpoints(client, tmp_path):
    assert "Sentinel" in client.get("/dashboard").text
    assert client.get("/live/cam1.jpg").status_code == 404  # no frame yet
    (tmp_path / "live").mkdir()
    (tmp_path / "live" / "cam1.jpg").write_bytes(b"\xff\xd8fakejpeg\xff\xd9")
    r = client.get("/live/cam1.jpg")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert client.get("/live/..%2Fsecret.jpg").status_code in (400, 404)
