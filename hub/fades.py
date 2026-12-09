"""Gradual transitions: pure step generation plus a thread-safe fade engine."""
import logging
import threading
from dataclasses import replace

from hub.devices.manager import DeviceManager
from hub.models import LightState

log = logging.getLogger(__name__)

STEP_SECONDS = 5


def _lerp(a: int, b: int, i: int, n: int) -> int:
    return round(a + (b - a) * i / n)


def _hue(a: int, b: int, i: int, n: int) -> int:
    diff = (b - a + 180) % 360 - 180  # shortest signed distance, -180..179
    return round(a + diff * i / n) % 360


def fade_steps(start: LightState | None, target: LightState, steps: int) -> list[LightState]:
    """Return `steps` states (step 1..n) leading from `start` to `target`; the last is `target`."""
    n = max(1, steps)
    start_on = start is not None and start.power
    out: list[LightState] = []
    for i in range(1, n + 1):
        if i == n:
            out.append(target)
        elif not target.power:
            if start_on:
                out.append(replace(start, brightness=max(1, _lerp(start.brightness, 1, i, n))))
            else:
                out.append(target)
        elif not start_on:
            out.append(replace(target, brightness=max(1, _lerp(0, target.brightness, i, n))))
        elif start.mode == target.mode:
            out.append(replace(
                target,
                brightness=max(1, _lerp(start.brightness, target.brightness, i, n)),
                sat=_lerp(start.sat, target.sat, i, n),
                temp=_lerp(start.temp, target.temp, i, n),
                hue=_hue(start.hue, target.hue, i, n),
            ))
        else:
            out.append(replace(target,
                               brightness=max(1, _lerp(start.brightness, target.brightness, i, n))))
    return out


class FadeEngine:
    """Shared across threads (Ruling R10).

    `_lock` guards the fade table only; `_db_lock` serialises every use of the
    manager (and its SQLite connection). `cancel`/`active` never wait on a send.
    """

    def __init__(self, manager: DeviceManager):
        self.manager = manager
        self._lock = threading.Lock()
        self._db_lock = threading.Lock()
        self._fades: dict[int, list[LightState]] = {}

    def start(self, targets: dict[int, LightState], minutes: int) -> None:
        steps = max(1, minutes * 60 // STEP_SECONDS)
        planned: dict[int, list[LightState]] = {}
        with self._db_lock:
            for device_id, target in targets.items():
                try:
                    device = self.manager.get(device_id)
                except KeyError:
                    continue
                if device.kind in ("plug", "unsupported") or device.needs_key:
                    continue
                planned[device_id] = fade_steps(device.last_state, target, steps)
        with self._lock:
            self._fades.update(planned)

    def cancel(self, device_id: int) -> None:
        with self._lock:
            self._fades.pop(device_id, None)

    def active(self) -> set[int]:
        with self._lock:
            return set(self._fades)

    def advance(self) -> None:
        batch: list[tuple[int, list[LightState], LightState]] = []
        with self._lock:
            for device_id, remaining in list(self._fades.items()):
                batch.append((device_id, remaining, remaining.pop(0)))
                if not remaining:
                    del self._fades[device_id]
        for device_id, remaining, state in batch:
            with self._db_lock:
                ok = self.manager.send(device_id, state)
            if not ok:
                with self._lock:
                    # Only drop it if the fade was not cancelled or replaced meanwhile.
                    if self._fades.get(device_id) is remaining:
                        del self._fades[device_id]
                log.warning("fade stopped for device %s: send failed", device_id)

    def run_forever(self, stop: threading.Event) -> None:
        while not stop.wait(STEP_SECONDS):
            try:
                self.advance()
            except Exception:
                log.exception("fade step failed")
