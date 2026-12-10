"""Synthetic tracks for rule tests: no video, no model."""

from datetime import datetime
from zoneinfo import ZoneInfo

from sentinel.types import FrameTime, Track


def track(tid: int, foot: tuple[float, float], cls: str = "person", conf: float = 0.9) -> Track:
    x, y = foot
    return Track(track_id=tid, object_class=cls, bbox=(x - 10, y - 50, x + 10, y),
                 confidence=conf, smoothed_conf=conf)


def at(mono: float, local: str = "2026-12-09 23:00:00", tz: str = "Asia/Kolkata") -> FrameTime:
    """FrameTime with a given monotonic time and a wall-clock local time."""
    wall = datetime.fromisoformat(local).replace(tzinfo=ZoneInfo(tz)).timestamp()
    return FrameTime(capture_ts=wall + mono, mono_ts=mono)


def run(rule, frames):
    """frames: list of (mono_ts, [tracks]) or (FrameTime, [tracks]). Returns all events."""
    events = []
    for t, tracks in frames:
        ft = t if isinstance(t, FrameTime) else at(t)
        events += rule.update(tracks, ft)
    return events
