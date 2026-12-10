"""Config schema, validated with Pydantic.

An invalid config is rejected with a clear error and never reaches a running
worker. Coordinates are in source-video pixels.
"""

from __future__ import annotations

import re
from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field, field_validator

Point = tuple[float, float]
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

COCO_CLASSES = {"person", "bicycle", "car", "motorcycle", "bus", "truck"}


class TimeWindow(BaseModel):
    """Active window in the camera's timezone. May wrap midnight (22:00-06:00)."""

    start: str
    end: str

    @field_validator("start", "end")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not _HHMM.match(v):
            raise ValueError(f"time must be HH:MM, got {v!r}")
        return v


class _RuleBase(BaseModel):
    id: str = Field(min_length=1)
    classes: list[str] = ["person"]
    enabled: bool = True

    @field_validator("classes")
    @classmethod
    def _known_classes(cls, v: list[str]) -> list[str]:
        unknown = set(v) - COCO_CLASSES
        if unknown:
            raise ValueError(f"unknown classes: {sorted(unknown)}")
        return v


class _PolygonRule(_RuleBase):
    polygon: list[Point]

    @field_validator("polygon")
    @classmethod
    def _min_points(cls, v: list[Point]) -> list[Point]:
        if len(v) < 3:
            raise ValueError("polygon needs at least 3 points")
        return v


class ZoneIntrusionRule(_PolygonRule):
    type: Literal["zone_intrusion"]
    time_window: TimeWindow | None = None
    min_dwell_s: float = Field(0.5, ge=0)
    exit_grace_s: float = Field(1.0, ge=0)
    min_conf: float = Field(0.45, ge=0, le=1)
    save_clip: bool = True


class LineCrossingRule(_RuleBase):
    type: Literal["line_crossing"]
    line: tuple[Point, Point]
    in_side: Literal["left", "right"] = "left"  # side of A->B that counts as IN
    in_label: str = Field("IN", min_length=1, max_length=16)  # e.g. "L->R"; shown in video, events, dashboard
    out_label: str = Field("OUT", min_length=1, max_length=16)  # e.g. "R->L"
    band_px: float = Field(6.0, ge=0)
    cooldown_s: float = Field(1.5, ge=0)


class LoiteringRule(_PolygonRule):
    type: Literal["loitering"]
    threshold_s: float = Field(30.0, gt=0)
    gap_grace_s: float = Field(2.0, ge=0)


Rule = Annotated[
    Union[ZoneIntrusionRule, LineCrossingRule, LoiteringRule],
    Field(discriminator="type"),
]


class CameraConfig(BaseModel):
    camera_id: str = Field(pattern=r"^[A-Za-z0-9_\-]+$")
    source: str  # rtsp://... or a file path
    loop: bool = False  # file sources only
    timezone: str = "Asia/Kolkata"
    priority: int = Field(2, ge=1, le=5)  # 1 = highest, never paused
    analysis_fps: float = Field(10.0, gt=0, le=30)
    classes: list[str] = sorted(COCO_CLASSES)
    min_box_height_px: float = 24.0
    rules: list[Rule] = []

    @field_validator("rules")
    @classmethod
    def _unique_rule_ids(cls, v: list) -> list:
        ids = [r.id for r in v]
        if len(ids) != len(set(ids)):
            raise ValueError("rule ids must be unique per camera")
        return v


class EngineSettings(BaseModel):
    data_dir: str = "/data"
    db_path: str = "/data/events.db"
    model_path: str = "models/yolo11n.onnx"
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    max_batch: int = Field(4, ge=1, le=32)
    batch_deadline_ms: int = Field(25, ge=1)
    heartbeat_timeout_s: float = 5.0
    media_retention_days: int = 7


class EngineConfig(BaseModel):
    engine: EngineSettings = EngineSettings()
    cameras: list[CameraConfig] = []

    @field_validator("cameras")
    @classmethod
    def _unique_camera_ids(cls, v: list[CameraConfig]) -> list[CameraConfig]:
        ids = [c.camera_id for c in v]
        if len(ids) != len(set(ids)):
            raise ValueError("camera_id values must be unique")
        return v
