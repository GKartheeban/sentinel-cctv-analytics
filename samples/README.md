# Sample output

Exported from a live run with `python scripts/export_samples.py` (all via the REST API).

## Event counts

| Camera | Event type | Count |
|---|---|---|
| cam1 | line_crossing | 343 |
| cam1 | loitering | 155 |
| cam1 | zone_intrusion | 131 |
| cam2 | line_crossing | 244 |
| cam2 | loitering | 77 |
| cam2 | zone_intrusion | 50 |

## Snapshots

| File | Event | Rule | Track | Detail |
|---|---|---|---|---|
| [snapshots/cam1_line_crossing_4eaf3e1d.jpg](snapshots/cam1_line_crossing_4eaf3e1d.jpg) | line_crossing | walkway_line | #8 person | R->L |
| [snapshots/cam2_line_crossing_d80f3c28.jpg](snapshots/cam2_line_crossing_d80f3c28.jpg) | line_crossing | plaza_line | #5992 person | R->L |
| [snapshots/cam1_zone_intrusion_ba2617a6.jpg](snapshots/cam1_zone_intrusion_ba2617a6.jpg) | zone_intrusion | keep_off_grass | #1991 person | dwell 0.5 s |
| [snapshots/cam1_loitering_9377a8ff.jpg](snapshots/cam1_loitering_9377a8ff.jpg) | loitering | plaza_loiter | #1991 person | dwell 6.0 s |
| [snapshots/cam1_line_crossing_a4f27e1d.jpg](snapshots/cam1_line_crossing_a4f27e1d.jpg) | line_crossing | walkway_line | #1991 person | L->R |
| [snapshots/cam2_loitering_89983828.jpg](snapshots/cam2_loitering_89983828.jpg) | loitering | centre_loiter | #5873 person | dwell 8.25 s |

## Clips (intrusion events, 5 s before + 5 s after)

- [clips/cam1_intrusion_7df132fc.mp4](clips/cam1_intrusion_7df132fc.mp4): cam1, keep_off_grass, track #1990
- [clips/cam1_intrusion_6c925555.mp4](clips/cam1_intrusion_6c925555.mp4): cam1, keep_off_grass, track #1956

`events.json` holds every event with all fields: event_id, camera_id, event_type, track_id, object_class, timestamp, zone_or_line, confidence, bbox, snapshot_path, clip_path, clip_status, extra, stored_at.
