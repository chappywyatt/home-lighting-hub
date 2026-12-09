# Home Lighting Hub Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A hub service on an ASUS Tinker Board that controls Tuya Wi-Fi lights and plugs over the home network (schedules, sun triggers, scenes, fades) with a phone web app as the remote.

**Architecture:** One Python process holds four parts: a device layer (tinytuya behind our own driver interface), a scheduler loop, a fade engine, and a FastAPI web API that also serves the built React app. State lives in one SQLite file. The hub owns all timing, so schedules fire with no phone present and no internet.

**Tech Stack:** Python 3.11+, FastAPI, uvicorn, tinytuya, astral, SQLite (stdlib `sqlite3`), pytest. React 18 + Vite + TypeScript, Vitest + Testing Library. systemd on Debian/Armbian.

**Spec:** `docs/superpowers/specs/2026-12-07-home-lighting-hub-design.md` (the approved "Home Lighting Hub: Design" doc, exported as Markdown). Read it before starting.

## Before the build starts (Matt)

- [ ] Flash the Tinker Board Rev 1.2 with Armbian (Debian 12 "bookworm"), join it to the home network, enable SSH, note its address.
- [ ] Create a free account at iot.tuya.com, create a cloud project, link the Smart Life app to it by QR code, and note the Access ID, Access Secret and data-center region.
- [ ] On the Nighthawk router, reserve a fixed address for each light, plug and the Tinker Board.
- [ ] Create a private GitHub repository named `home-lighting-hub`.
- [ ] Export the design doc as Markdown to the Spec path above.

## Global Constraints

- Runs on ARMv7 32-bit (Tinker Board Rev 1.2, 2 GB RAM). No dependency that fails to install there. If one fails in Task 1, stop and report; do not substitute silently.
- Python 3.11 or newer. The board never needs Node: `web/dist` is built on the development computer and committed.
- Control is local only. No call to Tuya's cloud except the user-triggered key sync in Task 3.
- Local keys and Tuya cloud credentials live only in `/var/lib/lighting-hub/secrets.json` (mode 600, owned by the service user). Never in the repository, the database, logs or API responses.
- The hub listens on the home network only (port 8080). No port forwarding, no outside access.
- No user accounts. An optional PIN is sent as header `X-Hub-Pin`.
- Smart plugs are on/off only and are skipped by fades.
- All schedule times are local wall-clock times in the configured timezone. Default location: latitude 34.2143, longitude -80.9740, timezone `America/New_York`.
- Every task ships with its tests, and is not done until they pass on the development computer. Tasks 1 and 10 also verify on the board.
- Blocking device calls never run on the web request event loop: FastAPI endpoints are plain `def`, and the scheduler and fades run on background threads. Each thread opens its own SQLite connection (WAL mode).

## Review Focus

1. **A light is offline when its schedule fires.** Expected: it is retried, the other lights in the scene still change, the failure is logged and shown as a warning in the app. (Test in Task 2 and Task 6.)
2. **The hub was off when a schedule should have fired.** Expected: on start it applies the most recent state each schedule should have produced in the last 24 hours. (Test in Task 6.)
3. **Daylight saving change days.** Expected: a 02:30 schedule fires once at 03:30 on spring-forward day; a 01:30 schedule fires once, not twice, on fall-back day. (Test in Task 4.)
4. **Someone changes a light by hand during a fade.** Expected: the fade stops for that light only and the manual setting stays. (Test in Task 5 and Task 7.)
5. **A synced device is not a light or plug (for example a gateway), or its key has gone stale.** Expected: it is listed as "unsupported" or "needs key refresh", never crashes a scan, and is not retried forever. (Test in Task 2 and Task 3.)

---

## File Structure

```
hub/
  config.py            paths and settings access
  db.py                connection factory, schema, migrations
  models.py            dataclasses shared by every part
  secrets_store.py     read/write secrets.json
  devices/
    base.py            DeviceDriver protocol, DeviceOffline, DeviceKeyInvalid
    fake.py            FakeDriver for tests
    tuya.py            TinyTuyaDriver
    manager.py         DeviceManager: send with retry, status, cache
    discovery.py       cloud key sync, LAN scan, classify, add
  suntime.py           sunrise and sunset for a date
  timing.py            next_fire for a schedule (pure)
  fades.py             fade_steps (pure) and FadeEngine
  actions.py           apply scene, group power, fade to scene, capture scene
  scheduler.py         SchedulerLoop: tick, fire, catch_up
  events.py            event log read/write
  api/
    app.py             create_app, PIN check, static files
    routes_devices.py  routes_groups.py  routes_scenes.py
    routes_schedules.py  routes_system.py
  main.py              wires parts, starts threads and uvicorn
web/                   React app (src/, dist/ committed)
scripts/
  board_check.sh  install.sh  hardware_check.py  backup.sh
  lighting-hub.service  lighting-hub-backup.service  lighting-hub-backup.timer
tests/                 mirrors hub/ one test file per module
```

---

### Task 1: Scaffold, data layer, and board proof

**Files:**
- Create: `pyproject.toml`, `hub/__init__.py`, `hub/config.py`, `hub/db.py`, `hub/models.py`, `hub/secrets_store.py`, `scripts/board_check.sh`, `.gitignore`, `README.md`
- Test: `tests/test_db.py`, `tests/test_secrets_store.py`

**Interfaces:**
- Produces:
  - `hub.config.DATA_DIR: Path` (env `HUB_DATA_DIR`, default `/var/lib/lighting-hub`), `DB_PATH`, `SECRETS_PATH`
  - `hub.db.connect(path: Path | None = None) -> sqlite3.Connection` (row factory `sqlite3.Row`, WAL, foreign keys on) and `hub.db.migrate(conn) -> None`
  - `hub.secrets_store.load() -> dict`, `save(data: dict) -> None` (writes mode 600), `local_key(tuya_id: str) -> str | None`, `set_local_key(tuya_id: str, key: str) -> None`
  - Dataclasses in `hub.models`:

```python
@dataclass(frozen=True)
class LightState:
    power: bool
    mode: Literal["color", "white"] = "white"
    hue: int = 0          # 0-359
    sat: int = 0          # 0-100
    brightness: int = 100 # 1-100
    temp: int = 0         # 0 = warmest, 100 = coolest

@dataclass
class Device:
    id: int; tuya_id: str; name: str; address: str; version: str
    kind: Literal["color_light", "white_light", "plug", "unsupported"]
    group_id: int | None; online: bool; needs_key: bool
    last_state: LightState | None

@dataclass
class Group:    id: int; name: str
@dataclass
class Scene:    id: int; name: str; states: dict[int, LightState]  # device_id -> state
@dataclass
class Schedule:
    id: int; name: str; enabled: bool
    trigger: Literal["fixed", "sunrise", "sunset"]
    time: str | None       # "HH:MM", fixed only
    offset_min: int        # sunrise/sunset only, may be negative
    days: list[int]        # 0 = Monday ... 6 = Sunday
    action: Literal["scene", "on", "off", "fade"]
    scene_id: int | None   # scene and fade
    group_id: int | None   # on and off
    fade_minutes: int      # fade only
    last_result: Literal["ok", "partial", "failed"] | None
@dataclass(frozen=True)
class Location: lat: float; lon: float; tz: str
@dataclass
class ActionResult: ok: list[int]; failed: list[int]  # device ids
```

  - `LightState.to_json() -> str` and `LightState.from_json(s: str) -> LightState`

Schema for `migrate` (one `schema_version` row; this is version 1):

```sql
CREATE TABLE groups(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE devices(id INTEGER PRIMARY KEY, tuya_id TEXT NOT NULL UNIQUE, name TEXT NOT NULL,
  address TEXT NOT NULL, version TEXT NOT NULL, kind TEXT NOT NULL,
  group_id INTEGER REFERENCES groups(id) ON DELETE SET NULL,
  online INTEGER NOT NULL DEFAULT 1, needs_key INTEGER NOT NULL DEFAULT 0, last_state TEXT);
CREATE TABLE scenes(id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE scene_states(scene_id INTEGER NOT NULL REFERENCES scenes(id) ON DELETE CASCADE,
  device_id INTEGER NOT NULL REFERENCES devices(id) ON DELETE CASCADE,
  state TEXT NOT NULL, PRIMARY KEY(scene_id, device_id));
CREATE TABLE schedules(id INTEGER PRIMARY KEY, name TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
  trigger TEXT NOT NULL, time TEXT, offset_min INTEGER NOT NULL DEFAULT 0, days TEXT NOT NULL,
  action TEXT NOT NULL, scene_id INTEGER REFERENCES scenes(id) ON DELETE CASCADE,
  group_id INTEGER REFERENCES groups(id) ON DELETE CASCADE,
  fade_minutes INTEGER NOT NULL DEFAULT 0, last_result TEXT);
CREATE TABLE events(id INTEGER PRIMARY KEY, ts TEXT NOT NULL, kind TEXT NOT NULL,
  schedule_id INTEGER, device_id INTEGER, ok INTEGER NOT NULL, detail TEXT NOT NULL DEFAULT '',
  acknowledged INTEGER NOT NULL DEFAULT 0);
CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
```

`settings` seeds: `lat=34.2143`, `lon=-80.9740`, `tz=America/New_York`, `pin_hash=` (empty means no PIN).

- [ ] **Step 1: Write failing tests** in `tests/test_db.py`: `test_migrate_creates_tables` (all seven tables exist), `test_migrate_is_idempotent` (second call raises nothing, version stays 1), `test_settings_seeded` (`tz == "America/New_York"`), `test_lightstate_json_roundtrip`. In `tests/test_secrets_store.py`: `test_save_sets_mode_600` (`stat.S_IMODE == 0o600`), `test_local_key_roundtrip`, `test_load_missing_file_returns_empty_dict`. Tests use `tmp_path` and set `HUB_DATA_DIR`.
- [ ] **Step 2: Run** `pytest tests/test_db.py tests/test_secrets_store.py -v`. Expected: FAIL, modules not found.
- [ ] **Step 3: Implement** `pyproject.toml` (dependencies: `fastapi`, `uvicorn`, `tinytuya`, `astral`; dev: `pytest`, `httpx`), then the four `hub/` modules to the interfaces above.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Write `scripts/board_check.sh`**: prints `python3 --version`, `uname -m`, creates a venv in `/tmp/hubcheck`, `pip install` the runtime dependencies, runs `python -c "import fastapi, tinytuya, astral, cryptography; print('BOARD OK')"`, and prints the `timedatectl` sync status.
- [ ] **Step 6: Run on the board** over SSH. Expected: Python 3.11+, `armv7l`, `BOARD OK`, clock synchronized. Any failure: stop and report to Matt with the output.
- [ ] **Step 7: Commit** `feat: scaffold, schema, secrets store, board check`.

---

### Task 2: Device layer

**Files:**
- Create: `hub/devices/__init__.py`, `hub/devices/base.py`, `hub/devices/fake.py`, `hub/devices/tuya.py`, `hub/devices/manager.py`, `hub/events.py`
- Test: `tests/test_manager.py`, `tests/test_tuya_driver.py`, `tests/test_events.py`

**Interfaces:**
- Consumes: Task 1 models, `db.connect`, `secrets_store.local_key`.
- Produces:
  - `base.DeviceDriver` Protocol: `get_state(self) -> LightState`, `set_state(self, state: LightState) -> None`. Exceptions `DeviceOffline`, `DeviceKeyInvalid`.
  - `fake.FakeDriver(kind)`: attributes `state: LightState`, `sent: list[LightState]`, `fail_next: int` (raise `DeviceOffline` that many times), `key_invalid: bool`.
  - `tuya.TinyTuyaDriver(device: Device, local_key: str)`.
  - `manager.DeviceManager(conn, driver_factory: Callable[[Device], DeviceDriver], sleep: Callable[[float], None] = time.sleep)` with `list() -> list[Device]`, `get(device_id: int) -> Device`, `send(device_id: int, state: LightState) -> bool`, `refresh(device_id: int) -> LightState | None`, `RETRY_DELAYS = (1, 3, 9)`.
  - `events.log(conn, kind: str, ok: bool, detail: str = "", schedule_id: int | None = None, device_id: int | None = None) -> int`, `events.recent(conn, limit: int = 100) -> list[dict]`, `events.unacknowledged_failures(conn) -> list[dict]`, `events.acknowledge(conn, event_id: int) -> None`. Kinds: `schedule_fired`, `command_failed`, `key_invalid`, `hub_started`.

`send` behavior: try once, then once after each delay in `RETRY_DELAYS`. On success set `online=1` and store `last_state`. After the last failure set `online=0`, log `command_failed`, return `False`. On `DeviceKeyInvalid` set `needs_key=1`, log `key_invalid`, return `False` with no retry. A device with `kind == "unsupported"` or `needs_key` returns `False` without calling the driver. For `kind == "plug"` only `power` is sent.

`TinyTuyaDriver`: use `tinytuya.BulbDevice` for lights and `tinytuya.OutletDevice` for plugs, with `set_version(float(device.version))` and a 5-second socket timeout. Read the installed tinytuya's `BulbDevice` documentation for the exact color, white and brightness calls before writing; map `LightState` hue/sat/brightness to its HSV call and temp/brightness to its white call. A tinytuya error result containing a decrypt or key error raises `DeviceKeyInvalid`; any other error or timeout raises `DeviceOffline`.

- [ ] **Step 1: Write failing tests.** `tests/test_manager.py`:

```python
def test_send_success_marks_online_and_caches(mgr, fake):
    assert mgr.send(1, LightState(power=True, brightness=50)) is True
    assert mgr.get(1).online and mgr.get(1).last_state.brightness == 50

def test_send_retries_then_succeeds(mgr, fake, sleeps):
    fake.fail_next = 2
    assert mgr.send(1, LightState(power=True)) is True
    assert sleeps == [1, 3]

def test_send_gives_up_marks_offline_and_logs(mgr, fake, sleeps, conn):
    fake.fail_next = 99
    assert mgr.send(1, LightState(power=True)) is False
    assert sleeps == [1, 3, 9] and mgr.get(1).online is False
    assert events.unacknowledged_failures(conn)[0]["kind"] == "command_failed"

def test_key_invalid_flags_device_without_retry(mgr, fake, sleeps):
    fake.key_invalid = True
    assert mgr.send(1, LightState(power=True)) is False
    assert sleeps == [] and mgr.get(1).needs_key is True

def test_unsupported_device_is_never_called(mgr_with_unsupported, fake):
    assert mgr_with_unsupported.send(1, LightState(power=True)) is False
    assert fake.sent == []

def test_plug_receives_power_only(mgr_with_plug, fake):
    mgr_with_plug.send(1, LightState(power=True, mode="color", hue=120, sat=100))
    assert fake.sent[-1] == LightState(power=True)
```

  `tests/test_tuya_driver.py` patches `tinytuya.BulbDevice`/`OutletDevice` with a mock: `test_key_error_raises_key_invalid`, `test_timeout_raises_offline`, `test_plug_uses_outlet_device`.
- [ ] **Step 2: Run** `pytest tests/test_manager.py tests/test_tuya_driver.py tests/test_events.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the modules to the interfaces above.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: device layer with retry, offline and key-invalid handling`.

---

### Task 3: Key sync, discovery and adding devices

**Files:**
- Create: `hub/devices/discovery.py`
- Test: `tests/test_discovery.py`

**Interfaces:**
- Consumes: `secrets_store`, `db.connect`, Task 2 manager.
- Produces:
  - `discovery.sync_keys(cloud=None) -> list[dict]`: reads `tuya_cloud` credentials (`region`, `access_id`, `access_secret`) from secrets, calls tinytuya's cloud device list, stores each `local_key` via `secrets_store.set_local_key`, returns `[{tuya_id, name, category}]`. Never returns keys.
  - `discovery.scan_lan(scanner=None) -> dict[str, dict]`: tinytuya LAN scan, returns `{tuya_id: {"address": str, "version": str}}`.
  - `discovery.classify(category: str) -> str`: Tuya category `dj`, `dd`, `dc`, `xdd`, `fwd` to `color_light`; `cz`, `pc` to `plug`; anything else to `unsupported`. After adding, a light whose first status read shows no color data point is stored as `white_light`.
  - `discovery.candidates(conn) -> list[dict]`: synced devices not yet in `devices`, each `{tuya_id, name, kind, address | None, version | None}`.
  - `discovery.add(conn, tuya_id: str) -> Device`: raises `ValueError("not found on network")` when the LAN scan has no address for it.
  - `discovery.relocate(conn, device_id: int) -> bool`: rescans and updates `address` by `tuya_id`.
  - Successful `sync_keys` clears `needs_key` on every device whose key changed.

- [ ] **Step 1: Write failing tests** with injected fake `cloud` and `scanner`: `test_sync_stores_keys_and_hides_them` (returned dicts have no `key` field; `secrets_store.local_key("abc") == "k1"`), `test_classify_known_and_unknown` (`classify("dj") == "color_light"`, `classify("cz") == "plug"`, `classify("wg2") == "unsupported"`), `test_candidates_excludes_added`, `test_add_fails_when_not_on_network`, `test_add_unsupported_device_is_stored_as_unsupported`, `test_relocate_updates_address`, `test_sync_clears_needs_key_when_key_changed`, `test_scan_error_on_one_device_does_not_abort` (a malformed scan entry is skipped).
- [ ] **Step 2: Run** `pytest tests/test_discovery.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `discovery.py`. Check the installed tinytuya's `Cloud` class and `deviceScan` function for the exact call names and return shapes first.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: key sync, LAN discovery, add devices`.

---

### Task 4: Sun times and schedule timing

**Files:**
- Create: `hub/suntime.py`, `hub/timing.py`
- Test: `tests/test_suntime.py`, `tests/test_timing.py`

**Interfaces:**
- Produces:
  - `suntime.sun_event(day: date, kind: Literal["sunrise", "sunset"], loc: Location) -> datetime` (timezone-aware, in `loc.tz`), using `astral`.
  - `timing.fire_time_on(s: Schedule, day: date, loc: Location) -> datetime | None`: the fire time on that local date, or `None` when `day.weekday()` is not in `s.days`.
  - `timing.next_fire(s: Schedule, after: datetime, loc: Location) -> datetime | None`: first fire time strictly after `after`; `None` when `s.days` is empty. Searches at most 8 days ahead.
  - `timing.previous_fire(s: Schedule, before: datetime, loc: Location, max_hours: int = 24) -> datetime | None`.

Fixed-time rule on clock-change days: a local time that does not exist moves forward by the gap (02:30 becomes 03:30); a local time that occurs twice uses the first occurrence only.

- [ ] **Step 1: Write failing tests.**

```python
LOC = Location(34.2143, -80.9740, "America/New_York")
TZ = ZoneInfo("America/New_York")

def test_summer_solstice_sunrise_and_sunset():
    r = sun_event(date(2026, 6, 21), "sunrise", LOC)
    s = sun_event(date(2026, 6, 21), "sunset", LOC)
    assert time(6, 5) <= r.timetz().replace(tzinfo=None) <= time(6, 25)
    assert time(20, 30) <= s.timetz().replace(tzinfo=None) <= time(20, 50)

def test_winter_solstice_sunset():
    s = sun_event(date(2026, 12, 21), "sunset", LOC)
    assert time(17, 5) <= s.timetz().replace(tzinfo=None) <= time(17, 30)

def test_fixed_weekday_schedule_skips_weekend():
    s = sched(trigger="fixed", time="06:30", days=[0, 1, 2, 3, 4])
    after = datetime(2026, 12, 11, 7, 0, tzinfo=TZ)        # Friday
    assert next_fire(s, after, LOC) == datetime(2026, 12, 14, 6, 30, tzinfo=TZ)

def test_sunset_offset_is_applied():
    s = sched(trigger="sunset", offset_min=-30, days=list(range(7)))
    f = next_fire(s, datetime(2026, 12, 21, 12, 0, tzinfo=TZ), LOC)
    assert f == sun_event(date(2026, 12, 21), "sunset", LOC) - timedelta(minutes=30)

def test_spring_forward_nonexistent_time_shifts_forward():
    s = sched(trigger="fixed", time="02:30", days=list(range(7)))
    f = next_fire(s, datetime(2027, 3, 14, 0, 0, tzinfo=TZ), LOC)
    assert (f.hour, f.minute, f.utcoffset()) == (3, 30, timedelta(hours=-4))

def test_fall_back_fires_once():
    s = sched(trigger="fixed", time="01:30", days=list(range(7)))
    first = next_fire(s, datetime(2027, 11, 7, 0, 0, tzinfo=TZ), LOC)
    assert first.utcoffset() == timedelta(hours=-4)
    assert next_fire(s, first, LOC).date() == date(2027, 11, 8)

def test_no_days_returns_none():
    assert next_fire(sched(days=[]), datetime(2026, 12, 7, tzinfo=TZ), LOC) is None

def test_previous_fire_within_24_hours():
    s = sched(trigger="fixed", time="22:00", days=list(range(7)))
    now = datetime(2026, 12, 8, 6, 0, tzinfo=TZ)
    assert previous_fire(s, now, LOC) == datetime(2026, 12, 7, 22, 0, tzinfo=TZ)
```

- [ ] **Step 2: Run** `pytest tests/test_suntime.py tests/test_timing.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** both modules. Do clock-change handling by converting through UTC, not by attaching `tzinfo` to a naive time.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: sun times and schedule timing with DST rules`.

---

### Task 5: Fades and actions

**Files:**
- Create: `hub/fades.py`, `hub/actions.py`
- Test: `tests/test_fades.py`, `tests/test_actions.py`

**Interfaces:**
- Consumes: `DeviceManager.send`, `DeviceManager.get`, models.
- Produces:
  - `fades.STEP_SECONDS = 5`
  - `fades.fade_steps(start: LightState | None, target: LightState, steps: int) -> list[LightState]` (pure; length is `steps`; last item equals `target`).
  - `fades.FadeEngine(manager: DeviceManager)` with `start(targets: dict[int, LightState], minutes: int) -> None`, `cancel(device_id: int) -> None`, `active() -> set[int]`, `advance() -> None` (sends the next step for every active device; called every `STEP_SECONDS` by `run_forever(stop: threading.Event)`).
  - `actions.Actions(conn, manager, fades)` with `apply_scene(scene_id: int) -> ActionResult`, `set_group_power(group_id: int, on: bool) -> ActionResult`, `fade_to_scene(scene_id: int, minutes: int) -> ActionResult`, `set_device(device_id: int, state: LightState) -> bool`, `capture_scene(name: str, group_id: int) -> int`, `end_state(schedule: Schedule) -> dict[int, LightState]` (the state each device has once the schedule's action completes).

`fade_steps` rules, step `i` of `n` (1-based), values rounded with `round()`:
- `start` is `None` or off, target on: brightness runs from 0 toward target; the first step is at least 1; color, temp and mode are the target's from step 1.
- Both on, same mode: brightness, sat and temp interpolate linearly; hue takes the shortest way round the 360 circle.
- Both on, different mode: mode, hue, sat and temp are the target's from step 1; brightness interpolates.
- Target off: brightness interpolates toward 1 with color unchanged; the last step is `LightState(power=False)`.

`FadeEngine.start` uses `steps = max(1, minutes * 60 // STEP_SECONDS)`, skips plugs and unsupported devices, and replaces any fade already running on the same device. `advance` drops a device from the fade when `send` returns `False`. `Actions.set_device` and `apply_scene` call `fades.cancel` for each device they touch before sending. `fade_to_scene` applies plug states immediately.

- [ ] **Step 1: Write failing tests.**

```python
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

def test_engine_runs_to_target(engine, fake):
    engine.start({1: LightState(True, brightness=80)}, minutes=1)   # 12 steps
    for _ in range(12): engine.advance()
    assert fake.sent[-1].brightness == 80 and engine.active() == set()

def test_cancel_stops_one_device_only(engine, fakes):
    engine.start({1: T, 2: T}, minutes=1); engine.advance()
    engine.cancel(1); engine.advance()
    assert len(fakes[1].sent) == 1 and len(fakes[2].sent) == 2

def test_manual_set_cancels_fade(actions, engine):
    engine.start({1: T}, minutes=1)
    actions.set_device(1, LightState(True, brightness=5))
    assert 1 not in engine.active()

def test_plugs_are_skipped_by_fades(engine_with_plug):
    engine_with_plug.start({1: T}, minutes=1)
    assert engine_with_plug.active() == set()

def test_apply_scene_reports_partial_failure(actions, fakes):
    fakes[2].fail_next = 99
    r = actions.apply_scene(1)
    assert r.ok == [1] and r.failed == [2]

def test_capture_scene_saves_current_states(actions, conn): ...
def test_end_state_of_fade_is_the_scene(actions): ...
def test_end_state_of_off_is_power_off_for_group(actions): ...
```

- [ ] **Step 2: Run** `pytest tests/test_fades.py tests/test_actions.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** both modules. `FadeEngine` guards its state with one `threading.Lock`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: fade engine and actions`.

---

### Task 6: Scheduler loop, event log and catch-up

**Files:**
- Create: `hub/scheduler.py`
- Test: `tests/test_scheduler.py`

**Interfaces:**
- Consumes: `timing.next_fire`, `timing.previous_fire`, `Actions`, `events.log`.
- Produces:
  - `scheduler.SchedulerLoop(conn, actions: Actions, loc_provider: Callable[[], Location], now: Callable[[], datetime])` with `tick() -> list[int]` (ids fired), `catch_up() -> list[int]` (device ids set), `run_forever(stop: threading.Event)` (calls `tick` every 20 seconds), `TICK_SECONDS = 20`.
  - `scheduler.load_schedules(conn) -> list[Schedule]`, `scheduler.result_of(r: ActionResult) -> str` (`ok` when `failed` is empty, `failed` when `ok` is empty and `failed` is not, else `partial`).

`tick` fires every enabled schedule whose fire time `f` satisfies `last_tick < f <= now`, in ascending `(f, id)` order, then stores `last_tick = now`. The first `tick` after start uses `last_tick = now`, so nothing fires twice with `catch_up`. Each firing runs the action, writes `last_result`, and logs `schedule_fired` with `ok = (result == "ok")` and a `detail` naming the failed devices. An exception inside one schedule is logged as failed and does not stop the others.

`catch_up` (run once at start, after logging `hub_started`): for each enabled schedule take `previous_fire` within 24 hours; order all of them by time; build a per-device final state by replaying `Actions.end_state` in order; send each device its final state.

- [ ] **Step 1: Write failing tests.**

```python
def test_tick_fires_due_schedule_once(loop, clock, fake):
    clock.set(2026, 12, 7, 6, 29, 50); loop.tick()
    clock.set(2026, 12, 7, 6, 30, 10); assert loop.tick() == [1]
    clock.set(2026, 12, 7, 6, 30, 30); assert loop.tick() == []

def test_disabled_schedule_does_not_fire(loop, clock): ...

def test_same_minute_schedules_fire_in_id_order(loop, clock, fake):
    # schedule 1: scene A at 22:00, schedule 2: off at 22:00
    assert loop.tick() == [1, 2] and fake.sent[-1].power is False

def test_offline_light_gives_partial_and_alert(loop, clock, fakes, conn):
    fakes[2].fail_next = 99
    loop.tick()
    assert load_schedules(conn)[0].last_result == "partial"
    assert fakes[1].sent != []
    assert any(e["kind"] == "schedule_fired" for e in events.unacknowledged_failures(conn))

def test_exception_in_one_schedule_does_not_stop_others(loop, clock): ...

def test_catch_up_applies_latest_state_after_outage(loop, clock, fake):
    # 21:00 wind-down fade to scene "Dim", 22:30 off; hub starts at 23:00
    clock.set(2026, 12, 7, 23, 0)
    loop.catch_up()
    assert fake.sent[-1].power is False

def test_catch_up_ignores_fires_older_than_24_hours(loop, clock, fake): ...

def test_catch_up_then_first_tick_does_not_refire(loop, clock): ...
```

- [ ] **Step 2: Run** `pytest tests/test_scheduler.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `scheduler.py`.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: scheduler loop with event log and catch-up`.

---

### Task 7: Web API

**Files:**
- Create: `hub/api/__init__.py`, `hub/api/app.py`, `hub/api/routes_devices.py`, `hub/api/routes_groups.py`, `hub/api/routes_scenes.py`, `hub/api/routes_schedules.py`, `hub/api/routes_system.py`, `hub/main.py`
- Test: `tests/test_api.py`

**Interfaces:**
- Consumes: everything above.
- Produces: `api.app.create_app(conn_factory, manager, actions, fades, discovery, loc_provider) -> FastAPI`; `main.main()` wires real parts, starts the fade and scheduler threads, runs `catch_up`, serves on `0.0.0.0:8080`.

Routes (JSON; all under `/api`; `LightState` as an object with the dataclass field names):

| Method and path | Body | Returns |
| --- | --- | --- |
| GET `/devices` | | list of Device (no keys) |
| POST `/devices/sync` | | candidates list; 400 with `{"detail": "Tuya credentials not set"}` when missing |
| POST `/devices` | `{tuya_id}` | Device; 404 when not on network |
| PATCH `/devices/{id}` | `{name?, group_id?}` | Device |
| DELETE `/devices/{id}` | | 204 |
| POST `/devices/{id}/state` | partial LightState, merged over `last_state` | `{ok: bool}` |
| GET, POST `/groups`; PATCH, DELETE `/groups/{id}` | `{name}` | Group |
| POST `/groups/{id}/power` | `{on: bool}` | ActionResult |
| GET, POST `/scenes`; PUT, DELETE `/scenes/{id}` | `{name, states: {device_id: LightState}}` | Scene |
| POST `/scenes/capture` | `{name, group_id}` | Scene |
| POST `/scenes/{id}/apply` | | ActionResult |
| GET, POST `/schedules`; PUT, DELETE `/schedules/{id}` | Schedule fields | Schedule plus `next_fire` (ISO 8601 or null) |
| GET `/status` | | `{alerts: [event], fading: [device_id], time: ISO}` |
| GET `/events` | | last 100 events |
| POST `/events/{id}/ack` | | 204 |
| GET, PUT `/settings` | `{lat, lon, tz, pin?, tuya_cloud?: {region, access_id, access_secret}}` | `{lat, lon, tz, pin_set: bool, tuya_cloud_set: bool}` |
| POST `/hardware-check` | | `[{device_id, name, ok, detail}]` |

Validation (422 on failure): `time` matches `HH:MM` and is required for `fixed`; `days` values are 0 to 6; `scene_id` required for `scene` and `fade`; `group_id` required for `on` and `off`; `fade_minutes` is 1 to 180 for `fade`; `offset_min` is -180 to 180; brightness 1 to 100; hue 0 to 359; `tz` is a valid IANA zone. PIN: when `pin_hash` is set, every `/api` request without a matching `X-Hub-Pin` header gets 401; the hash is SHA-256 with a per-install salt stored in settings. `PUT /settings` writes `tuya_cloud` to secrets only. The app serves `web/dist` at `/` with `index.html` as the fallback for non-API paths. `/hardware-check` turns each supported device on, sets a light to hue 120 at brightness 30, reads state back, then restores the prior state.

- [ ] **Step 1: Write failing tests** with `TestClient` and `FakeDriver`: `test_list_devices_never_exposes_keys`, `test_set_state_merges_partial` (POST `{brightness: 40}` keeps prior hue), `test_manual_state_cancels_fade` (after it, `/status` `fading` excludes the device), `test_scene_crud_and_apply`, `test_capture_scene`, `test_schedule_validation_rejects_missing_time` (422), `test_schedule_validation_rejects_fade_minutes_zero` (422), `test_schedule_returns_next_fire`, `test_status_lists_unacknowledged_failures_then_ack_clears`, `test_pin_required_when_set` (401 without header, 200 with), `test_settings_never_return_secrets`, `test_sync_without_credentials_is_400`, `test_delete_group_unassigns_devices`, `test_unknown_path_serves_index_html`.
- [ ] **Step 2: Run** `pytest tests/test_api.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the routes and `main.py`.
- [ ] **Step 4: Run** `pytest -v` (whole suite). Expected: PASS.
- [ ] **Step 5: Commit** `feat: web API and service entry point`.

---

### Task 8: Phone app, Home and Scenes

**Files:**
- Create: `web/package.json`, `web/vite.config.ts`, `web/index.html`, `web/public/manifest.webmanifest`, `web/src/main.tsx`, `web/src/App.tsx`, `web/src/api.ts`, `web/src/types.ts`, `web/src/components/TabBar.tsx`, `web/src/components/ColorControl.tsx`, `web/src/components/AlertBanner.tsx`, `web/src/screens/Home.tsx`, `web/src/screens/Room.tsx`, `web/src/screens/Scenes.tsx`, `web/src/styles.css`
- Test: `web/src/screens/Home.test.tsx`, `web/src/screens/Scenes.test.tsx`, `web/src/components/ColorControl.test.tsx`

**Interfaces:**
- Consumes: Task 7 routes.
- Produces: `api.ts` exports one typed function per route (`getDevices`, `setDeviceState`, `setGroupPower`, `getScenes`, `applyScene`, `captureScene`, `getStatus`, `ackEvent`, and the rest), each adding `X-Hub-Pin` when a PIN is stored. `types.ts` mirrors the API shapes with the same field names. `App.tsx` routes four tabs: Home, Schedules, Scenes, Settings (the last two are placeholders until Task 9).

Behavior:
- Home lists each room (group) with an on/off toggle, the count of lights on, and "Ungrouped" last. It polls `/status` and `/devices` every 5 seconds while visible.
- `AlertBanner` shows unacknowledged failures at the top of Home with a Dismiss button that calls `ackEvent`.
- Room shows each device: plugs get a toggle only; lights get `ColorControl` (power, brightness slider 1 to 100, a Color/White switch, hue and saturation sliders in Color, a warm-to-cool slider in White). Slider changes are sent 300 ms after the last movement. Offline devices are greyed out with "Offline"; `needs_key` devices show "Needs key refresh" and link to Settings.
- Room has a row of scene buttons for scenes that include a device in that room, and "Save as scene".
- Scenes lists scenes with Apply, Rename and Delete.
- Layout targets a 380 px wide phone, touch targets at least 44 px, light and dark by system setting. The PIN is kept in `localStorage` inside try/catch with an in-memory fallback. A 401 response shows a PIN prompt.
- `vite.config.ts` proxies `/api` to `http://localhost:8080` in development and builds to `web/dist`.

- [ ] **Step 1: Write failing tests** (API mocked with `vi.mock`): `Home` renders rooms and toggling calls `setGroupPower(id, true)`; `Home` shows the alert banner and Dismiss calls `ackEvent`; `ColorControl` hides hue and saturation in White mode; `ColorControl` debounces to one `onChange` after 300 ms; a plug renders no sliders; an offline device's controls are disabled; `Scenes` Apply calls `applyScene(id)`.
- [ ] **Step 2: Run** `npm test` in `web/`. Expected: FAIL.
- [ ] **Step 3: Implement** the files above.
- [ ] **Step 4: Run** `npm test` and `npm run build`. Expected: PASS and a `web/dist` folder.
- [ ] **Step 5: Commit** `feat: phone app home, room and scenes` (include `web/dist`).

---

### Task 9: Phone app, Schedules and Settings

**Files:**
- Create: `web/src/screens/Schedules.tsx`, `web/src/screens/ScheduleEditor.tsx`, `web/src/screens/Settings.tsx`, `web/src/components/DayPicker.tsx`
- Modify: `web/src/App.tsx`
- Test: `web/src/screens/ScheduleEditor.test.tsx`, `web/src/screens/Schedules.test.tsx`, `web/src/screens/Settings.test.tsx`

**Interfaces:**
- Consumes: Task 8 `api.ts`, `types.ts`.

Behavior:
- Schedules lists each schedule with name, a plain-language summary ("Weekdays at 6:30 AM, fade to Morning over 30 min"), next run time, last result (a warning mark for `partial` or `failed`), and an enable switch.
- "New schedule" offers three starting points: Blank, Wake-up fade (fixed 06:30, weekdays, fade, 30 minutes) and Wind-down fade (sunset, offset 60, every day, fade, 45 minutes). Each only prefills the editor.
- ScheduleEditor fields: name; trigger (At a time, Sunrise, Sunset); time or an offset in minutes with a Before/After choice; `DayPicker` with Every day, Weekdays and Weekends shortcuts; action (Apply scene, Fade to scene, Turn on, Turn off); scene or room picker; fade length. Save is disabled until the form is valid by Task 7's validation rules. Delete asks for confirmation inside the page, not with a browser dialog.
- Settings sections: Devices (rename, assign room, remove, status); Add devices ("Sync from Smart Life" calls `/devices/sync`, lists candidates with Add buttons, unsupported ones labeled and not addable); Rooms (add, rename, delete); Tuya connection (region, Access ID, Access Secret; write-only, shown as "Saved" once set); Location (latitude, longitude, timezone); PIN (set, change, remove); Hardware check (runs it and lists pass or fail per device); Event log (last 100).

- [ ] **Step 1: Write failing tests:** Wake-up preset prefills 06:30, weekdays, fade, 30; Save is disabled with no days selected; Sunset trigger hides the time field and shows offset; saving a Before offset of 30 sends `offset_min: -30`; the schedule list shows a warning mark for `partial`; Settings sync lists candidates and Add calls `addDevice(tuya_id)`; an unsupported candidate has no Add button; saved Tuya credentials render as "Saved" and never as values.
- [ ] **Step 2: Run** `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement** the screens.
- [ ] **Step 4: Run** `npm test` and `npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: phone app schedules and settings` (include `web/dist`).

---

### Task 10: Install on the board, hardware check and backup

**Files:**
- Create: `scripts/install.sh`, `scripts/lighting-hub.service`, `scripts/hardware_check.py`, `scripts/backup.sh`, `scripts/lighting-hub-backup.service`, `scripts/lighting-hub-backup.timer`
- Modify: `README.md`
- Test: `tests/test_end_to_end.py`

**Interfaces:**
- Consumes: `main.main`, `/api/hardware-check`.

- `install.sh` (idempotent, run with sudo on the board): creates system user `lighthub`; creates `/var/lib/lighting-hub` (mode 700, owned by `lighthub`); creates a venv at `/opt/lighting-hub/venv` and installs the package from the checked-out repository; installs and enables the three systemd units; prints the app address.
- `lighting-hub.service`: `User=lighthub`, `ExecStart=/opt/lighting-hub/venv/bin/python -m hub.main`, `Restart=always`, `RestartSec=5`, `After=network-online.target time-sync.target`, `Wants=network-online.target`.
- `backup.sh`: `sqlite3 hub.db ".backup ..."` into `/var/lib/lighting-hub/backups/hub-YYYYMMDD.db`, keeps the newest 14. The timer runs it daily at 03:15.
- `hardware_check.py`: command-line wrapper that calls `/api/hardware-check` on localhost and prints a pass/fail line per device; exit code 1 when any fails.
- `README.md`: first-time setup in order (install, open the app, enter Tuya credentials, Sync from Smart Life, add devices, make rooms, run the hardware check), how to update (`git pull`, `sudo scripts/install.sh`), how to refresh keys after re-pairing a device, and how to restore a backup.

- [ ] **Step 1: Write the failing end-to-end test** `tests/test_end_to_end.py` using `FakeDriver`, a fake clock and the real app: create a room with two devices, capture a scene, create a fixed schedule for one minute ahead, advance the clock and call `tick`, then assert both fakes received the scene state, `/api/schedules` shows `last_result == "ok"`, and `/api/status` has no alerts. A second test makes one device fail and asserts `partial` plus one alert.
- [ ] **Step 2: Run** `pytest tests/test_end_to_end.py -v`. Expected: FAIL until wiring gaps are fixed; fix wiring only, no new features.
- [ ] **Step 3: Write** the scripts, units and README.
- [ ] **Step 4: Run** `pytest -v` and `npm test`. Expected: all PASS.
- [ ] **Step 5: Deploy to the board:** clone the repository, run `sudo scripts/install.sh`, then `systemctl status lighting-hub`. Expected: active (running).
- [ ] **Step 6: With Matt,** complete the README first-time setup, then run `python scripts/hardware_check.py`. Expected: a pass line for both strip controllers and all four plugs. Record what the white box by the strips synced as (controller, gateway or unsupported) in the README.
- [ ] **Step 7: Reboot the board** and confirm the service returns and `hub_started` appears in the event log.
- [ ] **Step 8: Commit** `feat: install, backup, hardware check, end-to-end test`.

---

## Not in this plan (phase two)

- Voice control through the phone's assistant calling `POST /api/scenes/{id}/apply`. Needs Matt's answer on Siri, Alexa or Google.
- Access from outside the home network.
