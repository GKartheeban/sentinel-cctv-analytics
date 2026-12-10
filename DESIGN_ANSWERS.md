# Design answers

Short answers to the five system-design questions. "Today" means what this repo does;
the rest is how I would extend it.

---

## 1. Scaling to 200 cameras across 10 sites

**Edge for video, cloud for events.** Each site's 20 cameras are analysed on site, and only
events (plus snapshots and clips) go to the cloud. Moving 200 raw streams over the WAN would cost
about 0.4–0.8 Gbit/s and fail whenever a site link drops.

- **Per site:** one GPU box, sized by measurement (one T4/L4 class, or Jetson Orin for small sites).
  NVDEC hardware decoding; YOLO on TensorRT FP16; **one model instance batching frames from all
  cameras** (the planned `inference/batcher.py`) instead of one model per camera; same per-camera
  worker processes and Orchestrator as here. At 5–8 analysed FPS per camera, 20 cameras ≈ 100–160
  inferences/s, which a single mid-range GPU handles with batching.
- **Transport:** events published to MQTT or Kafka from the edge with **store-and-forward** (a local
  disk queue, like today's JSONL spool), so a WAN outage delays events but never loses them; media
  uploaded to S3-compatible storage with retries.
- **Central:** Postgres/TimescaleDB for events (partitioned by time and site), object storage for
  media, the same REST API behind authentication, alert routing (dashboard, SMS, webhooks).
- **Operations:** config pushed centrally and versioned (cameras.yaml per site in Git); containers
  via k3s or Compose with remote updates; Prometheus metrics (FPS, latency, reconnects, queue depth,
  GPU use) and alerts on camera offline / site offline / FPS drop.
- **Load control:** each site box sheds load predictably when over capacity: lower analysis FPS
  for quiet cameras first, then smaller input size, never drop events (the degrade ladder in
  `orchestrator/degrade.py`).

## 2. Camera disconnects, clock drift, night / IR

**Disconnects (implemented).** Every read has a timeout (open 10 s, read 5 s, frozen stream 5 s).
On any failure the worker reconnects with backoff 1 → 30 s; the Orchestrator restarts a worker that
crashes or hangs; `/health/{cam}` shows RECONNECTING with the reconnect count. After a gap over 10 s
the tracker is reset so old IDs aren't matched to new people. In production: an "offline > N min"
alert, and the NVR keeps recording so gaps can be reviewed.

**Clock drift.** Camera clocks are not trusted. Events are stamped by the engine host when the frame
is received (host synced by NTP/chrony), and all durations (dwell, loiter, cooldown) use frame
timestamps, never wall-clock deltas. Backward jumps in stream timestamps are detected and re-synced
(implemented). At scale, log each camera's own timestamp beside the host one and alert on skew.

**Night / IR.** IR images are grayscale with low contrast and noise, so a model trained on daytime
colour photos loses recall. Steps: measure on night footage first; per-camera day/night profiles
(lower confidence threshold, larger minimum dwell to compensate); fine-tune on IR footage with
grayscale and noise augmentation; mask IR glare zones; and if accuracy is still poor, a thermal
camera for critical zones.

## 3. Reducing false alarms

Most false alarms come from detector flicker, box jitter near boundaries, wrong objects and shadows.
Layers, cheapest first:

1. **Geometry (implemented):** foot point instead of box centre; minimum box height; zones drawn to
   avoid edges.
2. **Time (implemented):** zone needs `min_dwell_s` inside; exit grace before resetting; line uses
   a stable side with a dead band plus a real segment intersection and a cooldown; loiter tolerates
   short gaps and ID switches.
3. **Confidence (implemented):** EMA-smoothed confidence per track, compared to `min_conf`.
4. **Next:** require a minimum track age (k-of-n frames); privacy/ignore masks for trees and
   reflections; a second-stage verifier on the crop (a small classifier) before an intrusion fires.
5. **Process:** don't silently drop low-confidence alerts; send them to a review queue. Operator
   feedback ("false alarm") becomes labelled data per camera to tune thresholds.

Measured, not guessed: each change is checked against a labelled event set (question 4).

## 4. Measuring tracker and event accuracy

**Tracking.** Run the pipeline offline on sequences with ground truth (MOT17; PETS09-S2L1, which is
the same scene as cam1), write MOT-format output, and score with TrackEval or py-motmetrics:
**MOTA** (misses, false positives, ID switches), **IDF1** (how long IDs stay correct; the
most relevant for rules) and **HOTA**. Also count ID switches per track.

**Events.** Label ground-truth events on test videos (type, rule, time, direction). Match predicted to
true events by type and rule within a time tolerance (for example ±2 s), then report **precision,
recall and F1** per rule type, **count error** for lines (IN/OUT totals vs manual count), **dwell
timing error** for loitering, and **latency** (median and p95 of `stored_at − timestamp`).

**In practice.** Keep this as a regression suite: a fixed set of clips plus labels, run in CI on every
change to the model, tracker or rules, with thresholds that fail the build. The current 40 rule unit
tests check the logic with exact synthetic tracks; this suite checks the whole system on real video.

## 5. Privacy

- **Minimise:** store events, snapshots and 10 s clips, not continuous video; keep only the
  classes needed; no face recognition or identity.
- **Retention:** automatic deletion (for example 30 days for media, longer for event rows) by a
  sweeper (stub in `storage/retention.py`), configurable per site.
- **Redaction:** blur faces and number plates in stored snapshots/clips; privacy masks over
  windows, neighbouring property and public areas the operator should not watch.
- **Access:** authentication (OIDC) and role-based access (guard sees live, admin changes rules),
  an audit log of who viewed or exported what, and signed, expiring media links.
- **Security:** TLS for the API and RTSPS for cameras where supported; encryption at rest; camera
  passwords in a secrets store, not in `cameras.yaml`.
- **Law and notice:** signage and a stated purpose; follow India's DPDP Act 2023 (and GDPR where
  relevant): purpose limitation, data-subject requests, breach reporting.

**Today** this repo has none of the access controls or retention yet (listed under Limitations in the
README); it is a single-user demo on localhost.
