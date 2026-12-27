"""Local time in London, New York and Tokyo, and the five sessions (addendum 1).

The summer-time rules are written out: Windows has no time-zone data of its own, and
the rules did not change in the years of the study. Tested against ``zoneinfo``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from functools import cache

HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
MINUTE_MS = 60_000
LONDON, NEW_YORK, TOKYO, UTC_TIME = "London", "New York", "Tokyo", "UTC"


@cache
def _year(day: int) -> int:
    return datetime.fromtimestamp(day * 86_400, UTC).year


def year(at: int) -> int:
    return _year(at // DAY_MS)


def _sunday(year: int, month: int, which: int) -> date:
    """The first, second, ... Sunday of a month; -1 is the last one."""
    if which > 0:
        first = date(year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (which - 1))
    last = date(year, month, 31)  # March and October have 31 days
    return last - timedelta(days=(last.weekday() + 1) % 7)


def _ms(day: date, hour: int) -> int:
    at = datetime(day.year, day.month, day.day, hour, tzinfo=UTC)
    return int(at.timestamp()) * 1000


@cache
def _summer(city: str, year: int) -> tuple[int, int]:
    """From and to, in UTC. London: 01:00 UTC on the last Sundays of March and
    October. New York: 02:00 local on the second Sunday of March and the first one of
    November."""
    if city == LONDON:
        return _ms(_sunday(year, 3, -1), 1), _ms(_sunday(year, 10, -1), 1)
    return _ms(_sunday(year, 3, 2), 7), _ms(_sunday(year, 11, 1), 6)


def offset(at: int, city: str) -> int:
    """What to add to UTC to get the city's time."""
    if city == UTC_TIME:
        return 0
    if city == TOKYO:
        return 9 * HOUR_MS
    year = datetime.fromtimestamp(at / 1000, UTC).year
    first, end = _summer(city, year)
    winter = 0 if city == LONDON else -5 * HOUR_MS
    return winter + (HOUR_MS if first <= at < end else 0)


def local(at: int, city: str) -> tuple[int, int, int]:
    """The city's day (a running number), its weekday (Monday 0) and the milliseconds
    since its midnight."""
    day, clock = divmod(at + offset(at, city), DAY_MS)
    return day, (day + 3) % 7, clock  # day 0 was a Thursday


ASIA, EUROPE, OVERLAP, US, WEEKEND = SESSIONS = (
    "Asia",
    "Europe",
    "London and New York overlap",
    "US and after",
    "Weekend",
)


def session(at: int) -> str:
    """Addendum 1, section B. A UTC day starts at 09:00 in Tokyo, so on weekdays the
    four sessions follow each other inside one UTC day."""
    day, clock = divmod(at, DAY_MS)
    if (day + 3) % 7 >= 5:
        return WEEKEND
    london = clock + offset(at, LONDON)
    new_york = clock + offset(at, NEW_YORK)
    half = HOUR_MS // 2
    if london < 8 * HOUR_MS:
        return ASIA
    if new_york < 9 * HOUR_MS + half:
        return EUROPE
    return OVERLAP if london < 16 * HOUR_MS + half else US
