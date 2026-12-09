"""Frame source: video file or RTSP via PyAV.

demux -> packets -> decode -> YUV frame -> BGR ndarray. Every packet is decoded
(H.264 P/B-frames depend on earlier ones); the governor drops frames *after*
decode, before the costly colour conversion, to hit `analysis_fps`.

Raises on stream loss or timeout; the camera worker catches that and
reconnects with backoff.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np

from sentinel.types import FrameTime

RTSP_OPTIONS = {"rtsp_transport": "tcp", "stimeout": "5000000", "timeout": "5000000"}
OPEN_TIMEOUT_S, READ_TIMEOUT_S = 10.0, 5.0


@dataclass(slots=True)
class Frame:
    seq: int
    image: np.ndarray  # (H, W, 3) uint8 BGR
    t: FrameTime
    media_ts: float  # seconds since stream start, from the video's own timestamps


class FrameSource:
    def __init__(self, source: str, analysis_fps: float, realtime: bool = True):
        """realtime=True paces file playback at native speed, like a camera.
        Use realtime=False for offline processing (demo, benchmarks)."""
        self.source = source
        self.analysis_fps = analysis_fps
        self.realtime = realtime
        self.is_stream = "://" in source
        self.native_fps: float | None = None
        self.size: tuple[int, int] | None = None  # (width, height)

    def frames(self) -> Iterator[Frame]:
        import av

        options = RTSP_OPTIONS if self.source.startswith("rtsp") else None
        container = av.open(self.source, options=options, timeout=(OPEN_TIMEOUT_S, READ_TIMEOUT_S))
        try:
            stream = container.streams.video[0]
            stream.thread_type = "AUTO"
            self.native_fps = float(stream.average_rate) if stream.average_rate else None
            self.size = (stream.codec_context.width, stream.codec_context.height)

            interval = 1.0 / self.analysis_fps
            next_keep = 0.0
            seq = 0
            decoded = 0
            wall_start = time.monotonic()

            for frame in container.decode(stream):
                decoded += 1
                media_ts = float(frame.time) if frame.time is not None else decoded / (self.native_fps or 25.0)
                if media_ts + 1e-6 < next_keep:
                    continue  # governor: decoded but not analysed
                next_keep = max(next_keep + interval, media_ts + interval / 2)

                if self.realtime and not self.is_stream:
                    delay = wall_start + media_ts - time.monotonic()
                    if delay > 0:
                        time.sleep(delay)

                image = frame.to_ndarray(format="bgr24")
                seq += 1
                yield Frame(seq, image, FrameTime(capture_ts=time.time(), mono_ts=time.monotonic()), media_ts)
        finally:
            container.close()
