import sqlite3
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from hub.api.deps import (Ctx, LightStateIn, get_ctx, is_unique_violation, not_found,
                          require_row, schedules_in_use)
from hub.models import LightState

router = APIRouter()


class SceneIn(BaseModel):
    name: str = Field(min_length=1)
    states: dict[int, LightStateIn]


class CaptureIn(BaseModel):
    name: str = Field(min_length=1)
    group_id: int


def _scene(ctx: Ctx, scene_id: int) -> dict:
    row = ctx.conn.execute("SELECT id, name FROM scenes WHERE id=?", (scene_id,)).fetchone()
    if row is None:
        raise not_found("scene")
    rows = ctx.conn.execute(
        "SELECT device_id, state FROM scene_states WHERE scene_id=? ORDER BY device_id",
        (scene_id,))
    states = {r["device_id"]: asdict(LightState.from_json(r["state"])) for r in rows}
    return {"id": row["id"], "name": row["name"], "states": states}


def _check_devices(ctx: Ctx, body: SceneIn) -> None:
    for device_id in body.states:
        require_row(ctx.conn, "devices", device_id, f"device {device_id}")


def _duplicate() -> HTTPException:
    return HTTPException(409, "scene name already exists")


def _save(ctx: Ctx, scene_id: int | None, body: SceneIn) -> int:
    try:
        with ctx.conn:
            if scene_id is None:
                scene_id = ctx.conn.execute(
                    "INSERT INTO scenes(name) VALUES (?)", (body.name,)).lastrowid
            else:
                ctx.conn.execute("UPDATE scenes SET name=? WHERE id=?", (body.name, scene_id))
                ctx.conn.execute("DELETE FROM scene_states WHERE scene_id=?", (scene_id,))
            ctx.conn.executemany(
                "INSERT INTO scene_states(scene_id, device_id, state) VALUES (?,?,?)",
                [(scene_id, i, s.to_state().to_json()) for i, s in body.states.items()])
    except sqlite3.IntegrityError as e:
        if is_unique_violation(e):
            raise _duplicate() from None
        raise
    return scene_id


@router.get("/scenes")
def list_scenes(ctx: Ctx = Depends(get_ctx)):
    ids = [r[0] for r in ctx.conn.execute("SELECT id FROM scenes ORDER BY id")]
    return [_scene(ctx, i) for i in ids]


@router.post("/scenes")
def create_scene(body: SceneIn, ctx: Ctx = Depends(get_ctx)):
    _check_devices(ctx, body)
    return _scene(ctx, _save(ctx, None, body))


@router.post("/scenes/capture")
def capture_scene(body: CaptureIn, ctx: Ctx = Depends(get_ctx)):
    require_row(ctx.conn, "groups", body.group_id, "group")
    try:
        scene_id = ctx.actions.capture_scene(body.name, body.group_id)
    except ValueError:
        raise _duplicate() from None
    return _scene(ctx, scene_id)


@router.put("/scenes/{scene_id}")
def replace_scene(scene_id: int, body: SceneIn, ctx: Ctx = Depends(get_ctx)):
    _scene(ctx, scene_id)
    _check_devices(ctx, body)
    return _scene(ctx, _save(ctx, scene_id, body))


@router.delete("/scenes/{scene_id}", status_code=204)
def delete_scene(scene_id: int, force: bool = False, ctx: Ctx = Depends(get_ctx)):
    _scene(ctx, scene_id)
    conflict = schedules_in_use(ctx.conn, "scene_id", scene_id, "scene", force)
    if conflict is not None:
        return conflict
    # FK: schedules using this scene are deleted with it.
    with ctx.conn:
        ctx.conn.execute("DELETE FROM scenes WHERE id=?", (scene_id,))
    return Response(status_code=204)


@router.post("/scenes/{scene_id}/apply")
def apply_scene(scene_id: int, ctx: Ctx = Depends(get_ctx)):
    _scene(ctx, scene_id)
    return asdict(ctx.actions.apply_scene(scene_id))
