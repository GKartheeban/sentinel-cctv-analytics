"""Event sink (outbox): SQLite first, JSONL spool if the database is unavailable.

An event, once detected, is never silently lost:
  1. Try to INSERT it into SQLite (3 attempts with short backoff).
  2. If that keeps failing (locked, disk error, file deleted), append it to
     spool/events.jsonl, a plain append-only file that almost never fails.
  3. On every later successful write, first replay the spool into SQLite.
     Event ids are time-ordered UUIDs and the insert is INSERT OR IGNORE, so
     replaying twice never creates duplicates.

Today each camera worker owns one EventSink. SQLite in WAL mode with a 5 s
busy timeout handles a few writers safely; the design moves to a single
writer process when cameras scale up.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
from dataclasses import asdict
from pathlib import Path

from sentinel.storage.db import COLUMNS, connect
from sentinel.types import Event

log = logging.getLogger(__name__)

RETRIES = 3


def _row(e: Event) -> tuple:
    d = asdict(e)
    d["bbox"] = json.dumps(list(e.bbox))
    d["extra"] = json.dumps(e.extra)
    d["clip_status"] = "pending" if e.clip_path else "none"
    d["stored_at"] = time.time()  # for end-to-end latency: stored_at - timestamp (capture time)
    return tuple(d.get(c) for c in COLUMNS)


_INSERT = f"INSERT OR IGNORE INTO events ({', '.join(COLUMNS)}) VALUES ({', '.join('?' * len(COLUMNS))})"


class EventSink:
    def __init__(self, db_path: str, spool_dir: str):
        self.db_path = db_path
        self.spool_path = Path(spool_dir) / "events.jsonl"
        self.spool_path.parent.mkdir(parents=True, exist_ok=True)
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None
        self.written = 0
        self.spooled = 0
        self._lock = threading.Lock()  # the clip encoder thread also updates rows

    # ---- connection ------------------------------------------------------
    def _db(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = connect(self.db_path)
        return self._conn

    def _drop_conn(self) -> None:
        try:
            if self._conn is not None:
                self._conn.close()
        except sqlite3.Error:
            pass
        self._conn = None

    # ---- public ----------------------------------------------------------
    def write(self, event: Event) -> bool:
        """Store one event. Returns True if it reached SQLite, False if spooled."""
        with self._lock:
            return self._write(event)

    def update_clip(self, event_id: str, status: str, clip_path: str | None) -> bool:
        """Record the outcome of a clip (ready / failed / skipped) on an event row."""
        with self._lock:
            for attempt in range(RETRIES):
                try:
                    with self._db() as db:
                        cur = db.execute("UPDATE events SET clip_status = ?, clip_path = ? WHERE event_id = ?",
                                         (status, clip_path, event_id))
                    if cur.rowcount == 0:
                        log.warning("clip update for %s matched no row (event may be spooled)", event_id)
                    return cur.rowcount > 0
                except (sqlite3.Error, OSError) as exc:
                    log.warning("clip update failed (attempt %d/%d): %s", attempt + 1, RETRIES, exc)
                    self._drop_conn()
                    time.sleep(0.05 * (2 ** attempt))
            return False

    def _write(self, event: Event) -> bool:
        for attempt in range(RETRIES):
            try:
                db = self._db()
                if self.spool_path.exists():
                    try:
                        self._replay(db)
                    except Exception:  # never let a replay problem block new events
                        log.exception("spool replay failed; will retry on the next event")
                with db:
                    db.execute(_INSERT, _row(event))
                self.written += 1
                return True
            except (sqlite3.Error, OSError) as exc:
                log.warning("event write failed (attempt %d/%d): %s", attempt + 1, RETRIES, exc)
                self._drop_conn()
                time.sleep(0.05 * (2 ** attempt))
        self._spool(event)
        return False

    def pending_spool(self) -> int:
        if not self.spool_path.exists():
            return 0
        with open(self.spool_path, encoding="utf-8") as f:
            return sum(1 for line in f if line.strip())

    def close(self) -> None:
        self._drop_conn()

    # ---- spool -----------------------------------------------------------
    def _spool(self, event: Event) -> None:
        with open(self.spool_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(event)) + "\n")
            f.flush()
            os.fsync(f.fileno())
        self.spooled += 1
        log.error("event %s spooled to %s (database unavailable)", event.event_id, self.spool_path)

    def _replay(self, db: sqlite3.Connection) -> None:
        """Move spooled events into SQLite, then delete the spool."""
        tmp = self.spool_path.with_suffix(".replaying")
        os.replace(self.spool_path, tmp)  # new spool writes go to a fresh file meanwhile
        try:
            rows = []
            with open(tmp, encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    if not line.strip():
                        continue
                    try:
                        d = json.loads(line)
                        d["bbox"] = tuple(d["bbox"])
                        rows.append(_row(Event(**d)))
                    except (ValueError, TypeError, KeyError):
                        log.error("skipping corrupt spool line %d", n)  # e.g. a half-written last line
            with db:
                db.executemany(_INSERT, rows)
            tmp.unlink()
            log.info("replayed %d spooled events into SQLite", len(rows))
        except Exception:
            # put it back so nothing is lost; next write will retry
            with open(tmp, encoding="utf-8") as src, open(self.spool_path, "a", encoding="utf-8") as dst:
                dst.write(src.read())
            tmp.unlink(missing_ok=True)
            raise
