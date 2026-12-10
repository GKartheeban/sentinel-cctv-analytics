# Sample output

Exported from a live run with `python scripts/export_samples.py` (all via the REST API).

## Event counts

| Camera | Event type | Count |
|---|---|---|
| cam1 | line_crossing | 554 |
| cam1 | loitering | 244 |
| cam1 | zone_intrusion | 181 |
| cam2 | line_crossing | 21 |

## Snapshots

| File | Event | Rule | Track | Detail |
|---|---|---|---|---|
| [snapshots/cam1_zone_intrusion_01a25f81.jpg](snapshots/cam1_zone_intrusion_01a25f81.jpg) | zone_intrusion | keep_off_grass | #229 person | dwell 0.62 s |
| [snapshots/cam1_loitering_01a25f81.jpg](snapshots/cam1_loitering_01a25f81.jpg) | loitering | plaza_loiter | #229 person | dwell 6.0 s |
| [snapshots/cam1_line_crossing_01a25f81.jpg](snapshots/cam1_line_crossing_01a25f81.jpg) | line_crossing | walkway_line | #226 person | R->L |
| [snapshots/cam1_line_crossing_01a25f81.jpg](snapshots/cam1_line_crossing_01a25f81.jpg) | line_crossing | walkway_line | #229 person | L->R |
| [snapshots/cam2_line_crossing_01a25f80.jpg](snapshots/cam2_line_crossing_01a25f80.jpg) | line_crossing | dock_line | #988 person | OUT |
| [snapshots/cam2_line_crossing_01a25f7f.jpg](snapshots/cam2_line_crossing_01a25f7f.jpg) | line_crossing | dock_line | #594 person | IN |

## Clips (intrusion events, 5 s before + 5 s after)

- [clips/cam1_intrusion_01a25f81.mp4](clips/cam1_intrusion_01a25f81.mp4): cam1, keep_off_grass, track #216
- [clips/cam1_intrusion_01a25f81.mp4](clips/cam1_intrusion_01a25f81.mp4): cam1, keep_off_grass, track #203

`events.json` holds every event with all fields: event_id, camera_id, event_type, track_id, object_class, timestamp, zone_or_line, confidence, bbox, snapshot_path, clip_path, clip_status, extra, stored_at.
