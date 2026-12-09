"""Process entry points started by the Supervisor.

Each must be a top-level function (the 'spawn' start method imports it fresh)
and must write its heartbeat at least once per second.
"""

from __future__ import annotations

import logging
import threading
import time


def _heartbeat_thread(heartbeat, period: float = 1.0) -> None:
    def beat():
        while True:
            heartbeat.value = time.monotonic()
            time.sleep(period)

    threading.Thread(target=beat, name="heartbeat", daemon=True).start()


def run_api(host: str, port: int, config_path: str, data_dir: str, heartbeat) -> None:
    """FastAPI under Uvicorn, as a supervised child (design option A)."""
    import os

    import uvicorn

    logging.basicConfig(level=logging.INFO)
    os.environ["SENTINEL_CONFIG"] = config_path
    os.environ["SENTINEL_DATA_DIR"] = data_dir
    _heartbeat_thread(heartbeat)
    uvicorn.run("sentinel.api.main:app", host=host, port=port, log_level="info")


def run_camera(camera: dict, heartbeat) -> None:
    """One camera pipeline: ingest -> (inference via batcher) -> track -> rules.

    SKELETON: only heartbeats for now, so supervision can be tested end to end.
    TODO(day 1): open source with sentinel.ingest.source.FrameSource, publish
    frames to the shared-memory ring, consume detections, run tracker + rules.
    """
    logging.basicConfig(level=logging.INFO)
    log = logging.getLogger(f"camera.{camera['camera_id']}")
    log.info("camera worker started (skeleton) source=%s", camera["source"])
    while True:
        heartbeat.value = time.monotonic()
        time.sleep(1.0)
