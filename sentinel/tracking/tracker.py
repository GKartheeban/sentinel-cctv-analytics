"""Tracker wrapper: ByteTrack from the `supervision` library (MIT licence).

Kept behind this small interface so the tracker can be swapped (BoT-SORT etc.)
without touching rules. One Tracker instance per camera. TODO(day 1).
"""

from __future__ import annotations

from sentinel.types import Track


class Tracker:
    def __init__(self, frame_rate: float, lost_track_buffer_s: float = 10.0):
        self.frame_rate = frame_rate
        self.lost_track_buffer_s = lost_track_buffer_s
        # TODO: self._bt = supervision.ByteTrack(frame_rate=..., lost_track_buffer=...)

    def update(self, detections) -> list[Track]:
        raise NotImplementedError
