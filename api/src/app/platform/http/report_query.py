"""Report filter query parameters and money / ratio wire formatting shared by the profit,
reporting, moneyback, alerts, customers and inventory routers (WP-08 / WP-32 / WP-34).

Money on the wire: {"amount": "<4 dp string>", "currency": "XXX"}; ratios: 4 dp strings or
null (GV-017/019/048).
"""

import re
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Annotated

from fastapi import Query

from app.errors import AppError

Q4 = Decimal("0.0001")
PERIODS = ("today", "yesterday", "mtd", "last_month", "all", "custom")


class Filters:
    def __init__(
        self,
        entity: str = "consolidated",
        channel: str = "",
        store: str = "",
        period: str = "mtd",
        start: Annotated[date | None, Query(alias="from")] = None,
        end: Annotated[date | None, Query(alias="to")] = None,
        currency: str = "",
    ):
        if period not in PERIODS:
            raise AppError(400, "VALIDATION_ERROR", "Unknown period.")
        if currency and not re.fullmatch(r"[A-Z]{3}", currency):
            raise AppError(400, "VALIDATION_ERROR", "Currency must be an ISO 4217 code.")
        if period == "custom" and (start is None or end is None or start > end):
            raise AppError(400, "VALIDATION_ERROR", "Custom periods need from <= to.")
        self.entity, self.channel, self.store = entity, channel, store
        self.period, self.start, self.end, self.currency = period, start, end, currency


def money(value: Decimal | None, currency: str, flags) -> dict | None:
    if value is None or "FX_MISSING" in flags:
        return None
    return {
        "amount": format(value.quantize(Q4, rounding=ROUND_HALF_EVEN), "f"),
        "currency": currency,
    }


def ratio(value: Decimal | None) -> str | None:
    return None if value is None else format(value.quantize(Q4, rounding=ROUND_HALF_EVEN), "f")
