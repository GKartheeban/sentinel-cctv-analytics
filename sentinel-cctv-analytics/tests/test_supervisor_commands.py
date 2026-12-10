"""Orchestrator add/remove camera commands, without spawning real processes."""

import shutil
from pathlib import Path

import pytest

from sentinel.config.loader import load_config
from sentinel.orchestrator import supervisor as sup_mod

ROOT = Path(__file__).resolve().parents[1]

NEW_CAM = {
    "camera_id": "cam3",
    "source": "rtsp://mediamtx:8554/cam3",
    "analysis_fps": 5,
    "rules": [{"id": "door", "type": "line_crossing", "line": [[0, 100], [200, 100]]}],
}


class FakeProc:
    def __init__(self):
        self.alive, self.pid, self.exitcode = True, 4242, None

    def is_alive(self):
        return self.alive

    def terminate(self):
        self.alive = False

    def kill(self):
        self.alive = False

    def join(self, timeout=None):
        pass


@pytest.fixture()
def sup(tmp_path, monkeypatch):
    cfg_path = tmp_path / "cameras.yaml"
    shutil.copy(ROOT / "configs" / "cameras.yaml", cfg_path)
    cfg = load_config(cfg_path)
    cfg = cfg.model_copy(update={"engine": cfg.engine.model_copy(update={"data_dir": str(tmp_path)})})
    s = sup_mod.Supervisor(cfg, str(cfg_path))

    def fake_start(m):
        m.proc, m.state = FakeProc(), "RUNNING"

    monkeypatch.setattr(s, "_start", fake_start)
    s._register_children()
    for m in s.children.values():
        s._start(m)
    return s


def test_add_camera_saves_config_and_starts_worker(sup):
    r = sup.handle_command({"id": "1", "op": "add_camera", "camera": NEW_CAM})
    assert r["ok"] and r["code"] == 201
    assert "camera:cam3" in sup.children and sup.children["camera:cam3"].state == "RUNNING"
    on_disk = load_config(sup.config_path)
    assert [c.camera_id for c in on_disk.cameras] == ["cam1", "cam2", "cam3"]
    assert on_disk.cameras[2].rules[0].id == "door"


def test_duplicate_camera_is_409(sup):
    r = sup.handle_command({"id": "1", "op": "add_camera", "camera": {**NEW_CAM, "camera_id": "cam1"}})
    assert (r["ok"], r["code"]) == (False, 409)


def test_invalid_camera_is_422_and_nothing_changes(sup):
    bad = {**NEW_CAM, "rules": [{"id": "z", "type": "zone_intrusion", "polygon": [[0, 0], [1, 1]]}]}
    r = sup.handle_command({"id": "1", "op": "add_camera", "camera": bad})
    assert (r["ok"], r["code"]) == (False, 422)
    assert "camera:cam3" not in sup.children
    assert len(load_config(sup.config_path).cameras) == 2


def test_remove_camera_stops_worker_and_updates_config(sup):
    proc = sup.children["camera:cam2"].proc
    r = sup.handle_command({"id": "1", "op": "remove_camera", "camera_id": "cam2"})
    assert r["ok"] and r["code"] == 200
    assert "camera:cam2" not in sup.children and not proc.alive
    assert [c.camera_id for c in load_config(sup.config_path).cameras] == ["cam1"]


def test_remove_unknown_is_404_and_unknown_op_is_400(sup):
    assert sup.handle_command({"id": "1", "op": "remove_camera", "camera_id": "nope"})["code"] == 404
    assert sup.handle_command({"id": "2", "op": "reboot_universe"})["code"] == 400


def test_commands_flow_through_the_queues(sup):
    sup.cmd_q.put({"id": "abc", "op": "remove_camera", "camera_id": "nope"})
    import time

    time.sleep(0.2)  # multiprocessing queues deliver via a feeder thread
    sup._handle_commands()
    reply = sup.resp_q.get(timeout=2)
    assert reply["id"] == "abc" and reply["code"] == 404
