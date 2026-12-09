"""Pipeline wiring with a fake tracker: no model, no supervision needed."""

from pathlib import Path

import numpy as np

from sentinel.config.loader import load_config
from sentinel.inference.onnx_detector import Detections
from sentinel.pipeline import CameraPipeline
from sentinel.types import FrameTime, Track
from sentinel.viz import draw_rules, draw_tracks

ROOT = Path(__file__).resolve().parents[1]


class FakeTracker:
    """Replays a scripted list of tracks, one entry per frame."""

    def __init__(self, script):
        self.script = iter(script)

    def update(self, det):
        return [Track(*args) for args in next(self.script)]


def test_pipeline_runs_rules_and_filters_small_boxes():
    cam = load_config(ROOT / "configs" / "demo_vtest.yaml").cameras[0]
    # person walking left -> right across center_line (x=384), plus a tiny far-away box.
    # The line runs top->bottom; facing A->B, 'left' is screen-right, so this is IN.
    script = []
    for i in range(30):
        x = 300 + i * 6
        script.append([
            (1, "person", (x - 15, 250.0, x + 15, 350.0), 0.8),
            (2, "person", (10.0, 10.0, 15.0, 20.0), 0.9),  # 10 px tall: filtered
        ])
    pipe = CameraPipeline(cam, FakeTracker(script))
    events, seen_ids = [], set()
    for i in range(30):
        tracks, ev = pipe.process(Detections.empty(), FrameTime(1000.0 + i * 0.1, i * 0.1))
        seen_ids |= {t.track_id for t in tracks}
        events += ev
    assert seen_ids == {1}
    crossings = [e for e in events if e.event_type == "line_crossing"]
    assert len(crossings) == 1 and crossings[0].extra["direction"] == "IN"
    assert pipe.line_counts()["center_line"] == {"in": 1, "out": 0}


def test_viz_draws_without_error():
    cam = load_config(ROOT / "configs" / "demo_vtest.yaml").cameras[0]
    img = np.zeros((576, 768, 3), np.uint8)
    draw_rules(img, cam, {"center_line": {"in": 2, "out": 1}})
    draw_tracks(img, [Track(1, "person", (100, 100, 150, 250), 0.9, 0.9)], {1: "IN"})
    assert img.any()
