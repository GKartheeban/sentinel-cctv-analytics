# Sentinel: self-healing CCTV analytics engine

Reads camera streams (RTSP or video files), detects and tracks people and
vehicles, applies per-camera rules from YAML (zone intrusion, line crossing,
loitering), and emits events through a REST API.

> Status: **skeleton**. Supervision, config validation, the rules plugin
> registry and the API's health endpoints work. Ingest, inference, tracking,
> rule logic and events are stubs marked `TODO(day N)`.

## Quick start

```bash
docker compose up --build
```

First build takes a few minutes (it exports YOLO11n to ONNX inside Docker).
Then:

```bash
curl localhost:8000/health        # orchestrator + every child process
curl localhost:8000/cameras       # cameras from configs/cameras.yaml
ffprobe rtsp://localhost:8554/cam1   # the simulated camera stream
```

Without clips, each simulated camera streams a test pattern. To use real
footage, put `cam1.mp4` / `cam2.mp4` in `data/clips/`.

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest -q
```

## Layout

```text
sentinel/
  __main__.py     entry point: starts the Orchestrator
  types.py        Track, Event, FrameTime
  config/         Pydantic schema + atomic load/save
  orchestrator/   supervisor (parent process), backoff, degrade ladder, memory guard
  ingest/         PyAV frame source, shared-memory frame ring
  inference/      ONNX Runtime YOLO11n, dynamic batcher
  tracking/       ByteTrack wrapper
  rules/          Rule base + registry, geometry, zone / line / loiter plugins
  events/         outbox sink, snapshots, clips
  api/            FastAPI (runs as a supervised child)
  storage/        SQLite WAL, retention sweeper
configs/cameras.yaml   per-camera rules
docker/                simulated-camera streamer (FFmpeg -> MediaMTX)
tests/                 unit tests
```

## Credits

- YOLO11n weights: Ultralytics (AGPL-3.0)
- ByteTrack implementation: `supervision` by Roboflow (MIT)
- RTSP server: MediaMTX (MIT)
