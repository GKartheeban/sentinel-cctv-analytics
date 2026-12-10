"""REST API. Runs as a supervised child of the Orchestrator.

Reads health from the Orchestrator's snapshot and each camera's status file,
and events from SQLite through a read-only connection. It never touches video.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse

from sentinel import __version__
from sentinel.config.loader import load_config
from sentinel.storage.db import connect, get_event, query_events

app = FastAPI(title="Sentinel CCTV Analytics", version=__version__)

DATA_DIR = Path(os.environ.get("SENTINEL_DATA_DIR", "/data"))
CONFIG_PATH = os.environ.get("SENTINEL_CONFIG", "configs/cameras.yaml")
STALE_STATUS_S = 15.0  # a status file older than this means the worker isn't updating it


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
        import time

        st["status_age_s"] = round(time.time() - st["updated_at"], 1)
        if st["status_age_s"] > STALE_STATUS_S:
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


# TODO(day 2, next): POST /cameras, DELETE /cameras/{id} via the Orchestrator's control queue
# TODO(day 2, next): GET /events/{id}/clip once the clip recorder lands; GET /metrics
