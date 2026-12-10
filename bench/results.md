# Benchmark results

Measured 2026-12-10 13:00 UTC with `python bench/run_bench.py`.

- **Hardware:** AMD EPYC 7763 64-Core Processor, 4 vCPU, 15.6 GB RAM, GPU: none (CPU only)
- **Runtime:** Docker; YOLO11n (640x640) on ONNX Runtime CPU; ByteTrack; one model copy per camera, ONNX threads per camera = vCPUs / cameras; no cross-camera batching
- **Streams:** RTSP from MediaMTX; clip A 768x576 @ 10 FPS, clip B 768x576 @ 10 FPS; cameras alternate A, B
- **Latency:** frame captured by the engine → event row committed (`stored_at - timestamp`); includes detection, tracking, rules and the snapshot JPEG write
- **CPU:** engine container, 100% = one full core

| Streams | Target FPS / stream | Processing FPS / stream (mean) | Per stream | Latency p50 / p95 / max (ms) | Events | Engine CPU mean / max | Engine RAM mean / max |
|---|---|---|---|---|---|---|---|
| 1 | 8 | 7.82 | bench1: 7.82 | 73.6 / 143.2 / 180.2 | 41 | 335.2% / 376.3% | 311 / 381 MB |
| 2 | 8, 4 | 5.85 | bench1: 7.74, bench2: 3.97 | 91.0 / 239.0 / 336.0 | 64 | 288.0% / 380.4% | 507 / 597 MB |
| 4 | 8, 4, 8, 4 | 4.49 | bench1: 5.04, bench2: 3.93, bench3: 5.09, bench4: 3.88 | 192.7 / 321.1 / 728.5 | 125 | 360.5% / 389.1% | 1024 / 1156 MB |

Notes: processing FPS is frames actually analysed per second (the stream itself arrives at the clip's native rate, shown above). When it is below the target, the live reader drops stale frames, so latency stays bounded instead of growing.
