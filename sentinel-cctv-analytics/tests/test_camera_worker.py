"""The live worker's loop with fake streams: reconnect, events, status, tracker reset."""

import json

import numpy as np

from sentinel.camera_worker import CameraRunner
from sentinel.config.models import CameraConfig
from sentinel.inference.onnx_detector import Detections
from sentinel.ingest.source import Frame
from sentinel.orchestrator.backoff import Backoff
from sentinel.storage.db import connect, query_events
from sentinel.types import FrameTime, Track

CAM = CameraConfig(
    camera_id="cam1", source="rtsp://mediamtx:8554/cam1", analysis_fps=10, classes=["person"],
    rules=[{"id": "gate", "type": "line_crossing", "line": [[384, 100], [384, 500]], "classes": ["person"]}],
)


class FakeDetector:
    device = "cpu"

    def detect_batch(self, images):
        return [Detections.empty() for _ in images]


class ScriptedTracker:
    """Each call returns one person at the next x position."""

    def __init__(self, xs):
        self.xs = iter(xs)

    def update(self, det):
        x = next(self.xs)
        return [Track(1, "person", (x - 15, 200.0, x + 15, 300.0), 0.9)]


class FailingSource:
    def frames(self):
        raise ConnectionError("Connection refused")
        yield  # pragma: no cover


class ListSource:
    def __init__(self, t0, n, step=0.1):
        self.t0, self.n, self.step = t0, n, step

    def frames(self):
        img = np.zeros((576, 768, 3), np.uint8)
        for i in range(self.n):
            t = self.t0 + i * self.step
            yield Frame(seq=i + 1, image=img, t=FrameTime(capture_ts=1_765_000_000 + t, mono_ts=t), media_ts=t)


def make_runner(tmp_path, sources, tracker_xs):
    it = iter(sources)
    made = []

    def tracker_factory():
        made.append(1)
        return ScriptedTracker(tracker_xs)

    r = CameraRunner(
        CAM, data_dir=str(tmp_path), db_path=str(tmp_path / "events.db"),
        source_factory=lambda: next(it), detector=FakeDetector(), tracker_factory=tracker_factory,
        backoff=Backoff(base=0.01, cap=0.01, jitter=0), sleep=lambda s: None,
    )
    return r, made


def status(tmp_path):
    return json.loads((tmp_path / "status" / "cam1.json").read_text())


def test_reconnects_after_failure_then_stores_events(tmp_path):
    xs = [300 + i * 10 for i in range(20)]  # walks left -> right across x=384
    runner, _ = make_runner(tmp_path, [FailingSource(), ListSource(0.0, 20)], xs)
    runner.run(max_attempts=2)

    st = status(tmp_path)
    assert st["reconnects"] == 2  # the refused connection, then "stream ended" after the list
    assert st["frames"] == 20 and st["events"] == 1
    rows = query_events(connect(str(tmp_path / "events.db"), readonly=True))
    assert len(rows) == 1 and rows[0]["event_type"] == "line_crossing"
    assert rows[0]["extra"]["direction"] == "IN"
    snap = rows[0]["snapshot_path"]
    assert snap and snap.endswith(".jpg") and (tmp_path / "media" / "cam1").exists()


def test_status_reports_reconnecting_with_error(tmp_path):
    runner, _ = make_runner(tmp_path, [FailingSource()], [])
    runner.run(max_attempts=1)
    st = status(tmp_path)
    assert st["state"] == "RECONNECTING"
    assert "Connection refused" in st["last_error"]


def test_long_gap_resets_tracker_but_keeps_line_totals(tmp_path):
    xs = [300 + i * 10 for i in range(20)] * 2
    sources = [ListSource(0.0, 20), ListSource(60.0, 20)]  # 60 s later: > 10 s gap
    runner, made = make_runner(tmp_path, sources, xs)
    runner.run(max_attempts=2)
    assert len(made) == 2  # initial tracker + one reset
    assert runner.pipeline.line_counts()["gate"]["in"] == 2  # totals survive the reset


def test_backoff_resets_after_a_good_connection(tmp_path):
    runner, _ = make_runner(tmp_path, [FailingSource(), FailingSource(), ListSource(0.0, 3)], [400] * 3)
    runner.run(max_attempts=3)
    assert runner.backoff.attempt == 1  # reset on the first frame, then one more failure at stream end


def test_intrusion_event_gets_a_real_clip(tmp_path):
    import shutil

    import pytest

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    cam = CameraConfig(
        camera_id="cam1", source="rtsp://mediamtx:8554/cam1", analysis_fps=10, classes=["person"],
        rules=[{"id": "yard", "type": "zone_intrusion", "polygon": [[100, 100], [700, 100], [700, 500], [100, 500]],
                "min_dwell_s": 0.5, "min_conf": 0.4, "save_clip": True}],
    )
    r = CameraRunner(
        cam, data_dir=str(tmp_path), db_path=str(tmp_path / "events.db"),
        source_factory=lambda: ListSource(0.0, 120),  # 12 s; the person is inside from 3 s
        detector=FakeDetector(), tracker_factory=lambda: ScriptedTracker([50] * 30 + [400] * 90),
        backoff=Backoff(base=0.01, cap=0.01, jitter=0), sleep=lambda s: None,
    )
    r.run(max_attempts=1)
    r.clips.close()  # wait for the background encode
    rows = query_events(connect(str(tmp_path / "events.db"), readonly=True), event_type="zone_intrusion")
    assert len(rows) == 1
    row = rows[0]
    assert row["clip_status"] == "ready"
    assert row["clip_path"].endswith(".mp4")
    from pathlib import Path

    assert Path(row["clip_path"]).stat().st_size > 0
    assert status(tmp_path)["clips_ready"] == 1


def test_worker_publishes_live_frame(tmp_path):
    import cv2

    runner, _ = make_runner(tmp_path, [ListSource(0.0, 5)], [400] * 5)
    runner.run(max_attempts=1)
    live = tmp_path / "live" / "cam1.jpg"
    assert live.exists()
    img = cv2.imread(str(live))
    assert img is not None and img.shape == (576, 768, 3)
