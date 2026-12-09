"""Service entry point: wires the real parts, starts background threads, serves HTTP."""
import hashlib
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import uvicorn

from hub import db, events, secrets_store
from hub.actions import Actions
from hub.api.app import create_app
from hub.api.deps import load_location
from hub.devices import discovery
from hub.devices.manager import DeviceManager
from hub.devices.tuya import TinyTuyaDriver
from hub.fades import FadeEngine
from hub.models import Device, Location
from hub.scheduler import SchedulerLoop

log = logging.getLogger("hub")

# The installed service sets HUB_STATIC_DIR; from a git checkout the default is web/dist.
STATIC_DIR = Path(os.environ.get("HUB_STATIC_DIR")
                  or Path(__file__).resolve().parents[1] / "web" / "dist")


def driver_factory(device: Device) -> TinyTuyaDriver:
    key = secrets_store.local_key(device.tuya_id)
    if not key:
        raise LookupError("no local key for device")  # manager marks it needs_key
    return TinyTuyaDriver(device, key)


def key_fingerprint(device: Device) -> str | None:
    """Cache identity for a device's local key (in memory only; never logged or stored)."""
    key = secrets_store.local_key(device.tuya_id)
    return hashlib.sha256(key.encode()).hexdigest() if key else None


def make_manager(conn) -> DeviceManager:
    return DeviceManager(conn, driver_factory, ident=key_fingerprint)


def loc_provider() -> Location:
    conn = db.connect()
    try:
        return load_location(conn)
    finally:
        conn.close()


def _guarded(name: str, target: Callable[[], None], stop: threading.Event,
             exit: Callable[[int], None] = os._exit) -> None:
    """Run a background thread's body; if it dies (or returns before `stop`), log it
    and end the whole process non-zero so systemd restarts the hub."""
    try:
        target()
    except BaseException:
        log.exception("%s thread died; exiting so the service restarts", name)
        exit(1)
        return
    if not stop.is_set():
        log.error("%s thread stopped unexpectedly; exiting so the service restarts", name)
        exit(1)


def _run_scheduler(fades: FadeEngine, stop: threading.Event) -> None:
    conn = db.connect()
    actions = Actions(conn, make_manager(conn), fades)
    loop = SchedulerLoop(conn, actions, loc_provider, lambda: datetime.now(timezone.utc),
                         relocate=discovery.relocate)
    events.log(conn, "hub_started", True)
    try:
        loop.catch_up()
    except Exception:
        log.exception("catch-up failed")
    loop.run_forever(stop)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    conn = db.connect()
    db.migrate(conn)
    conn.close()

    stop = threading.Event()
    fade_conn = db.connect(check_same_thread=False)  # Ruling R10
    fades = FadeEngine(make_manager(fade_conn))
    threading.Thread(target=_guarded, name="fades", daemon=True,
                     args=("fades", lambda: fades.run_forever(stop), stop)).start()
    threading.Thread(target=_guarded, name="scheduler", daemon=True,
                     args=("scheduler", lambda: _run_scheduler(fades, stop), stop)).start()

    app = create_app(lambda: db.connect(check_same_thread=False),
                     make_manager,
                     fades, discovery, loc_provider, static_dir=STATIC_DIR)
    try:
        uvicorn.run(app, host="0.0.0.0", port=8080)
    finally:
        stop.set()


if __name__ == "__main__":
    main()
