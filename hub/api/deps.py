"""Per-request context, settings helpers and shared request models (Ruling R4).

Each request opens its own SQLite connection from `conn_factory` and builds its
own DeviceManager and Actions on it; only the FadeEngine is shared.
"""
import sqlite3
from dataclasses import asdict, dataclass
from typing import Any, Callable, Iterator, Literal

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from hub.actions import Actions
from hub.devices.manager import DeviceManager
from hub.fades import FadeEngine
from hub.models import Device, LightState, Location


@dataclass
class Ctx:
    conn: sqlite3.Connection
    manager: DeviceManager
    actions: Actions
    fades: FadeEngine
    discovery: Any
    loc_provider: Callable[[], Location]
    clock_synced: Callable[[], bool | None]


def get_ctx(request: Request) -> Iterator[Ctx]:
    hub = request.app.state.hub
    conn = hub.conn_factory()
    try:
        manager = hub.manager_factory(conn)
        yield Ctx(conn, manager, Actions(conn, manager, hub.fades), hub.fades,
                  hub.discovery, hub.loc_provider, hub.clock_synced)
    finally:
        conn.close()


# --- settings table ----------------------------------------------------------

def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_settings(conn: sqlite3.Connection, values: dict[str, str]) -> None:
    with conn:
        conn.executemany(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value", list(values.items()))


def load_location(conn: sqlite3.Connection) -> Location:
    return Location(float(get_setting(conn, "lat")), float(get_setting(conn, "lon")),
                    get_setting(conn, "tz"))


# --- shared shapes -----------------------------------------------------------

class LightStateIn(BaseModel):
    power: bool
    mode: Literal["color", "white"] = "white"
    hue: int = Field(0, ge=0, le=359)
    sat: int = Field(0, ge=0, le=100)
    brightness: int = Field(100, ge=1, le=100)
    temp: int = Field(0, ge=0, le=100)

    def to_state(self) -> LightState:
        return LightState(**self.model_dump())


def device_out(d: Device) -> dict:
    return asdict(d)  # Device has no key fields; last_state becomes an object or None


def not_found(what: str) -> HTTPException:
    return HTTPException(404, f"{what} not found")


def require_row(conn: sqlite3.Connection, table: str, row_id: int, what: str) -> None:
    if row_id is None or not conn.execute(
            f"SELECT 1 FROM {table} WHERE id=?", (row_id,)).fetchone():
        raise not_found(what)


def schedules_in_use(conn: sqlite3.Connection, column: str, row_id: int,
                     what: str, force: bool) -> JSONResponse | None:
    """409 naming the schedules that deleting this row would delete, unless `force`."""
    names = [r[0] for r in conn.execute(
        f"SELECT name FROM schedules WHERE {column}=? ORDER BY id", (row_id,))]
    if not names or force:
        return None
    return JSONResponse(status_code=409, content={
        "detail": f"Deleting this {what} also deletes these schedules: {', '.join(names)}",
        "schedules": names})


def is_unique_violation(e: sqlite3.IntegrityError) -> bool:
    return "UNIQUE" in str(e)
