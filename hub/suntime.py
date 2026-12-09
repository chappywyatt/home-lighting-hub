from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from astral import LocationInfo
from astral.sun import sunrise, sunset

from hub.models import Location


def sun_event(day: date, kind: Literal["sunrise", "sunset"], loc: Location) -> datetime:
    """Timezone-aware sunrise/sunset in loc.tz. Raises ValueError if the sun
    does not rise/set that day at this location."""
    info = LocationInfo("hub", "", loc.tz, loc.lat, loc.lon)
    fn = sunrise if kind == "sunrise" else sunset
    return fn(info.observer, date=day, tzinfo=ZoneInfo(loc.tz))
