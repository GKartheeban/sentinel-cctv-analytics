"""Zone intrusion: a person's foot point enters a polygon, optionally in a time window.

States per track: OUTSIDE -> ENTERING -> INSIDE (alerted).

- ENTERING -> INSIDE needs `min_dwell_s` continuously inside, an active time
  window and smoothed confidence >= `min_conf`. Until all three hold the track
  stays ENTERING, so someone who entered at 21:59 still fires at 22:00.
- Leaving starts an exit timer; only after `exit_grace_s` outside does the
  track return to OUTSIDE and re-arm. A brief step out does not re-fire.
"""

from __future__ import annotations

from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

from sentinel.rules.base import Rule, register_rule
from sentinel.rules.geometry import point_in_polygon
from sentinel.types import Event, FrameTime, Track

OUTSIDE, ENTERING, INSIDE = "OUTSIDE", "ENTERING", "INSIDE"


def window_active(start: str, end: str, now: dtime) -> bool:
    """True if `now` is in [start, end). Handles windows that wrap midnight."""
    s = dtime.fromisoformat(start)
    e = dtime.fromisoformat(end)
    if s == e:
        return True  # 00:00-00:00 means all day
    if s < e:
        return s <= now < e
    return now >= s or now < e


@register_rule("zone_intrusion")
class ZoneIntrusion(Rule):
    def __init__(self, cfg, camera_id: str, tz: str = "UTC"):
        super().__init__(cfg, camera_id, tz)
        self.polygon = [tuple(p) for p in cfg.polygon]
        self._zone = ZoneInfo(tz)
        self.state: dict[int, dict] = {}  # tid -> {"phase", "t_enter", "t_out"}

    def _window_ok(self, capture_ts: float) -> bool:
        tw = self.cfg.time_window
        if tw is None:
            return True
        local = datetime.fromtimestamp(capture_ts, self._zone).time()
        return window_active(tw.start, tw.end, local)

    def update(self, tracks: list[Track], t: FrameTime) -> list[Event]:
        events: list[Event] = []
        for tr in tracks:
            if not self.wants(tr):
                continue
            st = self.state.setdefault(tr.track_id, {"phase": OUTSIDE, "t_enter": 0.0, "t_out": None})
            inside = point_in_polygon(tr.foot_point, self.polygon)

            if inside:
                st["t_out"] = None
                if st["phase"] == OUTSIDE:
                    st["phase"], st["t_enter"] = ENTERING, t.mono_ts
                if st["phase"] == ENTERING and t.mono_ts - st["t_enter"] >= self.cfg.min_dwell_s:
                    conf = tr.smoothed_conf or tr.confidence
                    if conf >= self.cfg.min_conf and self._window_ok(t.capture_ts):
                        st["phase"] = INSIDE
                        events.append(
                            self.make_event(tr, t, dwell_s=round(t.mono_ts - st["t_enter"], 2))
                        )
            elif st["phase"] != OUTSIDE:
                if st["t_out"] is None:
                    st["t_out"] = t.mono_ts
                elif t.mono_ts - st["t_out"] >= self.cfg.exit_grace_s:
                    st["phase"], st["t_out"] = OUTSIDE, None
        return events

    def gc(self, live_track_ids: set[int]) -> None:
        for tid in list(self.state):
            if tid not in live_track_ids:
                del self.state[tid]
