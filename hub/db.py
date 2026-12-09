import sqlite3
from pathlib import Path

from hub import config

SCHEMA = """
CREATE TABLE groups(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE devices(id INTEGER PRIMARY KEY, tuya_id TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  address TEXT NOT NULL, version TEXT NOT NULL, kind TEXT NOT NULL,
  group_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
  online INTEGER NOT NULL DEFAULT 1, needs_key INTEGER NOT NULL DEFAULT 0, last_state TEXT);
CREATE TABLE scenes(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE scene_states(scene_id INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
  device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  state TEXT NOT NULL, PRIMARY KEY(scene_id, device_id));
CREATE TABLE schedules(id INTEGER PRIMARY KEY, name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
  trigger TEXT NOT NULL, time TEXT, offset_min INTEGER NOT NULL DEFAULT 0, days TEXT NOT NULL,
  action TEXT NOT NULL, scene_id INTEGER REFERENCES scenes(id) ON DELETE CASCADE,
  group_id INTEGER REFERENCES groups(id) ON DELETE CASCADE,
  fade_minutes INTEGER NOT NULL DEFAULT 0, last_result TEXT);
CREATE TABLE events(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL,
  schedule_id INTEGER, device_id INTEGER, ok INTEGER NOT NULL, detail TEXT NOT NULL DEFAULT '',
  acknowledged INTEGER NOT NULL DEFAULT 0);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

SEED_SETTINGS = [
    ("lat", "34.2143"),
    ("lon", "-80.9740"),
    ("tz", "America/New_York"),
    ("pin_hash", ""),
]


def connect(path: Path | None = None, *, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open the hub database. Pass check_same_thread=False only when the caller
    serialises use across threads itself (Ruling R10; per-request web connections)."""
    path = Path(path) if path is not None else config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL)")
    if conn.execute("SELECT 1 FROM schema_version").fetchone():
        return
    with conn:
        for stmt in SCHEMA.split(";"):
            if stmt.strip():
                conn.execute(stmt)
        conn.executemany("INSERT INTO settings(key, value) VALUES (?, ?)", SEED_SETTINGS)
        conn.execute("INSERT INTO schema_version(version) VALUES (1)")
