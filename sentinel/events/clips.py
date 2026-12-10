"""Clip recorder: 5 s before + 5 s after an intrusion, encoded to H.264 MP4.

    every analysed frame --annotate + JPEG--> pre-event ring (last PRE_S seconds)
    intrusion fires      --> job = copy of the ring; keep adding frames for POST_S
    POST_S later         --> background thread: FFmpeg turns the JPEGs into an MP4
                         --> on_done(event_id, "ready" | "failed" | "skipped", path)

Memory stays fixed: the ring is trimmed by time, frames are stored as JPEG
(about 40 KB at 768x576, so roughly 1.6 MB per camera at 8 FPS), and at most
MAX_PENDING encodes can wait at once. A burst of alerts beyond that marks the
extra clips "skipped" instead of piling up work. The event itself was already
stored before any of this, so a clip problem never loses an alert.
"""

from __future__ import annotations

import logging
import subprocess
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np

from sentinel.types import Event

log = logging.getLogger(__name__)

PRE_S = 5.0
POST_S = 5.0
MAX_PENDING = 2
JPEG_QUALITY = 80
ENCODE_TIMEOUT_S = 60.0

Frames = list[tuple[float, bytes]]  # (mono_ts, jpeg bytes)


def clip_path(media_dir: str | Path, event: Event) -> Path:
    day = datetime.fromtimestamp(event.timestamp, timezone.utc).strftime("%Y-%m-%d")
    return Path(media_dir) / event.camera_id / day / f"{event.event_id}.mp4"


def encode_mp4(frames: Frames, path: str | Path, timeout: float = ENCODE_TIMEOUT_S) -> None:
    """JPEG frames -> H.264 MP4 via FFmpeg. Frame rate is measured from the timestamps,
    so a clip recorded at a varying analysis rate still plays at real speed."""
    if len(frames) < 2:
        raise ValueError("need at least 2 frames for a clip")
    span = frames[-1][0] - frames[0][0]
    fps = (len(frames) - 1) / span if span > 0 else 8.0
    fps = min(30.0, max(1.0, fps))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".part.mp4")
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", f"{fps:.3f}", "-i", "-",
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",  # H.264 4:2:0 needs even sizes
        "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(tmp),
    ]
    subprocess.run(cmd, input=b"".join(jpg for _, jpg in frames), timeout=timeout,
                   check=True, capture_output=True)
    tmp.replace(path)  # appears complete or not at all


@dataclass
class _Job:
    event_id: str
    path: Path
    end_mono: float
    frames: Frames = field(default_factory=list)


class ClipRecorder:
    def __init__(
        self,
        media_dir: str | Path,
        on_done: Callable[[str, str, str | None], None],
        encoder: Callable[[Frames, Path], None] = encode_mp4,
        pre_s: float = PRE_S,
        post_s: float = POST_S,
        max_pending: int = MAX_PENDING,
    ):
        self.media_dir = Path(media_dir)
        self.on_done = on_done
        self.encoder = encoder
        self.pre_s, self.post_s, self.max_pending = pre_s, post_s, max_pending
        self.ring: deque[tuple[float, bytes]] = deque()
        self.jobs: list[_Job] = []
        self._pending = 0
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="clip-encode")

    # ---- called from the camera loop -------------------------------------------
    def add_frame(self, annotated: np.ndarray, mono_ts: float) -> None:
        ok, buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if ok:
            self.add_jpeg(buf.tobytes(), mono_ts)

    def add_jpeg(self, jpeg: bytes, mono_ts: float) -> None:
        """Same as add_frame, for a frame the caller already encoded (shared with the live view)."""
        item = (mono_ts, jpeg)
        self.ring.append(item)
        while self.ring and self.ring[0][0] < mono_ts - self.pre_s:
            self.ring.popleft()
        for job in self.jobs:
            job.frames.append(item)
        for job in [j for j in self.jobs if mono_ts >= j.end_mono]:
            self._finish(job)

    def start(self, event: Event, mono_ts: float) -> str:
        """Begin a clip for this event. Returns the path the clip will have."""
        path = clip_path(self.media_dir, event)
        self.jobs.append(_Job(event.event_id, path, mono_ts + self.post_s, list(self.ring)))
        return str(path)

    def flush(self) -> None:
        """Stream lost: encode what each open clip has so far rather than lose it."""
        for job in list(self.jobs):
            self._finish(job)

    def close(self) -> None:
        self.flush()
        self._pool.shutdown(wait=True)

    @property
    def ring_bytes(self) -> int:
        return sum(len(b) for _, b in self.ring)

    # ---- internals ---------------------------------------------------------------
    def _finish(self, job: _Job) -> None:
        self.jobs.remove(job)
        with self._lock:
            if self._pending >= self.max_pending:
                log.warning("clip %s skipped: %d encodes already waiting", job.event_id, self._pending)
                skip = True
            else:
                self._pending += 1
                skip = False
        if skip:
            self.on_done(job.event_id, "skipped", None)
            return
        self._pool.submit(self._encode, job)

    def _encode(self, job: _Job) -> None:
        try:
            self.encoder(job.frames, job.path)
            self.on_done(job.event_id, "ready", str(job.path))
        except Exception as exc:
            log.error("clip %s failed: %s", job.event_id, exc)
            self.on_done(job.event_id, "failed", None)
        finally:
            with self._lock:
                self._pending -= 1
