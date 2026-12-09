"""Frame source: file or RTSP via PyAV, with timeouts and reconnect.

demux -> packets -> decode -> YUV frame -> BGR ndarray. Every packet is decoded
(H.264 P/B-frames depend on earlier ones); the governor drops frames after decode.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np

from sentinel.types import FrameTime

RTSP_OPTIONS = {"rtsp_transport": "tcp", "timeout": "5000000"}  # 5 s, in microseconds


@dataclass(slots=True)
class Frame:
    seq: int
    image: np.ndarray  # (H, W, 3) uint8 BGR
    t: FrameTime


class FrameSource:
    def __init__(self, source: str, analysis_fps: float, loop: bool = False):
        self.source = source
        self.analysis_fps = analysis_fps
        self.loop = loop

    def frames(self) -> Iterator[Frame]:
        """Yield frames at analysis_fps. Raises on stream loss; the caller reconnects.

        TODO(day 1):
          container = av.open(source, options=RTSP_OPTIONS if rtsp else {})
          for packet in container.demux(video_stream):
              for frame in packet.decode():
                  if governor says skip: continue
                  img = frame.to_ndarray(format="bgr24")
                  yield Frame(seq, img, FrameTime(time.time(), time.monotonic()))
        """
        raise NotImplementedError
