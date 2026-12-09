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


class _Fade:
    """One device's running fade. Identity matters: a replaced fade is a new object."""
    __slots__ = ("steps",)

    def __init__(self, steps: list[LightState]):
        self.steps = steps


class FadeEngine:
    """Shared across threads (Ruling R10, amended).

    - `_lock` guards the fade table and the per-device send locks; it is never
      held during I/O.
    - `_db_lock` serialises every use of the manager (and its SQLite connection).
      It is re-entrant so a call made from inside a send on the same thread
      cannot self-deadlock.
    - Each device has a send lock held for the duration of a fade step's send.
      `cancel(id)` removes the fade, then waits on that device's send lock only,
      so once it returns no fade step to that device is in flight or will be sent.
      It never waits on other devices' sends or on `_db_lock`.
    """

    def __init__(self, manager: DeviceManager):
        self.manager = manager
        self._lock = threading.Lock()
        self._db_lock = threading.RLock()
        self._fades: dict[int, _Fade] = {}
        self._send_locks: dict[int, threading.Lock] = {}

    def _send_lock(self, device_id: int) -> threading.Lock:
        with self._lock:
            return self._send_locks.setdefault(device_id, threading.Lock())

    def start(self, targets: dict[int, LightState], minutes: int) -> None:
        """Start (or replace) fades. May wait behind an in-flight send: holds `_db_lock`."""
        steps = max(1, minutes * 60 // STEP_SECONDS)
        planned: dict[int, _Fade] = {}
        with self._db_lock:
            for device_id, target in targets.items():
                try:
                    device = self.manager.get(device_id)
                except KeyError:
                    continue
                if device.kind in ("plug", "unsupported") or device.needs_key:
                    continue
                start = device.last_state
                if not target.power and (start is None or not start.power):
                    # last_state may be stale or unknown: still send one off command.
                    planned[device_id] = _Fade([target])
                else:
                    planned[device_id] = _Fade(fade_steps(start, target, steps))
        with self._lock:
            self._fades.update(planned)

    def cancel(self, device_id: int) -> None:
        with self._lock:
            self._fades.pop(device_id, None)
        # Wait for any step to this device that is already on the wire.
        with self._send_lock(device_id):
            pass

    def active(self) -> set[int]:
        with self._lock:
            return set(self._fades)

    def _drop(self, device_id: int, fade: _Fade) -> None:
        with self._lock:
            if self._fades.get(device_id) is fade:
                del self._fades[device_id]

    def advance(self) -> None:
        with self._lock:
            batch = list(self._fades.items())
        for device_id, fade in batch:
            with self._send_lock(device_id):
                with self._lock:
                    # Skip if cancelled or replaced since the batch was taken.
                    if self._fades.get(device_id) is not fade or not fade.steps:
                        continue
                    state = fade.steps.pop(0)
                    finished = not fade.steps
                with self._db_lock:
                    ok = self.manager.send(device_id, state)
                if not ok:
                    log.warning("fade stopped for device %s: send failed", device_id)
                if finished or not ok:
                    self._drop(device_id, fade)

    def run_forever(self, stop: threading.Event) -> None:
        while not stop.wait(STEP_SECONDS):
            try:
                self.advance()
            except Exception:
                log.exception("fade step failed")
