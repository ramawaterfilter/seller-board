"""Periods: the store timezone drives Today / MTD; boundaries are computed server-side.
Tiles (CALC-108 comparisons), comparison windows (REQ-118) and per-period grouping."""

import calendar
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.profit.domain.pnl import Components
from app.profit.service.cells import Book, total


def today_in(tz: str) -> date:
    return datetime.now(ZoneInfo(tz)).date()


def month_start(day: date) -> date:
    return day.replace(day=1)


def shift_month(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 + months
    year, month = divmod(month_index, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last))


def resolve_period(
    key: str,
    today: date,
    first_day: date | None,
    start: date | None = None,
    end: date | None = None,
) -> tuple[date, date]:
    if key == "custom" and start and end and start <= end:
        return start, end
    if key == "today":
        return today, today
    if key == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    if key == "last_month":
        last = month_start(today) - timedelta(days=1)
        return month_start(last), last
    if key == "all":
        return first_day or today, today
    return month_start(today), today  # mtd (default)


def tiles(book: Book, today: date) -> list[dict]:
    """Today / Yesterday / MTD / forecast / Last month with CALC-108 comparisons."""
    yesterday = today - timedelta(days=1)
    mtd_from = month_start(today)
    prior_mtd_from = shift_month(mtd_from, -1)
    prior_mtd_to = shift_month(today, -1)
    last_to = mtd_from - timedelta(days=1)
    last_from = month_start(last_to)
    elapsed, days = today.day, calendar.monthrange(today.year, today.month)[1]
    cells = book.cells
    spec = [
        ("today", today, today, (yesterday, yesterday)),
        ("yesterday", yesterday, yesterday, (yesterday - timedelta(days=1),) * 2),
        ("mtd", mtd_from, today, (prior_mtd_from, prior_mtd_to)),
        ("last_month", last_from, last_to, None),
    ]
    out = []
    for key, start, end, prior in spec:
        current = total(cells, start, end)
        tile = {
            "key": key,
            "from": start,
            "to": end,
            "components": current,
            "prior": None,
            "prior_components": None,
        }
        if prior:
            tile["prior"] = {"from": prior[0], "to": prior[1]}
            tile["prior_components"] = total(cells, *prior)
        out.append(tile)
        if key == "mtd":
            out.append(
                {
                    "key": "forecast",
                    "from": mtd_from,
                    "to": today,
                    "components": current,
                    "scale": (elapsed, days),
                    "prior": None,
                    "prior_components": None,
                }
            )
    return out


def compare_range(start: date, end: date, mode: str) -> tuple[date, date] | None:
    """REQ-118 comparison window: the same number of days just before (previous) or the same
    dates one year earlier (yoy; 29 Feb maps to 28 Feb)."""
    if mode == "previous":
        days = (end - start).days + 1
        return start - timedelta(days=days), start - timedelta(days=1)
    if mode == "yoy":

        def shift(d: date) -> date:
            return d.replace(year=d.year - 1, day=28 if (d.month, d.day) == (2, 29) else d.day)

        return shift(start), shift(end)
    return None


def period_key(day: date, grain: str) -> str:
    return day.isoformat() if grain == "day" else day.strftime("%Y-%m")


def by_period(book: Book, grain: str) -> dict[str, Components]:
    grouped: dict[str, Components] = defaultdict(Components)
    for cell in book.cells:
        key = period_key(cell.day, grain)
        grouped[key] = grouped[key] + cell.c
    return dict(sorted(grouped.items()))
