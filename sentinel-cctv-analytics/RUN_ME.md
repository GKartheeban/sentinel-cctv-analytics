# Sentinel: run it in 2 minutes

Sentinel is a self-healing CCTV analytics engine: it reads camera streams, detects and
tracks people and vehicles (YOLO11n + ByteTrack), applies per-camera rules (zone
intrusion, line crossing with direction, loitering), and stores every event with a
snapshot; intrusions also get a 10-second clip. Everything is visible live in a browser.

This run-kit contains pre-built images, so nothing is compiled or downloaded at start-up.
Source code, design and tests: https://github.com/GKartheeban/sentinel-cctv-analytics

## Requirements

- **Docker Desktop** (Windows / macOS) or **Docker Engine 24+** with **Compose v2** (Linux)
- Give Docker at least **4 CPU cores and 4 GB RAM** (Docker Desktop → Settings → Resources)
- About **4 GB free disk**
- Ports **8000** and **8554** free (both can be changed, see Troubleshooting)
- No GPU needed. Images are built for x86-64; Apple Silicon Macs run them through Docker
  Desktop's emulation (works, at a lower frame rate)

## Start

**macOS / Linux**
```bash
./run.sh
```

**Windows (PowerShell)**
```powershell
.\run.ps1
```

**Or by hand, any system**
```bash
docker load -i sentinel-images-1.0.tar.gz     # first time only, about a minute
docker compose up -d
```

Then open **http://localhost:8000**. The cameras connect within about 30 seconds.

## What you will see

The dashboard shows two simulated cameras streaming public test clips over RTSP:

| Camera | Scene | Rules |
|---|---|---|
| **cam1** | Campus with a lawn, a paved walkway and a road | `keep_off_grass`: alert when a person walks on the front lawn (with a 10 s clip) · `walkway_line`: counts people walking **L->R** and **R->L** · `plaza_loiter`: person stays 6 s on the paved area |
| **cam2** | Pedestrian plaza | `restricted_corner`: zone intrusion (with clip) · `plaza_line`: L->R / R->L counting · `centre_loiter`: 8 s |

Each person gets a box, a track ID and a confidence; a box turns red with a label when it
triggers a rule. On the right, new events arrive with links to their snapshot and clip.

## Things to try

```bash
# health of every process and camera (state, FPS, reconnects, events)
curl -s localhost:8000/health

# latest events, newest first (filters: camera_id, event_type, start, end, limit)
curl -s "localhost:8000/events?limit=5"
curl -s "localhost:8000/events?camera_id=cam1&event_type=zone_intrusion"

# download the latest intrusion clip and its snapshot
EID=$(curl -s "localhost:8000/events?event_type=zone_intrusion&limit=1" \
      | python3 -c "import sys,json; e=json.load(sys.stdin)['events']; print(e[0]['event_id'] if e else '')")
curl -s -o clip.mp4 "localhost:8000/events/$EID/clip"
curl -s -o snapshot.jpg "localhost:8000/events/$EID/snapshot"

# self-healing: take the camera network down and watch the dashboard
docker compose restart mediamtx       # cameras show RECONNECTING, then RUNNING again by themselves

# self-healing: kill cam1's worker process; the Orchestrator restarts it within seconds
PID=$(curl -s localhost:8000/health \
      | python3 -c "import sys,json; print(json.load(sys.stdin)['children']['camera:cam1']['pid'])")
docker compose exec engine sh -c "kill -9 $PID"
curl -s localhost:8000/health/cam1          # new pid, restarts: 1

# add a camera at runtime (re-uses cam2's stream), then remove it
curl -s -X POST localhost:8000/cameras -H "Content-Type: application/json" \
  -d '{"camera_id":"cam3","source":"rtsp://mediamtx:8554/cam2","analysis_fps":2}'
curl -s -X DELETE localhost:8000/cameras/cam3
```

Interactive API documentation: **http://localhost:8000/docs**

## Stop and clean up

```bash
./run.sh stop       # or: docker compose down        (keeps results)
./run.sh clean      # or: docker compose down -v      (also deletes results and images)
```

## Troubleshooting

| Problem | Fix |
|---|---|
| Port 8000 or 8554 already in use | `SENTINEL_PORT=8080 RTSP_PORT=9554 docker compose up -d`, then open http://localhost:8080 |
| Cameras stay CONNECTING | Wait 30 s; check `docker compose logs streamer` |
| Low FPS or `engine` restarts | Give Docker more CPU and RAM (Settings → Resources) |
| `docker compose` not found | Install Compose v2 (included in Docker Desktop) |
| Windows blocks `run.ps1` | `powershell -ExecutionPolicy Bypass -File .\run.ps1` |
| Logs | `docker compose logs -f engine` |

## Use your own camera or video

Edit `configs/cameras.yaml`: set `source:` to an RTSP URL (e.g. `rtsp://user:pass@192.168.1.20:554/stream1`)
or replace `data/clips/cam1.mp4`, then `docker compose restart streamer engine`.
Zone and line coordinates are in the video's own pixels.

## Test clips and credits

- **cam2:** OpenCV sample `vtest.avi` (OpenCV project, Apache 2.0), converted to MP4.
- **cam1:** PETS 2009 benchmark, sequence S2.L1, view 001. J. Ferryman and A. Shahrokni,
  "PETS2009: Dataset and challenge," PETS-Winter 2009, doi:10.1109/PETS-WINTER.2009.5399556.
  Used for evaluation purposes.
- Detector: YOLO11n by Ultralytics (AGPL-3.0). Tracker: ByteTrack from `supervision` (MIT).
  RTSP server: MediaMTX (MIT).
