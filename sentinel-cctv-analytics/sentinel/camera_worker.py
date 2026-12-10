"""Live camera worker: pull the stream, analyse it, store events, heal the connection.

One process per camera, started and watched by the Orchestrator.

    MediaMTX --RTSP/TCP--> FrameSource --> YOLO11n --> ByteTrack --> rules
                                                                      |
                                       events.db + snapshot JPEG <----+

Stream healing (this file) vs process healing (Orchestrator):
  * The stream drops, freezes or the server restarts -> PyAV raises within
    5 s (read timeout) -> state RECONNECTING -> wait 1, 2, 4 ... 30 s (+/-20%
    jitter) -> reopen. The process never dies for a stream problem.
  * The process itself crashes or hangs -> the Orchestrator restarts it.

Heartbeat with a progress check: a background thread writes the heartbeat
every second, but ONLY while the main loop has made progress within
STALL_LIMIT_S. Every blocking call in the loop is bounded (open 10 s, read
5 s, backoff sleeps in 0.5 s steps), so a loop that stops making progress
for 20 s is truly stuck; the thread then goes silent and the Orchestrator
kills and restarts the process about 5 s later.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path

from sentinel.config.models import CameraConfig
from sentinel.orchestrator.backoff import Backoff

log = logging.getLogger(__name__)

STALL_LIMIT_S = 20.0
TRACK_RESET_GAP_S = 10.0  # stream gap longer than this -> fresh tracker
STATUS_EVERY_S = 1.0


class CameraStatus:
    """Per-camera live state, written atomically to <data_dir>/status/<camera>.json for the API."""

    def __init__(self, camera_id: str, data_dir: str):
        self.path = Path(data_dir) / "status" / f"{camera_id}.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data = {
            "camera_id": camera_id, "state": "STARTING", "fps": 0.0, "last_frame_time": None,
            "frames": 0, "events": 0, "reconnects": 0, "last_error": None,
            "next_retry_in_s": None, "spooled_events": 0, "detector_device": None,
            "clips_ready": 0, "clips_failed": 0, "clips_skipped": 0,
        }
        self._last_write = 0.0

    def update(self, force: bool = False, **kw) -> None:
        self.data.update(kw)
        now = time.monotonic()
        if force or now - self._last_write >= STATUS_EVERY_S:
            self.data["updated_at"] = time.time()
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data))
            os.replace(tmp, self.path)
            self._last_write = now


class CameraRunner:
    """The worker's main loop. Factories are injected so tests can run it without video or a model."""

    def __init__(
        self,
        cam: CameraConfig,
        data_dir: str,
        db_path: str,
        source_factory: Callable,
        detector,
        tracker_factory: Callable,
        backoff: Backoff | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        from sentinel.events.sink import EventSink
        from sentinel.pipeline import CameraPipeline

        self.cam = cam
        self.media_dir = Path(data_dir) / "media"
        self.source_factory = source_factory
        self.detector = detector
        self.tracker_factory = tracker_factory
        self.pipeline = CameraPipeline(cam, tracker_factory())
        self.sink = EventSink(db_path, str(Path(data_dir) / "spool" / cam.camera_id))
        self.status = CameraStatus(cam.camera_id, data_dir)
        # Intrusion rules that want a clip; only cameras with one pay for annotating + JPEG-encoding frames.
        self.clip_rules = {r.id for r in cam.rules if r.type == "zone_intrusion" and getattr(r, "save_clip", False)}
        self.clips = None
        if self.clip_rules:
            from sentinel.events.clips import ClipRecorder

            self.clips = ClipRecorder(self.media_dir, on_done=self._clip_done)
        self.backoff = backoff or Backoff(base=1.0, cap=30.0, jitter=0.2)
        self.sleep = sleep
        self.last_progress = time.monotonic()
        self.last_frame_mono: float | None = None
        self._fps_ema = 0.0
        self.live_path = Path(data_dir) / "live" / f"{cam.camera_id}.jpg"
        self.live_path.parent.mkdir(parents=True, exist_ok=True)
        self._alerting: dict[int, tuple[str, float]] = {}  # track -> (label, until mono) for highlight
        self._last_frame_wall: float | None = None
        self.status.update(force=True, detector_device=getattr(detector, "device", None))

    # ---- heartbeat ---------------------------------------------------------
    def progress(self) -> None:
        self.last_progress = time.monotonic()

    def start_heartbeat(self, heartbeat) -> None:
        def beat():
            while True:
                if time.monotonic() - self.last_progress < STALL_LIMIT_S:
                    heartbeat.value = time.monotonic()
                time.sleep(1.0)

        threading.Thread(target=beat, name="heartbeat", daemon=True).start()

    # ---- main loop -----------------------------------------------------------
    def run(self, max_attempts: int | None = None) -> None:
        """Connect, analyse, reconnect forever. max_attempts is for tests only."""
        attempts = 0
        while max_attempts is None or attempts < max_attempts:
            attempts += 1
            self.progress()
            self.status.update(force=True, state="CONNECTING", next_retry_in_s=None)
            log.info("connecting to %s", self.cam.source)
            try:
                try:
                    ended = self._consume(self.source_factory())
                finally:
                    if self.clips:
                        self.clips.flush()  # stream ended or broke: keep the partial clips
                if ended and not self.cam.source.startswith(("rtsp://", "rtsps://", "http")):
                    if not self.cam.loop:
                        self.status.update(force=True, state="FINISHED")
                        log.info("file source finished")
                        self._idle_forever(max_attempts)
                        return
                    log.info("file source ended; looping")
                    continue
                raise ConnectionError("stream ended")
            except Exception as exc:  # any stream problem: heal by reconnecting
                delay = self.backoff.next_delay()
                n = self.status.data["reconnects"] + 1
                log.warning("stream problem (%s: %s); reconnect #%d in %.1fs",
                            type(exc).__name__, exc, n, delay)
                self.status.update(force=True, state="RECONNECTING", reconnects=n,
                                   last_error=f"{type(exc).__name__}: {exc}"[:300],
                                   next_retry_in_s=round(delay, 1))
                self._sleep_with_progress(delay)

    def _consume(self, source) -> bool:
        """Process frames until the source ends. Returns True on a clean end."""
        first = True
        for frame in source.frames():
            self.progress()
            if first:
                first = False
                self.backoff.reset()
                gap = None if self.last_frame_mono is None else frame.t.mono_ts - self.last_frame_mono
                if gap is not None and gap > TRACK_RESET_GAP_S:
                    log.info("stream gap %.1fs > %.0fs: resetting tracker", gap, TRACK_RESET_GAP_S)
                    self.pipeline.reset_tracking(self.tracker_factory())
                self.status.update(force=True, state="RUNNING", last_error=None)
                log.info("stream up: %s", self.cam.source)
            self._process(frame)
        return True

    def _process(self, frame) -> None:
        det = self.detector.detect_batch([frame.image])[0]
        tracks, events = self.pipeline.process(det, frame.t)
        self.last_frame_mono = frame.t.mono_ts

        # One annotated JPEG per frame feeds both the live view and the clip recorder.
        jpeg = self._annotated_jpeg(frame.image, tracks, events, frame.t.mono_ts)
        if jpeg is not None:
            self._publish_live(jpeg)
        if self.clips is not None and jpeg is not None:
            self.clips.add_jpeg(jpeg, frame.t.mono_ts)
            for e in events:
                if e.event_type == "zone_intrusion" and e.zone_or_line in self.clip_rules:
                    e.clip_path = self.clips.start(e, frame.t.mono_ts)  # stored as clip_status=pending

        for e in events:
            self._store(e, frame.image, tracks)

        now = time.monotonic()
        if self._last_frame_wall is not None:
            inst = 1.0 / max(now - self._last_frame_wall, 1e-6)
            self._fps_ema = inst if self._fps_ema == 0 else 0.1 * inst + 0.9 * self._fps_ema
        self._last_frame_wall = now
        self.status.update(
            fps=round(self._fps_ema, 2), last_frame_time=frame.t.capture_ts,
            frames=self.status.data["frames"] + 1, spooled_events=self.sink.spooled,
        )

    def _store(self, event, image, tracks) -> None:
        from sentinel.events.snapshots import save_snapshot

        try:
            event.snapshot_path = save_snapshot(image, event, tracks, self.cam,
                                                self.pipeline.line_counts(), self.media_dir)
        except Exception:
            log.exception("snapshot failed for %s; storing event without it", event.event_id)
        self.sink.write(event)  # never raises: falls back to the spool
        self.status.update(events=self.status.data["events"] + 1)
        extra = ", ".join(f"{k}={v}" for k, v in event.extra.items())
        log.info("EVENT %s %s track #%d (%s) %s", event.event_type, event.zone_or_line,
                 event.track_id, event.object_class, extra)

    def _annotated_jpeg(self, image, tracks, events, mono_ts) -> bytes | None:
        """Draw zones, lines, boxes and recent alerts (held for 2 s), then JPEG-encode once."""
        import cv2

        from sentinel.viz import draw_header, draw_rules, draw_tracks, event_alert_map

        for tid, label in event_alert_map(events).items():
            self._alerting[tid] = (label, mono_ts + 2.0)
        self._alerting = {k: v for k, v in self._alerting.items() if v[1] >= mono_ts}
        img = image.copy()
        draw_rules(img, self.cam, self.pipeline.line_counts())
        draw_tracks(img, tracks, {k: v[0] for k, v in self._alerting.items()})
        draw_header(img, f"{self.cam.camera_id}  {time.strftime('%Y-%m-%d %H:%M:%S')}  "
                         f"tracks={len(tracks)}  fps={self._fps_ema:.1f}  events={self.status.data['events']}")
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return buf.tobytes() if ok else None

    def _publish_live(self, jpeg: bytes) -> None:
        """Newest annotated frame for the dashboard; atomic replace so readers never see half a file."""
        try:
            tmp = self.live_path.with_suffix(".tmp")
            tmp.write_bytes(jpeg)
            os.replace(tmp, self.live_path)
        except OSError:
            log.debug("live frame not written", exc_info=True)

    def _clip_done(self, event_id: str, status: str, path: str | None) -> None:
        """Runs on the encoder thread when a clip is ready, failed or skipped."""
        self.sink.update_clip(event_id, status, path)
        key = f"clips_{status}"
        if key in self.status.data:
            self.status.update(force=True, **{key: self.status.data[key] + 1})
        log.info("CLIP %s %s %s", status, event_id, path or "")

    def _sleep_with_progress(self, seconds: float) -> None:
        end = time.monotonic() + seconds
        while (left := end - time.monotonic()) > 0:
            self.progress()
            self.sleep(min(0.5, left))

    def _idle_forever(self, max_attempts) -> None:
        while max_attempts is None:
            self.progress()
            time.sleep(1.0)


def run_camera(camera: dict, settings: dict, heartbeat) -> None:
    """Process entry point used by the Orchestrator."""
    logging.basicConfig(
        level=logging.INFO,
        format=f"%(asctime)s %(levelname)-7s camera:{camera['camera_id']:<8} %(name)s: %(message)s",
    )
    from sentinel.inference.onnx_detector import OnnxDetector
    from sentinel.ingest.source import FrameSource
    from sentinel.tracking.tracker import Tracker

    cam = CameraConfig.model_validate(camera)
    heartbeat.value = time.monotonic()
    detector = OnnxDetector(settings["model_path"], intra_op_threads=settings.get("threads_per_camera"))
    runner = CameraRunner(
        cam,
        data_dir=settings["data_dir"],
        db_path=settings["db_path"],
        source_factory=lambda: FrameSource(cam.source, cam.analysis_fps, realtime=True),
        detector=detector,
        tracker_factory=lambda: Tracker(frame_rate=cam.analysis_fps),
    )
    runner.start_heartbeat(heartbeat)
    runner.run()
