# Sentinel: self-healing CCTV analytics engine

Sentinel reads camera streams (RTSP or video files), detects and tracks people and
vehicles, applies per-camera rules from YAML (zone intrusion with time windows, line
crossing with direction, loitering) and stores every event with a snapshot; intrusions
also get a 10-second clip. A REST API and a live dashboard expose health, events and
annotated video. Every part is supervised: dropped streams reconnect, crashed or hung
workers are restarted, and no single failure stops the system.

Built for the Velozity Global *CCTV Analytics Engineer* take-home.

- **Design answers:** [DESIGN_ANSWERS.md](DESIGN_ANSWERS.md)
- **Benchmark:** [bench/results.md](bench/results.md)
- **Sample output:** [samples/](samples/) (events.json, snapshots, clips)

---

## Quick start

### Option A: pre-built images (no build, about 2 minutes)

Download `sentinel-runkit-1.1.zip` from the [Releases page](../../releases), unzip it, then:

```bash
./run.sh            # macOS / Linux
.\run.ps1           # Windows PowerShell
```

Open **http://localhost:8000**. The run-kit contains the images, the config and both
test clips; see its `RUN_ME.md`.

### Option B: build from source

```bash
git clone https://github.com/GKartheeban/sentinel-cctv-analytics
cd sentinel-cctv-analytics
# test clips (not in git): put two videos at data/clips/cam1.mp4 and cam2.mp4 (see "Test clips"),
# or skip this and the cameras stream a synthetic test pattern
docker compose up --build -d          # first build about 5-10 min (exports YOLO11n to ONNX)
```

Open **http://localhost:8000** (dashboard) or **http://localhost:8000/docs** (API).

**Requirements:** Docker with Compose v2, 4 CPU cores and 4 GB RAM for Docker. No GPU needed.

---

## What it does

| Camera | Scene | Rules |
|---|---|---|
| cam1 | Campus: lawn, paved walkway, road (PETS 2009) | `keep_off_grass` zone intrusion (+ clip) · `walkway_line` counts **L->R / R->L** · `plaza_loiter` 6 s |
| cam2 | Pedestrian plaza (OpenCV vtest) | `restricted_corner` zone intrusion (+ clip) · `plaza_line` L->R / R->L · `centre_loiter` 8 s |

Each event has: `event_id, camera_id, event_type, track_id, object_class, timestamp,
zone_or_line, confidence, bbox, snapshot_path`, plus `clip_path` / `clip_status` for
intrusions, `extra` (direction and counts, or dwell time) and `stored_at`.

---

## Test it yourself (5 minutes)

With the stack running (`./run.sh` from the release, or `docker compose up -d`):

1. **Live detection:** open http://localhost:8000. Wait until someone steps onto the grass on cam1:
   the zone turns red and an event appears in the feed. The vertical line counts **L->R / R->L**.
2. **Events, snapshots, clips:** open http://localhost:8000/docs, then `GET /events?event_type=zone_intrusion&limit=3`,
   then `GET /events/{id}/snapshot` and `GET /events/{id}/clip` (10 s MP4, 5 s before and after).
3. **Stream drop:** `docker compose restart mediamtx`. Cameras show RECONNECTING, then RUNNING again by themselves.
4. **Worker crash:** kill the cam1 process and watch the Orchestrator restart it (`restarts` goes up in `/health`):
   ```bash
   PID=$(curl -s localhost:8000/health | python3 -c "import sys,json; print(json.load(sys.stdin)['children']['camera:cam1']['pid'])")
   docker compose exec engine sh -c "kill -9 $PID"
   ```
5. **Add / remove a camera at runtime:** `POST /cameras` in `/docs` with
   ```json
   {"camera_id": "cam3", "source": "rtsp://mediamtx:8554/cam2", "analysis_fps": 4,
    "rules": [{"id": "demo_line", "type": "line_crossing", "line": [[384,120],[384,570]], "in_side": "left"}]}
   ```
   then `DELETE /cameras/cam3`.
6. **Your own camera or video:** add it the same way with `rtsp://user:pass@ip:554/stream`, or put an MP4 in
   `data/clips/` and point a camera at it.

---

## Architecture

```mermaid
flowchart LR
  subgraph test["Test scaffolding (real IP cameras on a site)"]
    ST["streamer<br/>FFmpeg loops clips"] -- RTSP publish --> MX["mediamtx<br/>RTSP relay :8554"]
  end
  subgraph engine["engine container"]
    OR["Orchestrator (PID 1)<br/>start · watch · restart<br/>camera commands"]
    subgraph w1["camera worker (one process per camera)"]
      RD["reader thread<br/>decode, keep newest frame"] --> AN["analysis loop<br/>YOLO11n ONNX → ByteTrack → rules"]
      AN --> EV["events: SQLite + JPEG<br/>clips: FFmpeg MP4"]
    end
    API["API process<br/>FastAPI + dashboard :8000"]
    OR -. heartbeat .- w1
    OR -. heartbeat .- API
    API -- "cmd_q / resp_q" --> OR
  end
  MX -- RTSP pull --> RD
  EV --> DATA[("/data volume<br/>events.db · media · live · status")]
  DATA --> API
  API --> U["browser / client"]
```

**Processes.** The Orchestrator does no video work: it starts one process per camera and
one for the API, watches a heartbeat from each, restarts crashed or hung children with
exponential backoff (1 → 30 s, ±20% jitter), and quarantines a child that fails 5 times in
5 minutes. Docker restarts the container if the Orchestrator itself dies.

**Per frame.** A reader thread decodes every H.264 packet and keeps only the newest frame
("latest frame wins"), so a slow CPU drops stale frames instead of building a backlog.
The analysis loop runs YOLO11n (letterbox 640, class-aware NMS), ByteTrack, then the
rules on each track's foot point, using frame timestamps for every duration.

**Events.** Stored in SQLite (WAL) before any slow work. If the database fails, events go
to an fsync'd JSONL spool and are replayed. Intrusions keep a 5 s pre-event JPEG ring per
camera; 5 s after the alert, a background thread encodes a 10 s H.264 MP4.

Full write-ups: the *How Sentinel works* guide and step reports (PDFs in the submission).

---

## Design decisions

| Decision | Why |
|---|---|
| **YOLO11n on ONNX Runtime** | Smallest current YOLO with good person/vehicle accuracy; real-time on CPU (the brief requires CPU); ONNX Runtime uses CUDA automatically when available. RT-DETR is more accurate in crowds but several times heavier on CPU |
| **ByteTrack** (`supervision`, MIT) | Uses low-confidence detections to keep IDs through partial occlusion; no ReID model needed; behind a small interface so BoT-SORT could replace it |
| **One process per camera** | A crash or leak in one camera can't affect others or the API |
| **Supervisor with heartbeats + progress check** | Catches both crashes and hangs inside native decoder code; the heartbeat stops after 20 s without progress, because every blocking call is time-limited |
| **Latest frame wins** | Keeps live latency bounded when analysis is slower than the camera |
| **Foot point, not box centre** | CCTV looks down at an angle; feet decide whether someone is in a zone |
| **Frame timestamps for all durations** | Loiter and dwell timing stay correct when frames are dropped |
| **Rules as plugins with a circuit breaker** | A new rule type is one class with `@register_rule`; a failing rule pauses itself without stopping the camera |
| **Event before clip; spool on DB failure** | An alert is never lost or delayed by slow or failed media work |
| **SQLite** | Zero-setup single file; enough for a few cameras; Postgres + a queue at scale |
| **Config validated at start (Pydantic)** | A bad polygon or time fails clearly at start-up, not inside a running worker |

---

## Rules

Coordinates are in source-video pixels. Position = foot point (bottom-centre of the box).

- **Zone intrusion:** OUTSIDE → ENTERING → INSIDE per track. Fires after `min_dwell_s` inside, when the
  time window is open (windows may cross midnight) and smoothed confidence ≥ `min_conf`. Exit grace (1 s)
  stops repeat alerts; once per visit; optional clip.
- **Line crossing:** compares each track's *stable* side of segment A→B (a dead band ignores jitter) and
  requires the movement to cross the segment itself. Works at low FPS; 1.5 s cooldown per direction;
  optional `in_label` / `out_label` such as `L->R` / `R->L`; running totals in every event.
- **Loitering:** dwell inside the polygon ≥ `threshold_s`; gaps under `gap_grace_s` (occlusion) keep the
  clock; ID stitching keeps it if the tracker renumbers a person.

Place zones on a new clip: `python -m sentinel.demo --video <clip> --camera cam1 --config configs/cameras.yaml --grid out/grid.jpg`.

---

## API

| Endpoint | Purpose |
|---|---|
| `GET /` → `/dashboard` | Live annotated video per camera, health, rolling event feed |
| `GET /live/{camera}/stream`, `/live/{camera}.jpg` | Live MJPEG / newest annotated frame |
| `GET /health`, `/health/{camera}` | Process states; per-camera stream state, FPS, last frame time, reconnects |
| `GET /cameras` · `POST /cameras` · `DELETE /cameras/{id}` | List; add or remove a camera at runtime (201 / 409 / 422, 200 / 404) |
| `GET /events?camera_id&event_type&start&end&limit&offset` | Filtered events, newest first (times: epoch or ISO 8601) |
| `GET /events/{id}`, `/events/{id}/snapshot`, `/events/{id}/clip` | One event, its JPEG, its MP4 |

---

## Self-healing

| Failure | Detected by | Recovery |
|---|---|---|
| Stream drops / RTSP server restarts | read error or 5 s read timeout | reconnect, backoff 1 → 30 s |
| Stream open but frozen | no new frame for 5 s | same reconnect path |
| Worker crashes | Orchestrator sees the process exit | restart with backoff; quarantine after 5 in 5 min |
| Worker stuck in native code | heartbeat stops (20 s without progress) | kill and restart |
| Rule throws errors | per-rule circuit breaker | rule paused 60 s, others continue |
| Database unavailable | 3 failed writes | JSONL spool, replayed later |
| Orchestrator dies | container exits | Docker `restart: unless-stopped` |

Try it: `docker compose restart mediamtx` and watch the dashboard go RECONNECTING → RUNNING.

---

## Benchmark

Run `python bench/run_bench.py` with the stack up; it measures 1, 2 and 4 streams and writes
[bench/results.md](bench/results.md).

Measured on a GitHub Codespace: AMD EPYC 7763, **4 vCPU, 16 GB RAM, CPU only**; RTSP 768x576 streams.
Latency = frame captured by the engine → event row committed.

| Streams | Target FPS / stream | Processing FPS / stream (mean) | Per stream | Latency p50 / p95 / max (ms) | Events | Engine CPU mean / max | Engine RAM mean / max |
|---|---|---|---|---|---|---|---|
| 1 | 8 | 7.82 | bench1: 7.82 | 73.6 / 143.2 / 180.2 | 41 | 335.2% / 376.3% | 311 / 381 MB |
| 2 | 8, 4 | 5.85 | bench1: 7.74, bench2: 3.97 | 91.0 / 239.0 / 336.0 | 64 | 288.0% / 380.4% | 507 / 597 MB |
| 4 | 8, 4, 8, 4 | 4.49 | bench1: 5.04, bench2: 3.93, bench3: 5.09, bench4: 3.88 | 192.7 / 321.1 / 728.5 | 125 | 360.5% / 389.1% | 1024 / 1156 MB |

- **1–2 streams:** every camera reaches its target analysis rate.
- **4 streams:** the 4 cores are saturated; 4 FPS cameras keep their target, 8 FPS cameras drop to about 5.
  Latency stays bounded (p95 about 0.3 s) because stale frames are dropped rather than queued.
- **RAM grows about 250 MB per camera** (one model copy each); cross-camera batching is the next step (see Future work).

---

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q        # 100 tests
```

Rules (40 tests: timing, midnight windows, direction, jitter, low FPS, occlusion, ID switches,
200 random paths), ingestion with a fake stream, detection decoding, the camera worker's
reconnect/events/clips with fakes, the event store and spool, real FFmpeg clips,
Orchestrator commands, config validation and the API.

---

## Configuration

`configs/cameras.yaml` (validated at start; changes via the API are saved back to it):

```yaml
cameras:
  - camera_id: cam1
    source: rtsp://mediamtx:8554/cam1      # or a real camera: rtsp://user:pass@ip:554/stream
    analysis_fps: 8
    rules:
      - {id: keep_off_grass, type: zone_intrusion, polygon: [[0,251],[318,285],[381,304],[768,488],[768,576],[0,576]], save_clip: true}
      - {id: walkway_line, type: line_crossing, line: [[556,205],[556,372]], in_side: left, in_label: "L->R", out_label: "R->L"}
      - {id: plaza_loiter, type: loitering, polygon: [[420,200],[700,200],[700,450],[420,450]], threshold_s: 6}
```

---

## Repository layout

```text
sentinel/
  __main__.py         entry point: validate config, start the Orchestrator
  orchestrator/       supervisor (start, watch, restart, commands, health), backoff, degrade ladder
  camera_worker.py    one camera: connect, analyse, store, reconnect, live frame, clips
  ingest/             PyAV source: live latest-frame reader, file reader
  inference/          YOLO11n on ONNX Runtime
  tracking/           ByteTrack wrapper
  pipeline.py         per camera: track, filter, smooth, rules
  rules/              plugin base, geometry, zone, line, loiter
  events/             SQLite sink + spool, snapshots, clip recorder
  api/                FastAPI endpoints, dashboard.html
  config/, storage/   schema + atomic save; SQLite schema and queries
configs/              cameras.yaml, demo_vtest.yaml
docker/               simulated-camera streamer
bench/, scripts/      benchmark, sample export, release builder
tests/                100 tests
```

---

## Limitations

- **CPU sharing:** each camera runs its own model copy; on 4 cores, frame rate per camera drops as cameras are added. A cross-camera batcher (planned) would use one model for all.
- **Latency measured from engine ingest:** network and camera encoding delay before the frame reaches the engine are not included.
- **Gaps during a reconnect are not analysed** (RTSP is live-only); an NVR normally records independently.
- **Clips** run at the analysis frame rate (5–9 FPS), not the camera's full rate.
- **Live view** is MJPEG at analysis rate (a production system would use WebRTC/HLS); **no authentication** on the API or dashboard.
- **Several SQLite writers** (one per camera) are fine for a few cameras; at scale, one writer service and Postgres.
- **API camera changes rewrite cameras.yaml** (values kept, comments dropped).
- **GPU path untested:** ONNX Runtime picks CUDA when present, but no GPU numbers were measured.
- **Load-shedding ladder** (`orchestrator/degrade.py`) is implemented and tested but not yet wired to the workers.

## Future work

Cross-camera dynamic batching; TensorRT / GPU benchmarks; wire the degradation ladder and memory guard;
retention sweeper; authentication and roles; face / plate blurring in stored media; MOT metrics
(MOTA, IDF1) on PETS09-S2L1 ground truth; Postgres and an event queue (MQTT/Kafka) for multi-site.

---

## Test clips

- **cam1:** PETS 2009, sequence S2.L1, view 001 (University of Reading). J. Ferryman and A. Shahrokni,
  "PETS2009: Dataset and challenge," PETS-Winter 2009, doi:10.1109/PETS-WINTER.2009.5399556.
- **cam2:** OpenCV sample `vtest.avi` (Apache 2.0): https://github.com/opencv/opencv/blob/4.x/samples/data/vtest.avi

```bash
curl -L -o /tmp/vtest.avi https://github.com/opencv/opencv/raw/4.x/samples/data/vtest.avi
ffmpeg -y -i /tmp/vtest.avi -c:v libx264 -pix_fmt yuv420p data/clips/cam2.mp4
```

## Credits

YOLO11n weights: Ultralytics (AGPL-3.0) · ByteTrack: `supervision` by Roboflow (MIT) · MediaMTX (MIT) ·
FFmpeg / PyAV · FastAPI · ONNX Runtime.

Developed with the help of an AI coding assistant (Claude, Anthropic) for code generation and review;
the design, configuration and testing were directed, checked and run by the author.
