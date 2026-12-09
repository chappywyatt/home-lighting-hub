import pytest

from hub import db
from hub.devices.fake import FakeDriver
from hub.devices.manager import DeviceManager


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_DATA_DIR", str(tmp_path))
    c = db.connect()
    db.migrate(c)
    yield c
    c.close()


@pytest.fixture
def sleeps():
    return []


def insert_device(conn, id=1, kind="color_light", tuya_id=None, name=None,
                  address="192.168.1.10", version="3.3", needs_key=0):
    with conn:
        conn.execute(
            "INSERT INTO devices(id, tuya_id, name, address, version, kind, needs_key) "
            "VALUES (?,?,?,?,?,?,?)",
            (id, tuya_id or f"tuya{id}", name or f"Device {id}", address, version, kind, needs_key),
        )


@pytest.fixture
def add_device(conn):
    def _add(**kw):
        insert_device(conn, **kw)
    return _add


@pytest.fixture
def fakes():
    return {}


@pytest.fixture
def make_mgr(conn, fakes, sleeps):
    def _make():
        def factory(device):
            if device.id not in fakes:
                fakes[device.id] = FakeDriver(device.kind)
            return fakes[device.id]
        return DeviceManager(conn, factory, sleep=sleeps.append)
    return _make


@pytest.fixture
def mgr(make_mgr, add_device):
    add_device(id=1, kind="color_light")
    return make_mgr()


@pytest.fixture
def fake(mgr, fakes):
    mgr.get(1)
    mgr.refresh(1)  # materialises the driver for device 1
    return fakes[1]


@pytest.fixture
def mgr_with_unsupported(make_mgr, add_device):
    add_device(id=1, kind="unsupported")
    return make_mgr()


@pytest.fixture
def mgr_with_plug(make_mgr, add_device):
    add_device(id=1, kind="plug")
    return make_mgr()
