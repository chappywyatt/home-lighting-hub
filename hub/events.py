"""Event log helpers. Timestamps are ISO 8601 UTC."""
import sqlite3
from datetime import datetime, timezone


def log(conn: sqlite3.Connection, kind: str, ok: bool, detail: str = "",
        schedule_id: int | None = None, device_id: int | None = None) -> int:
    ts = datetime.now(timezone.utc).isoformat()
    with conn:
        cur = conn.execute(
            "INSERT INTO events(ts, kind, schedule_id, device_id, ok, detail) VALUES (?,?,?,?,?,?)",
            (ts, kind, schedule_id, device_id, 1 if ok else 0, detail),
        )
    return cur.lastrowid


def recent(conn: sqlite3.Connection, limit: int = 100) -> list[dict]:
    rows = conn.execute("SELECT * FROM events ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(r) for r in rows]


def unacknowledged_failures(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("SELECT * FROM events WHERE ok=0 AND acknowledged=0 ORDER BY id DESC")
    return [dict(r) for r in rows]


def acknowledge(conn: sqlite3.Connection, event_id: int) -> None:
    with conn:
        conn.execute("UPDATE events SET acknowledged=1 WHERE id=?", (event_id,))
