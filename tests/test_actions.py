import pytest

from hub.models import LightState, Schedule

T = LightState(True, brightness=80)


def sched(action, scene_id=None, group_id=None, fade_minutes=0):
    return Schedule(id=1, name="s", enabled=True, trigger="fixed", time="07:00", offset_min=0,
                    days=list(range(7)), action=action, scene_id=scene_id, group_id=group_id,
                    fade_minutes=fade_minutes, last_result=None)


def test_manual_set_cancels_fade(actions, engine):
    engine.start({1: T}, minutes=1)
    actions.set_device(1, LightState(True, brightness=5))
    assert 1 not in engine.active()


def test_manual_set_keeps_other_fades(actions, engine, fakes):
    engine.start({1: T, 2: T}, minutes=1)
    assert actions.set_device(1, LightState(True, brightness=5)) is True
    assert engine.active() == {2}
    assert fakes[1].sent[-1] == LightState(True, brightness=5)


def test_manual_change_during_another_devices_step_is_not_overwritten(actions, engine, fakes):
    engine.start({1: T, 2: T}, minutes=1)
    real_set = fakes[1].set_state

    def set_state(state):
        real_set(state)
        if not hasattr(set_state, "done"):
            set_state.done = True
            actions.set_device(2, LightState(True, brightness=5))

    fakes[1].set_state = set_state
    engine.advance()
    assert fakes[2].sent == [LightState(True, brightness=5)]
    assert actions.manager.get(2).last_state == LightState(True, brightness=5)
    assert engine.active() == {1}


def test_manual_send_is_last_after_cancel_waits(actions, engine, fakes):
    engine.start({1: T}, minutes=1)
    engine.advance()
    assert actions.set_device(1, LightState(True, brightness=5))
    engine.advance()
    assert fakes[1].sent[-1] == LightState(True, brightness=5)


def test_capture_scene_other_integrity_errors_propagate(actions, conn):
    import sqlite3
    conn.execute("PRAGMA foreign_keys=ON")
    with conn:
        conn.execute("UPDATE devices SET group_id=1 WHERE id=1")
    # Delete device 2 behind the manager's back after listing, forcing an FK failure.
    real_list = actions.manager.list

    def listing():
        devices = real_list()
        with conn:
            conn.execute("DELETE FROM devices WHERE id=2")
        return devices

    actions.manager.list = listing
    actions.manager.refresh = lambda i: LightState(True)
    with pytest.raises(sqlite3.IntegrityError):
        actions.capture_scene("New", 1)


def test_apply_scene_reports_partial_failure(actions, fakes):
    fakes[2].fail_next = 99
    r = actions.apply_scene(1)
    assert r.ok == [1] and r.failed == [2]


def test_apply_scene_sends_states_and_cancels_fades(actions, engine, fakes):
    engine.start({1: T, 2: T}, minutes=1)
    r = actions.apply_scene(1)
    assert r.ok == [1, 2] and r.failed == []
    assert engine.active() == set()
    assert fakes[2].sent[-1] == LightState(True, "color", hue=200, sat=50, brightness=40)


def test_set_group_power(actions, fakes, conn):
    with conn:
        conn.execute("UPDATE devices SET last_state=? WHERE id=1",
                     (LightState(False, brightness=30, temp=60).to_json(),))
    r = actions.set_group_power(1, True)
    assert r.ok == [1, 2] and r.failed == []
    assert fakes[1].sent[-1] == LightState(True, brightness=30, temp=60)
    r = actions.set_group_power(1, False)
    assert fakes[1].sent[-1] == LightState(False) and fakes[2].sent[-1] == LightState(False)


def test_set_group_power_skips_unsupported(actions, add_device, conn):
    add_device(id=3, kind="unsupported")
    with conn:
        conn.execute("UPDATE devices SET group_id=1 WHERE id=3")
    r = actions.set_group_power(1, False)
    assert r.ok == [1, 2] and r.failed == []


def test_fade_to_scene_sets_plugs_now_and_fades_lights(actions, engine, add_device, conn, fakes):
    add_device(id=3, kind="plug")
    with conn:
        conn.execute("INSERT INTO scene_states(scene_id, device_id, state) VALUES (1, 3, ?)",
                     (LightState(True).to_json(),))
    r = actions.fade_to_scene(1, minutes=10)
    assert sorted(r.ok) == [1, 2, 3] and r.failed == []
    assert engine.active() == {1, 2}
    assert fakes[3].sent == [LightState(True)]


def test_fade_to_scene_reports_needs_key_as_failed(actions, engine, conn):
    with conn:
        conn.execute("UPDATE devices SET needs_key=1 WHERE id=2")
    r = actions.fade_to_scene(1, minutes=10)
    assert r.ok == [1] and r.failed == [2] and engine.active() == {1}


def test_capture_scene_saves_current_states(actions, conn, fakes):
    fakes[1].state = LightState(True, "white", brightness=70, temp=40)
    fakes[2].state = LightState(True, "color", hue=10, sat=90, brightness=25)
    sid = actions.capture_scene("Captured", 1)
    rows = conn.execute("SELECT device_id, state FROM scene_states WHERE scene_id=? "
                        "ORDER BY device_id", (sid,)).fetchall()
    assert {r["device_id"]: LightState.from_json(r["state"]) for r in rows} == {
        1: LightState(True, "white", brightness=70, temp=40),
        2: LightState(True, "color", hue=10, sat=90, brightness=25),
    }
    assert conn.execute("SELECT name FROM scenes WHERE id=?", (sid,)).fetchone()["name"] == "Captured"


def test_capture_scene_falls_back_to_last_state(actions, conn, fakes):
    fakes[1].state = LightState(True, brightness=55)
    actions.set_device(1, LightState(True, brightness=55))
    fakes[1].fail_next = 1  # refresh fails; last_state is used
    sid = actions.capture_scene("Fallback", 1)
    row = conn.execute("SELECT state FROM scene_states WHERE scene_id=? AND device_id=1",
                       (sid,)).fetchone()
    assert LightState.from_json(row["state"]) == LightState(True, brightness=55)


def test_capture_scene_duplicate_name(actions):
    with pytest.raises(ValueError):
        actions.capture_scene("Evening", 1)


def test_end_state_of_fade_is_the_scene(actions):
    assert actions.end_state(sched("fade", scene_id=1, fade_minutes=30)) == {
        1: LightState(True, "white", brightness=60, temp=30),
        2: LightState(True, "color", hue=200, sat=50, brightness=40),
    }


def test_end_state_of_off_is_power_off_for_group(actions):
    assert actions.end_state(sched("off", group_id=1)) == {
        1: LightState(False), 2: LightState(False)}


def test_end_state_of_on_uses_last_state(actions, conn, add_device):
    add_device(id=3, kind="plug")
    with conn:
        conn.execute("UPDATE devices SET group_id=1 WHERE id=3")
        conn.execute("UPDATE devices SET last_state=? WHERE id=1",
                     (LightState(False, brightness=30).to_json(),))
        conn.execute("UPDATE devices SET last_state=NULL WHERE id=2")
    assert actions.end_state(sched("on", group_id=1)) == {
        1: LightState(True, brightness=30), 2: LightState(True), 3: LightState(True)}


def test_end_state_unknown_targets_are_empty(actions):
    assert actions.end_state(sched("scene", scene_id=99)) == {}
    assert actions.end_state(sched("off", group_id=99)) == {}
