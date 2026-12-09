import sqlite3

import pytest

from hub import db
from hub.models import LightState

TABLES = {"groups", "devices", "scenes", "scene_states", "schedules", "events", "settings"}


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    c = db.connect()
    yield c
    c.close()


def test_migrate_creates_tables(conn):
    db.migrate(conn)
    names = {r["name"] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert TABLES <= names


def test_migrate_is_idempotent(conn):
    db.migrate(conn)
    db.migrate(conn)
    rows = conn.execute("SELECT version FROM schema_version").fetchall()
    assert [r["version"] for r in rows] == [1]


def test_settings_seeded(conn):
    db.migrate(conn)
    s = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM settings")}
    assert s["tz"] == "America/New_York"
    assert s["lat"] == "34.2143"
    assert s["lon"] == "-80.9740"
    assert s["pin_hash"] == ""


def test_connect_pragmas(conn):
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.row_factory is sqlite3.Row


def test_lightstate_json_roundtrip():
    s = LightState(power=True, mode="color", hue=200, sat=50, brightness=30, temp=10)
    assert LightState.from_json(s.to_json()) == s
