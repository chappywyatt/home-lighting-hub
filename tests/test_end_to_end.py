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
def system(conn, fakes, add_device, fade_clock):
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
    fades = FadeEngine(manager_factory(fade_conn), clock=fade_clock)
    sched_conn = db.connect()
    loop = SchedulerLoop(sched_conn, Actions(sched_conn, manager_factory(sched_conn), fades),
                         loc_provider, lambda: now["t"])
    app = create_app(lambda: db.connect(check_same_thread=False), manager_factory, fades,
                     discovery, loc_provider)
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, fakes=fakes, loop=loop, now=now, fades=fades,
                              fade_clock=fade_clock)
    sched_conn.close()
    fade_conn.close()


def _setup_schedule(s, action="scene", fade_minutes=0):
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
        "offset_min": 0, "days": [0, 1, 2, 3, 4, 5, 6], "action": action,
        "scene_id": scene["id"], "group_id": None, "fade_minutes": fade_minutes}).json()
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


def test_offline_light_gives_partial_and_one_alert(system):
    sched = _setup_schedule(system)
    system.fakes[2].fail_next = 99
    assert system.loop.tick() == [sched["id"]]
    assert system.fakes[1].state.power is True  # the other light still changed
    assert system.fakes[2].state.power is False
    assert system.client.get("/api/schedules").json()[0]["last_result"] == "partial"
    alerts = system.client.get("/api/status").json()["alerts"]
    assert [a["kind"] for a in alerts] == ["schedule_fired"]
    assert "Evening lights" in alerts[0]["detail"]


def _run_fades(s, seconds=120):
    from hub.fades import STEP_SECONDS
    for _ in range(seconds // STEP_SECONDS):
        s.fade_clock.t += STEP_SECONDS
        s.fades.advance()


def test_scheduled_fade_with_offline_light_gives_partial_and_one_alert(system):
    sched = _setup_schedule(system, action="fade", fade_minutes=1)
    system.fakes[2].fail_next = 99
    assert system.loop.tick() == [sched["id"]]
    _run_fades(system)
    assert system.fades.active() == set()
    assert system.fakes[1].state == LightState(True, "white", brightness=60, temp=30)
    assert system.client.get("/api/schedules").json()[0]["last_result"] == "partial"
    alerts = system.client.get("/api/status").json()["alerts"]
    assert [(a["kind"], a["schedule_id"], a["device_id"]) for a in alerts] == [
        ("fade_failed", sched["id"], 2)]
    assert "Device 2" in alerts[0]["detail"]


def test_scheduled_fade_with_every_light_offline_is_failed(system):
    sched = _setup_schedule(system, action="fade", fade_minutes=1)
    system.fakes[1].fail_next = 99
    system.fakes[2].fail_next = 99
    system.loop.tick()
    _run_fades(system)
    assert system.client.get("/api/schedules").json()[0]["last_result"] == "failed"
    alerts = system.client.get("/api/status").json()["alerts"]
    assert sorted((a["kind"], a["device_id"]) for a in alerts) == [
        ("fade_failed", 1), ("fade_failed", 2)]
    assert all(a["schedule_id"] == sched["id"] for a in alerts)


def test_catch_up_failure_gives_one_alert_naming_the_light(system):
    _setup_schedule(system)
    system.fakes[2].fail_next = 99
    assert system.loop.catch_up() == [1]
    alerts = system.client.get("/api/status").json()["alerts"]
    assert [a["kind"] for a in alerts] == ["catch_up"]
    assert "Device 2" in alerts[0]["detail"] and "Device 1" not in alerts[0]["detail"]


def test_catch_up_success_logs_no_alert(system):
    _setup_schedule(system)
    assert sorted(system.loop.catch_up()) == [1, 2]
    assert system.client.get("/api/status").json()["alerts"] == []
