import tinytuya

from hub.devices.base import DeviceKeyInvalid, DeviceOffline
from hub.models import Device, LightState

SOCKET_TIMEOUT = 5
_KEY_ERR_CODES = {"914"}
_KEY_ERR_TEXT = ("decrypt", "key or version")


def _check(result) -> dict:
    """Raise on tinytuya error dicts; return the result otherwise."""
    if result is None:
        raise DeviceOffline("no response")
    if isinstance(result, dict) and ("Error" in result or "Err" in result):
        code = str(result.get("Err", ""))
        text = str(result.get("Error", ""))
        low = text.lower()
        if code in _KEY_ERR_CODES or any(t in low for t in _KEY_ERR_TEXT):
            raise DeviceKeyInvalid(text or code)
        raise DeviceOffline(text or code)
    return result


class TinyTuyaDriver:
    def __init__(self, device: Device, local_key: str):
        self.kind = device.kind
        cls = tinytuya.OutletDevice if device.kind == "plug" else tinytuya.BulbDevice
        self._dev = cls(device.tuya_id, device.address, local_key)
        self._dev.set_version(float(device.version))
        self._dev.set_socketTimeout(SOCKET_TIMEOUT)
        # DeviceManager owns retries and backoff; tinytuya's own (5 connects x 5 s
        # by default, plus payload re-sends) would stack under them.
        self._dev.set_socketRetryLimit(1)
        self._dev.set_socketRetryDelay(1)
        if hasattr(self._dev, "set_sendRetryLimit"):
            self._dev.set_sendRetryLimit(0)

    def _call(self, fn, *args, **kwargs):
        try:
            return _check(fn(*args, **kwargs))
        except (DeviceOffline, DeviceKeyInvalid):
            raise
        except Exception as e:  # sockets, timeouts, tinytuya RuntimeError
            raise DeviceOffline(str(e)) from e

    def set_state(self, state: LightState) -> None:
        d = self._dev
        if not state.power:
            self._call(d.turn_off)
        elif self.kind == "plug":
            self._call(d.turn_on)
        elif state.mode == "color":
            self._call(d.set_hsv, state.hue / 360, state.sat / 100, state.brightness / 100)
        else:
            self._call(d.set_white_percentage, brightness=state.brightness, colourtemp=state.temp)

    def get_state(self) -> LightState:
        d = self._dev
        status = self._call(d.status)
        if self.kind == "plug":
            return LightState(power=bool(status.get("dps", {}).get("1", False)))

        def parse():
            st = d.state()
            if "Error" in st:
                raise DeviceOffline(str(st["Error"]))
            power = bool(st.get("is_on"))
            vmax = d.dpset.get("value_max") or 1000
            if st.get("mode") == "colour" and st.get("colour"):
                h, s, v = tinytuya.BulbDevice.hexvalue_to_hsv(st["colour"], d.dpset.get("value_hexformat"))
                return LightState(power=power, mode="color", hue=round(h * 360) % 360,
                                  sat=round(s * 100), brightness=max(1, round(v * 100)))
            b = st.get("brightness")
            t = st.get("colourtemp")
            return LightState(power=power, mode="white",
                              brightness=max(1, round(100 * b / vmax)) if b is not None else 100,
                              temp=round(100 * t / vmax) if t is not None else 0)

        try:
            return parse()
        except (DeviceOffline, DeviceKeyInvalid):
            raise
        except Exception as e:
            raise DeviceOffline(str(e)) from e
