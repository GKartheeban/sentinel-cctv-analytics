from sentinel.events.sink import EventSink
from sentinel.rules.base import new_event_id
from sentinel.storage.db import connect, get_event, query_events
from sentinel.types import Event


def ev(ts=1000.0, cam="cam1", etype="line_crossing", **extra):
    return Event(event_id=new_event_id(ts), camera_id=cam, event_type=etype, track_id=3,
                 object_class="person", timestamp=ts, zone_or_line="gate", confidence=0.81,
                 bbox=(1.0, 2.0, 3.0, 4.0), extra=extra or {"direction": "IN"})


def test_write_and_read_back(tmp_path):
    db = tmp_path / "events.db"
    sink = EventSink(str(db), str(tmp_path / "spool"))
    e = ev()
    assert sink.write(e)
    row = get_event(connect(str(db), readonly=True), e.event_id)
    assert row["bbox"] == [1.0, 2.0, 3.0, 4.0]
    assert row["extra"] == {"direction": "IN"}
    assert row["clip_status"] == "none"


def test_duplicate_write_is_ignored(tmp_path):
    sink = EventSink(str(tmp_path / "events.db"), str(tmp_path / "spool"))
    e = ev()
    sink.write(e)
    sink.write(e)
    assert len(query_events(connect(str(tmp_path / "events.db"), readonly=True))) == 1


def test_db_failure_spools_then_replays(tmp_path):
    good = tmp_path / "events.db"
    sink = EventSink(str(good), str(tmp_path / "spool"))
    sink.db_path = str(tmp_path)  # a directory: SQLite cannot open it -> simulated DB failure
    first = ev(1000.0)
    assert sink.write(first) is False
    assert sink.pending_spool() == 1

    sink.db_path = str(good)  # database is back
    second = ev(1001.0)
    assert sink.write(second) is True
    assert sink.pending_spool() == 0
    ids = {r["event_id"] for r in query_events(connect(str(good), readonly=True))}
    assert ids == {first.event_id, second.event_id}


def test_query_filters_and_order(tmp_path):
    sink = EventSink(str(tmp_path / "events.db"), str(tmp_path / "spool"))
    sink.write(ev(100.0, cam="cam1", etype="loitering", dwell_s=6.0))
    sink.write(ev(200.0, cam="cam1", etype="line_crossing"))
    sink.write(ev(300.0, cam="cam2", etype="line_crossing"))
    conn = connect(str(tmp_path / "events.db"), readonly=True)
    assert [r["timestamp"] for r in query_events(conn)] == [300.0, 200.0, 100.0]  # newest first
    assert len(query_events(conn, camera_id="cam1")) == 2
    assert len(query_events(conn, event_type="line_crossing")) == 2
    assert [r["timestamp"] for r in query_events(conn, start=150, end=300)] == [200.0]


def test_event_ids_sort_by_time():
    ids = [new_event_id(t) for t in (1.0, 2.0, 3.0, 1000.0)]
    assert ids == sorted(ids)


def test_stored_at_is_set_for_latency(tmp_path):
    import time

    sink = EventSink(str(tmp_path / "events.db"), str(tmp_path / "spool"))
    e = ev(time.time() - 0.25)
    sink.write(e)
    row = get_event(connect(str(tmp_path / "events.db"), readonly=True), e.event_id)
    assert 0.2 <= row["stored_at"] - row["timestamp"] < 5


def test_old_database_gets_stored_at_column(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE events (event_id TEXT PRIMARY KEY, camera_id TEXT, event_type TEXT, track_id INTEGER,"
                " object_class TEXT, timestamp REAL, zone_or_line TEXT, confidence REAL, bbox TEXT,"
                " snapshot_path TEXT, clip_path TEXT, clip_status TEXT, extra TEXT)")
    old.commit()
    old.close()
    sink = EventSink(str(path), str(tmp_path / "spool"))
    assert sink.write(ev())  # works on a step-2/3 database without deleting it
