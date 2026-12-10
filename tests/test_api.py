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
