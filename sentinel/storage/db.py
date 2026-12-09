"""SQLite in WAL mode. One writer (the event sink), many read-only readers (API)."""

from __future__ import annotations

import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    event_id      TEXT PRIMARY KEY,
    camera_id     TEXT NOT NULL,
    event_type    TEXT NOT NULL,
    track_id      INTEGER NOT NULL,
    object_class  TEXT NOT NULL,
    timestamp     REAL NOT NULL,
    zone_or_line  TEXT NOT NULL,
    confidence    REAL NOT NULL,
    bbox          TEXT NOT NULL,          -- JSON [x1, y1, x2, y2]
    snapshot_path TEXT,
    clip_path     TEXT,
    clip_status   TEXT DEFAULT 'none',    -- none | pending | ready | failed | skipped
    extra         TEXT DEFAULT '{}'       -- JSON: direction, dwell_s, counts
);
CREATE INDEX IF NOT EXISTS idx_events_cam_time  ON events(camera_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_events_type_time ON events(event_type, timestamp);
"""


def connect(path: str, readonly: bool = False) -> sqlite3.Connection:
    uri = f"file:{path}?mode=ro" if readonly else f"file:{path}"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0, check_same_thread=False)
    if not readonly:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(SCHEMA)
    conn.execute("PRAGMA busy_timeout=5000")
    return conn
