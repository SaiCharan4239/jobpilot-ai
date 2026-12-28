"""Turning "every weekday at 7:30 in Kolkata" into the next moment in UTC."""

from datetime import UTC, datetime, time, timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo, available_timezones


@lru_cache
def _known() -> frozenset[str]:
    return frozenset(available_timezones())


def valid_timezone(name: str) -> str:
    if name not in _known():
        raise ValueError("Unknown time zone")
    return name


def zone(name: str | None) -> ZoneInfo:
    return ZoneInfo(name if name in _known() else "UTC")


def next_occurrence(
    times: list[str], weekdays: list[int], timezone: str | None, after: datetime
) -> datetime:
    """The first of these local times that comes after `after`.

    When clocks go forward, a time that does not exist that day moves to just after the gap.
    When they go back, a time that occurs twice counts once, the first time.
    """
    tz = zone(timezone)
    today = after.astimezone(tz).date()
    for days in range(9):
        day = today + timedelta(days=days)
        if day.weekday() not in weekdays:
            continue
        moments = sorted(
            datetime.combine(day, time.fromisoformat(t), tz).astimezone(UTC) for t in times
        )
        for moment in moments:
            if moment > after:
                return moment
    raise ValueError("No weekday chosen")
