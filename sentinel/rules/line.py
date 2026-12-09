"""Line crossing with direction (IN / OUT).

Compares stable sides (outside a dead band) and requires the move to cross the
segment itself. See design doc, "Rules engine algorithms". TODO(day 1).
"""

from __future__ import annotations

from sentinel.rules.base import Rule, register_rule
from sentinel.types import Event, FrameTime, Track


@register_rule("line_crossing")
class LineCrossing(Rule):
    def __init__(self, cfg, camera_id: str):
        super().__init__(cfg, camera_id)
        self.last_side: dict[int, tuple[int, tuple[float, float]]] = {}  # tid -> (side, point)
        self.last_count_ts: dict[tuple[int, str], float] = {}  # (tid, direction) -> mono_ts
        self.count_in = 0
        self.count_out = 0

    def update(self, tracks: list[Track], t: FrameTime) -> list[Event]:
        # TODO: side_of_line(..., band_px); on stable side flip, check
        # segments_intersect(p_prev, p, A, B); map to IN/OUT via cfg.in_side;
        # apply per-direction cooldown; emit event with running counts in extra.
        return []

    def gc(self, live_track_ids: set[int]) -> None:
        for tid in list(self.last_side):
            if tid not in live_track_ids:
                del self.last_side[tid]
        for key in list(self.last_count_ts):
            if key[0] not in live_track_ids:
                del self.last_count_ts[key]
