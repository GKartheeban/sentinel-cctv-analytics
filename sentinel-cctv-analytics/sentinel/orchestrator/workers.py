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


def run_api(host: str, port: int, config_path: str, data_dir: str, cmd_q, resp_q, heartbeat) -> None:
    """FastAPI under Uvicorn, as a supervised child (design option A).

    cmd_q / resp_q are the control channel to the Orchestrator (add/remove camera).
    """
    import os

    os.environ["SENTINEL_CONFIG"] = config_path
    os.environ["SENTINEL_DATA_DIR"] = data_dir
    import uvicorn

    from sentinel.api import main

    logging.basicConfig(level=logging.INFO)
    main.set_control(cmd_q, resp_q)
    _heartbeat_thread(heartbeat)
    uvicorn.run(main.app, host=host, port=port, log_level="info")


def run_camera(camera: dict, settings: dict, heartbeat) -> None:
    """Moved to sentinel.camera_worker; kept here so old imports keep working."""
    from sentinel.camera_worker import run_camera as _run

    _run(camera, settings, heartbeat)
