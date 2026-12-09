"""Real app + real scheduler loop + fake drivers + fake clock, set up through the HTTP API."""
from datetime import datetime, timedelta
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from hub import db
from hub.actions import Actions
from hub.api.app import create_app
from hub.api.deps import load_location
from hub.devices import discovery
from hub.devices.fake import FakeDriver
from hub.devices.manager import DeviceManager
from hub.fades import FadeEngine
from hub.models import LightState
from hub.scheduler import SchedulerLoop

TZ = ZoneInfo("America/New_York")


@pytest.fixture
def system(conn, fakes, add_device):
    add_device(id=1, kind="color_light")
    add_device(id=2, kind="color_light")
    now = {"t": datetime(2026, 6, 15, 18, 0, tzinfo=TZ)}

    def factory(device):
        if device.id not in fakes:
            fakes[device.id] = FakeDriver(device.kind)
        return fakes[device.id]

    def manager_factory(c):
        return DeviceManager(c, factory, sleep=lambda s: None)

    def loc_provider():
        c = db.connect()
        try:
            return load_location(c)
        finally:
            c.close()

    fade_conn = db.connect(check_same_thread=False)
    fades = FadeEngine(manager_factory(fade_conn))
    sched_conn = db.connect()
    loop = SchedulerLoop(sched_conn, Actions(sched_conn, manager_factory(sched_conn), fades),
                         loc_provider, lambda: now["t"])
    app = create_app(lambda: db.connect(check_same_thread=False), manager_factory, fades,
                     discovery, loc_provider)
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, fakes=fakes, loop=loop, now=now)
    sched_conn.close()
    fade_conn.close()


def _setup_schedule(s):
    c = s.client
    gid = c.post("/api/groups", json={"name": "Living room"}).json()["id"]
    for d in (1, 2):
        assert c.patch(f"/api/devices/{d}", json={"group_id": gid}).status_code == 200
    warm = {"power": True, "mode": "white", "brightness": 60, "temp": 30}
    assert c.post("/api/devices/1/state", json=warm).json() == {"ok": True}
    assert c.post("/api/devices/2/state", json={**warm, "brightness": 40}).json() == {"ok": True}
    scene = c.post("/api/scenes/capture", json={"name": "Evening", "group_id": gid}).json()
    # Lights get changed by hand afterwards, so the schedule has something to restore.
    for d in (1, 2):
        c.post(f"/api/devices/{d}/state", json={"power": False})
    fire = (s.now["t"] + timedelta(minutes=1)).strftime("%H:%M")
    sched = c.post("/api/schedules", json={
        "name": "Evening lights", "enabled": True, "trigger": "fixed", "time": fire,
        "offset_min": 0, "days": [0, 1, 2, 3, 4, 5, 6], "action": "scene",
        "scene_id": scene["id"], "group_id": None, "fade_minutes": 0}).json()
    s.loop.tick()  # sets last_tick
    s.now["t"] += timedelta(minutes=2)
    return sched


def test_schedule_applies_scene_and_reports_ok(system):
    sched = _setup_schedule(system)
    assert system.loop.tick() == [sched["id"]]
    assert system.fakes[1].state == LightState(True, "white", brightness=60, temp=30)
    assert system.fakes[2].state == LightState(True, "white", brightness=40, temp=30)
    listed = system.client.get("/api/schedules").json()
    assert [x["last_result"] for x in listed] == ["ok"]
    assert system.client.get("/api/status").json()["alerts"] == []


def test_offline_light_gives_partial_and_alerts(system):
    sched = _setup_schedule(system)
    system.fakes[2].fail_next = 99
    assert system.loop.tick() == [sched["id"]]
    assert system.fakes[1].state.power is True  # the other light still changed
    assert system.fakes[2].state.power is False
    assert system.client.get("/api/schedules").json()[0]["last_result"] == "partial"
    alerts = system.client.get("/api/status").json()["alerts"]
    # One alert from the device layer and one from the schedule, each exactly once.
    assert sorted(a["kind"] for a in alerts) == ["command_failed", "schedule_fired"]
    fired = next(a for a in alerts if a["kind"] == "schedule_fired")
    assert "Evening lights" in fired["detail"]
