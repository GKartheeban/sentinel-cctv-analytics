"""Benchmark the live stack: 1, 2 and 4 streams.

Run on the machine where `docker compose up` is running (e.g. the codespace):

    python bench/run_bench.py                    # 1, 2, 4 streams, 60 s each
    python bench/run_bench.py --streams 1 2 --seconds 30

For each stream count it writes a camera config, restarts the engine, waits until
every camera is RUNNING, warms up, then measures:
  * processing FPS per stream: from the workers' frame counters (frames / second)
  * latency: stored_at - timestamp of every event stored in the window
    (frame captured by the engine -> event row committed; includes detection,
    tracking, rules and the snapshot write). p50 / p95 / max.
  * engine CPU and RAM: `docker stats` samples (CPU 100% = one full core)
Hardware is read from lscpu / /proc/meminfo; resolution and source FPS from the clips.

Writes bench/results.md (table for the README) and bench/results.json.
The original configs/cameras.yaml is restored at the end, even on Ctrl+C.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "configs" / "cameras.yaml"
API = os.environ.get("SENTINEL_API", "http://localhost:8000")


def sh(cmd: list[str], check: bool = True) -> str:
    return subprocess.run(cmd, cwd=ROOT, check=check, capture_output=True, text=True).stdout.strip()


def get(path: str, timeout: float = 5.0):
    with urllib.request.urlopen(API + path, timeout=timeout) as r:
        return json.loads(r.read())


def hardware() -> dict:
    info = {"cpu": platform.processor() or "unknown", "cores": os.cpu_count(), "ram_gb": None, "gpu": "none (CPU only)"}
    try:
        for line in sh(["lscpu"]).splitlines():
            if line.startswith("Model name:"):
                info["cpu"] = line.split(":", 1)[1].strip()
    except Exception:
        pass
    try:
        kb = int(next(l for l in open("/proc/meminfo") if l.startswith("MemTotal")).split()[1])
        info["ram_gb"] = round(kb / 1024 / 1024, 1)
    except Exception:
        pass
    if shutil.which("nvidia-smi"):
        try:
            info["gpu"] = sh(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"]).splitlines()[0]
        except Exception:
            pass
    return info


def clip_info(path: Path) -> str:
    if not path.exists() or not shutil.which("ffprobe"):
        return "unknown"
    out = sh(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
              "stream=width,height,r_frame_rate", "-of", "csv=p=0", str(path)], check=False)
    try:
        w, h, rate = out.split(",")
        num, den = rate.split("/")
        return f"{w}x{h} @ {float(num) / float(den):.0f} FPS"
    except ValueError:
        return "unknown"


def make_config(base: dict, n: int) -> dict:
    """n cameras: cam1-like and cam2-like alternately, each pulling one of the two real streams."""
    cfg = copy.deepcopy(base)
    templates = base["cameras"][:2] if len(base["cameras"]) >= 2 else base["cameras"] * 2
    cams = []
    for i in range(n):
        cam = copy.deepcopy(templates[i % 2])
        cam["camera_id"] = f"bench{i + 1}"
        cams.append(cam)
    cfg["cameras"] = cams
    return cfg


def container_id() -> str:
    cid = sh(["docker", "compose", "ps", "-q", "engine"])
    if not cid:
        sys.exit("engine container is not running: start the stack with `docker compose up -d` first")
    return cid


def wait_running(ids: list[str], timeout: float = 120) -> None:
    end = time.time() + timeout
    while time.time() < end:
        try:
            cams = get("/health").get("cameras", {})
            if all(cams.get(c, {}).get("state") == "RUNNING" for c in ids):
                return
        except Exception:
            pass
        time.sleep(2)
    raise TimeoutError(f"cameras {ids} not RUNNING after {timeout:.0f}s")


def frames(cam: str) -> int:
    return int((get(f"/health/{cam}").get("stream") or {}).get("frames") or 0)


def docker_stats(cid: str) -> tuple[float, float] | None:
    """One CPU/RAM sample; None if the container is not running at that moment (e.g. restarting)."""
    try:
        out = sh(["docker", "stats", "--no-stream", "--format", "{{.CPUPerc}};{{.MemUsage}}", cid])
        cpu, mem = out.split(";")
    except (subprocess.CalledProcessError, ValueError):
        time.sleep(1)
        return None
    used = mem.split("/")[0].strip()
    num = float("".join(ch for ch in used if ch.isdigit() or ch == "."))
    mb = num * 1024 if "GiB" in used else num / 1024 if "KiB" in used else num
    return float(cpu.strip().rstrip("%")), mb


def container_state(cid: str) -> dict:
    try:
        out = sh(["docker", "inspect", "-f", "{{.RestartCount}};{{.State.OOMKilled}};{{.State.Status}}", cid],
                 check=False)
        restarts, oom, status = out.split(";")
        return {"restart_count": int(restarts), "oom_killed": oom == "true", "status": status}
    except (ValueError, subprocess.CalledProcessError):
        return {"restart_count": None, "oom_killed": None, "status": "unknown"}


def worker_restarts(ids: list[str]) -> int:
    try:
        ch = get("/health").get("children", {})
        return sum(int(ch.get(f"camera:{c}", {}).get("restarts") or 0) for c in ids)
    except Exception:
        return -1


def pct(values: list[float], q: float) -> float:
    if not values:
        return float("nan")
    values = sorted(values)
    k = (len(values) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def run_one(base: dict, n: int, warmup: float, seconds: float) -> dict:
    cfg = make_config(base, n)
    ids = [c["camera_id"] for c in cfg["cameras"]]
    CONFIG.write_text(yaml.safe_dump(cfg, sort_keys=False))
    print(f"\n=== {n} stream(s): {', '.join(ids)}")
    sh(["docker", "compose", "restart", "engine"])
    cid = container_id()
    time.sleep(5)
    wait_running(ids)
    print(f"    all RUNNING; warming up {warmup:.0f}s")
    time.sleep(warmup)

    state0, wr0 = container_state(cid), worker_restarts(ids)
    t0 = time.time()
    f0 = {c: frames(c) for c in ids}
    cpu, mem, missed = [], [], 0
    while time.time() - t0 < seconds:
        sample = docker_stats(cid)  # takes about 1-2 s itself
        if sample is None:
            missed += 1
            continue
        cpu.append(sample[0])
        mem.append(sample[1])
    t1 = time.time()
    try:
        f1 = {c: frames(c) for c in ids}
    except Exception:  # API restarting: wait and retry once
        time.sleep(10)
        f1 = {c: frames(c) for c in ids}
    state1, wr1 = container_state(cid), worker_restarts(ids)
    problems = []
    if missed:
        problems.append(f"{missed} stats samples missed (container not running)")
    if state1["restart_count"] is not None and state0["restart_count"] is not None \
            and state1["restart_count"] > state0["restart_count"]:
        problems.append(f"container restarted {state1['restart_count'] - state0['restart_count']}x")
    if state1["oom_killed"]:
        problems.append("OOM-killed")
    if wr1 > wr0 >= 0:
        problems.append(f"{wr1 - wr0} camera worker restart(s)")
    # frame counters restart from 0 if a worker restarts: count only forward progress
    fps = {c: max(f1[c] - f0[c], 0) / (t1 - t0) for c in ids}

    events = get(f"/events?start={t0}&end={t1}&limit=1000").get("events", [])
    lat = [(e["stored_at"] - e["timestamp"]) * 1000 for e in events if e.get("stored_at")]
    target = [c["analysis_fps"] for c in cfg["cameras"]]
    res = {
        "streams": n, "cameras": ids, "target_fps": target,
        "fps_per_stream": {c: round(v, 2) for c, v in fps.items()},
        "fps_mean": round(statistics.mean(fps.values()), 2),
        "events": len(events), "latency_ms_p50": round(pct(lat, 0.5), 1),
        "latency_ms_p95": round(pct(lat, 0.95), 1), "latency_ms_max": round(max(lat), 1) if lat else None,
        "cpu_percent_mean": round(statistics.mean(cpu), 1) if cpu else None,
        "cpu_percent_max": round(max(cpu), 1) if cpu else None,
        "ram_mb_mean": round(statistics.mean(mem)) if mem else None,
        "ram_mb_max": round(max(mem)) if mem else None, "seconds": round(t1 - t0, 1),
        "problems": problems,
    }
    print(f"    FPS/stream {res['fps_per_stream']}  latency p50 {res['latency_ms_p50']} ms "
          f"p95 {res['latency_ms_p95']} ms ({len(lat)} events)  CPU {res['cpu_percent_mean']}%  "
          f"RAM {res['ram_mb_mean']} MB" + (f"  PROBLEMS: {'; '.join(problems)}" if problems else ""))
    return res


def write_report(hw: dict, res: list[dict], res1: str, res2: str) -> None:
    lines = [
        "# Benchmark results", "",
        f"Measured {time.strftime('%Y-%m-%d %H:%M %Z')} with `python bench/run_bench.py`.", "",
        f"- **Hardware:** {hw['cpu']}, {hw['cores']} vCPU, {hw['ram_gb']} GB RAM, GPU: {hw['gpu']}",
        "- **Runtime:** Docker; YOLO11n (640x640) on ONNX Runtime CPU; ByteTrack; one model copy per camera, "
        "ONNX threads per camera = vCPUs / cameras; no cross-camera batching",
        f"- **Streams:** RTSP from MediaMTX; clip A {res1}, clip B {res2}; cameras alternate A, B",
        "- **Latency:** frame captured by the engine → event row committed (`stored_at - timestamp`); "
        "includes detection, tracking, rules and the snapshot JPEG write",
        "- **CPU:** engine container, 100% = one full core", "",
        "| Streams | Target FPS / stream | Processing FPS / stream (mean) | Per stream | Latency p50 / p95 / max (ms) | Events | Engine CPU mean / max | Engine RAM mean / max |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in res:
        if r.get("error"):
            lines.append(f"| {r['streams']} | failed: {r['error']} | | | | | | |")
            continue
        per = ", ".join(f"{k}: {v}" for k, v in r["fps_per_stream"].items())
        lat = (f"{r['latency_ms_p50']} / {r['latency_ms_p95']} / {r['latency_ms_max']}"
               if r["latency_ms_max"] is not None else "no events in window")
        lines.append(
            f"| {r['streams']} | {', '.join(str(t) for t in r['target_fps'])} | {r['fps_mean']} | {per} | {lat} | "
            f"{r['events']} | {r['cpu_percent_mean']}% / {r['cpu_percent_max']}% | "
            f"{r['ram_mb_mean']} / {r['ram_mb_max']} MB |")
        if r.get("problems"):
            lines.append(f"|  | ⚠ {'; '.join(r['problems'])} | | | | | | |")
    lines += ["", "Notes: processing FPS is frames actually analysed per second (the stream itself arrives at the clip's "
              "native rate, shown above). "
              "When it is below the target, the live reader drops stale frames, so latency "
              "stays bounded instead of growing."]
    (ROOT / "bench" / "results.md").write_text("\n".join(lines) + "\n")
    (ROOT / "bench" / "results.json").write_text(json.dumps({"hardware": hw, "results": res}, indent=2))
    print("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--streams", type=int, nargs="+", default=[1, 2, 4])
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--warmup", type=float, default=20)
    args = ap.parse_args()

    original = CONFIG.read_text()
    base = yaml.safe_load(original)
    hw = hardware()
    print(f"Hardware: {hw}")
    results = []
    clips = (clip_info(ROOT / "data/clips/cam1.mp4"), clip_info(ROOT / "data/clips/cam2.mp4"))
    try:
        for n in args.streams:
            try:
                results.append(run_one(base, n, args.warmup, args.seconds))
            except Exception as exc:  # one failed run must not lose the others
                print(f"    run with {n} streams failed: {exc!r}")
                results.append({"streams": n, "error": f"{type(exc).__name__}: {exc}"[:120]})
            write_report(hw, results, *clips)  # saved after every run
    finally:
        CONFIG.write_text(original)
        print("\nRestored configs/cameras.yaml; restarting engine")
        sh(["docker", "compose", "restart", "engine"], check=False)


if __name__ == "__main__":
    main()
