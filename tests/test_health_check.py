"""I2: the scheduler thread brings offline lights back (refresh, then relocate)."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from hub.devices.fake import FakeDriver
from hub.devices.manager import DeviceManager
from hub.fades import FadeEngine
from hub.actions import Actions
from hub.models import Location
from hub.scheduler import SchedulerLoop

LOC = Location(34.2143, -80.9740, "America/New_York")
NY = ZoneInfo("America/New_York")


@pytest.fixture
def setup(conn, add_device):
    add_device(id=1, address="10.0.0.1")
    add_device(id=2, kind="unsupported")
    add_device(id=3, needs_key=1)
    with conn:
        conn.execute("UPDATE devices SET online=0")
    # A device answers only at its "real" address.
    real = {"tuya1": "10.0.0.1", "tuya3": "10.0.0.3"}
    built = []

    def factory(device):
        built.append(device.id)
        d = FakeDriver(device.kind)
        if device.address != real.get(device.tuya_id):
            d.fail_next = 10**6
        return d

    relocations = []

    def relocate(c, device_id):
        relocations.append(device_id)
        tuya = c.execute("SELECT tuya_id FROM devices WHERE id=?", (device_id,)).fetchone()[0]
        with c:
            c.execute("UPDATE devices SET address=? WHERE id=?", (real[tuya], device_id))
        return True

    now = {"t": datetime(2026, 12, 7, 12, 0, tzinfo=NY)}
    mgr = DeviceManager(conn, factory, sleep=lambda s: None)
    loop = SchedulerLoop(conn, Actions(conn, mgr, FadeEngine(mgr)), lambda: LOC,
                         lambda: now["t"], relocate=relocate)
    return dict(loop=loop, now=now, real=real, relocations=relocations, built=built,
                online=lambda i: bool(conn.execute(
                    "SELECT online FROM devices WHERE id=?", (i,)).fetchone()[0]))


def test_offline_device_that_answers_again_comes_back_online(setup):
    setup["loop"].health_check()
    assert setup["online"](1) is True
    assert setup["relocations"] == []
    assert setup["online"](2) is False and setup["online"](3) is False  # never contacted
    assert 2 not in setup["built"] and 3 not in setup["built"]


def test_moved_device_is_relocated_once_per_ten_minutes(setup):
    setup["real"]["tuya1"] = "10.0.0.99"  # the router gave it a new address
    loop, now = setup["loop"], setup["now"]
    loop.health_check()
    assert setup["relocations"] == [1] and setup["online"](1) is True

    # It moves again and goes offline: refresh is retried each minute, but the slow
    # LAN scan runs at most once per 10 minutes per device.
    setup["real"]["tuya1"] = "10.0.0.50"
    loop.conn.execute("UPDATE devices SET online=0 WHERE id=1")
    loop.conn.execute("UPDATE devices SET address='10.0.0.77' WHERE id=1")
    setup["relocations"].clear()
    relocate = loop.relocate
    loop.relocate = lambda c, i: setup["relocations"].append(i) or False
    now["t"] += timedelta(minutes=1)
    loop.health_check()
    assert setup["relocations"] == []  # last scan for device 1 was 1 minute ago
    loop.relocate = relocate
    now["t"] += timedelta(minutes=10)
    loop.health_check()
    assert setup["relocations"] == [1] and setup["online"](1) is True


def test_health_check_is_throttled_to_once_a_minute(setup):
    loop, now = setup["loop"], setup["now"]
    assert loop.maybe_health_check() is True
    now["t"] += timedelta(seconds=20)
    assert loop.maybe_health_check() is False
    now["t"] += timedelta(seconds=40)
    assert loop.maybe_health_check() is True


def test_without_relocate_offline_device_stays_offline(conn, add_device):
    add_device(id=1)
    with conn:
        conn.execute("UPDATE devices SET online=0")

    def factory(device):
        d = FakeDriver(device.kind)
        d.fail_next = 10
        return d

    mgr = DeviceManager(conn, factory, sleep=lambda s: None)
    loop = SchedulerLoop(conn, Actions(conn, mgr, FadeEngine(mgr)), lambda: LOC,
                         lambda: datetime(2026, 12, 7, 12, 0, tzinfo=NY))
    loop.health_check()
    assert conn.execute("SELECT online FROM devices").fetchone()[0] == 0
