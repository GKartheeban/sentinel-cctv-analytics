"""API request/response models. TODO(day 2): fill as endpoints land."""

from __future__ import annotations

from pydantic import BaseModel


class EventOut(BaseModel):
    event_id: str
    camera_id: str
    event_type: str
    track_id: int
    object_class: str
    timestamp: float
    zone_or_line: str
    confidence: float
    bbox: tuple[float, float, float, float]
    snapshot_path: str | None = None
    clip_path: str | None = None
