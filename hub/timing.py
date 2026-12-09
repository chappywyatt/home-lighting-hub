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
        sun = sun_event(day, s.trigger, loc).astimezone(timezone.utc)
        return (sun + timedelta(minutes=s.offset_min)).astimezone(tz)
    except ValueError:
        return None


def _require_aware(dt: datetime) -> None:
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timezone-aware datetime required")


# Note: s.days filters the anchor date (the fixed/sun day), not the date a
# fire that crosses midnight (via offset) actually lands on.
def next_fire(s: Schedule, after: datetime, loc: Location) -> datetime | None:
    _require_aware(after)
    if not s.days:
        return None
    after_utc = after.astimezone(timezone.utc)
    start = after.astimezone(ZoneInfo(loc.tz)).date()
    best = None
    for i in range(-1, _SEARCH_DAYS):
        f = fire_time_on(s, start + timedelta(days=i), loc)
        if f is None:
            continue
        fu = f.astimezone(timezone.utc)
        if fu > after_utc and (best is None or fu < best.astimezone(timezone.utc)):
            best = f
    return best


def previous_fire(s: Schedule, before: datetime, loc: Location,
                  max_hours: int = 24) -> datetime | None:
    _require_aware(before)
    if not s.days:
        return None
    before_utc = before.astimezone(timezone.utc)
    earliest = before_utc - timedelta(hours=max_hours)
    start = before.astimezone(ZoneInfo(loc.tz)).date()
    best = None
    for i in range(-(max_hours // 24 + 2), 2):
        f = fire_time_on(s, start + timedelta(days=i), loc)
        if f is None:
            continue
        fu = f.astimezone(timezone.utc)
        if earliest <= fu <= before_utc and (
                best is None or fu > best.astimezone(timezone.utc)):
            best = f
    return best
