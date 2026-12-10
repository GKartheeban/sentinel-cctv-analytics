"""Draw zones, lines, tracks and recent alerts on a frame (demo + dashboard)."""

from __future__ import annotations

import cv2
import numpy as np

from sentinel.types import Event, Track

# BGR colours
ZONE_COLOR = (60, 60, 230)  # red: intrusion zones
LOITER_COLOR = (0, 200, 255)  # amber: loiter zones
LINE_COLOR = (255, 160, 0)  # blue: counting lines
ALERT_COLOR = (0, 0, 255)
CLASS_COLORS = {
    "person": (80, 220, 80),
    "car": (230, 180, 60),
    "truck": (200, 120, 40),
    "bus": (180, 90, 200),
    "bicycle": (60, 200, 200),
    "motorcycle": (90, 160, 250),
}
FONT = cv2.FONT_HERSHEY_SIMPLEX


def _label(img, text, org, color, scale=0.5):
    (w, h), _ = cv2.getTextSize(text, FONT, scale, 1)
    x, y = int(org[0]), int(org[1])
    cv2.rectangle(img, (x, y - h - 6), (x + w + 6, y), color, -1)
    cv2.putText(img, text, (x + 3, y - 4), FONT, scale, (255, 255, 255), 1, cv2.LINE_AA)


def draw_rules(img: np.ndarray, cam_cfg, line_counts: dict) -> None:
    overlay = img.copy()
    for r in cam_cfg.rules:
        if r.type in ("zone_intrusion", "loitering"):
            color = ZONE_COLOR if r.type == "zone_intrusion" else LOITER_COLOR
            pts = np.array(r.polygon, dtype=np.int32)
            cv2.fillPoly(overlay, [pts], color)
            cv2.polylines(img, [pts], True, color, 2, cv2.LINE_AA)
            _label(img, f"{r.id} ({r.type})", pts[0], color)
        elif r.type == "line_crossing":
            (ax, ay), (bx, by) = r.line
            cv2.line(img, (int(ax), int(ay)), (int(bx), int(by)), LINE_COLOR, 3, cv2.LINE_AA)
            c = line_counts.get(r.id, {"in": 0, "out": 0})
            _label(img, f"{r.id}  {r.in_label} {c['in']}  {r.out_label} {c['out']}", (ax, ay - 4), LINE_COLOR, 0.55)
    cv2.addWeighted(overlay, 0.18, img, 0.82, 0, dst=img)


def draw_tracks(img: np.ndarray, tracks: list[Track], alerting: dict[int, str]) -> None:
    for tr in tracks:
        x1, y1, x2, y2 = (int(v) for v in tr.bbox)
        alert = alerting.get(tr.track_id)
        color = ALERT_COLOR if alert else CLASS_COLORS.get(tr.object_class, (200, 200, 200))
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 3 if alert else 2)
        cv2.circle(img, (int(tr.foot_point[0]), int(tr.foot_point[1])), 3, color, -1)
        text = f"#{tr.track_id} {tr.object_class} {tr.smoothed_conf:.2f}"
        if alert:
            text += f"  {alert.upper()}"
        _label(img, text, (x1, y1), color, 0.45)


def draw_header(img: np.ndarray, text: str) -> None:
    cv2.rectangle(img, (0, 0), (img.shape[1], 26), (30, 30, 30), -1)
    cv2.putText(img, text, (8, 18), FONT, 0.5, (255, 255, 255), 1, cv2.LINE_AA)


def draw_grid(img: np.ndarray, step: int = 50) -> np.ndarray:
    """Coordinate grid, to help you write zone and line coordinates into the config."""
    out = img.copy()
    h, w = out.shape[:2]
    for x in range(0, w, step):
        cv2.line(out, (x, 0), (x, h), (255, 255, 255) if x % 100 == 0 else (120, 120, 120), 1)
        if x % 100 == 0:
            cv2.putText(out, str(x), (x + 2, 12), FONT, 0.4, (0, 255, 255), 1)
    for y in range(0, h, step):
        cv2.line(out, (0, y), (w, y), (255, 255, 255) if y % 100 == 0 else (120, 120, 120), 1)
        if y % 100 == 0:
            cv2.putText(out, str(y), (2, y - 2), FONT, 0.4, (0, 255, 255), 1)
    return out


def event_alert_map(events: list[Event]) -> dict[int, str]:
    return {e.track_id: e.event_type if e.event_type != "line_crossing"
            else e.extra.get("label", e.extra["direction"]) for e in events}
