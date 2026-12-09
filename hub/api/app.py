"""FastAPI application factory.

Deviation from the plan's `create_app(conn_factory, manager, actions, ...)` (Ruling R4):
the app takes a `manager_factory(conn)` and builds a DeviceManager and Actions per
request on that request's own connection; only the FadeEngine is shared.
"""
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from starlette.concurrency import run_in_threadpool

from hub.clock import ClockStatus
from hub.api import routes_devices, routes_groups, routes_scenes, routes_schedules, routes_system
from hub.devices.manager import DeviceManager
from hub.fades import FadeEngine
from hub.models import Location

PIN_HEADER = "X-Hub-Pin"


def create_app(conn_factory: Callable[[], sqlite3.Connection],
               manager_factory: Callable[[sqlite3.Connection], DeviceManager],
               fades: FadeEngine,
               discovery: Any,
               loc_provider: Callable[[], Location],
               *, static_dir: Path | None = None,
               clock_synced: Callable[[], bool | None] | None = None) -> FastAPI:
    """`clock_synced()` reports NTP sync for /api/status (default: timedatectl, cached)."""
    app = FastAPI(title="Lighting hub", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.hub = SimpleNamespace(conn_factory=conn_factory, manager_factory=manager_factory,
                                    fades=fades, discovery=discovery, loc_provider=loc_provider,
                                    clock_synced=clock_synced or ClockStatus())

    def pin_ok(pin: str | None) -> bool:
        conn = conn_factory()
        try:
            return routes_system.pin_matches(conn, pin)
        finally:
            conn.close()

    @app.middleware("http")
    async def require_pin(request: Request, call_next):
        path = request.url.path
        if path == "/api" or path.startswith("/api/"):
            if not await run_in_threadpool(pin_ok, request.headers.get(PIN_HEADER)):
                return JSONResponse({"detail": "PIN required"}, status_code=401)
        return await call_next(request)

    api = APIRouter(prefix="/api")
    for module in (routes_devices, routes_groups, routes_scenes, routes_schedules,
                   routes_system):
        api.include_router(module.router)
    app.include_router(api)

    if static_dir is not None and Path(static_dir).is_dir():
        root = Path(static_dir).resolve()
        index = root / "index.html"

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404, "Not Found")
            if path:
                candidate = (root / path).resolve()
                if candidate.is_relative_to(root) and candidate.is_file():
                    return FileResponse(candidate)
            if index.is_file():
                return FileResponse(index)
            raise HTTPException(404, "Not Found")

    return app
