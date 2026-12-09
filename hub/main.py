"""Service entry point: wires the real parts, starts background threads, serves HTTP."""
import logging
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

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


def loc_provider() -> Location:
    conn = db.connect()
    try:
        return load_location(conn)
    finally:
        conn.close()


def _run_scheduler(fades: FadeEngine, stop: threading.Event) -> None:
    conn = db.connect()
    actions = Actions(conn, DeviceManager(conn, driver_factory), fades)
    loop = SchedulerLoop(conn, actions, loc_provider, lambda: datetime.now(timezone.utc))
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
    fades = FadeEngine(DeviceManager(fade_conn, driver_factory))
    threading.Thread(target=fades.run_forever, args=(stop,), name="fades", daemon=True).start()
    threading.Thread(target=_run_scheduler, args=(fades, stop), name="scheduler",
                     daemon=True).start()

    app = create_app(lambda: db.connect(check_same_thread=False),
                     lambda c: DeviceManager(c, driver_factory),
                     fades, discovery, loc_provider, static_dir=STATIC_DIR)
    try:
        uvicorn.run(app, host="0.0.0.0", port=8080)
    finally:
        stop.set()


if __name__ == "__main__":
    main()
