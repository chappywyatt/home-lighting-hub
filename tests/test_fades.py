import threading

from hub.fades import STEP_SECONDS, fade_steps
from hub.models import LightState

T = LightState(True, brightness=80)


def test_step_seconds():
    assert STEP_SECONDS == 5


def test_fade_up_from_off():
    out = fade_steps(None, LightState(True, "white", brightness=80, temp=20), 4)
    assert [s.brightness for s in out] == [20, 40, 60, 80]
    assert all(s.power and s.temp == 20 for s in out)


def test_hue_takes_shortest_path():
    a = LightState(True, "color", hue=350, sat=100, brightness=50)
    b = LightState(True, "color", hue=10, sat=100, brightness=50)
    assert [s.hue for s in fade_steps(a, b, 4)] == [355, 0, 5, 10]


def test_fade_to_off_ends_with_power_off():
    out = fade_steps(LightState(True, brightness=81), LightState(False), 4)
    assert [s.brightness for s in out[:3]] == [61, 41, 21]
    assert out[3] == LightState(power=False)


def test_first_step_never_below_one():
    out = fade_steps(None, LightState(True, brightness=10), 360)
    assert out[0].brightness == 1


def test_fade_to_off_keeps_color():
    start = LightState(True, "color", hue=120, sat=70, brightness=50)
    out = fade_steps(start, LightState(False), 3)
    assert all(s.mode == "color" and s.hue == 120 and s.sat == 70 for s in out[:2])


def test_different_mode_switches_immediately():
    start = LightState(True, "white", brightness=20, temp=90)
    target = LightState(True, "color", hue=240, sat=80, brightness=60)
    out = fade_steps(start, target, 4)
    assert all(s.mode == "color" and s.hue == 240 and s.sat == 80 and s.temp == 0 for s in out)
    assert [s.brightness for s in out] == [30, 40, 50, 60]


def test_last_step_is_target_and_length_is_steps():
    target = LightState(True, "white", brightness=33, temp=70)
    out = fade_steps(LightState(True, "white", brightness=90, temp=10), target, 7)
    assert len(out) == 7 and out[-1] == target


def test_engine_runs_to_target(engine, fake, tick):
    engine.start({1: LightState(True, brightness=80)}, minutes=1)   # 12 steps
    for _ in range(12): tick(engine)
    assert fake.sent[-1].brightness == 80 and engine.active() == set()


def test_cancel_stops_one_device_only(engine, fakes, tick):
    engine.start({1: T, 2: T}, minutes=1); tick(engine)
    engine.cancel(1); tick(engine)
    assert len(fakes[1].sent) == 1 and len(fakes[2].sent) == 2


def test_plugs_are_skipped_by_fades(engine_with_plug):
    engine_with_plug.start({1: T}, minutes=1)
    assert engine_with_plug.active() == set()


def test_unknown_and_needs_key_devices_are_skipped(engine, conn):
    with conn:
        conn.execute("UPDATE devices SET needs_key=1 WHERE id=2")
    engine.start({2: T, 99: T}, minutes=1)
    assert engine.active() == set()


def test_start_replaces_running_fade(engine, fake, tick):
    engine.start({1: T}, minutes=1)
    tick(engine)
    engine.start({1: LightState(True, brightness=10)}, minutes=0)  # one step
    tick(engine)
    assert fake.sent[-1].brightness == 10 and engine.active() == set()


def test_failed_steps_drop_device_after_consecutive_misses(engine, fake, fakes, tick, sleeps):
    engine.start({1: T, 2: T}, minutes=1)
    fake.fail_next = 99
    tick(engine)
    tick(engine)
    assert engine.active() == {1, 2}  # a missed step is followed by the next
    tick(engine)
    assert engine.active() == {2}
    assert sleeps == []  # fade steps are single attempts, no backoff


def test_missed_steps_then_recovery_reaches_target(engine, fake, tick):
    engine.start({1: LightState(True, brightness=80)}, minutes=1)
    fake.fail_next = 2
    for _ in range(12): tick(engine)
    assert fake.sent[-1].brightness == 80 and engine.active() == set()


def test_key_rejected_during_fade_drops_device_at_once(engine, fake, tick):
    engine.start({1: T}, minutes=1)
    fake.key_invalid = True
    tick(engine)
    assert engine.active() == set()


def test_slow_sends_do_not_stretch_the_fade(engine, fake, fade_clock):
    target = LightState(True, brightness=80)
    engine.start({1: target}, minutes=1)  # 12 steps, last due 55 s in
    started = fade_clock.t
    real_set = fake.set_state

    def slow_set(state):
        fade_clock.t += 12  # each send takes 12 s
        real_set(state)

    fake.set_state = slow_set
    advances = 0
    while engine.active() and advances < 50:
        engine.advance()
        advances += 1
    assert fake.sent[-1] == target
    assert len(fake.sent) < 12  # past steps were skipped
    assert fade_clock.t - started <= 60 + 12


def test_late_advance_skips_to_the_step_due(engine, fake, tick):
    target = LightState(True, brightness=80)
    engine.start({1: target}, minutes=1)
    tick(engine, 300)  # thread stalled well past the fade's end
    assert fake.sent == [target] and engine.active() == set()


def test_step_not_due_yet_is_not_sent_again(engine, fake, tick):
    engine.start({1: T}, minutes=1)
    tick(engine)
    tick(engine, 1)  # same step still due
    assert len(fake.sent) == 1


def test_cancel_of_same_device_waits_for_inflight_step(engine, fake, tick):
    engine.start({1: T}, minutes=1)
    order = []
    real_set = fake.set_state
    t = threading.Thread(target=lambda: (engine.cancel(1), order.append("cancel returned")))

    def set_state(state):
        t.start()
        t.join(timeout=0.2)
        order.append("cancel still waiting" if t.is_alive() else "cancel did not wait")
        real_set(state)
        order.append("step landed")

    fake.set_state = set_state
    engine.advance()
    t.join(timeout=2)
    assert order == ["cancel still waiting", "step landed", "cancel returned"]
    assert engine.active() == set()
    fake.set_state = real_set
    tick(engine)
    assert len(fake.sent) == 1


def test_cancel_does_not_wait_on_other_devices_send(engine, fake):
    engine.start({1: T, 2: T}, minutes=1)
    done = threading.Event()
    real_set = fake.set_state

    def set_state(state):
        t = threading.Thread(target=lambda: (engine.cancel(2), done.set()))
        t.start()
        t.join(timeout=2)
        real_set(state)

    fake.set_state = set_state
    engine.advance()
    assert done.is_set() and engine.active() == {1}


def test_fade_to_off_when_already_off_sends_one_off(engine, fake):
    engine.start({1: LightState(False)}, minutes=1)  # device 1 last_state is off (refreshed)
    engine.advance()
    engine.advance()
    assert fake.sent == [LightState(False)] and engine.active() == set()


def test_fade_to_off_with_unknown_state_sends_one_off(engine, fakes, conn):
    assert engine.manager.get(2).last_state is None
    engine.start({2: LightState(False)}, minutes=1)
    engine.advance()
    engine.advance()
    assert fakes[2].sent == [LightState(False)] and engine.active() == set()


def test_failed_send_does_not_drop_a_replacing_fade(engine, fake, monkeypatch, tick):
    engine.start({1: T}, minutes=0)  # one step: a failure would end it
    fake.fail_next = 99
    real_send = engine.manager.send

    def send(device_id, state, **kw):
        ok = real_send(device_id, state, **kw)
        fake.fail_next = 0
        engine.start({1: LightState(True, brightness=10)}, minutes=0)  # replaces mid-send
        return ok

    monkeypatch.setattr(engine.manager, "send", send)
    engine.advance()
    assert engine.active() == {1}
    monkeypatch.setattr(engine.manager, "send", real_send)
    tick(engine)
    assert fake.sent[-1].brightness == 10 and engine.active() == set()


def test_run_forever_advances_until_stopped(engine, monkeypatch):
    import hub.fades as fades
    calls = []

    class FakeStop:
        def wait(self, timeout):
            calls.append(timeout)
            return calls.count(timeout) > 3

    monkeypatch.setattr(engine, "advance", lambda: calls.append("adv"))
    engine.run_forever(FakeStop())
    assert calls == [fades.STEP_SECONDS, "adv", fades.STEP_SECONDS, "adv",
                     fades.STEP_SECONDS, "adv", fades.STEP_SECONDS]


def _events(conn, kind):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM events WHERE kind=? ORDER BY id", (kind,))]


def test_fade_failure_logs_event_without_schedule(engine, fake, tick, conn):
    engine.start({1: T, 2: T}, minutes=1)
    fake.fail_next = 99
    for _ in range(3): tick(engine)
    ev = _events(conn, "fade_failed")
    assert [(e["ok"], e["device_id"], e["schedule_id"]) for e in ev] == [(0, 1, None)]
    assert "Device 1" in ev[0]["detail"]


def test_fade_failure_marks_schedule_partial_then_failed(engine, fakes, tick, conn):
    with conn:
        conn.execute("INSERT INTO schedules(id, name, trigger, time, days, action, last_result)"
                     " VALUES (7, 'Wake', 'fixed', '06:30', '[0]', 'fade', 'ok')")
    engine.manager.refresh(1); engine.manager.refresh(2)  # materialise both drivers
    engine.start({1: T, 2: T}, minutes=1, schedule_id=7)
    fakes[1].fail_next = 99
    for _ in range(3): tick(engine)
    last = lambda: conn.execute("SELECT last_result FROM schedules WHERE id=7").fetchone()[0]
    assert last() == "partial"
    fakes[2].fail_next = 99
    for _ in range(3): tick(engine)
    assert last() == "failed"
    assert [e["schedule_id"] for e in _events(conn, "fade_failed")] == [7, 7]


def test_failed_final_step_is_a_fade_failure(engine, fake, tick, conn):
    engine.start({1: T}, minutes=0, schedule_id=None)
    fake.fail_next = 1
    tick(engine)
    assert engine.active() == set() and len(_events(conn, "fade_failed")) == 1


def test_cancelled_fade_is_not_a_failure(engine, fake, tick, conn):
    engine.start({1: T}, minutes=1)
    fake.fail_next = 1
    tick(engine)
    engine.cancel(1)
    tick(engine)
    assert _events(conn, "fade_failed") == []
