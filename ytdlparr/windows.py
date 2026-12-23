"""Schedule windows. A job step outside its window waits, and Sonarr
sees it queued - the same thing it sees during a SAB unpack."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def minutes(clock):
    """"09:30" -> 570. "24:00" is allowed as an end-of-day bound."""
    hours, mins = clock.split(":")

    return int(hours) * 60 + int(mins)


def covers(window, moment):
    """Whether one window contains a local moment. One that ends before it
    starts runs past midnight, and belongs to the day it starts on."""
    days = window.get("days", DAYS)
    now = moment.hour * 60 + moment.minute
    start, end = minutes(window["from"]), minutes(window["to"])
    is_today = DAYS[moment.weekday()] in days

    if start < end:
        return is_today and start <= now < end

    is_yesterday = DAYS[moment.weekday() - 1] in days

    return (is_today and now >= start) or (is_yesterday and now < end)


def is_open(windows, timezone, now=None):
    """Whether any window is open. No windows at all means always."""
    if not windows:
        return True

    moment = (now or datetime.now(ZoneInfo(timezone))).astimezone(
        ZoneInfo(timezone)
    )

    return any(covers(window, moment) for window in windows)


def next_opening(windows, timezone, now=None):
    """When the next window opens, as local time. None without any."""
    zone = ZoneInfo(timezone)
    moment = (now or datetime.now(zone)).astimezone(zone)
    openings = [
        datetime.combine(day, datetime.min.time(), zone).replace(
            hour=minutes(window["from"]) // 60, minute=minutes(window["from"]) % 60
        )
        for window in windows
        for day in (moment.date() + timedelta(days=ahead) for ahead in range(8))
        if DAYS[day.weekday()] in window.get("days", DAYS)
    ]

    return min((opening for opening in openings if opening > moment), default=None)
