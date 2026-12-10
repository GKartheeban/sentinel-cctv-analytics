"""SQLite in WAL mode. One writer (the event sink), many read-only readers (API)."""

from __future__ import annotations

import json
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
    extra         TEXT DEFAULT '{}',      -- JSON: direction, dwell_s, counts
    stored_at     REAL                    -- wall time the row was written (latency = stored_at - timestamp)
);
CREATE INDEX IF NOT EXISTS idx_events_cam_time  ON events(camera_id, timestamp);
CREATE INDEX IF NOT EXISTS idx_events_type_time ON events(event_type, timestamp);
"""


COLUMNS = ("event_id", "camera_id", "event_type", "track_id", "object_class", "timestamp",
           "zone_or_line", "confidence", "bbox", "snapshot_path", "clip_path", "clip_status", "extra",
           "stored_at")


def _migrate(conn: sqlite3.Connection) -> None:
    """Add columns introduced after a database was first created (keeps existing data)."""
    have = {row[1] for row in conn.execute("PRAGMA table_info(events)")}
    if "stored_at" not in have:
        try:
            conn.execute("ALTER TABLE events ADD COLUMN stored_at REAL")
            conn.commit()
        except sqlite3.OperationalError as exc:  # another camera process added it first
            if "duplicate column" not in str(exc):
                raise


def connect(path: str, readonly: bool = False) -> sqlite3.Connection:
    uri = f"file:{path}?mode=ro" if readonly else f"file:{path}"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    if not readonly:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(SCHEMA)
        _migrate(conn)
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def row_to_dict(row: sqlite3.Row) -> dict:
    d = dict(row)
    d["bbox"] = json.loads(d["bbox"])
    d["extra"] = json.loads(d["extra"] or "{}")
    return d


def query_events(
    conn: sqlite3.Connection,
    camera_id: str | None = None,
    event_type: str | None = None,
    start: float | None = None,
    end: float | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:
    """Newest first. start/end are epoch seconds (inclusive start, exclusive end)."""
    where, args = [], []
    if camera_id:
        where.append("camera_id = ?")
        args.append(camera_id)
    if event_type:
        where.append("event_type = ?")
        args.append(event_type)
    if start is not None:
        where.append("timestamp >= ?")
        args.append(start)
    if end is not None:
        where.append("timestamp < ?")
        args.append(end)
    sql = "SELECT * FROM events"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY timestamp DESC LIMIT ? OFFSET ?"
    args += [limit, offset]
    return [row_to_dict(r) for r in conn.execute(sql, args)]


def get_event(conn: sqlite3.Connection, event_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM events WHERE event_id = ?", (event_id,)).fetchone()
    return row_to_dict(row) if row else None
