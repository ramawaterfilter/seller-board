"""Workspace-wide indirect expenses are split by each store's converted sales (CALC-023). When a
store's sales cannot be converted (no FX rate) its share is unknown: the split is flagged
FX_MISSING (money null on the wire), never silently re-weighted to the other stores (LLD finding).
"""

from datetime import date
from decimal import Decimal

import pytest
from app.profit.domain.pnl import Components
from app.profit.service import book as book_svc
from app.profit.service.cells import Book, Cell, total
from app.profit.service.views import metrics_out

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


def expense_without_rate(monkeypatch, rule: dict) -> list:
    """One store, one rule in GBP, reporting INR with no GBP rate."""
    monkeypatch.setattr(book_svc.read, "expenses", lambda *a: [rule])
    monkeypatch.setattr(book_svc.read, "active_store_ids", lambda *a: [IN])
    monkeypatch.setattr(book_svc.read, "daily_store_sales", lambda *a: [])

    def convert(amount, source, day, c: Components):
        if source != "INR":
            c.flags.add("FX_MISSING")
            return Decimal(0)
        return Decimal(amount)

    book = Book("INR", [Cell({"id": IN}, DAY, None, Components(gross=Decimal("500"), orders=2))])
    book_svc.add_expenses(None, "ws", book, {IN: {"id": IN}}, DAY, DAY, convert)
    return [c.c for c in book.cells[1:]]


@pytest.mark.req("REQ-036")
def test_indirect_expense_without_rate_is_kept_as_flagged_null(monkeypatch):
    """CALC-013 (audit 2026-12-22 P0): never a silent zero in net profit."""
    (cell,) = expense_without_rate(
        monkeypatch,
        {
            "kind": "indirect",
            "store_id": None,
            "amount": Decimal("300"),
            "currency": "GBP",
            "frequency": "one_time",
            "starts_on": DAY,
            "ends_on": DAY,
        },
    )
    assert "FX_MISSING" in cell.flags
    out = metrics_out(total(book_cells(cell)), "INR")
    assert out["expenses"] is None and out["net_profit"] is None
    assert out["status"] == "incomplete"


@pytest.mark.req("REQ-036")
def test_variable_expense_without_rate_is_kept_as_flagged_null(monkeypatch):
    """CALC-091 (audit 2026-12-22 P0): per-order rule in GBP without a rate."""
    (cell,) = expense_without_rate(
        monkeypatch,
        {
            "kind": "variable",
            "store_id": IN,
            "amount": Decimal("5"),
            "rate": None,
            "currency": "GBP",
            "calc_basis": "per_order",
            "show_under_advertising": False,
            "starts_on": DAY,
            "ends_on": None,
        },
    )
    assert "FX_MISSING" in cell.flags
    assert metrics_out(total(book_cells(cell)), "INR")["net_profit"] is None


@pytest.mark.req("REQ-036")
def test_unrecognized_day_without_rate_adds_no_cell(monkeypatch):
    """A rate is only needed when something is recognized (monthly rule, not its day)."""
    cells = expense_without_rate(
        monkeypatch,
        {
            "kind": "indirect",
            "store_id": None,
            "amount": Decimal("300"),
            "currency": "GBP",
            "frequency": "monthly",
            "starts_on": date(2026, 10, 15),
            "ends_on": None,
        },
    )
    assert cells == []


def book_cells(c: Components) -> list[Cell]:
    return [Cell({"id": IN}, DAY, None, c)]
