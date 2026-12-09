"""Tracker wrapper: ByteTrack from the `supervision` library (MIT licence).

Kept behind this small interface so the tracker can be swapped (BoT-SORT etc.)
without touching the rules. One Tracker per camera.
"""

from __future__ import annotations

import numpy as np

from sentinel.inference.onnx_detector import COCO_KEEP, Detections
from sentinel.types import Track


class Tracker:
    def __init__(self, frame_rate: float, lost_track_buffer_s: float = 10.0):
        import supervision as sv

        # supervision scales lost_track_buffer by frame_rate / 30, so express it in 30-FPS frames.
        self._sv = sv
        self._bt = sv.ByteTrack(
            frame_rate=max(1, int(round(frame_rate))),
            lost_track_buffer=int(lost_track_buffer_s * 30),
        )

    def update(self, det: Detections) -> list[Track]:
        sv_det = self._sv.Detections(
            xyxy=det.xyxy.astype(np.float32),
            confidence=det.confidence.astype(np.float32),
            class_id=det.class_id.astype(int),
        )
        out = self._bt.update_with_detections(sv_det)
        if out.tracker_id is None:
            return []
        tracks = []
        for xyxy, conf, cls, tid in zip(out.xyxy, out.confidence, out.class_id, out.tracker_id):
            tracks.append(
                Track(
                    track_id=int(tid),
                    object_class=COCO_KEEP.get(int(cls), str(cls)),
                    bbox=tuple(float(v) for v in xyxy),
                    confidence=float(conf),
                )
            )
        return tracks
