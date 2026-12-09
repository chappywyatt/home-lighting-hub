"""Is the system clock NTP-synchronised? Read from timedatectl, cached."""
import logging
import subprocess
import threading
import time
from typing import Callable

log = logging.getLogger(__name__)

CACHE_SECONDS = 60
_CMD = ["timedatectl", "show", "-p", "NTPSynchronized", "--value"]


def read_ntp_synced(run: Callable = subprocess.run) -> bool | None:
    """True/False from timedatectl; None when it is missing or answers oddly."""
    try:
        r = run(_CMD, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    value = (r.stdout or "").strip()
    return {"yes": True, "no": False}.get(value)


class ClockStatus:
    """Callable returning the cached sync status (thread-safe)."""

    def __init__(self, reader: Callable[[], bool | None] = read_ntp_synced,
                 monotonic: Callable[[], float] = time.monotonic):
        self.reader = reader
        self.monotonic = monotonic
        self._lock = threading.Lock()
        self._value: bool | None = None
        self._read_at: float | None = None

    def __call__(self) -> bool | None:
        with self._lock:
            now = self.monotonic()
            if self._read_at is None or now - self._read_at >= CACHE_SECONDS:
                try:
                    self._value = self.reader()
                except Exception:
                    log.exception("could not read clock sync status")
                    self._value = None
                self._read_at = now
            return self._value
