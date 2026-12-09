import json
import re
from dataclasses import asdict
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field, model_validator

from hub.api.deps import Ctx, get_ctx, not_found, require_row
from hub.models import Location, Schedule
from hub.scheduler import load_schedules
from hub.timing import next_fire

router = APIRouter()

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class ScheduleIn(BaseModel):
    name: str = Field(min_length=1)
    enabled: bool = True
    trigger: Literal["fixed", "sunrise", "sunset"]
    time: str | None = None
    offset_min: int = Field(0, ge=-180, le=180)
    days: list[Annotated[int, Field(ge=0, le=6)]]
    action: Literal["scene", "on", "off", "fade"]
    scene_id: int | None = None
    group_id: int | None = None
    fade_minutes: int = Field(0, ge=0, le=180)

    @model_validator(mode="after")
    def _rules(self):
        if self.time is not None and not _HHMM.match(self.time):
            raise ValueError("time must be HH:MM")
        if self.trigger == "fixed" and self.time is None:
            raise ValueError("time is required for fixed schedules")
        if self.action in ("scene", "fade") and self.scene_id is None:
            raise ValueError("scene_id is required for scene and fade")
        if self.action in ("on", "off") and self.group_id is None:
            raise ValueError("group_id is required for on and off")
        if self.action == "fade" and not 1 <= self.fade_minutes <= 180:
            raise ValueError("fade_minutes must be 1 to 180 for fade")
        return self

    def columns(self) -> dict:
        return {
            "name": self.name, "enabled": int(self.enabled), "trigger": self.trigger,
            "time": self.time if self.trigger == "fixed" else None,
            "offset_min": self.offset_min, "days": json.dumps(sorted(set(self.days))),
            "action": self.action,
            "scene_id": self.scene_id if self.action in ("scene", "fade") else None,
            "group_id": self.group_id if self.action in ("on", "off") else None,
            "fade_minutes": self.fade_minutes if self.action == "fade" else 0,
        }


def schedule_out(s: Schedule, loc: Location) -> dict:
    nf = None
    if s.enabled:
        f = next_fire(s, datetime.now(ZoneInfo(loc.tz)), loc)
        nf = f.isoformat() if f is not None else None
    return {**asdict(s), "next_fire": nf}


def _get(ctx: Ctx, schedule_id: int) -> Schedule:
    for s in load_schedules(ctx.conn):
        if s.id == schedule_id:
            return s
    raise not_found("schedule")


def _check_refs(ctx: Ctx, cols: dict) -> None:
    if cols["scene_id"] is not None:
        require_row(ctx.conn, "scenes", cols["scene_id"], "scene")
    if cols["group_id"] is not None:
        require_row(ctx.conn, "groups", cols["group_id"], "group")


@router.get("/schedules")
def list_schedules(ctx: Ctx = Depends(get_ctx)):
    loc = ctx.loc_provider()
    return [schedule_out(s, loc) for s in load_schedules(ctx.conn)]


@router.post("/schedules")
def create_schedule(body: ScheduleIn, ctx: Ctx = Depends(get_ctx)):
    cols = body.columns()
    _check_refs(ctx, cols)
    with ctx.conn:
        sid = ctx.conn.execute(
            f"INSERT INTO schedules({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            tuple(cols.values())).lastrowid
    return schedule_out(_get(ctx, sid), ctx.loc_provider())


@router.put("/schedules/{schedule_id}")
def replace_schedule(schedule_id: int, body: ScheduleIn, ctx: Ctx = Depends(get_ctx)):
    _get(ctx, schedule_id)
    cols = body.columns()
    _check_refs(ctx, cols)
    with ctx.conn:
        ctx.conn.execute(
            f"UPDATE schedules SET {', '.join(f'{k}=?' for k in cols)} WHERE id=?",
            (*cols.values(), schedule_id))
    return schedule_out(_get(ctx, schedule_id), ctx.loc_provider())


@router.delete("/schedules/{schedule_id}", status_code=204)
def delete_schedule(schedule_id: int, ctx: Ctx = Depends(get_ctx)):
    _get(ctx, schedule_id)
    with ctx.conn:
        ctx.conn.execute("DELETE FROM schedules WHERE id=?", (schedule_id,))
    return Response(status_code=204)
