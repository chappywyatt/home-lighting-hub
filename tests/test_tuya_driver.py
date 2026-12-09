from unittest.mock import MagicMock

import pytest

import hub.devices.tuya as tuya_mod
from hub.devices.base import DeviceKeyInvalid, DeviceOffline
from hub.devices.tuya import TinyTuyaDriver
from hub.models import Device, LightState


def dev(kind="color_light"):
    return Device(1, "abc", "L", "10.0.0.5", "3.3", kind, None, True, False, None)


@pytest.fixture
def bulb(monkeypatch):
    cls = MagicMock()
    monkeypatch.setattr(tuya_mod.tinytuya, "BulbDevice", cls)
    monkeypatch.setattr(tuya_mod.tinytuya, "OutletDevice", MagicMock())
    return cls.return_value


def test_setup(bulb, monkeypatch):
    TinyTuyaDriver(dev(), "key")
    bulb.set_version.assert_called_with(3.3)
    bulb.set_socketTimeout.assert_called_with(5)
    # The manager owns retries: tinytuya makes one connection attempt, sends once.
    bulb.set_socketRetryLimit.assert_called_with(1)
    bulb.set_socketRetryDelay.assert_called_with(1)
    bulb.set_sendRetryLimit.assert_called_with(0)


def test_color_maps_to_hsv(bulb):
    bulb.set_hsv.return_value = {"dps": {}}
    TinyTuyaDriver(dev(), "k").set_state(LightState(power=True, mode="color", hue=180, sat=50, brightness=80))
    bulb.set_hsv.assert_called_once_with(0.5, 0.5, 0.8)


def test_white_maps_to_percentage(bulb):
    bulb.set_white_percentage.return_value = {"dps": {}}
    TinyTuyaDriver(dev("white_light"), "k").set_state(LightState(power=True, mode="white", brightness=40, temp=70))
    bulb.set_white_percentage.assert_called_once_with(brightness=40, colourtemp=70)


def test_power_off_uses_turn_off(bulb):
    bulb.turn_off.return_value = {"dps": {}}
    TinyTuyaDriver(dev(), "k").set_state(LightState(power=False))
    bulb.turn_off.assert_called_once()
    bulb.set_hsv.assert_not_called()


def test_key_error_raises_key_invalid(bulb):
    bulb.turn_off.return_value = {"Error": "Check device key or version", "Err": "914", "Payload": None}
    with pytest.raises(DeviceKeyInvalid):
        TinyTuyaDriver(dev(), "k").set_state(LightState(power=False))


def test_decrypt_text_raises_key_invalid(bulb):
    bulb.status.return_value = {"Error": "Unable to decrypt payload", "Err": "904"}
    with pytest.raises(DeviceKeyInvalid):
        TinyTuyaDriver(dev(), "k").get_state()


def test_timeout_raises_offline(bulb):
    bulb.status.return_value = {"Error": "Timeout Waiting for Device", "Err": "902"}
    with pytest.raises(DeviceOffline):
        TinyTuyaDriver(dev(), "k").get_state()


def test_exception_raises_offline(bulb):
    bulb.turn_on.side_effect = OSError("no route")
    bulb.set_white_percentage.side_effect = OSError("no route")
    with pytest.raises(DeviceOffline):
        TinyTuyaDriver(dev(), "k").set_state(LightState(power=True))


def test_plug_uses_outlet_device(monkeypatch):
    outlet = MagicMock()
    bulb_cls = MagicMock()
    monkeypatch.setattr(tuya_mod.tinytuya, "BulbDevice", bulb_cls)
    monkeypatch.setattr(tuya_mod.tinytuya, "OutletDevice", outlet)
    outlet.return_value.turn_on.return_value = {"dps": {"1": True}}
    TinyTuyaDriver(dev("plug"), "k").set_state(LightState(power=True))
    outlet.return_value.turn_on.assert_called_once()
    bulb_cls.assert_not_called()


def test_get_state_plug(monkeypatch):
    outlet = MagicMock()
    monkeypatch.setattr(tuya_mod.tinytuya, "OutletDevice", outlet)
    outlet.return_value.status.return_value = {"dps": {"1": True}}
    assert TinyTuyaDriver(dev("plug"), "k").get_state().power is True


def test_get_state_color_light(bulb):
    bulb.status.return_value = {"dps": {"20": True}}
    bulb.state.return_value = {"is_on": True, "mode": "colour", "brightness": 500, "colourtemp": 0, "colour": "00b403e803e8"}
    bulb.dpset = {"value_max": 1000, "value_hexformat": "hsv16"}
    tuya_mod.tinytuya.BulbDevice.hexvalue_to_hsv.return_value = (0.5, 1.0, 1.0)
    s = TinyTuyaDriver(dev(), "k").get_state()
    assert s.power is True and s.mode == "color" and s.hue == 180 and s.sat == 100


def test_unrelated_key_text_is_offline(bulb):
    bulb.status.return_value = {"Error": "Unexpected key in payload", "Err": "904"}
    with pytest.raises(DeviceOffline):
        TinyTuyaDriver(dev(), "k").get_state()
