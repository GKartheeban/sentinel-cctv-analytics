"""Zone intrusion: a person's foot point enters a polygon, optionally in a time window.

States per (track, zone): OUTSIDE -> ENTERING -> INSIDE. See design doc,
"Rules engine algorithms". TODO(day 1): implement update().
"""

from __future__ import annotations

from sentinel.rules.base import Rule, register_rule
from sentinel.types import Event, FrameTime, Track


@register_rule("zone_intrusion")
class ZoneIntrusion(Rule):
    def __init__(self, cfg, camera_id: str):
        super().__init__(cfg, camera_id)
        self.state: dict[int, dict] = {}  # track_id -> {"phase", "t_enter", "t_exit"}

    def update(self, tracks: list[Track], t: FrameTime) -> list[Event]:
        # TODO: OUTSIDE->ENTERING on foot point inside; ENTERING->INSIDE after
        # min_dwell_s (fire if time window active and smoothed_conf >= min_conf);
        # back to OUTSIDE after exit_grace_s outside.
        return []

    def gc(self, live_track_ids: set[int]) -> None:
        for tid in list(self.state):
            if tid not in live_track_ids:
                del self.state[tid]
