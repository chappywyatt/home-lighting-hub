"""Tuya cloud key sync (user-triggered), LAN discovery and adding devices.

Local keys go only to the secrets store; they are never logged or returned.
Synced device metadata (no keys) is kept in settings['synced_devices'].
"""
import json
import logging
import sqlite3
from typing import Callable

import tinytuya

from hub import secrets_store
from hub.devices.manager import _COLS, _row_to_device
from hub.models import Device

log = logging.getLogger(__name__)

SYNCED_KEY = "synced_devices"
COLOR_CATEGORIES = {"dj", "dd", "dc", "xdd", "fwd"}
PLUG_CATEGORIES = {"cz", "pc"}
COLOR_DPS = ("24", "5")  # colour data point: newer / older lights
DEFAULT_VERSION = "3.3"


class CredentialsMissing(Exception):
    """Tuya cloud credentials are not set."""


class CloudError(Exception):
    """The Tuya cloud returned an error (message never contains secrets)."""


def classify(category: str) -> str:
    if category in COLOR_CATEGORIES:
        return "color_light"
    if category in PLUG_CATEGORIES:
        return "plug"
    return "unsupported"


def _build_cloud():
    creds = secrets_store.load().get("tuya_cloud") or {}
    region, key, secret = creds.get("region"), creds.get("access_id"), creds.get("access_secret")
    if not (region and key and secret):
        raise CredentialsMissing("Tuya credentials not set")
    return tinytuya.Cloud(apiRegion=region, apiKey=key, apiSecret=secret)


def _save_synced(conn: sqlite3.Connection, devices: list[dict]) -> None:
    with conn:
        conn.execute("INSERT INTO settings(key, value) VALUES (?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                     (SYNCED_KEY, json.dumps(devices)))


def _load_synced(conn: sqlite3.Connection) -> list[dict]:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (SYNCED_KEY,)).fetchone()
    return json.loads(row[0]) if row else []


def sync_keys(conn: sqlite3.Connection, cloud=None) -> list[dict]:
    if cloud is None:
        cloud = _build_cloud()
    else:
        creds = secrets_store.load().get("tuya_cloud")
        if not creds:
            raise CredentialsMissing("Tuya credentials not set")
    try:
        result = cloud.getdevices()
    except Exception as e:
        raise CloudError(f"Tuya cloud request failed ({type(e).__name__})") from None
    if not isinstance(result, list):
        what = result.get("Error", "unknown error") if isinstance(result, dict) else "unexpected reply"
        raise CloudError(f"Tuya cloud error: {what}")

    synced, keyed = [], []
    for d in result:
        if not isinstance(d, dict) or not d.get("id"):
            continue
        tuya_id = str(d["id"])
        synced.append({"tuya_id": tuya_id, "name": str(d.get("name") or tuya_id),
                       "category": str(d.get("category") or "")})
        key = d.get("key") or d.get("local_key")
        if key:
            if secrets_store.local_key(tuya_id) != key:
                secrets_store.set_local_key(tuya_id, key)
            keyed.append(tuya_id)
    _save_synced(conn, synced)
    # Every device the cloud gave a key for gets another chance, changed or not: a
    # device may have been flagged by a manager that still held a stale driver.
    if keyed:
        with conn:
            conn.executemany("UPDATE devices SET needs_key=0 WHERE tuya_id=?",
                             [(t,) for t in keyed])
    return synced


def scan_lan(scanner: Callable[[], dict] | None = None) -> dict[str, dict]:
    if scanner is None:
        scanner = lambda: tinytuya.deviceScan(verbose=False, color=False)  # noqa: E731
    raw = scanner()
    out: dict[str, dict] = {}
    if not isinstance(raw, dict):
        return out
    for ip, info in raw.items():
        try:
            tuya_id = info.get("gwId") or info.get("id")
            if not tuya_id or not ip:
                continue
            out[str(tuya_id)] = {"address": str(ip),
                                 "version": str(info.get("version") or DEFAULT_VERSION)}
        except Exception:
            log.warning("skipping malformed scan entry")
    return out


def candidates(conn: sqlite3.Connection, *, scanner=None) -> list[dict]:
    added = {r[0] for r in conn.execute("SELECT tuya_id FROM devices")}
    found = scan_lan(scanner)
    out = []
    for d in _load_synced(conn):
        if d["tuya_id"] in added:
            continue
        loc = found.get(d["tuya_id"])
        out.append({"tuya_id": d["tuya_id"], "name": d["name"], "kind": classify(d["category"]),
                    "address": loc["address"] if loc else None,
                    "version": loc["version"] if loc else None})
    return out


def _default_probe(device: Device) -> dict | None:
    key = secrets_store.local_key(device.tuya_id)
    if not key:
        return None
    dev = tinytuya.BulbDevice(device.tuya_id, device.address, key)
    dev.set_version(float(device.version))
    dev.set_socketTimeout(5)
    status = dev.status()
    if not isinstance(status, dict) or "Error" in status or "Err" in status:
        return None
    dps = status.get("dps")
    return dps if isinstance(dps, dict) else None


def add(conn: sqlite3.Connection, tuya_id: str, *, scanner=None,
        probe: Callable[[Device], dict | None] | None = None) -> Device:
    if conn.execute("SELECT 1 FROM devices WHERE tuya_id=?", (tuya_id,)).fetchone():
        raise ValueError("already added")
    meta = next((d for d in _load_synced(conn) if d["tuya_id"] == tuya_id), None)
    if meta is None:
        raise ValueError("unknown device; sync keys first")
    loc = scan_lan(scanner).get(tuya_id)
    if loc is None:
        raise ValueError("not found on network")
    kind = classify(meta["category"])
    with conn:
        cur = conn.execute(
            "INSERT INTO devices(tuya_id, name, address, version, kind) VALUES (?,?,?,?,?)",
            (tuya_id, meta["name"], loc["address"], loc["version"], kind))
    device_id = cur.lastrowid
    if kind == "color_light":
        device = _row_to_device(conn.execute(
            f"SELECT {_COLS} FROM devices WHERE id=?", (device_id,)).fetchone())
        try:
            dps = (probe or _default_probe)(device)
        except Exception as e:
            log.warning("probe of %s failed: %s", tuya_id, type(e).__name__)
            dps = None
        if dps is not None and not any(k in dps for k in COLOR_DPS):
            with conn:
                conn.execute("UPDATE devices SET kind='white_light' WHERE id=?", (device_id,))
    return _row_to_device(conn.execute(
        f"SELECT {_COLS} FROM devices WHERE id=?", (device_id,)).fetchone())


def relocate(conn: sqlite3.Connection, device_id: int, *, scanner=None) -> bool:
    row = conn.execute("SELECT tuya_id FROM devices WHERE id=?", (device_id,)).fetchone()
    if row is None:
        raise KeyError(device_id)
    loc = scan_lan(scanner).get(row[0])
    if loc is None:
        return False
    with conn:
        conn.execute("UPDATE devices SET address=?, version=? WHERE id=?",
                     (loc["address"], loc["version"], device_id))
    return True
