"""Live reader (latest frame wins) with a fake PyAV: no network, no codec."""

import sys
import time
import types

import numpy as np
import pytest

from sentinel.ingest import source as src


class FakeFrame:
    def __init__(self, t):
        self.time = t

    def to_ndarray(self, format):
        return np.zeros((4, 4, 3), np.uint8)


class FakeContainer:
    """Emits frames in real time at `fps`; can fail or freeze after some frames."""

    def __init__(self, n, fps=25, fail_after=None, freeze_after=None):
        self.n, self.fps, self.fail_after, self.freeze_after = n, fps, fail_after, freeze_after
        stream = types.SimpleNamespace(average_rate=fps, thread_type=None,
                                       codec_context=types.SimpleNamespace(width=4, height=4))
        self.streams = types.SimpleNamespace(video=[stream])
        self.start = None
        self.closed = False

    def decode(self, stream):
        self.start = time.monotonic()
        for i in range(self.n):
            time.sleep(max(0.0, self.start + (i + 1) / self.fps - time.monotonic()))
            if self.fail_after is not None and i == self.fail_after:
                raise ConnectionError("connection reset by peer")
            if self.freeze_after is not None and i == self.freeze_after:
                time.sleep(2.0)  # camera stops sending
            yield FakeFrame(i / self.fps)

    def close(self):
        self.closed = True


@pytest.fixture()
def fake_av(monkeypatch):
    holder = {}

    def install(container):
        holder["c"] = container
        monkeypatch.setitem(sys.modules, "av", types.SimpleNamespace(open=lambda *a, **k: container))
        return container

    return install


def test_slow_consumer_gets_fresh_frames_not_a_backlog(fake_av):
    c = fake_av(FakeContainer(n=75, fps=25))  # 3 s of video
    s = src.FrameSource("rtsp://cam/1", analysis_fps=10, realtime=True)
    latencies = []
    for fr in s.frames():
        produced_at = c.start + fr.media_ts + 1 / 25
        latencies.append(time.monotonic() - produced_at)
        time.sleep(0.2)  # analysis is slower (5 FPS) than requested (10 FPS)
    assert len(latencies) >= 10
    assert max(latencies) < 0.35, latencies  # bounded: never more than ~one analysis step behind
    assert s.dropped > 0
    assert c.closed


def test_stream_error_reaches_the_worker(fake_av):
    fake_av(FakeContainer(n=50, fail_after=5))
    s = src.FrameSource("rtsp://cam/1", analysis_fps=25, realtime=True)
    with pytest.raises(ConnectionError):
        for _ in s.frames():
            pass


def test_frozen_stream_times_out(fake_av, monkeypatch):
    monkeypatch.setattr(src, "READ_TIMEOUT_S", 0.3)
    fake_av(FakeContainer(n=50, freeze_after=3))
    s = src.FrameSource("rtsp://cam/1", analysis_fps=25, realtime=True)
    t0 = time.monotonic()
    with pytest.raises(TimeoutError):
        for _ in s.frames():
            pass
    assert time.monotonic() - t0 < 3.0


def test_clean_end_of_stream_returns(fake_av):
    fake_av(FakeContainer(n=10, fps=50))
    s = src.FrameSource("rtsp://cam/1", analysis_fps=100, realtime=True)
    assert len(list(s.frames())) >= 5
