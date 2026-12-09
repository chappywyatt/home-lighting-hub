import logging
import sqlite3
import time
from typing import Callable, Hashable

from hub import events
from hub.devices.base import DeviceDriver, DeviceKeyInvalid, DeviceOffline
from hub.models import Device, LightState

log = logging.getLogger(__name__)

_COLS = "id, tuya_id, name, address, version, kind, group_id, online, needs_key, last_state"


def _row_to_device(r: sqlite3.Row) -> Device:
    return Device(
        id=r["id"], tuya_id=r["tuya_id"], name=r["name"], address=r["address"],
        version=r["version"], kind=r["kind"], group_id=r["group_id"],
        online=bool(r["online"]), needs_key=bool(r["needs_key"]),
        last_state=LightState.from_json(r["last_state"]) if r["last_state"] else None,
    )


class DeviceManager:
    RETRY_DELAYS = (1, 3, 9)

    def __init__(self, conn: sqlite3.Connection,
                 driver_factory: Callable[[Device], DeviceDriver],
                 sleep: Callable[[float], None] = time.sleep,
                 ident: Callable[[Device], Hashable] | None = None):
        """`ident(device)` adds to the cached driver's identity (e.g. a key fingerprint),
        so a driver is rebuilt when anything it was built from changes."""
        self.conn = conn
        self.driver_factory = driver_factory
        self.sleep = sleep
        self.ident = ident
        self._drivers: dict[int, tuple[Hashable, DeviceDriver]] = {}

    def list(self) -> list[Device]:
        rows = self.conn.execute(f"SELECT {_COLS} FROM devices ORDER BY id")
        return [_row_to_device(r) for r in rows]

    def get(self, device_id: int) -> Device:
        r = self.conn.execute(f"SELECT {_COLS} FROM devices WHERE id=?", (device_id,)).fetchone()
        if r is None:
            raise KeyError(device_id)
        return _row_to_device(r)

    def forget(self, device_id: int) -> None:
        """Drop the cached driver so the next call rebuilds it (new key/address)."""
        self._drivers.pop(device_id, None)

    def _driver(self, device: Device) -> DeviceDriver:
        ident = (device.address, device.version, device.kind,
                 self.ident(device) if self.ident is not None else None)
        cached = self._drivers.get(device.id)
        if cached is not None and cached[0] == ident:
            return cached[1]
        drv = self.driver_factory(device)
        self._drivers[device.id] = (ident, drv)
        return drv

    def _build(self, device: Device) -> DeviceDriver | None:
        """Build the driver; on failure record the problem and return None."""
        try:
            return self._driver(device)
        except (DeviceKeyInvalid, LookupError) as e:
            self.forget(device.id)
            log.warning("no usable local key for device %s: %s", device.id, type(e).__name__)
            self._key_invalid(device)
        except Exception as e:
            self.forget(device.id)
            log.warning("driver setup failed for device %s: %s", device.id, type(e).__name__)
            self._set(device.id, online=0)
            events.log(self.conn, "command_failed", False,
                       detail=f"{device.name}: driver setup failed: {e}", device_id=device.id)
        return None

    def _set(self, device_id: int, **cols) -> None:
        assignments = ", ".join(f"{k}=?" for k in cols)
        with self.conn:
            self.conn.execute(f"UPDATE devices SET {assignments} WHERE id=?",
                              (*cols.values(), device_id))

    def _key_invalid(self, device: Device) -> None:
        self._set(device.id, needs_key=1)
        events.log(self.conn, "key_invalid", False,
                   detail=f"{device.name}: local key rejected", device_id=device.id)

    def send(self, device_id: int, state: LightState, retry: bool = True) -> bool:
        """Send `state`. With retry=False, one attempt and no backoff (fade steps:
        a missed step is followed by the next one)."""
        device = self.get(device_id)
        if device.kind == "unsupported" or device.needs_key:
            return False
        if device.kind == "plug":
            state = LightState(power=state.power)
        elif device.kind == "white_light" and state.mode == "color":
            state = LightState(power=state.power, mode="white", brightness=state.brightness)
        driver = self._build(device)
        if driver is None:
            return False
        delays = (None, *self.RETRY_DELAYS) if retry else (None,)
        last_error = ""
        for delay in delays:
            if delay is not None:
                self.sleep(delay)
            try:
                driver.set_state(state)
            except DeviceKeyInvalid:
                self.forget(device_id)
                self._key_invalid(device)
                return False
            except DeviceOffline as e:
                last_error = str(e)
                log.warning("send to device %s failed (%s)", device_id, last_error)
                continue
            self._set(device_id, online=1, last_state=state.to_json())
            return True
        self._set(device_id, online=0)
        events.log(self.conn, "command_failed", False,
                   detail=f"{device.name}: {last_error or 'offline'}", device_id=device_id)
        return False

    def refresh(self, device_id: int) -> LightState | None:
        device = self.get(device_id)
        if device.kind == "unsupported" or device.needs_key:
            return None
        driver = self._build(device)
        if driver is None:
            return None
        try:
            state = driver.get_state()
        except DeviceKeyInvalid:
            self.forget(device_id)
            self._key_invalid(device)
            return None
        except DeviceOffline:
            self._set(device_id, online=0)
            return None
        self._set(device_id, online=1, last_state=state.to_json())
        return state
