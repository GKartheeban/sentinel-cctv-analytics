"""REST API. Runs as a supervised child of the Orchestrator.

Reads health from the Orchestrator's snapshot and each camera's status file,
and events from SQLite through a read-only connection. It never touches video.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response, StreamingResponse

from sentinel import __version__
from sentinel.config.loader import load_config
from sentinel.config.models import CameraConfig
from sentinel.storage.db import connect, get_event, query_events

app = FastAPI(title="Sentinel CCTV Analytics", version=__version__)

DATA_DIR = Path(os.environ.get("SENTINEL_DATA_DIR", "/data"))
CONFIG_PATH = os.environ.get("SENTINEL_CONFIG", "configs/cameras.yaml")
STALE_STATUS_S = 15.0  # a status file older than this means the worker isn't updating it
COMMAND_TIMEOUT_S = 10.0

# Control channel to the Orchestrator, set by the process entry point (workers.run_api).
_control: dict = {"cmd": None, "resp": None}
_control_lock = threading.Lock()  # one command at a time; camera changes are rare


def set_control(cmd_q, resp_q) -> None:
    _control["cmd"], _control["resp"] = cmd_q, resp_q


def _send(command: dict) -> dict:
    """Send a command to the Orchestrator and wait for the reply with the same id."""
    if _control["cmd"] is None:
        raise HTTPException(503, "control channel to the Orchestrator is not available")
    with _control_lock:
        rid = uuid.uuid4().hex
        _control["cmd"].put({**command, "id": rid})
        deadline = time.monotonic() + COMMAND_TIMEOUT_S
        while True:
            left = deadline - time.monotonic()
            if left <= 0:
                raise HTTPException(504, "Orchestrator did not answer in time")
            try:
                reply = _control["resp"].get(timeout=left)
            except queue.Empty:
                raise HTTPException(504, "Orchestrator did not answer in time")
            if reply.get("id") == rid:  # ignore stale replies from an earlier, timed-out request
                break
    if not reply.get("ok"):
        raise HTTPException(reply.get("code", 500), reply.get("error", "command failed"))
    return reply


def _read_json(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def _health_snapshot() -> dict:
    return _read_json(DATA_DIR / "health.json") or {"children": {}}


def _camera_status(camera_id: str) -> dict | None:
    st = _read_json(DATA_DIR / "status" / f"{camera_id}.json")
    if st and st.get("updated_at"):
        st["status_age_s"] = round(time.time() - st["updated_at"], 1)
        if st["status_age_s"] > STALE_STATUS_S and st.get("state") != "FINISHED":
            st["state"] = "STALE"
    return st


def _db_path() -> str:
    try:
        return load_config(CONFIG_PATH).engine.db_path
    except Exception:
        return str(DATA_DIR / "events.db")


def _parse_time(value: str | None) -> float | None:
    """Accepts epoch seconds ('1765280000') or ISO 8601 ('2026-12-10T10:00:00+05:30')."""
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        pass
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        raise HTTPException(422, f"bad time {value!r}: use epoch seconds or ISO 8601")


DASHBOARD_HTML = (Path(__file__).parent / "dashboard.html").read_text(encoding="utf-8")


# ---- live view ----------------------------------------------------------------
@app.get("/", include_in_schema=False)
def root():
    return RedirectResponse("dashboard")


@app.get("/dashboard", response_class=HTMLResponse)
def dashboard() -> str:
    """Live annotated video for every camera, camera health, and a rolling event feed."""
    return DASHBOARD_HTML


def _live_path(camera_id: str) -> Path:
    if "/" in camera_id or ".." in camera_id:
        raise HTTPException(400, "bad camera id")
    return DATA_DIR / "live" / f"{camera_id}.jpg"


@app.get("/live/{camera_id}.jpg")
def live_frame(camera_id: str):
    """The newest annotated frame, as a still image."""
    path = _live_path(camera_id)
    if not path.exists():
        raise HTTPException(404, f"no live frame for {camera_id!r} yet")
    return Response(path.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


def _mjpeg(path: Path, poll_s: float = 0.05):
    """Yield each new frame as one part of a multipart/x-mixed-replace (MJPEG) stream."""
    last = None
    while True:
        try:
            mtime = path.stat().st_mtime_ns
            if mtime != last:
                data = path.read_bytes()
                last = mtime
                yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                       + str(len(data)).encode() + b"\r\n\r\n" + data + b"\r\n")
        except FileNotFoundError:
            pass
        time.sleep(poll_s)


@app.get("/live/{camera_id}/stream")
def live_stream(camera_id: str):
    """Live annotated video as MJPEG: open in a browser or use as an <img> source."""
    path = _live_path(camera_id)
    return StreamingResponse(_mjpeg(path), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


# ---- health -----------------------------------------------------------------
@app.get("/health")
def health() -> dict:
    snap = _health_snapshot()
    children = snap.get("children", {})
    cameras = {}
    for name in children:
        if name.startswith("camera:"):
            cid = name.split(":", 1)[1]
            st = _camera_status(cid) or {}
            cameras[cid] = {k: st.get(k) for k in ("state", "fps", "last_frame_time", "reconnects", "events")}
    procs_ok = bool(children) and all(c["state"] == "RUNNING" for c in children.values())
    cams_ok = all(c.get("state") in ("RUNNING", "FINISHED") for c in cameras.values())
    return {"status": "ok" if procs_ok and cams_ok else "degraded", "cameras": cameras, **snap}


@app.get("/health/{camera_id}")
def camera_health(camera_id: str) -> dict:
    child = _health_snapshot().get("children", {}).get(f"camera:{camera_id}")
    if child is None:
        raise HTTPException(404, f"unknown camera {camera_id!r}")
    return {"camera_id": camera_id, "process": child, "stream": _camera_status(camera_id)}


# ---- cameras ----------------------------------------------------------------
@app.get("/cameras")
def list_cameras() -> list[dict]:
    cfg = load_config(CONFIG_PATH)
    return [{"camera_id": c.camera_id, "source": c.source, "analysis_fps": c.analysis_fps,
             "rules": [{"id": r.id, "type": r.type} for r in c.rules]} for c in cfg.cameras]


@app.post("/cameras", status_code=201)
def add_camera(camera: CameraConfig) -> dict:
    """Add a camera at runtime. The Orchestrator saves cameras.yaml and starts its worker."""
    reply = _send({"op": "add_camera", "camera": camera.model_dump(mode="json")})
    return {"added": reply["camera"]["camera_id"], "camera": reply["camera"]}


@app.delete("/cameras/{camera_id}")
def remove_camera(camera_id: str) -> dict:
    """Stop a camera's worker and remove it from cameras.yaml. Its stored events are kept."""
    _send({"op": "remove_camera", "camera_id": camera_id})
    return {"removed": camera_id}


# ---- events -----------------------------------------------------------------
@app.get("/events")
def list_events(
    camera_id: str | None = None,
    event_type: str | None = Query(None, pattern="^(zone_intrusion|line_crossing|loitering)$"),
    start: str | None = Query(None, description="epoch seconds or ISO 8601, inclusive"),
    end: str | None = Query(None, description="epoch seconds or ISO 8601, exclusive"),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
) -> dict:
    path = _db_path()
    if not Path(path).exists():
        return {"count": 0, "events": []}
    conn = connect(path, readonly=True)
    try:
        events = query_events(conn, camera_id, event_type, _parse_time(start), _parse_time(end), limit, offset)
    finally:
        conn.close()
    return {"count": len(events), "events": events}


@app.get("/events/{event_id}")
def one_event(event_id: str) -> dict:
    path = _db_path()
    if not Path(path).exists():
        raise HTTPException(404, "no events yet")
    conn = connect(path, readonly=True)
    try:
        ev = get_event(conn, event_id)
    finally:
        conn.close()
    if ev is None:
        raise HTTPException(404, f"unknown event {event_id!r}")
    return ev


@app.get("/events/{event_id}/snapshot")
def event_snapshot(event_id: str):
    ev = one_event(event_id)
    snap = ev.get("snapshot_path")
    if not snap or not Path(snap).exists():
        raise HTTPException(404, "snapshot not available")
    return FileResponse(snap, media_type="image/jpeg")


@app.get("/events/{event_id}/clip")
def event_clip(event_id: str):
    ev = one_event(event_id)
    status, clip = ev.get("clip_status"), ev.get("clip_path")
    if status != "ready" or not clip or not Path(clip).exists():
        raise HTTPException(404, f"clip not available (clip_status={status})")
    return FileResponse(clip, media_type="video/mp4", filename=f"{event_id}.mp4")
