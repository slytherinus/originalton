"""Europe/Berlin time handling without the tzdata package (Windows has no IANA database).

EU rule: summer time from the last Sunday of March 01:00 UTC to the last Sunday of
October 01:00 UTC.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

CET = timezone(timedelta(hours=1), "CET")
CEST = timezone(timedelta(hours=2), "CEST")


def _last_sunday(year: int, month: int) -> date:
    d = date(year, month, 31)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def berlin_tz_for_local(local: datetime) -> timezone:
    """Timezone for a naive Berlin wall-clock time."""
    start = datetime.combine(_last_sunday(local.year, 3), datetime.min.time()).replace(hour=2)
    end = datetime.combine(_last_sunday(local.year, 10), datetime.min.time()).replace(hour=3)
    return CEST if start <= local < end else CET


def berlin(local: datetime) -> datetime:
    """Attach the right Berlin offset to a naive local datetime."""
    return local.replace(tzinfo=berlin_tz_for_local(local))


def to_berlin(dt: datetime) -> datetime:
    """Convert an aware datetime to Berlin local time."""
    utc = dt.astimezone(timezone.utc).replace(tzinfo=None)
    start = datetime.combine(_last_sunday(utc.year, 3), datetime.min.time()).replace(hour=1)
    end = datetime.combine(_last_sunday(utc.year, 10), datetime.min.time()).replace(hour=1)
    tz = CEST if start <= utc < end else CET
    return dt.astimezone(tz)


def now_berlin() -> datetime:
    return to_berlin(datetime.now(timezone.utc))
