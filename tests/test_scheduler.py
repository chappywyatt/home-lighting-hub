import json
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from hub import events
from hub.models import ActionResult, Location
from hub.scheduler import SchedulerLoop, load_schedules, result_of

NY = ZoneInfo("America/New_York")
LOC = Location(34.2143, -80.9740, "America/New_York")


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 7, 12, 0, tzinfo=NY)

    def set(self, y, m, d, h, mi, s=0, fold=0):
        self.t = datetime(y, m, d, h, mi, s, fold=fold, tzinfo=NY)

    def now(self):
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def loop(conn, actions, clock):
    return SchedulerLoop(conn, actions, lambda: LOC, clock.now)


def add_sched(conn, id, time, action="scene", scene_id=1, group_id=None, fade=0,
              enabled=1, days=range(7), name="Evening"):
    with conn:
        conn.execute(
            "INSERT INTO schedules(id, name, enabled, trigger, time, offset_min, days, action,"
            " scene_id, group_id, fade_minutes) VALUES (?,?,?,?,?,0,?,?,?,?,?)",
            (id, name, enabled, "fixed", time, json.dumps(list(days)), action,
             scene_id, group_id, fade))


def test_result_of():
    assert result_of(ActionResult([1], [])) == "ok"
    assert result_of(ActionResult([], [])) == "ok"
    assert result_of(ActionResult([], [1])) == "failed"
    assert result_of(ActionResult([1], [2])) == "partial"


def test_tick_fires_due_schedule_once(loop, clock, conn, fake):
    add_sched(conn, 1, "06:30")
    clock.set(2026, 12, 7, 6, 29, 50); loop.tick()
    clock.set(2026, 12, 7, 6, 30, 10); assert loop.tick() == [1]
    clock.set(2026, 12, 7, 6, 30, 30); assert loop.tick() == []
    assert load_schedules(conn)[0].last_result == "ok"
    assert fake.sent != []
    ev = [e for e in events.recent(conn) if e["kind"] == "schedule_fired"]
    assert len(ev) == 1 and ev[0]["ok"] == 1 and ev[0]["schedule_id"] == 1


def test_first_tick_fires_nothing(loop, clock, conn):
    add_sched(conn, 1, "06:30")
    clock.set(2026, 12, 7, 6, 31)
    assert loop.tick() == []


def test_disabled_schedule_does_not_fire(loop, clock, conn):
    add_sched(conn, 1, "06:30", enabled=0)
    clock.set(2026, 12, 7, 6, 29, 50); loop.tick()
    clock.set(2026, 12, 7, 6, 30, 10)
    assert loop.tick() == []


def test_same_minute_schedules_fire_in_id_order(loop, clock, conn, fake):
    add_sched(conn, 2, "22:00", action="off", scene_id=None, group_id=1)
    add_sched(conn, 1, "22:00", action="scene", scene_id=1)
    clock.set(2026, 12, 7, 21, 59, 50); loop.tick()
    clock.set(2026, 12, 7, 22, 0, 10)
    assert loop.tick() == [1, 2]
    assert fake.sent[-1].power is False


def test_offline_light_gives_partial_and_alert(loop, clock, conn, fakes):
    add_sched(conn, 1, "06:30")
    clock.set(2026, 12, 7, 6, 29, 50); loop.tick()
    fakes[2].fail_next = 99
    clock.set(2026, 12, 7, 6, 30, 10); loop.tick()
    assert load_schedules(conn)[0].last_result == "partial"
    assert fakes[1].sent != []
    fails = [e for e in events.unacknowledged_failures(conn) if e["kind"] == "schedule_fired"]
    assert fails and "Evening: failed: Device 2" == fails[0]["detail"]


def test_exception_in_one_schedule_does_not_stop_others(loop, clock, conn, fake, actions):
    add_sched(conn, 1, "06:30", name="Boom")
    add_sched(conn, 2, "06:30", name="Fine")
    real = actions.apply_scene
    calls = []

    def apply_scene(scene_id):
        calls.append(scene_id)
        if len(calls) == 1:
            raise RuntimeError("kaput")
        return real(scene_id)

    actions.apply_scene = apply_scene
    clock.set(2026, 12, 7, 6, 29, 50); loop.tick()
    clock.set(2026, 12, 7, 6, 30, 10)
    assert loop.tick() == [1, 2]
    s = load_schedules(conn)
    assert s[0].last_result == "failed" and s[1].last_result == "ok"
    ev = {e["schedule_id"]: e for e in events.recent(conn) if e["kind"] == "schedule_fired"}
    assert ev[1]["ok"] == 0 and "kaput" in ev[1]["detail"]
    assert ev[2]["ok"] == 1
    assert fake.sent != []


def test_short_gap_fires_every_due_schedule(loop, clock, conn):
    add_sched(conn, 1, "06:30", name="A")
    add_sched(conn, 2, "06:35", name="B")
    clock.set(2026, 12, 7, 6, 29); loop.tick()
    clock.set(2026, 12, 7, 6, 38)  # 9 minute gap, within GAP_COLLAPSE_SECONDS
    assert loop.tick() == [1, 2]
    assert not [e for e in events.recent(conn) if e["kind"] == "clock_jump"]


def test_long_gap_collapses_to_latest_fire_per_schedule(loop, clock, conn):
    add_sched(conn, 1, "06:30")
    clock.set(2026, 12, 7, 6, 0); loop.tick()
    clock.set(2026, 12, 9, 7, 0)
    assert loop.tick() == [1]
    jumps = [e for e in events.recent(conn) if e["kind"] == "clock_jump"]
    assert len(jumps) == 1 and jumps[0]["ok"] == 1
    assert jumps[0]["detail"].startswith("2 missed fires collapsed over")
    assert len([e for e in events.recent(conn) if e["kind"] == "schedule_fired"]) == 1


def test_long_gap_collapse_orders_by_time_and_keeps_latest_state(loop, clock, conn, fake):
    add_sched(conn, 1, "06:00", action="off", scene_id=None, group_id=1, name="Off")
    add_sched(conn, 2, "07:00", action="scene", scene_id=1, name="On")
    clock.set(2026, 12, 7, 5, 0); loop.tick()
    clock.set(2026, 12, 8, 8, 0)
    assert loop.tick() == [1, 2]
    assert fake.sent[-1].power is True


def test_write_error_in_fire_does_not_refire_next_tick(loop, clock, conn, monkeypatch):
    add_sched(conn, 1, "06:30")
    clock.set(2026, 12, 7, 6, 29, 50); loop.tick()
    clock.set(2026, 12, 7, 6, 30, 10)

    def boom(*a, **k):
        raise RuntimeError("disk full")

    monkeypatch.setattr(events, "log", boom)
    assert loop.tick() == [1]
    clock.set(2026, 12, 7, 6, 30, 30)
    assert loop.tick() == []


def test_catch_up_end_state_error_does_not_stop_others(loop, clock, conn, fake, actions):
    add_sched(conn, 1, "06:00", name="Bad")
    add_sched(conn, 2, "07:00", name="Good")
    real = actions.end_state

    def end_state(s):
        if s.id == 1:
            raise RuntimeError("bad")
        return real(s)

    actions.end_state = end_state
    clock.set(2026, 12, 7, 8, 0)
    assert sorted(loop.catch_up()) == [1, 2]
    assert fake.sent != []


def test_fall_back_fires_once(loop, clock, conn):
    add_sched(conn, 1, "01:30")
    fired = []
    clock.set(2027, 11, 7, 1, 29, fold=0); loop.tick()
    clock.set(2027, 11, 7, 1, 31, fold=0); fired += loop.tick()
    clock.set(2027, 11, 7, 1, 20, fold=1); fired += loop.tick()
    clock.set(2027, 11, 7, 1, 31, fold=1); fired += loop.tick()
    assert fired == [1]


def test_spring_forward_fires_once_at_0330(loop, clock, conn):
    add_sched(conn, 1, "02:30")
    clock.set(2027, 3, 14, 1, 59); loop.tick()
    clock.set(2027, 3, 14, 3, 29); assert loop.tick() == []
    clock.set(2027, 3, 14, 3, 31); assert loop.tick() == [1]


def _wind_down_setup(conn):
    with conn:
        conn.execute("INSERT INTO scenes(id, name) VALUES (2, 'Dim')")
        conn.execute("INSERT INTO scene_states(scene_id, device_id, state) VALUES (2, 1, ?)",
                     ('{"brightness": 10, "hue": 0, "mode": "white", "power": true,'
                      ' "sat": 0, "temp": 0}',))
    add_sched(conn, 1, "21:00", action="fade", scene_id=2, fade=30, name="Wind down")
    add_sched(conn, 2, "22:30", action="off", scene_id=None, group_id=1, name="Off")


def test_catch_up_applies_latest_state_after_outage(loop, clock, conn, fake, fakes):
    _wind_down_setup(conn)
    clock.set(2026, 12, 7, 23, 0)
    sent = loop.catch_up()
    assert fake.sent[-1].power is False
    assert fakes[2].sent[-1].power is False
    assert sorted(sent) == [1, 2]
    assert not [e for e in events.recent(conn) if e["kind"] == "schedule_fired"]


def test_catch_up_between_fire_times_uses_earlier_state(loop, clock, conn, fake):
    _wind_down_setup(conn)
    clock.set(2026, 12, 7, 22, 0)
    loop.catch_up()
    assert fake.sent[-1].brightness == 10 and fake.sent[-1].power is True


def test_catch_up_ignores_fires_older_than_24_hours(loop, clock, conn, fake):
    add_sched(conn, 1, "12:00", days=[0])  # Mondays only; 2026-12-07 is a Monday
    clock.set(2026, 12, 8, 12, 1)
    assert loop.catch_up() == []
    assert fake.sent == []
    clock.set(2026, 12, 8, 11, 59)
    assert sorted(loop.catch_up()) == [1, 2]
    assert fake.sent != []


def test_catch_up_then_first_tick_does_not_refire(loop, clock, conn):
    add_sched(conn, 1, "22:00")
    clock.set(2026, 12, 7, 22, 0, 5)
    loop.catch_up()
    clock.set(2026, 12, 7, 22, 0, 25)
    assert loop.tick() == []
    assert not [e for e in events.recent(conn) if e["kind"] == "schedule_fired"]


def test_run_forever_ticks_and_survives_exceptions(loop, monkeypatch):
    stop = threading.Event()
    calls = []

    def tick():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        stop.set()
        return []

    loop.tick = tick
    monkeypatch.setattr("hub.scheduler.TICK_SECONDS", 0)
    loop.run_forever(stop)
    assert len(calls) == 2


def test_fade_schedule_passes_its_id_to_the_fade(loop, clock, conn, actions, monkeypatch):
    add_sched(conn, 4, "06:30", action="fade", fade=5)
    seen = []
    monkeypatch.setattr(actions.fades, "start",
                        lambda targets, minutes, schedule_id=None: seen.append(schedule_id))
    clock.set(2026, 12, 7, 6, 29, 50); loop.tick()
    clock.set(2026, 12, 7, 6, 30, 10); assert loop.tick() == [4]
    assert seen == [4]


def test_location_failure_retries_the_window_next_tick(conn, actions, clock):
    add_sched(conn, 1, "06:30")
    calls = {"n": 0}

    def loc():
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("database is locked")
        return LOC

    loop = SchedulerLoop(conn, actions, loc, clock.now)
    clock.set(2026, 12, 7, 6, 29, 50); loop.tick()
    clock.set(2026, 12, 7, 6, 30, 10)
    with pytest.raises(RuntimeError):
        loop.tick()
    clock.set(2026, 12, 7, 6, 30, 30)
    assert loop.tick() == [1]
