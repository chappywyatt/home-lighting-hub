import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from hub import db, events, secrets_store
from hub.api.deps import load_location
from hub.devices import discovery as real_discovery
from hub.devices.fake import FakeDriver
from hub.devices.manager import DeviceManager
from hub.fades import FadeEngine
from hub.models import LightState


def _not_found(conn, tuya_id, **kw):
    raise ValueError("not found on network")


@pytest.fixture
def disc():
    return SimpleNamespace(
        sync_keys=real_discovery.sync_keys,
        candidates=lambda conn, **kw: [],
        add=_not_found,
    )


@pytest.fixture
def static_dir(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<html>hub index</html>")
    (d / "assets" / "app.js").write_text("console.log('hub')")
    return d


@pytest.fixture
def hub(conn, fakes, sleeps, disc, static_dir):
    def factory(device):
        if device.id not in fakes:
            fakes[device.id] = FakeDriver(device.kind)
        return fakes[device.id]

    def manager_factory(c):
        return DeviceManager(c, factory, sleep=sleeps.append)

    def loc_provider():  # as in production: settings read from a fresh connection
        c = db.connect()
        try:
            return load_location(c)
        finally:
            c.close()

    fade_conn = db.connect(check_same_thread=False)
    fades = FadeEngine(manager_factory(fade_conn))
    from hub.api.app import create_app
    clock = {"synced": True}
    app = create_app(lambda: db.connect(check_same_thread=False), manager_factory, fades,
                     disc, loc_provider, static_dir=static_dir,
                     clock_synced=lambda: clock["synced"])
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, fades=fades, fakes=fakes, conn=conn, clock=clock)
    fade_conn.close()


@pytest.fixture
def client(hub):
    return hub.client


@pytest.fixture
def living(conn, add_device):
    """Group 1 'Living room' with color light 1 and color light 2."""
    add_device(id=1, kind="color_light")
    add_device(id=2, kind="color_light")
    with conn:
        conn.execute("INSERT INTO groups(id, name) VALUES (1, 'Living room')")
        conn.execute("UPDATE devices SET group_id=1 WHERE id IN (1, 2)")


def state(**kw):
    base = {"power": True, "mode": "white", "hue": 0, "sat": 0, "brightness": 100, "temp": 0}
    base.update(kw)
    return base


# --- devices -----------------------------------------------------------------

def test_list_devices_never_exposes_keys(client, add_device):
    add_device(id=1, kind="color_light", tuya_id="abc123")
    secrets_store.set_local_key("abc123", "SUPERSECRETKEY99")
    r = client.get("/api/devices")
    assert r.status_code == 200
    assert "SUPERSECRETKEY99" not in r.text
    assert "key" not in {k for d in r.json() for k in d if k != "needs_key"}
    d = r.json()[0]
    assert d["id"] == 1 and d["tuya_id"] == "abc123" and d["kind"] == "color_light"
    assert d["last_state"] is None and d["needs_key"] is False and d["online"] is True


def test_set_state_merges_partial(client, living, hub):
    r = client.post("/api/devices/1/state", json=state(mode="color", hue=200, sat=80,
                                                       brightness=90))
    assert r.json() == {"ok": True}
    r = client.post("/api/devices/1/state", json={"brightness": 40})
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert hub.fakes[1].state == LightState(True, "color", hue=200, sat=80, brightness=40)
    got = client.get("/api/devices").json()[0]["last_state"]
    assert got == state(mode="color", hue=200, sat=80, brightness=40)


def test_set_state_without_prior_state_defaults_to_on(client, living, hub):
    assert client.post("/api/devices/1/state", json={"brightness": 40}).json() == {"ok": True}
    assert hub.fakes[1].state == LightState(True, brightness=40)


@pytest.mark.parametrize("body", [{"brightness": 0}, {"brightness": 101}, {"hue": 360},
                                  {"hue": -1}, {"sat": 101}, {"temp": 101},
                                  {"mode": "disco"}])
def test_set_state_validation(client, living, body):
    assert client.post("/api/devices/1/state", json=body).status_code == 422


def test_set_state_unknown_device_is_404(client):
    assert client.post("/api/devices/99/state", json={"power": True}).status_code == 404


def test_manual_state_cancels_fade(client, living, hub):
    hub.fades.start({1: LightState(True, brightness=80), 2: LightState(True, brightness=80)}, 1)
    assert client.get("/api/status").json()["fading"] == [1, 2]
    assert client.post("/api/devices/1/state", json={"brightness": 5}).json() == {"ok": True}
    fading = client.get("/api/status").json()["fading"]
    assert 1 not in fading and fading == [2]
    hub.fades.advance()
    assert hub.fakes[1].state.brightness == 5


def test_patch_and_delete_device(client, living, conn):
    with conn:
        conn.execute("INSERT INTO scenes(id, name) VALUES (1, 'S')")
        conn.execute("INSERT INTO scene_states VALUES (1, 1, ?)", (LightState(True).to_json(),))
    r = client.patch("/api/devices/1", json={"name": "Lamp", "group_id": None})
    assert r.status_code == 200
    assert r.json()["name"] == "Lamp" and r.json()["group_id"] is None
    r = client.patch("/api/devices/1", json={"group_id": 1})
    assert r.json()["group_id"] == 1 and r.json()["name"] == "Lamp"
    assert client.patch("/api/devices/1", json={"group_id": 42}).status_code == 404
    assert client.patch("/api/devices/99", json={"name": "x"}).status_code == 404
    assert client.delete("/api/devices/1").status_code == 204
    assert [d["id"] for d in client.get("/api/devices").json()] == [2]
    assert client.get("/api/scenes").json()[0]["states"] == {}
    assert client.delete("/api/devices/1").status_code == 404


def test_add_device_errors(client, disc):
    assert client.post("/api/devices", json={"tuya_id": "x"}).status_code == 404

    def already(conn, tuya_id, **kw):
        raise ValueError("already added")
    disc.add = already
    assert client.post("/api/devices", json={"tuya_id": "x"}).status_code == 409


def test_add_device_returns_device(client, disc):
    def add(conn, tuya_id, **kw):
        with conn:
            conn.execute("INSERT INTO devices(id, tuya_id, name, address, version, kind) "
                         "VALUES (7, ?, 'Plug', '10.0.0.7', '3.3', 'plug')", (tuya_id,))
        return DeviceManager(conn, None).get(7)
    disc.add = add
    r = client.post("/api/devices", json={"tuya_id": "plug7"})
    assert r.status_code == 200
    assert r.json()["id"] == 7 and r.json()["tuya_id"] == "plug7"


def test_sync_without_credentials_is_400(client):
    r = client.post("/api/devices/sync")
    assert r.status_code == 400
    assert r.json() == {"detail": "Tuya credentials not set"}


def test_sync_cloud_error_is_502(client, disc):
    def boom(conn, cloud=None):
        raise real_discovery.CloudError("Tuya cloud error: secret-ish detail")
    disc.sync_keys = boom
    r = client.post("/api/devices/sync")
    assert r.status_code == 502 and "secret-ish" not in r.text


def test_sync_returns_candidates(client, disc):
    calls = []
    disc.sync_keys = lambda conn, cloud=None: calls.append("sync") or []
    disc.candidates = lambda conn, **kw: [{"tuya_id": "t1", "name": "Lamp", "kind": "plug",
                                           "address": "10.0.0.5", "version": "3.3"}]
    r = client.post("/api/devices/sync")
    assert r.status_code == 200 and calls == ["sync"]
    assert r.json()[0]["tuya_id"] == "t1"


# --- groups ------------------------------------------------------------------

def test_group_crud_and_power(client, living, hub):
    assert client.get("/api/groups").json() == [{"id": 1, "name": "Living room"}]
    r = client.post("/api/groups", json={"name": "Kitchen"})
    assert r.status_code == 200 and r.json()["name"] == "Kitchen"
    gid = r.json()["id"]
    assert client.post("/api/groups", json={"name": "Kitchen"}).status_code == 409
    assert client.patch(f"/api/groups/{gid}", json={"name": "Cook"}).json() == {
        "id": gid, "name": "Cook"}
    assert client.patch("/api/groups/99", json={"name": "x"}).status_code == 404
    assert client.patch(f"/api/groups/{gid}", json={"name": "Living room"}).status_code == 409
    assert client.post("/api/groups", json={"name": ""}).status_code == 422
    r = client.post("/api/groups/1/power", json={"on": True})
    assert r.json() == {"ok": [1, 2], "failed": []}
    assert hub.fakes[1].state.power and hub.fakes[2].state.power
    assert client.post("/api/groups/99/power", json={"on": True}).status_code == 404


def test_delete_group_unassigns_devices(client, living, conn):
    with conn:
        conn.execute(
            "INSERT INTO schedules(id, name, trigger, time, days, action, group_id) "
            "VALUES (1, 'off', 'fixed', '23:00', '[0]', 'off', 1)")
    r = client.delete("/api/groups/1")
    assert r.status_code == 409 and r.json()["schedules"] == ["off"]
    assert "schedules" in r.json()["detail"]
    assert len(client.get("/api/schedules").json()) == 1  # nothing deleted
    assert client.delete("/api/groups/1?force=true").status_code == 204
    assert [d["group_id"] for d in client.get("/api/devices").json()] == [None, None]
    assert client.get("/api/groups").json() == []
    assert client.get("/api/schedules").json() == []
    assert client.delete("/api/groups/1").status_code == 404


# --- scenes ------------------------------------------------------------------

def test_scene_crud_and_apply(client, living, hub):
    body = {"name": "Evening", "states": {"1": state(brightness=60),
                                          "2": state(mode="color", hue=200, sat=50)}}
    r = client.post("/api/scenes", json=body)
    assert r.status_code == 200
    scene = r.json()
    assert scene["name"] == "Evening" and scene["states"] == body["states"]
    sid = scene["id"]
    assert client.post("/api/scenes", json=body).status_code == 409
    assert client.get("/api/scenes").json() == [scene]

    body2 = {"name": "Late", "states": {"1": state(brightness=10)}}
    r = client.put(f"/api/scenes/{sid}", json=body2)
    assert r.json() == {"id": sid, **body2}
    assert client.put("/api/scenes/99", json=body2).status_code == 404
    bad = {"name": "Bad", "states": {"1": state(brightness=0)}}
    assert client.post("/api/scenes", json=bad).status_code == 422
    assert client.post("/api/scenes", json={"name": "X", "states": {"9": state()}}
                       ).status_code == 404

    r = client.post(f"/api/scenes/{sid}/apply")
    assert r.json() == {"ok": [1], "failed": []}
    assert hub.fakes[1].state == LightState(True, brightness=10)
    assert client.post("/api/scenes/99/apply").status_code == 404

    assert client.delete(f"/api/scenes/{sid}").status_code == 204
    assert client.get("/api/scenes").json() == []
    assert client.delete(f"/api/scenes/{sid}").status_code == 404


def test_delete_scene_used_by_schedules_needs_force(client, living, conn):
    sid = client.post("/api/scenes", json={"name": "Evening",
                                           "states": {"1": state()}}).json()["id"]
    with conn:
        conn.executemany(
            "INSERT INTO schedules(name, trigger, time, days, action, scene_id, fade_minutes) "
            "VALUES (?, 'fixed', '20:00', '[0]', ?, ?, ?)",
            [("Dusk", "scene", sid, 0), ("Wind down", "fade", sid, 30)])
    r = client.delete(f"/api/scenes/{sid}")
    assert r.status_code == 409
    assert r.json()["schedules"] == ["Dusk", "Wind down"]
    assert len(client.get("/api/scenes").json()) == 1
    assert client.delete(f"/api/scenes/{sid}?force=false").status_code == 409
    assert client.delete(f"/api/scenes/{sid}?force=true").status_code == 204
    assert client.get("/api/scenes").json() == [] and client.get("/api/schedules").json() == []


def test_capture_scene(client, living, hub):
    client.post("/api/devices/1/state", json=state(brightness=33))
    client.post("/api/devices/2/state", json=state(mode="color", hue=90, sat=70))
    r = client.post("/api/scenes/capture", json={"name": "Now", "group_id": 1})
    assert r.status_code == 200
    assert r.json()["name"] == "Now"
    assert r.json()["states"] == {"1": state(brightness=33),
                                  "2": state(mode="color", hue=90, sat=70)}
    assert client.post("/api/scenes/capture", json={"name": "Now", "group_id": 1}
                       ).status_code == 409
    assert client.post("/api/scenes/capture", json={"name": "X", "group_id": 9}
                       ).status_code == 404


# --- schedules ---------------------------------------------------------------

def sched_body(**kw):
    body = {"name": "Morning", "enabled": True, "trigger": "fixed", "time": "06:30",
            "offset_min": 0, "days": [0, 1, 2, 3, 4, 5, 6], "action": "on",
            "scene_id": None, "group_id": 1, "fade_minutes": 0}
    body.update(kw)
    return body


def test_schedule_validation_rejects_missing_time(client, living):
    assert client.post("/api/schedules", json=sched_body(time=None)).status_code == 422


def test_schedule_validation_rejects_fade_minutes_zero(client, living, conn):
    with conn:
        conn.execute("INSERT INTO scenes(id, name) VALUES (1, 'S')")
    body = sched_body(action="fade", scene_id=1, group_id=None, fade_minutes=0)
    assert client.post("/api/schedules", json=body).status_code == 422
    body["fade_minutes"] = 181
    assert client.post("/api/schedules", json=body).status_code == 422
    body["fade_minutes"] = 30
    assert client.post("/api/schedules", json=body).status_code == 200


@pytest.mark.parametrize("change", [
    {"time": "24:00"}, {"time": "6:30"}, {"time": "06:60"}, {"days": [7]}, {"days": [-1]},
    {"action": "scene", "group_id": None}, {"action": "on", "group_id": None},
    {"trigger": "sunset", "offset_min": 181}, {"trigger": "sunrise", "offset_min": -181},
    {"trigger": "noon"}, {"action": "dance"}, {"name": ""},
])
def test_schedule_validation_other_rules(client, living, change):
    assert client.post("/api/schedules", json=sched_body(**change)).status_code == 422


def test_schedule_returns_next_fire(client, living):
    r = client.post("/api/schedules", json=sched_body())
    assert r.status_code == 200
    s = r.json()
    assert s["next_fire"] is not None
    assert s["next_fire"][11:16] == "06:30"
    assert s["days"] == [0, 1, 2, 3, 4, 5, 6] and s["last_result"] is None
    sun = client.post("/api/schedules", json=sched_body(
        name="Dusk", trigger="sunset", time=None, offset_min=-15)).json()
    assert sun["next_fire"] is not None and sun["time"] is None
    assert [x["id"] for x in client.get("/api/schedules").json()] == [s["id"], sun["id"]]

    r = client.put(f"/api/schedules/{s['id']}", json=sched_body(enabled=False, time="07:00"))
    assert r.status_code == 200
    assert r.json()["time"] == "07:00" and r.json()["next_fire"] is None
    assert client.put("/api/schedules/99", json=sched_body()).status_code == 404
    assert client.post("/api/schedules", json=sched_body(group_id=9)).status_code == 404
    assert client.delete(f"/api/schedules/{s['id']}").status_code == 204
    assert client.delete(f"/api/schedules/{s['id']}").status_code == 404


# --- status, events ----------------------------------------------------------

def test_status_lists_unacknowledged_failures_then_ack_clears(client, conn):
    events.log(conn, "hub_started", True)
    fid = events.log(conn, "schedule_fired", False, detail="Evening: failed: Lamp")
    st = client.get("/api/status").json()
    assert [a["id"] for a in st["alerts"]] == [fid]
    assert st["alerts"][0]["detail"] == "Evening: failed: Lamp"
    assert st["fading"] == [] and st["time"][-6:] in ("-05:00", "-04:00")
    assert [e["kind"] for e in client.get("/api/events").json()] == [
        "schedule_fired", "hub_started"]
    assert client.post(f"/api/events/{fid}/ack").status_code == 204
    assert client.get("/api/status").json()["alerts"] == []
    assert client.post("/api/events/999/ack").status_code == 404


def test_status_reports_clock_sync(client, hub):
    assert client.get("/api/status").json()["clock_synced"] is True
    hub.clock["synced"] = False
    assert client.get("/api/status").json()["clock_synced"] is False
    hub.clock["synced"] = None
    assert client.get("/api/status").json()["clock_synced"] is None


def test_command_failed_alone_is_not_a_status_alert(client, conn):
    events.log(conn, "command_failed", False, detail="Lamp: offline", device_id=1)
    kid = events.log(conn, "key_invalid", False, detail="Lamp: key", device_id=1)
    assert [a["id"] for a in client.get("/api/status").json()["alerts"]] == [kid]
    assert [e["kind"] for e in client.get("/api/events").json()] == ["key_invalid",
                                                                    "command_failed"]


def test_events_returns_last_100(client, conn):
    for i in range(105):
        events.log(conn, "x", True, detail=str(i))
    got = client.get("/api/events").json()
    assert len(got) == 100 and got[0]["detail"] == "104"


# --- settings and PIN ---------------------------------------------------------

def test_settings_defaults(client):
    assert client.get("/api/settings").json() == {
        "lat": 34.2143, "lon": -80.974, "tz": "America/New_York",
        "pin_set": False, "tuya_cloud_set": False}


def test_settings_validation(client):
    ok = {"lat": 40.0, "lon": -74.0, "tz": "America/New_York"}
    assert client.put("/api/settings", json={**ok, "tz": "Mars/Base"}).status_code == 422
    assert client.put("/api/settings", json={**ok, "lat": 91}).status_code == 422
    assert client.put("/api/settings", json={**ok, "lon": -181}).status_code == 422
    r = client.put("/api/settings", json={**ok, "tz": "Europe/London"})
    assert r.status_code == 200 and r.json()["tz"] == "Europe/London"
    assert client.get("/api/status").json()["time"][-6:] in ("+00:00", "+01:00")


def test_settings_never_return_secrets(client, conn):
    secrets_store.set_local_key("dev1", "LOCALKEY")
    body = {"lat": 34.2, "lon": -80.9, "tz": "America/New_York", "pin": "4321",
            "tuya_cloud": {"region": "us", "access_id": "ACCESSID9",
                           "access_secret": "ACCESSSECRET9"}}
    r = client.put("/api/settings", json=body)
    assert r.status_code == 200
    assert r.json() == {"lat": 34.2, "lon": -80.9, "tz": "America/New_York",
                        "pin_set": True, "tuya_cloud_set": True}
    r2 = client.get("/api/settings", headers={"X-Hub-Pin": "4321"})
    pin_hash = conn.execute("SELECT value FROM settings WHERE key='pin_hash'").fetchone()[0]
    salt = conn.execute("SELECT value FROM settings WHERE key='pin_salt'").fetchone()[0]
    for text in (r.text, r2.text):
        for secret in ("ACCESSID9", "ACCESSSECRET9", "4321", "LOCALKEY", pin_hash, salt):
            assert secret not in text
    stored = secrets_store.load()
    assert stored["tuya_cloud"] == body["tuya_cloud"]
    assert stored["local_keys"] == {"dev1": "LOCALKEY"}
    db_text = json.dumps([list(r) for r in conn.execute("SELECT * FROM settings")])
    assert "ACCESSSECRET9" not in db_text and "4321" not in db_text


def test_pin_required_when_set(client):
    base = {"lat": 34.2, "lon": -80.9, "tz": "America/New_York"}
    assert client.get("/api/devices").status_code == 200
    assert client.put("/api/settings", json={**base, "pin": "1234"}).status_code == 200
    r = client.get("/api/devices")
    assert r.status_code == 401 and r.json() == {"detail": "PIN required"}
    assert client.get("/api/devices", headers={"X-Hub-Pin": "9999"}).status_code == 401
    assert client.get("/api/devices", headers={"X-Hub-Pin": "1234"}).status_code == 200
    assert client.get("/").status_code == 200  # the app shell itself is not gated
    # pin omitted keeps it; empty string removes it
    assert client.put("/api/settings", json=base, headers={"X-Hub-Pin": "1234"}
                      ).json()["pin_set"] is True
    assert client.get("/api/devices").status_code == 401
    r = client.put("/api/settings", json={**base, "pin": ""}, headers={"X-Hub-Pin": "1234"})
    assert r.json()["pin_set"] is False
    assert client.get("/api/devices").status_code == 200


# --- static ------------------------------------------------------------------

def test_unknown_path_serves_index_html(client):
    for path in ("/", "/schedules", "/scenes/3/edit"):
        r = client.get(path)
        assert r.status_code == 200 and "hub index" in r.text
    assert "console.log" in client.get("/assets/app.js").text
    r = client.get("/api/nope")
    assert r.status_code == 404 and r.headers["content-type"].startswith("application/json")


def test_static_does_not_escape_dist(client, static_dir):
    (static_dir.parent / "outside.txt").write_text("TOP SECRET")
    r = client.get("/assets/..%2F..%2Foutside.txt")
    assert "TOP SECRET" not in r.text


# --- hardware check ----------------------------------------------------------

def test_hardware_check(client, add_device, hub, conn):
    add_device(id=1, kind="color_light", name="Lamp")
    add_device(id=2, kind="plug", name="Plug")
    add_device(id=3, kind="white_light", name="Bulb")
    add_device(id=4, kind="unsupported", name="Gateway")
    add_device(id=5, kind="color_light", name="Stale", needs_key=1)
    add_device(id=6, kind="color_light", name="Gone")
    prior = LightState(True, "color", hue=10, sat=20, brightness=70)
    hub.fakes[1] = FakeDriver("color_light")
    hub.fakes[1].state = prior
    hub.fakes[6] = FakeDriver("color_light")
    hub.fakes[6].fail_next = 100
    r = client.post("/api/hardware-check")
    assert r.status_code == 200
    by_id = {x["device_id"]: x for x in r.json()}
    assert by_id[1]["ok"] and by_id[1]["name"] == "Lamp"
    assert by_id[2]["ok"] and by_id[3]["ok"]
    assert by_id[4] == {"device_id": 4, "name": "Gateway", "ok": False, "detail": "unsupported"}
    assert by_id[5]["ok"] is False and by_id[5]["detail"] == "needs key refresh"
    assert by_id[6]["ok"] is False and by_id[6]["detail"]
    assert LightState(True, "color", hue=120, sat=100, brightness=30) in hub.fakes[1].sent
    assert LightState(True, "white", brightness=30) in hub.fakes[3].sent
    # prior states restored
    assert hub.fakes[1].state == prior
    assert hub.fakes[2].state == LightState(False)


def test_hardware_check_detects_mismatch(client, add_device, hub):
    add_device(id=1, kind="color_light", name="Lamp")

    class Liar(FakeDriver):
        def get_state(self):
            self._check()
            return LightState(True, "color", hue=0, sat=100, brightness=100)
    hub.fakes[1] = Liar("color_light")
    r = client.post("/api/hardware-check").json()
    assert r[0]["ok"] is False and "mismatch" in r[0]["detail"]


# --- entry point -------------------------------------------------------------

def test_main_imports_and_driver_factory_requires_key(conn, add_device):
    from hub import main
    from hub.devices.tuya import TinyTuyaDriver
    assert callable(main.main)
    assert main.STATIC_DIR.parts[-2:] == ("web", "dist")
    add_device(id=1, kind="plug", tuya_id="nokey")
    device = DeviceManager(conn, None).get(1)
    with pytest.raises(LookupError):
        main.driver_factory(device)
    secrets_store.set_local_key("nokey", "0123456789abcdef")
    assert isinstance(main.driver_factory(device), TinyTuyaDriver)
    assert main.loc_provider().tz == "America/New_York"
