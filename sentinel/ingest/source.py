"""Frame source: video file or RTSP via PyAV.

demux -> packets -> decode -> YUV frame -> BGR ndarray. Every packet is decoded
(H.264 P/B-frames depend on earlier ones); the governor drops frames *after*
decode, before the costly colour conversion, to hit `analysis_fps`.

Two modes:
  * live streams (RTSP, realtime=True): a reader thread decodes continuously and
    keeps only the newest frame, so a slow model never builds a backlog;
  * files: frames are read in order (optionally paced to native speed).

Raises on stream loss or timeout; the camera worker catches that and
reconnects with backoff.
"""

from __future__ import annotations

import threading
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
        if self.is_stream and self.realtime:
            yield from self._frames_live()
        else:
            yield from self._frames_sequential()

    def _open(self):
        import av

        options = RTSP_OPTIONS if self.source.startswith("rtsp") else None
        return av.open(self.source, options=options, timeout=(OPEN_TIMEOUT_S, READ_TIMEOUT_S))

    # ---- live streams: latest frame wins -------------------------------------------
    def _frames_live(self) -> Iterator[Frame]:
        """A reader thread decodes every packet and keeps ONLY the newest frame.

        The analysis loop takes the freshest frame at up to analysis_fps. If analysis
        is slower than the camera, older frames are overwritten (counted in
        `dropped`), so latency stays bounded instead of a backlog growing forever.
        No new frame for READ_TIMEOUT_S -> TimeoutError (frozen-stream watchdog).
        """
        container = self._open()
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        self.native_fps = float(stream.average_rate) if stream.average_rate else None
        self.size = (stream.codec_context.width, stream.codec_context.height)

        cond = threading.Condition()
        state = {"frame": None, "version": 0, "error": None, "done": False}
        stop = threading.Event()
        self.dropped = 0

        def reader():
            try:
                for f in container.decode(stream):
                    if stop.is_set():
                        return
                    with cond:
                        if state["frame"] is not None:
                            self.dropped += 1  # an unanalysed frame is being replaced
                        state["frame"] = f
                        state["version"] += 1
                        cond.notify()
                with cond:
                    state["done"] = True
                    cond.notify()
            except Exception as exc:  # stream error: hand it to the consumer
                with cond:
                    state["error"] = exc
                    cond.notify()

        t = threading.Thread(target=reader, name=f"reader:{self.source}", daemon=True)
        t.start()
        interval = 1.0 / self.analysis_fps
        next_due = time.monotonic()
        seen = 0
        seq = 0
        try:
            while True:
                wait = next_due - time.monotonic()
                if wait > 0:
                    time.sleep(wait)  # pace to analysis_fps
                with cond:
                    deadline = time.monotonic() + READ_TIMEOUT_S
                    while state["version"] == seen and state["error"] is None and not state["done"]:
                        left = deadline - time.monotonic()
                        if left <= 0:
                            raise TimeoutError(f"no new frame for {READ_TIMEOUT_S:.0f}s")
                        cond.wait(left)
                    if state["error"] is not None:
                        raise state["error"]
                    if state["version"] == seen and state["done"]:
                        return  # stream ended cleanly
                    f, seen = state["frame"], state["version"]
                    state["frame"] = None
                next_due = max(next_due + interval, time.monotonic())
                media_ts = float(f.time) if f.time is not None else seen / (self.native_fps or 25.0)
                image = f.to_ndarray(format="bgr24")
                seq += 1
                yield Frame(seq, image, FrameTime(capture_ts=time.time(), mono_ts=time.monotonic()), media_ts)
        finally:
            # Let the reader leave PyAV's native code before closing the container:
            # it exits on its next frame or at the 5 s read timeout at the latest.
            stop.set()
            t.join(timeout=READ_TIMEOUT_S + 1.0)
            if not t.is_alive():
                try:
                    container.close()
                except Exception:
                    pass

    # ---- files: sequential, every frame considered ------------------------------
    def _frames_sequential(self) -> Iterator[Frame]:
        container = self._open()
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
                if media_ts + 1.0 < next_keep - interval:
                    next_keep = media_ts  # timestamps jumped backwards (source restarted): resync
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
