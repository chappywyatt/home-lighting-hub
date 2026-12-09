from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from hub.models import Location, Schedule
from hub.suntime import sun_event

_SEARCH_DAYS = 8


def _local_fixed(day: date, hhmm: str, tz: ZoneInfo) -> datetime:
    h, m = (int(p) for p in hhmm.split(":"))
    naive = datetime.combine(day, time(h, m))
    # fold=0: ambiguous times use the first occurrence. Round-tripping through
    # UTC makes a nonexistent wall time move forward by the gap (02:30 -> 03:30).
    first = naive.replace(tzinfo=tz, fold=0)
    return first.astimezone(timezone.utc).astimezone(tz)


def fire_time_on(s: Schedule, day: date, loc: Location) -> datetime | None:
    if day.weekday() not in s.days:
        return None
    tz = ZoneInfo(loc.tz)
    if s.trigger == "fixed":
        if not s.time:
            return None
        return _local_fixed(day, s.time, tz)
    try:
        return sun_event(day, s.trigger, loc) + timedelta(minutes=s.offset_min)
    except ValueError:
        return None


def next_fire(s: Schedule, after: datetime, loc: Location) -> datetime | None:
    if not s.days:
        return None
    start = after.astimezone(ZoneInfo(loc.tz)).date()
    for i in range(_SEARCH_DAYS):
        f = fire_time_on(s, start + timedelta(days=i), loc)
        if f is not None and f > after:
            return f
    return None


def previous_fire(s: Schedule, before: datetime, loc: Location,
                  max_hours: int = 24) -> datetime | None:
    if not s.days:
        return None
    earliest = before - timedelta(hours=max_hours)
    start = before.astimezone(ZoneInfo(loc.tz)).date()
    for i in range(max_hours // 24 + 2):
        f = fire_time_on(s, start - timedelta(days=i), loc)
        if f is not None and earliest <= f < before:
            return f
    return None
