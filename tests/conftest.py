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


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


@pytest.fixture
def fade_clock():
    return FakeClock()


@pytest.fixture
def tick(fade_clock):
    """Move the fade clock on by one step, then advance the engine."""
    from hub.fades import STEP_SECONDS

    def _tick(engine, seconds=STEP_SECONDS):
        fade_clock.t += seconds
        engine.advance()
    return _tick


@pytest.fixture
def engine(mgr, add_device, fade_clock):
    from hub.fades import FadeEngine
    add_device(id=2, kind="color_light")
    return FadeEngine(mgr, clock=fade_clock)


@pytest.fixture
def engine_with_plug(mgr_with_plug, fade_clock):
    from hub.fades import FadeEngine
    return FadeEngine(mgr_with_plug, clock=fade_clock)


SCENE_STATES = {
    1: '{"brightness": 60, "hue": 0, "mode": "white", "power": true, "sat": 0, "temp": 30}',
    2: '{"brightness": 40, "hue": 200, "mode": "color", "power": true, "sat": 50, "temp": 0}',
}


@pytest.fixture
def actions(conn, mgr, engine, fakes):
    """Group 1 holds color lights 1 and 2; scene 1 sets both. Drivers are materialised."""
    from hub.actions import Actions
    with conn:
        conn.execute("INSERT INTO groups(id, name) VALUES (1, 'Living room')")
        conn.execute("UPDATE devices SET group_id=1 WHERE id IN (1, 2)")
        conn.execute("INSERT INTO scenes(id, name) VALUES (1, 'Evening')")
        conn.executemany("INSERT INTO scene_states(scene_id, device_id, state) VALUES (1,?,?)",
                         list(SCENE_STATES.items()))
    mgr.refresh(1)
    mgr.refresh(2)
    return Actions(conn, mgr, engine)
