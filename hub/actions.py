"""High-level lighting actions. One Actions instance per thread (Ruling R4)."""
import sqlite3
from dataclasses import replace

from hub.devices.manager import DeviceManager
from hub.fades import FadeEngine
from hub.models import ActionResult, Device, LightState, Schedule


class Actions:
    def __init__(self, conn: sqlite3.Connection, manager: DeviceManager, fades: FadeEngine):
        self.conn = conn
        self.manager = manager
        self.fades = fades

    def _scene_states(self, scene_id: int) -> dict[int, LightState]:
        rows = self.conn.execute(
            "SELECT device_id, state FROM scene_states WHERE scene_id=? ORDER BY device_id",
            (scene_id,))
        return {r["device_id"]: LightState.from_json(r["state"]) for r in rows}

    def _group_devices(self, group_id: int) -> list[Device]:
        return [d for d in self.manager.list()
                if d.group_id == group_id and d.kind != "unsupported"]

    def _device(self, device_id: int) -> Device | None:
        try:
            return self.manager.get(device_id)
        except KeyError:
            return None

    @staticmethod
    def _on_state(device: Device) -> LightState:
        if device.kind == "plug" or device.last_state is None:
            return LightState(True)
        return replace(device.last_state, power=True)

    def _send_all(self, states: dict[int, LightState]) -> ActionResult:
        result = ActionResult(ok=[], failed=[])
        for device_id, state in states.items():
            if self.set_device(device_id, state):
                result.ok.append(device_id)
            else:
                result.failed.append(device_id)
        return result

    def set_device(self, device_id: int, state: LightState) -> bool:
        self.fades.cancel(device_id)
        return self.manager.send(device_id, state)

    def apply_scene(self, scene_id: int) -> ActionResult:
        return self._send_all(self._scene_states(scene_id))

    def set_group_power(self, group_id: int, on: bool) -> ActionResult:
        return self._send_all({
            d.id: self._on_state(d) if on else LightState(power=False)
            for d in self._group_devices(group_id)
        })

    def fade_to_scene(self, scene_id: int, minutes: int,
                      schedule_id: int | None = None) -> ActionResult:
        """Plugs switch now; lights start fading. Lights that fail later during the
        fade are reported by the FadeEngine (fade_failed event, schedule last_result)."""
        result = ActionResult(ok=[], failed=[])
        light_targets: dict[int, LightState] = {}
        for device_id, state in self._scene_states(scene_id).items():
            device = self._device(device_id)
            if device is None or device.kind == "unsupported" or device.needs_key:
                result.failed.append(device_id)
            elif device.kind == "plug":
                (result.ok if self.set_device(device_id, state) else result.failed).append(device_id)
            else:
                light_targets[device_id] = state
        if light_targets:
            self.fades.start(light_targets, minutes, schedule_id=schedule_id)
            result.ok.extend(light_targets)
        return result

    def capture_scene(self, name: str, group_id: int) -> int:
        states: dict[int, LightState] = {}
        for d in self._group_devices(group_id):
            state = self.manager.refresh(d.id) or d.last_state
            if state is not None:
                states[d.id] = state
        try:
            with self.conn:
                scene_id = self.conn.execute(
                    "INSERT INTO scenes(name) VALUES (?)", (name,)).lastrowid
                self.conn.executemany(
                    "INSERT INTO scene_states(scene_id, device_id, state) VALUES (?,?,?)",
                    [(scene_id, i, s.to_json()) for i, s in states.items()])
        except sqlite3.IntegrityError as e:
            if "UNIQUE" not in str(e):
                raise
            raise ValueError(f"scene name already exists: {name}") from e
        return scene_id

    def end_state(self, schedule: Schedule) -> dict[int, LightState]:
        if schedule.action in ("scene", "fade"):
            if schedule.scene_id is None:
                return {}
            out = {}
            for device_id, state in self._scene_states(schedule.scene_id).items():
                device = self._device(device_id)
                if device is not None and device.kind != "unsupported":
                    out[device_id] = state
            return out
        if schedule.group_id is None:
            return {}
        devices = self._group_devices(schedule.group_id)
        if schedule.action == "on":
            return {d.id: self._on_state(d) for d in devices}
        return {d.id: LightState(power=False) for d in devices}
