from typing import Protocol

from hub.models import LightState


class DeviceOffline(Exception):
    """Device unreachable, timed out, or returned a non-key error."""


class DeviceKeyInvalid(Exception):
    """Device rejected our local key (stale key or wrong protocol version)."""


class DeviceDriver(Protocol):
    def get_state(self) -> LightState: ...

    def set_state(self, state: LightState) -> None: ...
