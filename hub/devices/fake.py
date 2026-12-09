from hub.devices.base import DeviceKeyInvalid, DeviceOffline
from hub.models import LightState


class FakeDriver:
    def __init__(self, kind: str = "color_light"):
        self.kind = kind
        self.state = LightState(power=False)
        self.sent: list[LightState] = []
        self.fail_next = 0
        self.key_invalid = False

    def _check(self) -> None:
        if self.key_invalid:
            raise DeviceKeyInvalid("fake key invalid")
        if self.fail_next > 0:
            self.fail_next -= 1
            raise DeviceOffline("fake offline")

    def get_state(self) -> LightState:
        self._check()
        return self.state

    def set_state(self, state: LightState) -> None:
        self._check()
        self.sent.append(state)
        self.state = state
