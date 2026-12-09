"""Scheduler loop: fires due schedules, logs results, catches up after an outage."""
import json
import logging
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Callable

from hub import events
from hub.actions import Actions
from hub.models import ActionResult, Location, Schedule
from hub.timing import next_fire, previous_fire

TICK_SECONDS = 20
GAP_COLLAPSE_SECONDS = 600  # longer gaps (clock jump, reboot) fire only the latest due fire
_MAX_FIRES_PER_SCHEDULE = 1000  # safety cap per tick window; a warning is logged when hit

log = logging.getLogger(__name__)


def load_schedules(conn: sqlite3.Connection) -> list[Schedule]:
    out = []
    for r in conn.execute("SELECT * FROM schedules ORDER BY id"):
        out.append(Schedule(
            id=r["id"], name=r["name"], enabled=bool(r["enabled"]), trigger=r["trigger"],
            time=r["time"], offset_min=r["offset_min"], days=list(json.loads(r["days"])),
            action=r["action"], scene_id=r["scene_id"], group_id=r["group_id"],
            fade_minutes=r["fade_minutes"], last_result=r["last_result"]))
    return out


def result_of(r: ActionResult) -> str:
    if not r.failed:
        return "ok"
    if not r.ok:
        return "failed"
    return "partial"


class SchedulerLoop:
    def __init__(self, conn: sqlite3.Connection, actions: Actions,
                 loc_provider: Callable[[], Location], now: Callable[[], datetime]):
        self.conn = conn
        self.actions = actions
        self.loc_provider = loc_provider
        self.now = now
        self.last_tick: datetime | None = None

    def _due(self, s: Schedule, last: datetime, now: datetime, loc: Location) -> list[datetime]:
        last_u = last.astimezone(timezone.utc)
        now_u = now.astimezone(timezone.utc)
        out = []
        cursor = last
        for _ in range(_MAX_FIRES_PER_SCHEDULE):
            f = next_fire(s, cursor, loc)
            if f is None or f.astimezone(timezone.utc) > now_u:
                break
            if f.astimezone(timezone.utc) > last_u:
                out.append(f)
            cursor = f
        else:
            log.warning("schedule %s hit the %d-fire cap in one tick window",
                        s.id, _MAX_FIRES_PER_SCHEDULE)
        return out

    def _run_action(self, s: Schedule) -> ActionResult:
        if s.action == "scene":
            return self.actions.apply_scene(s.scene_id)
        if s.action in ("on", "off"):
            return self.actions.set_group_power(s.group_id, s.action == "on")
        if s.action == "fade":
            return self.actions.fade_to_scene(s.scene_id, s.fade_minutes, schedule_id=s.id)
        raise ValueError(f"unknown action: {s.action}")

    def _device_names(self, ids: list[int]) -> str:
        names = []
        for i in ids:
            row = self.conn.execute("SELECT name FROM devices WHERE id=?", (i,)).fetchone()
            names.append(row["name"] if row else f"device {i}")
        return ", ".join(names)

    def _fire(self, s: Schedule) -> None:
        try:
            r = self._run_action(s)
            result = result_of(r)
            detail = s.name if not r.failed else f"{s.name}: failed: {self._device_names(r.failed)}"
        except Exception as e:  # one bad schedule must not stop the others
            log.exception("schedule %s failed", s.id)
            result, detail = "failed", f"{s.name}: {e}"
        try:
            with self.conn:
                self.conn.execute("UPDATE schedules SET last_result=? WHERE id=?", (result, s.id))
            events.log(self.conn, "schedule_fired", ok=(result == "ok"), detail=detail,
                       schedule_id=s.id)
        except Exception:
            log.exception("could not record result of schedule %s", s.id)

    def tick(self) -> list[int]:
        now = self.now()
        if self.last_tick is None:
            self.last_tick = now
            return []
        last = self.last_tick
        collapse = (now - last).total_seconds() > GAP_COLLAPSE_SECONDS
        loc = self.loc_provider()
        due: list[tuple[datetime, int, Schedule]] = []
        skipped = 0
        for s in load_schedules(self.conn):
            if not s.enabled:
                continue
            fires = self._due(s, last, now, loc)
            if collapse and len(fires) > 1:
                skipped += len(fires) - 1
                fires = fires[-1:]
            for f in fires:
                due.append((f.astimezone(timezone.utc), s.id, s))
        due.sort(key=lambda t: (t[0], t[1]))
        # Set once the due list is built: a failure above (location, schedules) retries
        # this window next tick; a failure below must not make later ticks re-fire it.
        self.last_tick = now
        if skipped:
            try:
                events.log(self.conn, "clock_jump", ok=True,
                           detail=f"{skipped} missed fires collapsed over {now - last}")
            except Exception:
                log.exception("could not log clock_jump")
        fired = []
        for _, sid, s in due:
            self._fire(s)
            fired.append(sid)
        return fired

    def catch_up(self) -> list[int]:
        now = self.now()
        loc = self.loc_provider()
        prev = []
        for s in load_schedules(self.conn):
            if not s.enabled:
                continue
            f = previous_fire(s, now, loc)
            if f is not None:
                prev.append((f.astimezone(timezone.utc), s.id, s))
        prev.sort(key=lambda t: (t[0], t[1]))
        final = {}
        for _, _, s in prev:
            try:
                final.update(self.actions.end_state(s))
            except Exception:
                log.exception("catch-up could not evaluate schedule %s", s.id)
        sent, failed = [], []
        for i, state in final.items():
            (sent if self.actions.set_device(i, state) else failed).append(i)
        if failed:
            try:
                events.log(self.conn, "catch_up", ok=False,
                           detail=f"Catch-up after restart: failed: {self._device_names(failed)}")
            except Exception:
                log.exception("could not log catch-up failure")
        self.last_tick = now
        return sent

    def run_forever(self, stop: threading.Event) -> None:
        while True:
            try:
                self.tick()
            except Exception:
                log.exception("scheduler tick failed")
            if stop.wait(TICK_SECONDS):
                return
