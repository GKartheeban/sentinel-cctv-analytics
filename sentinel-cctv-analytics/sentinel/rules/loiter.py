"""Loitering: a person stays inside a zone longer than `threshold_s`.

- The clock starts when the foot point is first inside the zone.
- Gaps up to `gap_grace_s` (occlusion, missed detections, stepping out) keep
  the clock running; a longer gap resets it and re-arms the rule.
- Fires once per visit, with the measured dwell.
- ID stitching: if the tracker switches IDs after an occlusion, a new track
  that appears inside the zone within STITCH_S and STITCH_PX of where an
  unseen track was last inside inherits that track's clock.

All timing uses the frame's monotonic timestamp, so dropping frames under load
never changes the measured dwell.
"""

from __future__ import annotations

import math

from sentinel.rules.base import Rule, register_rule
from sentinel.rules.geometry import point_in_polygon
from sentinel.types import Event, FrameTime, Track

STITCH_S = 1.5
STITCH_PX = 50.0


@register_rule("loitering")
class Loitering(Rule):
    def __init__(self, cfg, camera_id: str, tz: str = "UTC"):
        super().__init__(cfg, camera_id, tz)
        self.polygon = [tuple(p) for p in cfg.polygon]
        # tid -> {"t_first", "t_last", "p", "fired"}; t_last/p = last time/point seen INSIDE
        self.state: dict[int, dict] = {}

    def _stitch(self, tid: int, p: tuple[float, float], now: float, seen: set[int]) -> dict | None:
        best, best_d = None, STITCH_PX
        for other, st in self.state.items():
            if other == tid or other in seen:
                continue
            if 0 < now - st["t_last"] <= STITCH_S:
                d = math.dist(p, st["p"])
                if d <= best_d:
                    best, best_d = other, d
        if best is None:
            return None
        return self.state.pop(best)

    def update(self, tracks: list[Track], t: FrameTime) -> list[Event]:
        events: list[Event] = []
        now = t.mono_ts
        seen = {tr.track_id for tr in tracks}
        for tr in tracks:
            if not self.wants(tr):
                continue
            p = tr.foot_point
            if not point_in_polygon(p, self.polygon):
                continue  # outside: the gap check on the next inside frame handles resets

            st = self.state.get(tr.track_id)
            if st is None:
                inherited = self._stitch(tr.track_id, p, now, seen)
                st = inherited or {"t_first": now, "fired": False}
                self.state[tr.track_id] = st
            elif now - st["t_last"] > self.cfg.gap_grace_s:
                st["t_first"], st["fired"] = now, False  # new visit

            st["t_last"], st["p"] = now, p
            dwell = now - st["t_first"]
            if not st["fired"] and dwell >= self.cfg.threshold_s:
                st["fired"] = True
                events.append(self.make_event(tr, t, dwell_s=round(dwell, 2)))
        return events

    def gc(self, live_track_ids: set[int]) -> None:
        for tid in list(self.state):
            if tid not in live_track_ids:
                del self.state[tid]
