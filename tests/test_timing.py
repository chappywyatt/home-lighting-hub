from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from hub.models import Location, Schedule
from hub.suntime import sun_event
from hub.timing import fire_time_on, next_fire, previous_fire

LOC = Location(34.2143, -80.9740, "America/New_York")
TZ = ZoneInfo("America/New_York")


def sched(**kw):
    base = dict(id=1, name="t", enabled=True, trigger="fixed", time="06:30",
                offset_min=0, days=list(range(7)), action="on", scene_id=None,
                group_id=1, fade_minutes=0, last_result=None)
    base.update(kw)
    return Schedule(**base)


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


def test_previous_fire_none_when_older_than_window():
    s = sched(trigger="fixed", time="22:00", days=[0])  # Mondays only
    now = datetime(2026, 12, 9, 6, 0, tzinfo=TZ)  # Wednesday
    assert previous_fire(s, now, LOC) is None


def test_weekday_limited_sunrise_schedule():
    s = sched(trigger="sunrise", offset_min=15, days=[0, 1, 2, 3, 4])
    f = next_fire(s, datetime(2026, 12, 11, 12, 0, tzinfo=TZ), LOC)  # Fri noon
    assert f == sun_event(date(2026, 12, 14), "sunrise", LOC) + timedelta(minutes=15)
    assert fire_time_on(s, date(2026, 12, 13), LOC) is None  # Sunday
