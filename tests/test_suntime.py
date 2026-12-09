from datetime import date, time

from hub.models import Location
from hub.suntime import sun_event

LOC = Location(34.2143, -80.9740, "America/New_York")


def test_summer_solstice_sunrise_and_sunset():
    r = sun_event(date(2026, 6, 21), "sunrise", LOC)
    s = sun_event(date(2026, 6, 21), "sunset", LOC)
    assert time(6, 5) <= r.timetz().replace(tzinfo=None) <= time(6, 25)
    assert time(20, 30) <= s.timetz().replace(tzinfo=None) <= time(20, 50)


def test_winter_solstice_sunset():
    s = sun_event(date(2026, 12, 21), "sunset", LOC)
    assert time(17, 5) <= s.timetz().replace(tzinfo=None) <= time(17, 30)
