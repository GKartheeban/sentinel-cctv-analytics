"""Event sink (outbox): single SQLite writer, batched, with a JSONL spool.

Order per event: insert row -> write snapshot -> request clip. On DB error:
retry 3x, then append to spool/events.jsonl; replay later (INSERT OR IGNORE,
UUIDv7 ids make replays idempotent). TODO(day 2).
"""
