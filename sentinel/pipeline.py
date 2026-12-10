"""Per-camera analytics: detections -> tracks -> rules -> events.

Shared by the live camera worker and the offline demo, so both run exactly
the same logic.
"""

from __future__ import annotations

from sentinel.config.models import CameraConfig
from sentinel.inference.onnx_detector import Detections
from sentinel.rules.base import build_rules
from sentinel.types import Event, FrameTime, Track

EMA_ALPHA = 0.3
STATE_TTL_S = 10.0  # forget a track this long after it was last seen


class CameraPipeline:
    def __init__(self, cam: CameraConfig, tracker):
        self.cam = cam
        self.tracker = tracker
        self.rules = build_rules(cam)
        self.allowed = set(cam.classes)
        self.ema: dict[int, float] = {}
        self.last_seen: dict[int, float] = {}
        self.frames = 0

    def process(self, det: Detections, t: FrameTime) -> tuple[list[Track], list[Event]]:
        self.frames += 1
        tracks = []
        for tr in self.tracker.update(det):
            if tr.object_class not in self.allowed or tr.height < self.cam.min_box_height_px:
                continue  # small / far-away boxes cause most false alarms
            prev = self.ema.get(tr.track_id, tr.confidence)
            tr.smoothed_conf = EMA_ALPHA * tr.confidence + (1 - EMA_ALPHA) * prev
            self.ema[tr.track_id] = tr.smoothed_conf
            self.last_seen[tr.track_id] = t.mono_ts
            tracks.append(tr)

        events: list[Event] = []
        for rule in self.rules:
            events += rule.update(tracks, t)

        if self.frames % 25 == 0:
            self._gc(t.mono_ts)
        return tracks, events

    def _gc(self, now: float) -> None:
        live = {tid for tid, ts in self.last_seen.items() if now - ts <= STATE_TTL_S}
        for tid in list(self.last_seen):
            if tid not in live:
                self.last_seen.pop(tid, None)
                self.ema.pop(tid, None)
        for rule in self.rules:
            rule.rule.gc(live)

    def reset_tracking(self, tracker) -> None:
        """After a long stream gap: fresh tracker, forget per-track state, keep line totals.

        A new tracker restarts IDs at 1, so per-track rule state from before the
        gap must go, or an old track #3 would be confused with a new track #3.
        """
        self.tracker = tracker
        self.ema.clear()
        self.last_seen.clear()
        for rule in self.rules:
            rule.rule.gc(set())

    def line_counts(self) -> dict[str, dict[str, int]]:
        out = {}
        for g in self.rules:
            r = g.rule
            if r.type == "line_crossing":
                out[r.cfg.id] = {"in": r.count_in, "out": r.count_out}
        return out
