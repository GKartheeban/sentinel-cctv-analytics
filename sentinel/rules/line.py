"""Line crossing with direction (IN / OUT).

The line is the segment A->B. Each track remembers its last *stable* side
(outside a dead band of `band_px`) and the point where it was seen there.
A crossing counts when the stable side flips AND the move from that point to
the new one crosses the segment itself (not the infinite line). Comparing
stable sides rather than consecutive frames keeps counts right at low FPS,
when a person can jump across in one step.

Side convention: `side_of_line` returns +1 when cross(B-A, P-A) > 0. In image
coordinates (y down) that is the right-hand side when looking from A to B.
`in_side: left` means the side with sign -1 counts as IN; `right` means +1.
The convention is fixed in tests, so a config written once stays correct.
"""

from __future__ import annotations

from sentinel.rules.base import Rule, register_rule
from sentinel.rules.geometry import segments_intersect, side_of_line
from sentinel.types import Event, FrameTime, Track


@register_rule("line_crossing")
class LineCrossing(Rule):
    def __init__(self, cfg, camera_id: str, tz: str = "UTC"):
        super().__init__(cfg, camera_id, tz)
        self.a, self.b = tuple(cfg.line[0]), tuple(cfg.line[1])
        self.in_sign = -1 if cfg.in_side == "left" else 1
        self.last_side: dict[int, tuple[int, tuple[float, float]]] = {}
        self.last_count_ts: dict[tuple[int, str], float] = {}
        self.count_in = 0
        self.count_out = 0

    def update(self, tracks: list[Track], t: FrameTime) -> list[Event]:
        events: list[Event] = []
        for tr in tracks:
            if not self.wants(tr):
                continue
            p = tr.foot_point
            side = side_of_line(self.a, self.b, p, self.cfg.band_px)
            if side == 0:
                continue  # in the dead band: never changes state
            prev = self.last_side.get(tr.track_id)
            self.last_side[tr.track_id] = (side, p)
            if prev is None or prev[0] == side:
                continue

            prev_point = prev[1]
            if not segments_intersect(prev_point, p, self.a, self.b):
                continue  # walked around the end of the line

            direction = "IN" if side == self.in_sign else "OUT"
            key = (tr.track_id, direction)
            if t.mono_ts - self.last_count_ts.get(key, float("-inf")) < self.cfg.cooldown_s:
                continue
            self.last_count_ts[key] = t.mono_ts
            if direction == "IN":
                self.count_in += 1
            else:
                self.count_out += 1
            label = self.cfg.in_label if direction == "IN" else self.cfg.out_label
            events.append(
                self.make_event(
                    tr, t, direction=direction, label=label, count_in=self.count_in,
                    count_out=self.count_out, in_label=self.cfg.in_label, out_label=self.cfg.out_label,
                )
            )
        return events

    def gc(self, live_track_ids: set[int]) -> None:
        for tid in list(self.last_side):
            if tid not in live_track_ids:
                del self.last_side[tid]
        for key in list(self.last_count_ts):
            if key[0] not in live_track_ids:
                del self.last_count_ts[key]
