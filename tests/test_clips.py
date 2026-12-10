import json
import shutil
import subprocess
import threading

import numpy as np
import pytest

from sentinel.events.clips import ClipRecorder, encode_mp4
from sentinel.rules.base import new_event_id
from sentinel.types import Event

IMG = np.zeros((120, 160, 3), np.uint8)


def ev(ts=1000.0):
    return Event(new_event_id(ts), "cam1", "zone_intrusion", 1, "person", ts, "yard", 0.9, (0, 0, 1, 1))


class Collect:
    def __init__(self):
        self.done, self.encoded = [], []

    def on_done(self, eid, status, path):
        self.done.append((eid, status, path))

    def encoder(self, frames, path):
        self.encoded.append(len(frames))


def test_ring_keeps_only_the_last_pre_seconds():
    c = Collect()
    rec = ClipRecorder("/tmp/x", c.on_done, encoder=c.encoder, pre_s=5)
    for i in range(200):  # 20 s at 10 FPS
        rec.add_frame(IMG, i * 0.1)
    assert 50 <= len(rec.ring) <= 51
    assert rec.ring[0][0] >= 19.9 - 5 - 1e-9


def test_clip_has_pre_and_post_frames_and_reports_ready(tmp_path):
    c = Collect()
    rec = ClipRecorder(tmp_path, c.on_done, encoder=c.encoder, pre_s=5, post_s=5)
    for i in range(100):  # 10 s of history
        rec.add_frame(IMG, i * 0.1)
    e = ev()
    path = rec.start(e, 9.9)
    for i in range(100, 160):  # 6 more seconds
        rec.add_frame(IMG, i * 0.1)
    rec.close()
    assert c.encoded == [51 + 50]  # 5 s before (incl. the trigger frame) + 5 s after
    assert c.done == [(e.event_id, "ready", path)]
    assert path.endswith(f"{e.event_id}.mp4")


def test_burst_of_clips_beyond_limit_is_skipped(tmp_path):
    c = Collect()
    gate = threading.Event()

    def slow_encoder(frames, path):
        gate.wait(5)

    rec = ClipRecorder(tmp_path, c.on_done, encoder=slow_encoder, pre_s=1, post_s=0.2, max_pending=2)
    events = [ev(1000 + k) for k in range(4)]
    for k, e in enumerate(events):
        rec.add_frame(IMG, k * 1.0)
        rec.start(e, k * 1.0)
        rec.add_frame(IMG, k * 1.0 + 0.5)  # finishes this clip
    gate.set()
    rec.close()
    statuses = sorted(s for _, s, _ in c.done)
    assert statuses.count("skipped") == 2 and statuses.count("ready") == 2


def test_flush_saves_partial_clip_when_stream_drops(tmp_path):
    c = Collect()
    rec = ClipRecorder(tmp_path, c.on_done, encoder=c.encoder, pre_s=5, post_s=5)
    for i in range(30):
        rec.add_frame(IMG, i * 0.1)
    rec.start(ev(), 2.9)
    rec.add_frame(IMG, 3.0)
    rec.flush()  # stream lost after 0.1 s of the 5 s post window
    rec.close()
    assert c.encoded == [31] and c.done[0][1] == "ready"


def test_encoder_failure_reports_failed(tmp_path):
    c = Collect()

    def broken(frames, path):
        raise RuntimeError("ffmpeg exploded")

    rec = ClipRecorder(tmp_path, c.on_done, encoder=broken, pre_s=1, post_s=0)
    rec.add_frame(IMG, 0.0)
    rec.start(ev(), 0.0)
    rec.add_frame(IMG, 0.1)
    rec.close()
    assert c.done[0][1:] == ("failed", None)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")
def test_real_ffmpeg_encode_produces_10s_h264(tmp_path):
    import cv2

    frames = []
    for i in range(81):  # 10 s at 8 FPS
        img = np.full((577, 769, 3), (i * 3) % 255, np.uint8)  # odd size on purpose
        frames.append((i * 0.125, cv2.imencode(".jpg", img)[1].tobytes()))
    out = tmp_path / "clip.mp4"
    encode_mp4(frames, out)
    assert out.exists() and out.stat().st_size > 0
    assert not (tmp_path / "clip.part.mp4").exists()
    if shutil.which("ffprobe"):
        info = json.loads(subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
             "stream=codec_name,width,height:format=duration", "-of", "json", str(out)],
            capture_output=True, text=True, check=True).stdout)
        st = info["streams"][0]
        assert st["codec_name"] == "h264" and st["width"] % 2 == 0 and st["height"] % 2 == 0
        assert 9.5 <= float(info["format"]["duration"]) <= 10.6
