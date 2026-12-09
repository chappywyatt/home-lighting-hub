import logging
from dataclasses import replace
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from hub.api.deps import Ctx, device_out, get_ctx, not_found, require_row
from hub.devices.discovery import CloudError, CredentialsMissing
from hub.models import LightState

log = logging.getLogger(__name__)
router = APIRouter()


class AddDevice(BaseModel):
    tuya_id: str = Field(min_length=1)


class PatchDevice(BaseModel):
    name: str | None = Field(None, min_length=1)
    group_id: int | None = None


class StatePatch(BaseModel):
    power: bool | None = None
    mode: Literal["color", "white"] | None = None
    hue: int | None = Field(None, ge=0, le=359)
    sat: int | None = Field(None, ge=0, le=100)
    brightness: int | None = Field(None, ge=1, le=100)
    temp: int | None = Field(None, ge=0, le=100)


def _device(ctx: Ctx, device_id: int):
    try:
        return ctx.manager.get(device_id)
    except KeyError:
        raise not_found("device") from None


@router.get("/devices")
def list_devices(ctx: Ctx = Depends(get_ctx)):
    return [device_out(d) for d in ctx.manager.list()]


@router.post("/devices/sync")
def sync(ctx: Ctx = Depends(get_ctx)):
    try:
        ctx.discovery.sync_keys(ctx.conn)
    except CredentialsMissing:
        raise HTTPException(400, "Tuya credentials not set") from None
    except CloudError as e:
        log.warning("key sync failed: %s", type(e).__name__)
        raise HTTPException(502, "Tuya cloud request failed") from None
    return ctx.discovery.candidates(ctx.conn)


@router.post("/devices")
def add_device(body: AddDevice, ctx: Ctx = Depends(get_ctx)):
    try:
        device = ctx.discovery.add(ctx.conn, body.tuya_id)
    except ValueError as e:
        if "already added" in str(e):
            raise HTTPException(409, "device already added") from None
        raise HTTPException(404, str(e)) from None
    return device_out(device)


@router.patch("/devices/{device_id}")
def patch_device(device_id: int, body: PatchDevice, ctx: Ctx = Depends(get_ctx)):
    _device(ctx, device_id)
    cols: dict = {}
    if body.name is not None:
        cols["name"] = body.name
    if "group_id" in body.model_fields_set:
        if body.group_id is not None:
            require_row(ctx.conn, "groups", body.group_id, "group")
        cols["group_id"] = body.group_id
    if cols:
        with ctx.conn:
            ctx.conn.execute(
                f"UPDATE devices SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?",
                (*cols.values(), device_id))
    return device_out(ctx.manager.get(device_id))


@router.delete("/devices/{device_id}", status_code=204)
def delete_device(device_id: int, ctx: Ctx = Depends(get_ctx)):
    _device(ctx, device_id)
    ctx.fades.cancel(device_id)
    with ctx.conn:
        ctx.conn.execute("DELETE FROM devices WHERE id=?", (device_id,))
    return Response(status_code=204)


@router.post("/devices/{device_id}/state")
def set_state(device_id: int, body: StatePatch, ctx: Ctx = Depends(get_ctx)):
    device = _device(ctx, device_id)
    base = device.last_state or LightState(power=True)
    state = replace(base, **body.model_dump(exclude_none=True))
    return {"ok": ctx.actions.set_device(device_id, state)}
