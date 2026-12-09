"""Loitering: a person stays inside a zone longer than threshold_s.

Gaps up to gap_grace_s keep the clock running; ID stitching carries the clock
across a tracker ID switch. See design doc. TODO(day 1).
"""

from __future__ import annotations

from sentinel.rules.base import Rule, register_rule
from sentinel.types import Event, FrameTime, Track


@register_rule("loitering")
class Loitering(Rule):
    def __init__(self, cfg, camera_id: str):
        super().__init__(cfg, camera_id)
        self.state: dict[int, dict] = {}  # tid -> {"t_first", "t_last_inside", "fired"}
        self.recently_lost: list[dict] = []  # for ID stitching: {"point", "t_first", "t_lost"}

    def update(self, tracks: list[Track], t: FrameTime) -> list[Event]:
        # TODO: dwell = t.mono_ts - t_first; fire once at threshold_s;
        # reset after gap_grace_s outside; stitch new track within 1.5 s / 50 px.
        return []

    def gc(self, live_track_ids: set[int]) -> None:
        for tid in list(self.state):
            if tid not in live_track_ids:
                del self.state[tid]
