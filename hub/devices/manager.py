import logging
import sqlite3
import time
from typing import Callable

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
                 sleep: Callable[[float], None] = time.sleep):
        self.conn = conn
        self.driver_factory = driver_factory
        self.sleep = sleep
        self._drivers: dict[int, DeviceDriver] = {}

    def list(self) -> list[Device]:
        rows = self.conn.execute(f"SELECT {_COLS} FROM devices ORDER BY id")
        return [_row_to_device(r) for r in rows]

    def get(self, device_id: int) -> Device:
        r = self.conn.execute(f"SELECT {_COLS} FROM devices WHERE id=?", (device_id,)).fetchone()
        if r is None:
            raise KeyError(device_id)
        return _row_to_device(r)

    def _driver(self, device: Device) -> DeviceDriver:
        drv = self._drivers.get(device.id)
        if drv is None:
            drv = self._drivers[device.id] = self.driver_factory(device)
        return drv

    def _set(self, device_id: int, **cols) -> None:
        assignments = ", ".join(f"{k}=?" for k in cols)
        with self.conn:
            self.conn.execute(f"UPDATE devices SET {assignments} WHERE id=?",
                              (*cols.values(), device_id))

    def _key_invalid(self, device: Device) -> None:
        self._set(device.id, needs_key=1)
        events.log(self.conn, "key_invalid", False,
                   detail=f"{device.name}: local key rejected", device_id=device.id)

    def send(self, device_id: int, state: LightState) -> bool:
        device = self.get(device_id)
        if device.kind == "unsupported" or device.needs_key:
            return False
        if device.kind == "plug":
            state = LightState(power=state.power)
        driver = self._driver(device)
        delays = (None, *self.RETRY_DELAYS)
        last_error = ""
        for delay in delays:
            if delay is not None:
                self.sleep(delay)
            try:
                driver.set_state(state)
            except DeviceKeyInvalid:
                self._key_invalid(device)
                return False
            except DeviceOffline as e:
                last_error = str(e)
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
        try:
            state = self._driver(device).get_state()
        except DeviceKeyInvalid:
            self._key_invalid(device)
            return None
        except DeviceOffline:
            self._set(device_id, online=0)
            return None
        self._set(device_id, online=1, last_state=state.to_json())
        return state
