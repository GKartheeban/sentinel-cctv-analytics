"""Small data types shared across the pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field

BBox = tuple[float, float, float, float]  # x1, y1, x2, y2 in source pixels


@dataclass(slots=True)
class FrameTime:
    """Two clocks per frame: wall time for events, monotonic time for durations."""

    capture_ts: float  # UTC epoch seconds, reported in events
    mono_ts: float  # time.monotonic(), used by rules for dwell / loiter timing


@dataclass(slots=True)
class Track:
    """One tracked object in one frame, as produced by the tracker."""

    track_id: int
    object_class: str
    bbox: BBox
    confidence: float  # raw detection confidence this frame
    smoothed_conf: float = 0.0  # EMA, maintained by the analytics worker

    @property
    def foot_point(self) -> tuple[float, float]:
        """Bottom-centre of the box: where the object touches the ground."""
        x1, _, x2, y2 = self.bbox
        return ((x1 + x2) / 2.0, y2)

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]


@dataclass(slots=True)
class Event:
    """A rule firing. Matches the fields the brief requires."""

    event_id: str
    camera_id: str
    event_type: str  # zone_intrusion | line_crossing | loitering
    track_id: int
    object_class: str
    timestamp: float  # capture_ts of the triggering frame
    zone_or_line: str  # rule id
    confidence: float
    bbox: BBox
    snapshot_path: str | None = None
    clip_path: str | None = None
    extra: dict = field(default_factory=dict)  # e.g. direction, dwell_s, counts
