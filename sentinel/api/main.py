"""REST API. Runs as a supervised child of the Orchestrator.

Reads health from the Orchestrator's snapshot; never touches video.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException

from sentinel import __version__
from sentinel.config.loader import load_config

app = FastAPI(title="Sentinel CCTV Analytics", version=__version__)

DATA_DIR = Path(os.environ.get("SENTINEL_DATA_DIR", "/data"))
CONFIG_PATH = os.environ.get("SENTINEL_CONFIG", "configs/cameras.yaml")


def _health_snapshot() -> dict:
    try:
        return json.loads((DATA_DIR / "health.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {"children": {}}


@app.get("/health")
def health() -> dict:
    snap = _health_snapshot()
    children = snap.get("children", {})
    ok = bool(children) and all(c["state"] == "RUNNING" for c in children.values())
    return {"status": "ok" if ok else "degraded", **snap}


@app.get("/health/{camera_id}")
def camera_health(camera_id: str) -> dict:
    child = _health_snapshot().get("children", {}).get(f"camera:{camera_id}")
    if child is None:
        raise HTTPException(404, f"unknown camera {camera_id!r}")
    # TODO(day 2): add current FPS and last_frame_time from the camera worker
    return {"camera_id": camera_id, **child}


@app.get("/cameras")
def list_cameras() -> list[dict]:
    cfg = load_config(CONFIG_PATH)
    return [{"camera_id": c.camera_id, "source": c.source, "rules": len(c.rules)} for c in cfg.cameras]


# TODO(day 2): POST /cameras, DELETE /cameras/{id} via the Orchestrator's control queue
# TODO(day 2): GET /events?camera_id&event_type&start&end&limit&cursor
# TODO(day 2): GET /events/{id}/snapshot, GET /events/{id}/clip, GET /metrics
