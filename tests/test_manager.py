import pytest

from hub import events
from hub.models import LightState


def test_send_success_marks_online_and_caches(mgr, fake):
    assert mgr.send(1, LightState(power=True, brightness=50)) is True
    assert mgr.get(1).online and mgr.get(1).last_state.brightness == 50


def test_send_retries_then_succeeds(mgr, fake, sleeps):
    fake.fail_next = 2
    assert mgr.send(1, LightState(power=True)) is True
    assert sleeps == [1, 3]


def test_send_gives_up_marks_offline_and_logs(mgr, fake, sleeps, conn):
    fake.fail_next = 99
    assert mgr.send(1, LightState(power=True)) is False
    assert sleeps == [1, 3, 9] and mgr.get(1).online is False
    assert events.unacknowledged_failures(conn)[0]["kind"] == "command_failed"


def test_key_invalid_flags_device_without_retry(mgr, fake, sleeps, conn):
    fake.key_invalid = True
    assert mgr.send(1, LightState(power=True)) is False
    assert sleeps == [] and mgr.get(1).needs_key is True
    assert events.unacknowledged_failures(conn)[0]["kind"] == "key_invalid"


def test_needs_key_device_is_not_called(mgr, fake, conn):
    conn.execute("UPDATE devices SET needs_key=1 WHERE id=1")
    assert mgr.send(1, LightState(power=True)) is False
    assert fake.sent == []


def test_unsupported_device_is_never_called(mgr_with_unsupported, fakes):
    assert mgr_with_unsupported.send(1, LightState(power=True)) is False
    assert fakes == {}


def test_plug_receives_power_only(mgr_with_plug, fakes):
    mgr_with_plug.send(1, LightState(power=True, mode="color", hue=120, sat=100))
    assert fakes[1].sent[-1] == LightState(power=True)


def test_get_unknown_raises(mgr):
    with pytest.raises(KeyError):
        mgr.get(99)


def test_list(mgr):
    assert [d.id for d in mgr.list()] == [1]


def test_refresh_success_updates_state(mgr, fake):
    fake.state = LightState(power=True, brightness=33)
    assert mgr.refresh(1) == LightState(power=True, brightness=33)
    assert mgr.get(1).online and mgr.get(1).last_state.brightness == 33


def test_refresh_offline_returns_none_and_marks_offline(mgr, fake):
    fake.fail_next = 1
    assert mgr.refresh(1) is None
    assert mgr.get(1).online is False


def test_refresh_key_invalid_flags_and_logs(mgr, fake, conn):
    fake.key_invalid = True
    assert mgr.refresh(1) is None
    assert mgr.get(1).needs_key is True
    assert events.recent(conn)[0]["kind"] == "key_invalid"


def _mgr(conn, sleeps, factory):
    from hub.devices.manager import DeviceManager
    return DeviceManager(conn, factory, sleep=sleeps.append)


def test_driver_rebuilt_after_key_invalid_and_resync(conn, sleeps, add_device):
    from hub.devices.fake import FakeDriver
    add_device(id=1)
    built = []

    def factory(device):
        d = FakeDriver(device.kind)
        d.key_invalid = len(built) == 0
        built.append(d)
        return d

    m = _mgr(conn, sleeps, factory)
    assert m.send(1, LightState(power=True)) is False
    assert m.get(1).needs_key
    conn.execute("UPDATE devices SET needs_key=0 WHERE id=1")
    assert m.send(1, LightState(power=True)) is True
    assert len(built) == 2


def test_driver_rebuilt_when_address_changes(conn, sleeps, add_device):
    from hub.devices.fake import FakeDriver
    add_device(id=1)
    built = []
    m = _mgr(conn, sleeps, lambda d: built.append(d.address) or FakeDriver(d.kind))
    m.send(1, LightState(power=True))
    m.send(1, LightState(power=True))
    conn.execute("UPDATE devices SET address='10.9.9.9' WHERE id=1")
    m.send(1, LightState(power=True))
    assert built == ["192.168.1.10", "10.9.9.9"]


def test_forget_drops_cached_driver(conn, sleeps, add_device):
    from hub.devices.fake import FakeDriver
    add_device(id=1)
    built = []
    m = _mgr(conn, sleeps, lambda d: built.append(1) or FakeDriver(d.kind))
    m.send(1, LightState(power=True))
    m.forget(1)
    m.send(1, LightState(power=True))
    assert len(built) == 2


def test_factory_missing_key_flags_needs_key(conn, sleeps, add_device):
    add_device(id=1)

    def factory(device):
        raise KeyError("no local key")

    m = _mgr(conn, sleeps, factory)
    assert m.send(1, LightState(power=True)) is False
    assert sleeps == [] and m.get(1).needs_key
    assert events.unacknowledged_failures(conn)[0]["kind"] == "key_invalid"
    conn.execute("UPDATE devices SET needs_key=0 WHERE id=1")
    assert m.refresh(1) is None and m.get(1).needs_key


def test_factory_other_error_is_offline(conn, sleeps, add_device):
    add_device(id=1)

    def factory(device):
        raise RuntimeError("boom")

    m = _mgr(conn, sleeps, factory)
    assert m.send(1, LightState(power=True)) is False
    assert m.get(1).online is False and not m.get(1).needs_key
    assert events.unacknowledged_failures(conn)[0]["kind"] == "command_failed"
    assert m.refresh(1) is None


def test_white_light_gets_color_converted_to_white(conn, sleeps, add_device, fakes):
    from hub.devices.fake import FakeDriver
    add_device(id=1, kind="white_light")
    m = _mgr(conn, sleeps, lambda d: fakes.setdefault(d.id, FakeDriver(d.kind)))
    m.send(1, LightState(power=True, mode="color", hue=120, sat=100, brightness=40))
    assert fakes[1].sent[-1] == LightState(power=True, mode="white", brightness=40)


def test_driver_rebuilt_when_kind_changes(conn, sleeps, add_device):
    from hub.devices.fake import FakeDriver
    add_device(id=1)
    built = []
    m = _mgr(conn, sleeps, lambda d: built.append(d.kind) or FakeDriver(d.kind))
    m.send(1, LightState(power=True))
    conn.execute("UPDATE devices SET kind='white_light' WHERE id=1")
    m.send(1, LightState(power=True))
    assert built == ["color_light", "white_light"]


def test_driver_rebuilt_when_ident_changes(conn, sleeps, add_device):
    from hub.devices.fake import FakeDriver
    from hub.devices.manager import DeviceManager
    add_device(id=1)
    built, fp = [], {"v": "a"}
    m = DeviceManager(conn, lambda d: built.append(1) or FakeDriver(d.kind),
                      sleep=sleeps.append, ident=lambda d: fp["v"])
    m.send(1, LightState(power=True))
    m.send(1, LightState(power=True))
    fp["v"] = "b"
    m.send(1, LightState(power=True))
    assert len(built) == 2


def test_send_without_retry_tries_once_and_does_not_sleep(mgr, fake, sleeps):
    fake.fail_next = 1
    assert mgr.send(1, LightState(power=True), retry=False) is False
    assert sleeps == [] and mgr.get(1).online is False
    assert mgr.send(1, LightState(power=True), retry=False) is True
    assert mgr.get(1).online is True
