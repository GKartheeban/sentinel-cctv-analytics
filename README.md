# Sentinel: self-healing CCTV analytics engine

Reads camera streams (RTSP or video files), detects and tracks people and
vehicles, applies per-camera rules from YAML (zone intrusion, line crossing,
loitering), and emits events through a REST API.

> Status: **step 3**. Live RTSP analysis with reconnect, SQLite events with
> snapshots, 10 s H.264 clips for intrusion events, and cameras added or removed
> at runtime through the API (the Orchestrator starts/stops workers and saves
> cameras.yaml). Benchmarks, batching and load shedding are next.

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

## Live dashboard

Open **http://localhost:8000/dashboard** (in Codespaces: Ports tab → port 8000 → globe
icon, then add `/dashboard`). It shows each camera's live annotated video (MJPEG),
its state, FPS and reconnects, and a rolling event feed with snapshot and clip links.
Single camera stream: `/live/<camera_id>/stream`; still frame: `/live/<camera_id>.jpg`.

## Live: events from the RTSP streams

```bash
cp data/clips/vtest.mp4 data/clips/cam1.mp4     # cam1 streams real pedestrians
docker compose up --build -d
docker compose logs -f engine | grep -E "EVENT|stream|reconnect"
curl -s localhost:8000/health | python -m json.tool
curl -s "localhost:8000/events?camera_id=cam1&limit=5" | python -m json.tool
```

Intrusion clips (5 s before + 5 s after): `curl -s -o clip.mp4 localhost:8000/events/<event_id>/clip`
(only for `zone_intrusion` events; check `clip_status` is `ready`).

Add and remove a camera at runtime:

```bash
curl -s -X POST localhost:8000/cameras -H "Content-Type: application/json" \
  -d '{"camera_id": "cam3", "source": "rtsp://mediamtx:8554/cam1", "analysis_fps": 2,
       "rules": [{"id": "door", "type": "line_crossing", "line": [[384,120],[384,570]]}]}'
curl -s -X DELETE localhost:8000/cameras/cam3
```

Reconnect test: `docker compose restart mediamtx`, then watch `/health/cam1` go
RECONNECTING -> RUNNING.

## Demo: run the full pipeline on a video

Runs YOLO11n -> ByteTrack -> zone / line / loiter rules on a file and saves an
annotated video, `events.json` and one snapshot per event.

```bash
pip install -r requirements.txt
mkdir -p models data/clips out

# model: copy it out of the engine image (the stack must be running)
docker compose up -d engine
docker compose cp engine:/app/models/yolo11n.onnx models/

# test clip: OpenCV's pedestrian sample, converted to MP4
curl -L -o /tmp/vtest.avi https://github.com/opencv/opencv/raw/4.x/samples/data/vtest.avi
ffmpeg -y -loglevel error -i /tmp/vtest.avi -c:v libx264 -pix_fmt yuv420p data/clips/vtest.mp4

python -m sentinel.demo --video data/clips/vtest.mp4 --config configs/demo_vtest.yaml --camera vtest --out out/
```

To place zones and lines for a new clip, save its first frame with a
coordinate grid: `python -m sentinel.demo --video <clip> --camera vtest --config configs/demo_vtest.yaml --grid out/grid.jpg`.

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
