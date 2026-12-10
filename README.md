# Sentinel: self-healing CCTV analytics engine

Reads camera streams (RTSP or video files), detects and tracks people and
vehicles, applies per-camera rules from YAML (zone intrusion, line crossing,
loitering), and emits events through a REST API.

> Status: **day 2, step 2**. The live stack works end to end: camera workers pull
> RTSP from MediaMTX, run YOLO11n + ByteTrack + the three rules, reconnect with
> backoff when the stream drops, and store events in SQLite with snapshots. The API
> serves health per camera and events with filters. Clips, cross-camera batching
> and load shedding are next.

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

## Live: events from the RTSP streams

```bash
cp data/clips/vtest.mp4 data/clips/cam1.mp4     # cam1 streams real pedestrians
docker compose up --build -d
docker compose logs -f engine | grep -E "EVENT|stream|reconnect"
curl -s localhost:8000/health | python -m json.tool
curl -s "localhost:8000/events?camera_id=cam1&limit=5" | python -m json.tool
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
