"""Workspace-wide indirect expenses are split by each store's converted sales (CALC-023). When a
store's sales cannot be converted (no FX rate) its share is unknown: the split is flagged
FX_MISSING (money null on the wire), never silently re-weighted to the other stores (LLD finding).
"""

from datetime import date
from decimal import Decimal

import pytest
from app.profit.domain.pnl import Components
from app.profit.service import book as book_svc
from app.profit.service.cells import Book

DAY = date(2026, 11, 2)
IN, UK = "store-in", "store-uk"


def allocate(monkeypatch, rates: dict) -> list:
    monkeypatch.setattr(
        book_svc.read,
        "expenses",
        lambda *a: [
            {
                "kind": "indirect",
                "store_id": None,
                "amount": Decimal("3000"),
                "currency": "INR",
                "frequency": "one_time",
                "starts_on": DAY,
                "ends_on": DAY,
            }
        ],
    )
    monkeypatch.setattr(book_svc.read, "active_store_ids", lambda *a: [IN, UK])
    monkeypatch.setattr(
        book_svc.read,
        "daily_store_sales",
        lambda *a: [
            {"store_id": IN, "day": DAY, "sales": Decimal("100"), "currency": "INR"},
            {"store_id": UK, "day": DAY, "sales": Decimal("100"), "currency": "GBP"},
        ],
    )

    def convert(amount, source, day, c: Components):
        if source not in rates:
            c.flags.add("FX_MISSING")
            return Decimal(0)
        return Decimal(amount) * rates[source]

    book = Book("INR", [])
    book_svc.add_expenses(None, "ws", book, {IN: {"id": IN}}, DAY, DAY, convert)
    return [c.c for c in book.cells]


@pytest.mark.req("REQ-036")
def test_share_is_flagged_when_another_store_has_no_rate(monkeypatch):
    (india,) = allocate(monkeypatch, {"INR": Decimal(1)})  # no GBP -> INR rate
    assert "FX_MISSING" in india.flags  # not 100 % of the expense as a silent 3000


@pytest.mark.req("REQ-036")
def test_share_follows_converted_sales_when_rates_exist(monkeypatch):
    (india,) = allocate(monkeypatch, {"INR": Decimal(1), "GBP": Decimal(2)})
    assert not india.flags and india.indirect_expenses == Decimal("1000")  # 100 of 300
