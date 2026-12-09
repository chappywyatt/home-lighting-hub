import hashlib
import hmac
import logging
import secrets
import sqlite3
from datetime import datetime
from zoneinfo import ZoneInfo, available_timezones

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, field_validator

from hub import events, secrets_store
from hub.api.deps import Ctx, get_ctx, get_setting, load_location, not_found, set_settings
from hub.models import Device, LightState

log = logging.getLogger(__name__)
router = APIRouter()


# --- PIN ---------------------------------------------------------------------

def _hash_pin(salt: str, pin: str) -> str:
    return hashlib.sha256((salt + pin).encode()).hexdigest()


def pin_matches(conn: sqlite3.Connection, pin: str | None) -> bool:
    """True when no PIN is set, or `pin` matches the stored hash."""
    pin_hash = get_setting(conn, "pin_hash")
    if not pin_hash:
        return True
    if pin is None:
        return False
    return hmac.compare_digest(_hash_pin(get_setting(conn, "pin_salt"), pin), pin_hash)


def _set_pin(conn: sqlite3.Connection, pin: str) -> None:
    if pin == "":
        set_settings(conn, {"pin_hash": ""})
        return
    salt = get_setting(conn, "pin_salt") or secrets.token_hex(16)
    set_settings(conn, {"pin_salt": salt, "pin_hash": _hash_pin(salt, pin)})


# --- status and events -------------------------------------------------------

def _event_out(e: dict) -> dict:
    return {**e, "ok": bool(e["ok"]), "acknowledged": bool(e["acknowledged"])}


@router.get("/status")
def status(ctx: Ctx = Depends(get_ctx)):
    loc = ctx.loc_provider()
    # Per-device command_failed stays in the event log; the schedule's own failure, a
    # fade_failed or a catch_up failure is the alert (Ruling R16).
    alerts = [e for e in events.unacknowledged_failures(ctx.conn)
              if e["kind"] != "command_failed"]
    return {"alerts": [_event_out(e) for e in alerts],
            "fading": sorted(ctx.fades.active()),
            "time": datetime.now(ZoneInfo(loc.tz)).isoformat(),
            "clock_synced": ctx.clock_synced()}


@router.get("/events")
def list_events(ctx: Ctx = Depends(get_ctx)):
    return [_event_out(e) for e in events.recent(ctx.conn, 100)]


@router.post("/events/{event_id}/ack", status_code=204)
def ack_event(event_id: int, ctx: Ctx = Depends(get_ctx)):
    if not ctx.conn.execute("SELECT 1 FROM events WHERE id=?", (event_id,)).fetchone():
        raise not_found("event")
    events.acknowledge(ctx.conn, event_id)
    return Response(status_code=204)


# --- settings ----------------------------------------------------------------

class TuyaCloudIn(BaseModel):
    region: str = Field(min_length=1)
    access_id: str = Field(min_length=1)
    access_secret: str = Field(min_length=1)


class SettingsIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    tz: str
    pin: str | None = Field(None, max_length=64)
    tuya_cloud: TuyaCloudIn | None = None

    @field_validator("tz")
    @classmethod
    def _tz(cls, v: str) -> str:
        if v not in available_timezones():
            raise ValueError("tz must be an IANA timezone")
        return v


def _settings_out(conn: sqlite3.Connection) -> dict:
    loc = load_location(conn)
    creds = secrets_store.load().get("tuya_cloud") or {}
    return {"lat": loc.lat, "lon": loc.lon, "tz": loc.tz,
            "pin_set": bool(get_setting(conn, "pin_hash")),
            "tuya_cloud_set": bool(creds.get("region") and creds.get("access_id")
                                   and creds.get("access_secret"))}


@router.get("/settings")
def read_settings(ctx: Ctx = Depends(get_ctx)):
    return _settings_out(ctx.conn)


@router.put("/settings")
def write_settings(body: SettingsIn, ctx: Ctx = Depends(get_ctx)):
    set_settings(ctx.conn, {"lat": repr(body.lat), "lon": repr(body.lon), "tz": body.tz})
    if body.pin is not None:
        _set_pin(ctx.conn, body.pin)
    if body.tuya_cloud is not None:
        data = secrets_store.load()  # keep local_keys
        data["tuya_cloud"] = body.tuya_cloud.model_dump()
        secrets_store.save(data)
    return _settings_out(ctx.conn)


# --- hardware check ----------------------------------------------------------

def _test_state(d: Device) -> LightState:
    if d.kind == "plug":
        return LightState(True)
    if d.kind == "color_light":
        return LightState(True, "color", hue=120, sat=100, brightness=30)
    return LightState(True, "white", brightness=30)


def _mismatch(d: Device, want: LightState, got: LightState) -> str:
    problems = []
    if got.power != want.power:
        problems.append(f"power {got.power}")
    if d.kind != "plug":
        if abs(got.brightness - want.brightness) > 2:
            problems.append(f"brightness {got.brightness}")
        if d.kind == "color_light":
            diff = abs(got.hue - want.hue) % 360
            if min(diff, 360 - diff) > 2:
                problems.append(f"hue {got.hue}")
    return ", ".join(problems)


def _check_one(ctx: Ctx, d: Device) -> dict:
    out = {"device_id": d.id, "name": d.name, "ok": False}
    if d.kind == "unsupported":
        return {**out, "detail": "unsupported"}
    if d.needs_key:
        return {**out, "detail": "needs key refresh"}
    prior = ctx.manager.refresh(d.id) or d.last_state
    test = _test_state(d)
    if not ctx.actions.set_device(d.id, test):
        result = {**out, "detail": "could not send command (offline or key rejected)"}
    else:
        got = ctx.manager.refresh(d.id)
        problem = _mismatch(d, test, got) if got is not None else ""
        if got is None:
            result = {**out, "detail": "command sent but state could not be read back"}
        elif problem:
            result = {**out, "detail": f"state mismatch: {problem}"}
        else:
            result = {**out, "ok": True, "detail": "ok"}
    if not ctx.actions.set_device(d.id, prior or LightState(False)):
        log.warning("hardware check could not restore device %s", d.id)
        result["detail"] += "; prior state not restored"
    return result


@router.post("/hardware-check")
def hardware_check(ctx: Ctx = Depends(get_ctx)):
    return [_check_one(ctx, d) for d in ctx.manager.list()]
