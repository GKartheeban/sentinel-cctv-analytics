"""Offline demo: run the full pipeline on a video file and save the results.

    python -m sentinel.demo --video data/clips/vtest.mp4 \
        --config configs/demo_vtest.yaml --camera vtest --out out/

Writes:
    out/annotated.mp4    zones, lines, tracks, alerts drawn on every analysed frame
    out/events.json      every event the rules produced
    out/snapshots/*.jpg  one annotated frame per event

Timing uses the video's own timestamps, so loiter/dwell results are the same
whether processing runs faster or slower than real time.

Helper to design zones:  --grid out/grid.jpg  saves the first frame with a
coordinate grid and exits.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from collections import Counter
from dataclasses import asdict
from pathlib import Path

import cv2

from sentinel.config.loader import load_config
from sentinel.ingest.source import FrameSource
from sentinel.inference.onnx_detector import OnnxDetector
from sentinel.pipeline import CameraPipeline
from sentinel.tracking.tracker import Tracker
from sentinel.types import FrameTime
from sentinel.viz import draw_grid, draw_header, draw_rules, draw_tracks, event_alert_map

ALERT_HOLD_S = 2.0  # keep a track highlighted this long after it fired


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run Sentinel on a video file")
    p.add_argument("--video", required=True)
    p.add_argument("--config", default="configs/cameras.yaml")
    p.add_argument("--camera", required=True, help="camera_id in the config whose rules to apply")
    p.add_argument("--model", default="models/yolo11n.onnx")
    p.add_argument("--out", default="out")
    p.add_argument("--fps", type=float, default=None, help="analysis FPS (default: camera's analysis_fps)")
    p.add_argument("--max-seconds", type=float, default=None, help="stop after this much video")
    p.add_argument("--grid", default=None, help="save first frame with a coordinate grid to this path and exit")
    return p.parse_args()


def save_grid(video: str, path: str) -> None:
    src = FrameSource(video, analysis_fps=1, realtime=False)
    frame = next(src.frames())
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(path, draw_grid(frame.image))
    print(f"saved {path}  ({frame.image.shape[1]}x{frame.image.shape[0]})")


def to_h264(src: Path, dst: Path) -> bool:
    """OpenCV writes mp4v, which browsers and VS Code won't play; re-encode to H.264."""
    if not shutil.which("ffmpeg"):
        return False
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-c:v", "libx264",
           "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(dst)]
    return subprocess.run(cmd).returncode == 0


def main() -> None:
    args = parse_args()
    if args.grid:
        save_grid(args.video, args.grid)
        return

    cfg = load_config(args.config)
    cams = {c.camera_id: c for c in cfg.cameras}
    if args.camera not in cams:
        sys.exit(f"camera {args.camera!r} not in {args.config}; available: {sorted(cams)}")
    cam = cams[args.camera]
    fps = args.fps or cam.analysis_fps
    if not Path(args.model).exists():
        sys.exit(f"model not found: {args.model}  (see README: copy it out of the engine image)")

    out = Path(args.out)
    snaps = out / "snapshots"
    snaps.mkdir(parents=True, exist_ok=True)

    detector = OnnxDetector(args.model)
    pipeline = CameraPipeline(cam, Tracker(frame_rate=fps))
    source = FrameSource(args.video, analysis_fps=fps, realtime=False)

    writer = None
    raw_path = out / "annotated_raw.mp4"
    all_events = []
    alerting: dict[int, tuple[str, float]] = {}
    wall_start = time.time()
    t0 = time.perf_counter()
    last_print = t0
    n = 0

    print(f"running {args.video} with camera {cam.camera_id!r} rules at {fps} FPS on {detector.device}")
    for frame in source.frames():
        if args.max_seconds and frame.media_ts > args.max_seconds:
            break
        # Video time drives the rules: identical results at any processing speed.
        t = FrameTime(capture_ts=wall_start + frame.media_ts, mono_ts=frame.media_ts)
        det = detector.detect_batch([frame.image])[0]
        tracks, events = pipeline.process(det, t)
        n += 1

        for tid, label in event_alert_map(events).items():
            alerting[tid] = (label, frame.media_ts)
        alerting = {k: v for k, v in alerting.items() if frame.media_ts - v[1] <= ALERT_HOLD_S}

        img = frame.image
        draw_rules(img, cam, pipeline.line_counts())
        draw_tracks(img, tracks, {k: v[0] for k, v in alerting.items()})
        draw_header(img, f"{cam.camera_id}  t={frame.media_ts:6.1f}s  tracks={len(tracks)}  events={len(all_events) + len(events)}")

        for e in events:
            e.snapshot_path = str(snaps / f"{e.event_id}.jpg")
            cv2.imwrite(e.snapshot_path, img)
            all_events.append(e)
            extra = ", ".join(f"{k}={v}" for k, v in e.extra.items())
            print(f"  [{frame.media_ts:6.1f}s] {e.event_type:<15} {e.zone_or_line:<16} track #{e.track_id} ({e.object_class}) {extra}")

        if writer is None:
            h, w = img.shape[:2]
            writer = cv2.VideoWriter(str(raw_path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        writer.write(img)

        now = time.perf_counter()
        if now - last_print >= 5:
            print(f"  ... {frame.media_ts:.1f}s of video, {n / (now - t0):.1f} frames/s processed")
            last_print = now

    if writer:
        writer.release()
    elapsed = time.perf_counter() - t0

    final = out / "annotated.mp4"
    if raw_path.exists() and to_h264(raw_path, final):
        raw_path.unlink()
    elif raw_path.exists():
        raw_path.rename(final)

    with open(out / "events.json", "w") as f:
        json.dump([asdict(e) for e in all_events], f, indent=2)

    by_type = Counter(e.event_type for e in all_events)
    print("\n=== summary ===")
    print(f"frames analysed : {n} in {elapsed:.1f}s  ({n / max(elapsed, 1e-9):.1f} FPS on {detector.device})")
    print(f"events          : {len(all_events)}  {dict(by_type)}")
    for line_id, c in pipeline.line_counts().items():
        print(f"line {line_id:<11}: IN {c['in']}  OUT {c['out']}")
    print(f"outputs         : {final}, {out / 'events.json'}, {snaps}/")


if __name__ == "__main__":
    main()
