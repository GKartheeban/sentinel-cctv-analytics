"""Snapshot writer: one annotated JPEG per event.

Path layout: <media_dir>/<camera>/<yyyy-mm-dd UTC>/<event_id>.jpg
The frame is copied before drawing, so the live frame is never modified.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from sentinel.types import Event, Track
from sentinel.viz import draw_header, draw_rules, draw_tracks

JPEG_QUALITY = 85


def snapshot_path(media_dir: str | Path, event: Event) -> Path:
    day = datetime.fromtimestamp(event.timestamp, timezone.utc).strftime("%Y-%m-%d")
    return Path(media_dir) / event.camera_id / day / f"{event.event_id}.jpg"


def save_snapshot(
    image: np.ndarray, event: Event, tracks: list[Track], cam_cfg, line_counts: dict, media_dir: str | Path
) -> str:
    img = image.copy()
    draw_rules(img, cam_cfg, line_counts)
    label = event.event_type if event.event_type != "line_crossing" else event.extra.get(
        "label", event.extra.get("direction", "line"))
    draw_tracks(img, tracks, {event.track_id: label})
    ts = datetime.fromtimestamp(event.timestamp, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    draw_header(img, f"{event.camera_id}  {event.event_type}  {event.zone_or_line}  track #{event.track_id}  {ts}")
    path = snapshot_path(media_dir, event)
    path.parent.mkdir(parents=True, exist_ok=True)
    ok = cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise OSError(f"could not write snapshot {path}")
    return str(path)
