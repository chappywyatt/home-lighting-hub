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
    assert fakes.get(1) is None or fakes[1].sent == []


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
