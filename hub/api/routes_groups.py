import sqlite3
from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from hub.api.deps import (Ctx, get_ctx, is_unique_violation, not_found, require_row,
                          schedules_in_use)

router = APIRouter()


class GroupIn(BaseModel):
    name: str = Field(min_length=1)


class PowerIn(BaseModel):
    on: bool


def _group(ctx: Ctx, group_id: int) -> dict:
    row = ctx.conn.execute("SELECT id, name FROM groups WHERE id=?", (group_id,)).fetchone()
    if row is None:
        raise not_found("group")
    return dict(row)


def _write(ctx: Ctx, sql: str, args: tuple) -> int:
    try:
        with ctx.conn:
            return ctx.conn.execute(sql, args).lastrowid
    except sqlite3.IntegrityError as e:
        if is_unique_violation(e):
            raise HTTPException(409, "group name already exists") from None
        raise


@router.get("/groups")
def list_groups(ctx: Ctx = Depends(get_ctx)):
    return [dict(r) for r in ctx.conn.execute("SELECT id, name FROM groups ORDER BY id")]


@router.post("/groups")
def create_group(body: GroupIn, ctx: Ctx = Depends(get_ctx)):
    gid = _write(ctx, "INSERT INTO groups(name) VALUES (?)", (body.name,))
    return _group(ctx, gid)


@router.patch("/groups/{group_id}")
def rename_group(group_id: int, body: GroupIn, ctx: Ctx = Depends(get_ctx)):
    _group(ctx, group_id)
    _write(ctx, "UPDATE groups SET name=? WHERE id=?", (body.name, group_id))
    return _group(ctx, group_id)


@router.delete("/groups/{group_id}", status_code=204)
def delete_group(group_id: int, force: bool = False, ctx: Ctx = Depends(get_ctx)):
    _group(ctx, group_id)
    conflict = schedules_in_use(ctx.conn, "group_id", group_id, "room", force)
    if conflict is not None:
        return conflict
    # FKs: devices.group_id -> NULL, schedules on this group are deleted.
    with ctx.conn:
        ctx.conn.execute("DELETE FROM groups WHERE id=?", (group_id,))
    return Response(status_code=204)


@router.post("/groups/{group_id}/power")
def group_power(group_id: int, body: PowerIn, ctx: Ctx = Depends(get_ctx)):
    require_row(ctx.conn, "groups", group_id, "group")
    return asdict(ctx.actions.set_group_power(group_id, body.on))
