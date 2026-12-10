"""Export sample output for the submission: events.json, a few snapshots and clips.

Run while the stack is up and has produced events (a few minutes of running is enough):

    python scripts/export_samples.py            # writes samples/
    python scripts/export_samples.py --snapshots 6 --clips 2

Everything is fetched through the public API, exactly as a client would.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
API = os.environ.get("SENTINEL_API", "http://localhost:8000")


def get_json(path: str):
    with urllib.request.urlopen(API + path, timeout=10) as r:
        return json.loads(r.read())


def download(path: str, dest: Path) -> bool:
    try:
        with urllib.request.urlopen(API + path, timeout=30) as r:
            dest.write_bytes(r.read())
        return True
    except Exception as exc:
        print(f"  skip {path}: {exc}")
        return False


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "samples"))
    ap.add_argument("--snapshots", type=int, default=6)
    ap.add_argument("--clips", type=int, default=2)
    args = ap.parse_args()

    out = Path(args.out)
    (out / "snapshots").mkdir(parents=True, exist_ok=True)
    (out / "clips").mkdir(parents=True, exist_ok=True)

    events = get_json("/events?limit=1000")["events"]
    if not events:
        raise SystemExit("no events yet: let the stack run a few minutes first")
    (out / "events.json").write_text(json.dumps(events, indent=2))
    print(f"events.json: {len(events)} events")

    # snapshots: spread across event types and cameras
    picked, seen = [], set()
    for e in events:
        key = (e["camera_id"], e["event_type"], e.get("extra", {}).get("label"))
        if key not in seen and e.get("snapshot_path"):
            seen.add(key)
            picked.append(e)
    for e in events:
        if len(picked) >= args.snapshots:
            break
        if e not in picked and e.get("snapshot_path"):
            picked.append(e)
    rows = []
    for e in picked[: args.snapshots]:
        name = f"{e['camera_id']}_{e['event_type']}_{e['event_id'][-8:]}.jpg"
        if download(f"/events/{e['event_id']}/snapshot", out / "snapshots" / name):
            rows.append((name, e))

    clips = [e for e in events if e.get("clip_status") == "ready"][: args.clips]
    clip_rows = []
    for e in clips:
        name = f"{e['camera_id']}_intrusion_{e['event_id'][-8:]}.mp4"
        if download(f"/events/{e['event_id']}/clip", out / "clips" / name):
            clip_rows.append((name, e))

    counts = Counter((e["camera_id"], e["event_type"]) for e in events)
    md = ["# Sample output", "",
          "Exported from a live run with `python scripts/export_samples.py` (all via the REST API).", "",
          "## Event counts", "", "| Camera | Event type | Count |", "|---|---|---|"]
    md += [f"| {c} | {t} | {n} |" for (c, t), n in sorted(counts.items())]
    md += ["", "## Snapshots", "", "| File | Event | Rule | Track | Detail |", "|---|---|---|---|---|"]
    for name, e in rows:
        x = e.get("extra", {})
        detail = x.get("label") or (f"dwell {x['dwell_s']} s" if "dwell_s" in x else "")
        md.append(f"| [snapshots/{name}](snapshots/{name}) | {e['event_type']} | {e['zone_or_line']} | "
                  f"#{e['track_id']} {e['object_class']} | {detail} |")
    md += ["", "## Clips (intrusion events, 5 s before + 5 s after)", ""]
    md += [f"- [clips/{name}](clips/{name}): {e['camera_id']}, {e['zone_or_line']}, track #{e['track_id']}"
           for name, e in clip_rows] or ["- none ready yet"]
    md += ["", "`events.json` holds every event with all fields: event_id, camera_id, event_type, track_id, "
           "object_class, timestamp, zone_or_line, confidence, bbox, snapshot_path, clip_path, clip_status, "
           "extra, stored_at."]
    (out / "README.md").write_text("\n".join(md) + "\n")
    print(f"snapshots: {len(rows)}, clips: {len(clip_rows)} -> {out}")


if __name__ == "__main__":
    main()
