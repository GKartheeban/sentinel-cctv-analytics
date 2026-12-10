# Demo video script (about 4.5 minutes)

Record the codespace browser tab plus a terminal (OBS, or the Windows Game Bar: Win+Alt+R).
Before recording: `docker compose up -d`, wait about 2 minutes so events exist, open the forwarded
port 8000 tab, and have a terminal ready. Speak over each part; the lines below are suggestions.

| Time | Show | Say |
|---|---|---|
| 0:00–0:20 | README top + architecture diagram | "Sentinel: a self-healing video analytics engine. Three containers: a simulated camera, an RTSP relay, and the engine. One process per camera, watched by an Orchestrator." |
| 0:20–1:10 | Dashboard, cam1 | "Live RTSP, YOLO11n on CPU, ByteTrack IDs. Red area is the keep-off-grass zone; the vertical line counts walkers left-to-right and right-to-left; the box is a loitering area." Wait for someone to step onto the grass: the zone flashes, an event appears in the feed. |
| 1:10–1:30 | Dashboard, cam2 | "Second camera, different rules from the same YAML file." Point at the L->R / R->L counters. |
| 1:30–2:10 | `/docs`: `GET /events?event_type=zone_intrusion&limit=3`; open one snapshot and its clip | "Each event has the required fields, a snapshot, and for intrusions a 10-second clip: 5 seconds before, 5 after." Play the clip. |
| 2:10–2:40 | Terminal: `docker compose restart mediamtx`; dashboard | "I'm killing the RTSP server. The cameras go RECONNECTING, then come back by themselves." |
| 2:40–3:10 | Terminal: kill a worker (command below); dashboard / `/health` | "Now I kill a camera process. The Orchestrator sees it, restarts it with backoff; restarts count goes up; the other camera never stopped." |
| 3:10–3:40 | `/docs`: `POST /cameras` (body below), then `DELETE /cameras/cam3` | "Cameras can be added and removed at runtime without a restart." |
| 3:40–4:10 | Terminal: `pytest -q` | "100 tests, including 40 for the rules: midnight windows, jitter, low FPS, occlusion, ID switches." |
| 4:10–4:30 | `bench/results.md` | "Benchmark on this 4-core codespace: FPS per stream, latency from frame to stored event, CPU and RAM. Design answers for 200 cameras are in DESIGN_ANSWERS.md." |

## Commands

Kill the cam1 worker (uses the PID from /health):

```bash
PID=$(curl -s localhost:8000/health | python3 -c "import sys,json; print(json.load(sys.stdin)['children']['camera:cam1']['pid'])")
docker compose exec engine sh -c "kill -9 $PID"
```


Add a camera (paste in `/docs` → `POST /cameras`):

```json
{"camera_id": "cam3", "source": "rtsp://mediamtx:8554/cam2", "analysis_fps": 4,
 "rules": [{"id": "demo_line", "type": "line_crossing", "line": [[384,120],[384,570]],
            "in_side": "left", "in_label": "L->R", "out_label": "R->L"}]}
```

## Tips

- Keep it under 5 minutes; cut waiting time in editing.
- 1080p, browser zoom about 90% so the dashboard fits.
- Upload to YouTube as **Unlisted** (or Google Drive "anyone with the link") and put the link at the top of the README.
