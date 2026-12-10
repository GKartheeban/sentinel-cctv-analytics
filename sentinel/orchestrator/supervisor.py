"""The Orchestrator: parent process of the engine.

It does no video work itself. It starts children, watches their heartbeats,
restarts them with backoff, quarantines ones that keep failing, and publishes
health. Docker restarts the Orchestrator itself if it ever dies.
"""

from __future__ import annotations

import json
import logging
import multiprocessing as mp
import os
import queue
import signal
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from sentinel.camera_worker import run_camera
from pydantic import ValidationError

from sentinel.config.loader import save_config
from sentinel.config.models import CameraConfig, EngineConfig
from sentinel.orchestrator import workers
from sentinel.orchestrator.backoff import Backoff, RestartBreaker

log = logging.getLogger("orchestrator")
CTX = mp.get_context("spawn")

HEALTHY_RESET_S = 60.0  # a child running this long gets its backoff reset
QUARANTINE_PROBE_S = 300.0


@dataclass
class Managed:
    name: str
    target: Callable[..., None]
    args: tuple[Any, ...]
    heartbeat: Any = field(default_factory=lambda: CTX.Value("d", 0.0))
    backoff: Backoff = field(default_factory=Backoff)
    breaker: RestartBreaker = field(default_factory=RestartBreaker)
    proc: Any = None
    state: str = "STOPPED"  # STARTING RUNNING RESTARTING QUARANTINED STOPPED
    started_at: float = 0.0
    restart_at: float = 0.0
    restarts: int = 0


class Supervisor:
    def __init__(self, config: EngineConfig, config_path: str):
        self.config = config
        self.config_path = config_path
        self.settings = config.engine
        self.children: dict[str, Managed] = {}
        self.stopping = False
        Path(self.settings.data_dir).mkdir(parents=True, exist_ok=True)
        # Control channel: the API sends commands here and waits for the reply.
        self.cmd_q = CTX.Queue()
        self.resp_q = CTX.Queue()
        n_cams = max(1, len(config.cameras))
        self.cam_settings = {
            "data_dir": self.settings.data_dir,
            "db_path": self.settings.db_path,
            "model_path": self.settings.model_path,
            # share the CPU fairly: each camera's ONNX session gets its slice of the cores
            "threads_per_camera": max(1, (os.cpu_count() or 2) // n_cams),
        }

    # ---- lifecycle -------------------------------------------------------
    def run(self) -> None:
        signal.signal(signal.SIGTERM, self._on_signal)
        signal.signal(signal.SIGINT, self._on_signal)
        self._register_children()
        for m in self.children.values():
            self._start(m)
        log.info("orchestrator up: %d children", len(self.children))

        while not self.stopping:
            now = time.monotonic()
            for m in self.children.values():
                self._check(m, now)
            self._handle_commands()
            # TODO(day 3): self.degrade.tick(self.metrics())
            self._write_health()
            time.sleep(0.5)

        self._stop_all()

    def _register_children(self) -> None:
        s = self.settings
        self.children["api"] = Managed(
            name="api",
            target=workers.run_api,
            args=(s.api_host, s.api_port, self.config_path, s.data_dir, self.cmd_q, self.resp_q),
        )
        for cam in self.config.cameras:
            m = self._camera_child(cam)
            self.children[m.name] = m

    def _camera_child(self, cam: CameraConfig) -> Managed:
        name = f"camera:{cam.camera_id}"
        return Managed(name=name, target=run_camera, args=(cam.model_dump(mode="json"), self.cam_settings))

    # ---- control commands from the API ------------------------------------
    def _handle_commands(self) -> None:
        while True:
            try:
                cmd = self.cmd_q.get_nowait()
            except queue.Empty:
                return
            reply = self.handle_command(cmd)
            self.resp_q.put(reply)

    def handle_command(self, cmd: dict) -> dict:
        """add_camera / remove_camera. Config is saved first, then the worker is started or
        stopped, so what is running always matches what is on disk after a restart."""
        rid, op = cmd.get("id"), cmd.get("op")
        try:
            if op == "add_camera":
                cam = CameraConfig.model_validate(cmd.get("camera") or {})
                if any(c.camera_id == cam.camera_id for c in self.config.cameras):
                    return {"id": rid, "ok": False, "code": 409, "error": f"camera {cam.camera_id!r} already exists"}
                new_cfg = EngineConfig.model_validate(
                    {**self.config.model_dump(mode="json"),
                     "cameras": [*(c.model_dump(mode="json") for c in self.config.cameras),
                                 cam.model_dump(mode="json")]})
                save_config(new_cfg, self.config_path)
                self.config = new_cfg
                m = self._camera_child(cam)
                self.children[m.name] = m
                self._start(m)
                log.info("camera %s added via API", cam.camera_id)
                return {"id": rid, "ok": True, "code": 201, "camera": cam.model_dump(mode="json")}

            if op == "remove_camera":
                cid = cmd.get("camera_id")
                name = f"camera:{cid}"
                if name not in self.children:
                    return {"id": rid, "ok": False, "code": 404, "error": f"unknown camera {cid!r}"}
                new_cfg = self.config.model_copy(
                    update={"cameras": [c for c in self.config.cameras if c.camera_id != cid]})
                save_config(new_cfg, self.config_path)
                self.config = new_cfg
                m = self.children.pop(name)
                self._kill(m)
                (Path(self.settings.data_dir) / "status" / f"{cid}.json").unlink(missing_ok=True)
                log.info("camera %s removed via API", cid)
                return {"id": rid, "ok": True, "code": 200, "camera_id": cid}

            return {"id": rid, "ok": False, "code": 400, "error": f"unknown command {op!r}"}
        except ValidationError as exc:
            return {"id": rid, "ok": False, "code": 422, "error": exc.errors(include_url=False)}
        except Exception as exc:  # e.g. config file not writable: report, keep running
            log.exception("command %s failed", op)
            return {"id": rid, "ok": False, "code": 500, "error": f"{type(exc).__name__}: {exc}"}

    # ---- supervision -----------------------------------------------------
    def _start(self, m: Managed) -> None:
        m.heartbeat.value = time.monotonic()
        m.proc = CTX.Process(target=m.target, args=(*m.args, m.heartbeat), name=m.name, daemon=True)
        m.proc.start()
        m.state, m.started_at = "RUNNING", time.monotonic()
        log.info("started %s (pid %s)", m.name, m.proc.pid)

    def _check(self, m: Managed, now: float) -> None:
        if m.state in ("RESTARTING", "QUARANTINED"):
            if now >= m.restart_at:
                self._start(m)
            return
        if m.state != "RUNNING":
            return

        if not m.proc.is_alive():
            log.warning("%s exited with code %s", m.name, m.proc.exitcode)
            self._schedule_restart(m, now)
        elif now - m.heartbeat.value > self.settings.heartbeat_timeout_s:
            log.warning("%s missed heartbeat for %.1fs: killing", m.name, now - m.heartbeat.value)
            self._kill(m)
            self._schedule_restart(m, now)
        elif now - m.started_at > HEALTHY_RESET_S:
            m.backoff.reset()

    def _schedule_restart(self, m: Managed, now: float) -> None:
        m.restarts += 1
        if m.breaker.record_restart():
            m.state, m.restart_at = "QUARANTINED", now + QUARANTINE_PROBE_S
            log.error("%s QUARANTINED, next probe in %.0fs", m.name, QUARANTINE_PROBE_S)
        else:
            delay = m.backoff.next_delay()
            m.state, m.restart_at = "RESTARTING", now + delay
            log.info("%s restart in %.1fs", m.name, delay)

    @staticmethod
    def _kill(m: Managed) -> None:
        if m.proc and m.proc.is_alive():
            m.proc.terminate()
            m.proc.join(2.0)
            if m.proc.is_alive():
                m.proc.kill()
                m.proc.join(1.0)

    def _stop_all(self) -> None:
        log.info("stopping all children")
        for m in self.children.values():
            self._kill(m)
            m.state = "STOPPED"
        self._write_health()

    def _on_signal(self, signum, _frame) -> None:
        log.info("signal %s received", signum)
        self.stopping = True

    # ---- health ----------------------------------------------------------
    def _write_health(self) -> None:
        """Atomic JSON snapshot the API serves. TODO: move to shared memory."""
        now = time.monotonic()
        data = {
            "updated_at": time.time(),
            "children": {
                m.name: {
                    "state": m.state,
                    "pid": m.proc.pid if m.proc else None,
                    "restarts": m.restarts,
                    "heartbeat_age_s": round(now - m.heartbeat.value, 2),
                }
                for m in self.children.values()
            },
        }
        path = Path(self.settings.data_dir) / "health.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, path)
