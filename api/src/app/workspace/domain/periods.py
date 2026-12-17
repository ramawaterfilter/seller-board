"""Period close rules (REQ-174, F-D09; CALC-024, GV-025; spec §4.3). Pure: no framework imports.

A period is a workspace-level calendar month 'YYYY-MM'; each store's local days of that month
belong to it. A fact recorded after its month was closed posts to the earliest later month that
was still open when it was recorded, with lineage ORIGINAL:<month>. The SQL function
ws.posted_day (migration 0029) mirrors posting(); test_periods checks they agree.
"""

import hashlib
import json
import re
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

KEY = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


def month_key(day: date) -> str:
    return f"{day.year:04d}-{day.month:02d}"


def first_day(key: str) -> date:
    return date(int(key[:4]), int(key[5:7]), 1)


def next_key(key: str) -> str:
    day = first_day(key)
    return month_key(date(day.year + day.month // 12, day.month % 12 + 1, 1))


def last_day(key: str) -> date:
    return first_day(next_key(key)) - timedelta(days=1)


def bounds(key: str, tz: str) -> tuple[datetime, datetime]:
    """[starts_at, ends_at) of the month in the timezone (computed server-side)."""
    zone = ZoneInfo(tz)
    return (
        datetime.combine(first_day(key), time(), zone),
        datetime.combine(first_day(next_key(key)), time(), zone),
    )


def ended(key: str, timezones: list[str], now: datetime) -> bool:
    """The month is over in every timezone that reports it (workspace and each store)."""
    return all(now.astimezone(ZoneInfo(tz)).date() > last_day(key) for tz in timezones)


def posting(original: str, closed_at: dict[str, datetime], recorded_at: datetime):
    """CALC-024 / GV-025: (posted period key, lineage or None) of a fact of month `original`
    recorded at `recorded_at`, given each closed month's close time."""

    def closed(key: str) -> bool:
        at = closed_at.get(key)
        return at is not None and at < recorded_at

    if not closed(original):
        return original, None
    key = next_key(original)
    while closed(key):
        key = next_key(key)
    return key, f"ORIGINAL:{original}"


def close_hash(totals: dict) -> str:
    """sha256 of the month's totals as canonical JSON (amounts already 4 dp strings)."""
    body = json.dumps(totals, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(body.encode()).hexdigest()
