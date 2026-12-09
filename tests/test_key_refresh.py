"""C1: a key refresh (re-pair + Sync) reaches every DeviceManager, including long-lived ones."""
from hub import db, secrets_store
from hub.devices import discovery
from hub.devices.base import DeviceKeyInvalid
from hub.devices.manager import DeviceManager
from hub.main import key_fingerprint
from hub.models import LightState

REAL_KEY = {"t1": "k1"}  # the key the physical device currently accepts


class KeyedDriver:
    def __init__(self, key):
        self.key = key

    def set_state(self, state):
        if self.key != REAL_KEY["t1"]:
            raise DeviceKeyInvalid("914")

    def get_state(self):
        return LightState(True)


def factory(device):  # same shape as hub.main.driver_factory
    key = secrets_store.local_key(device.tuya_id)
    if not key:
        raise LookupError("no local key")
    return KeyedDriver(key)


class Cloud:
    def getdevices(self):
        return [{"id": "t1", "name": "Strip", "category": "dj", "key": REAL_KEY["t1"]}]


import pytest

_OPEN = []


@pytest.fixture(autouse=True)
def _close_conns():
    yield
    while _OPEN:
        _OPEN.pop().close()


def _mgr():
    c = db.connect()
    _OPEN.append(c)
    return DeviceManager(c, factory, sleep=lambda s: None, ident=key_fingerprint)


def needs_key(conn):
    return conn.execute("SELECT needs_key FROM devices WHERE id=1").fetchone()[0]


def test_resync_reaches_long_lived_and_per_request_managers(conn):
    REAL_KEY["t1"] = "k1"
    secrets_store.save({"tuya_cloud": {"region": "us", "access_id": "a", "access_secret": "s"}})
    discovery.sync_keys(conn, cloud=Cloud())
    with conn:
        conn.execute("INSERT INTO devices(id, tuya_id, name, address, version, kind) "
                     "VALUES (1, 't1', 'Strip', '10.0.0.5', '3.3', 'color_light')")
    scheduler_mgr = _mgr()  # long-lived, caches its driver
    assert scheduler_mgr.send(1, LightState(True)) is True

    REAL_KEY["t1"] = "k2"  # device re-paired in Smart Life
    discovery.sync_keys(conn, cloud=Cloud())  # user taps Sync
    assert _mgr().send(1, LightState(True)) is True  # per-request manager
    # The long-lived manager must not keep using the stale driver.
    assert scheduler_mgr.send(1, LightState(True)) is True
    assert needs_key(conn) == 0


def test_second_sync_clears_needs_key_even_when_key_unchanged(conn):
    REAL_KEY["t1"] = "k1"
    secrets_store.save({"tuya_cloud": {"region": "us", "access_id": "a", "access_secret": "s"}})
    discovery.sync_keys(conn, cloud=Cloud())
    with conn:
        conn.execute("INSERT INTO devices(id, tuya_id, name, address, version, kind, needs_key) "
                     "VALUES (1, 't1', 'Strip', '10.0.0.5', '3.3', 'color_light', 1)")
    discovery.sync_keys(conn, cloud=Cloud())  # key unchanged
    assert needs_key(conn) == 0
    assert _mgr().send(1, LightState(True)) is True


def test_fingerprint_is_not_the_key(conn):
    secrets_store.set_local_key("t1", "secretkey")
    from hub.models import Device
    d = Device(id=1, tuya_id="t1", name="x", address="a", version="3.3", kind="color_light",
               group_id=None, online=True, needs_key=False, last_state=None)
    fp = key_fingerprint(d)
    assert fp and "secretkey" not in str(fp)
    secrets_store.set_local_key("t1", "other")
    assert key_fingerprint(d) != fp
    d2 = Device(**{**d.__dict__, "tuya_id": "none"})
    assert key_fingerprint(d2) is None
