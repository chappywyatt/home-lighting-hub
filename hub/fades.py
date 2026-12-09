"""Gradual transitions: pure step generation plus a thread-safe fade engine."""
import logging
import threading
import time
from dataclasses import replace
from typing import Callable

from hub import events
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


class _Run:
    """The lights started together by one `start` call (e.g. one schedule firing)."""
    __slots__ = ("schedule_id", "devices", "failed")

    def __init__(self, schedule_id: int | None, devices: set[int]):
        self.schedule_id = schedule_id
        self.devices = devices
        self.failed: set[int] = set()


class _Fade:
    """One device's running fade. Identity matters: a replaced fade is a new object.

    Steps are sent by elapsed time, not by count: `advance` sends the step due now
    and skips any that a slow send or a stalled thread made it miss.
    """
    __slots__ = ("steps", "started", "sent", "misses", "run")

    def __init__(self, steps: list[LightState], started: float, run: _Run):
        self.steps = steps
        self.started = started
        self.run = run
        self.sent = -1  # index of the last step sent
        self.misses = 0  # consecutive failed steps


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

    Each step is one attempt (no retry, no backoff): a missed step is followed by
    the next. A device is dropped from its fade after MAX_MISSES consecutive missed
    steps, when its final step fails, or as soon as its key is rejected. A dropped
    device logs a "fade_failed" event; if the fade was started by a schedule, that
    schedule's last_result becomes "partial", or "failed" once every light in that
    run has failed (Ruling R16).
    """

    MAX_MISSES = 3

    def __init__(self, manager: DeviceManager, clock: Callable[[], float] = time.monotonic):
        self.manager = manager
        self.clock = clock
        self._lock = threading.Lock()
        self._db_lock = threading.RLock()
        self._fades: dict[int, _Fade] = {}
        self._send_locks: dict[int, threading.Lock] = {}

    def _send_lock(self, device_id: int) -> threading.Lock:
        with self._lock:
            return self._send_locks.setdefault(device_id, threading.Lock())

    def start(self, targets: dict[int, LightState], minutes: int,
              schedule_id: int | None = None) -> None:
        """Start (or replace) fades. May wait behind an in-flight send: holds `_db_lock`."""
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
                start = device.last_state
                if not target.power and (start is None or not start.power):
                    # last_state may be stale or unknown: still send one off command.
                    planned[device_id] = [target]
                else:
                    planned[device_id] = fade_steps(start, target, steps)
        now = self.clock()
        run = _Run(schedule_id, set(planned))
        with self._lock:
            self._fades.update({i: _Fade(st, now, run) for i, st in planned.items()})

    def cancel(self, device_id: int) -> None:
        with self._lock:
            self._fades.pop(device_id, None)
        # Wait for any step to this device that is already on the wire.
        with self._send_lock(device_id):
            pass

    def active(self) -> set[int]:
        with self._lock:
            return set(self._fades)

    def _drop(self, device_id: int, fade: _Fade) -> bool:
        """Remove `fade` if it is still the device's current fade; True if it was."""
        with self._lock:
            if self._fades.get(device_id) is fade:
                del self._fades[device_id]
                return True
            return False

    def _sendable(self, device_id: int) -> bool:
        try:
            device = self.manager.get(device_id)
        except KeyError:
            return False
        return device.kind != "unsupported" and not device.needs_key

    def advance(self) -> None:
        with self._lock:
            batch = list(self._fades.items())
        for device_id, fade in batch:
            with self._send_lock(device_id):
                with self._lock:
                    # Skip if cancelled or replaced since the batch was taken.
                    if self._fades.get(device_id) is not fade:
                        continue
                    last = len(fade.steps) - 1
                    due = min(last, int((self.clock() - fade.started) // STEP_SECONDS))
                    if due <= fade.sent:
                        continue
                    fade.sent = due
                    state = fade.steps[due]
                with self._db_lock:
                    ok = self.manager.send(device_id, state, retry=False)
                    gone = not ok and not self._sendable(device_id)
                if ok:
                    fade.misses = 0
                    if due == last:
                        self._drop(device_id, fade)
                    continue
                fade.misses += 1
                if due == last or gone or fade.misses >= self.MAX_MISSES:
                    if self._drop(device_id, fade):
                        log.warning("fade stopped for device %s: send failed", device_id)
                        self._record_failure(device_id, fade.run)

    def _record_failure(self, device_id: int, run: _Run) -> None:
        with self._lock:
            run.failed.add(device_id)
            all_failed = run.failed >= run.devices
        try:
            with self._db_lock:
                conn = self.manager.conn
                row = conn.execute("SELECT name FROM devices WHERE id=?", (device_id,)).fetchone()
                name = row["name"] if row else f"device {device_id}"
                events.log(conn, "fade_failed", False,
                           detail=f"{name}: fade stopped, the light did not respond",
                           schedule_id=run.schedule_id, device_id=device_id)
                if run.schedule_id is not None:
                    with conn:
                        conn.execute("UPDATE schedules SET last_result=? WHERE id=?",
                                     ("failed" if all_failed else "partial", run.schedule_id))
        except Exception:
            log.exception("could not record fade failure for device %s", device_id)

    def run_forever(self, stop: threading.Event) -> None:
        while not stop.wait(STEP_SECONDS):
            try:
                self.advance()
            except Exception:
                log.exception("fade step failed")
