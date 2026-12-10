# Benchmark results

Measured 2026-12-10 12:11 UTC with `python bench/run_bench.py`.

- **Hardware:** AMD EPYC 7763 64-Core Processor, 4 vCPU, 15.6 GB RAM, GPU: none (CPU only)
- **Runtime:** Docker; YOLO11n (640x640) on ONNX Runtime CPU; ByteTrack; one model copy per camera, ONNX threads per camera = vCPUs / cameras; no cross-camera batching
- **Streams:** RTSP from MediaMTX; clip A unknown, clip B unknown; cameras alternate A, B
- **Latency:** frame captured by the engine → event row committed (`stored_at - timestamp`); includes detection, tracking, rules and the snapshot JPEG write
- **CPU:** engine container, 100% = one full core

| Streams | Target FPS / stream | Processing FPS / stream (mean) | Per stream | Latency p50 / p95 / max (ms) | Events | Engine CPU mean / max | Engine RAM mean / max |
|---|---|---|---|---|---|---|---|
| 1 | 8 | 8.05 | bench1: 8.05 | no events in window | 0 | 313.3% / 328.7% | 260 / 263 MB |
| 2 | 8, 4 | 5.74 | bench1: 7.46, bench2: 4.03 | no events in window | 0 | 299.7% / 320.9% | 455 / 462 MB |
| 4 | 8, 4, 8, 4 | 3.98 | bench1: 4.04, bench2: 4.01, bench3: 4.06, bench4: 3.78 | no events in window | 0 | 307.2% / 323.5% | 851 / 858 MB |

Notes: processing FPS is frames actually analysed per second (the stream itself arrives at the clip's native rate, shown above). When it is below the target, the CPU is saturated; the live reader drops stale frames, so latency stays bounded instead of growing.
