"""Profit domain invariants and FX / period helpers (WP-07 / WP-08). No database."""

import random
from datetime import date
from decimal import Decimal

import pytest
from app.profit.domain import calcs, pnl
from app.profit.domain.pnl import Components
from app.profit.service import report

D = Decimal


def _random_components(rng: random.Random, exclusive: bool = False) -> Components:
    cents = lambda lo, hi: D(rng.randint(lo, hi)) / 100  # noqa: E731
    tax = cents(0, 50000)
    refunded_tax = cents(0, 5000)
    return Components(
        gross=cents(0, 500000),
        promo=cents(0, 20000),
        shipping_charged=cents(0, 3000),
        output_tax=tax,
        refunded=cents(0, 30000),
        refunded_tax=refunded_tax,
        payment_fees=-cents(0, 9000),
        unclassified_fees=-cents(0, 500),
        other_fees=-cents(0, 300),
        ad_spend=cents(0, 40000),
        cogs=cents(0, 200000),
        orders=rng.randint(0, 50),
        units=rng.randint(0, 90),
        returned_units=rng.randint(0, 5),
        ad_expenses=cents(0, 4000),
        variable_expenses=cents(0, 6000),
        indirect_expenses=cents(0, 9000),
        tax_exclusive_sales=tax if exclusive else D(0),
        tax_exclusive_refunds=refunded_tax if exclusive else D(0),
    )


def test_invariant_compat_equals_cm_net_profit():
    rng = random.Random(1)
    for i in range(300):
        c = _random_components(rng, exclusive=i % 2 == 0)
        assert pnl.compat_lines(c)["net_profit"] == pnl.cm_lines(c)["net_profit"]
        assert "PL_MODE_MISMATCH" not in pnl.metrics(c)["flags"]


def test_invariant_null_propagation():
    c = Components(gross=D("100"), output_tax=D("18"), ad_spend=D("10"), cogs=None, units=1)
    m = pnl.metrics(c)
    assert m["cogs"] is None and m["gross_profit"] is None and m["net_profit"] is None
    assert m["np_margin"] is None and m["roi"] is None and m["poas"] is None
    assert m["sales"] == D("100") and m["roas"] == D("10")  # still known
    assert "COGS_MISSING" in m["flags"] and m["status"] == "incomplete"
    assert (c + Components(cogs=D("5"))).cogs is None  # unknown stays unknown


def test_invariant_ratio_of_sums():
    rng = random.Random(2)
    a, b = _random_components(rng), _random_components(rng)
    combined = pnl.metrics(a + b)
    ma, mb = pnl.metrics(a), pnl.metrics(b)
    expected = calcs.ratio(ma["net_profit"] + mb["net_profit"], ma["net_sales"] + mb["net_sales"])
    assert combined["np_margin"] == expected


def test_invariant_allocation_conservation():
    rng = random.Random(3)
    for _ in range(300):
        amount = D(rng.randint(-10_000_000, 10_000_000)) / 10000
        weights = [D(rng.randint(0, 100000)) / 100 for _ in range(rng.randint(1, 12))]
        parts = calcs.allocate(amount, weights, D("0.0001"))
        if sum(weights) == 0:
            assert parts == []
        else:
            assert sum(parts) == amount and len(parts) == len(weights)


def test_zero_denominators_are_null_not_zero():
    m = pnl.metrics(Components())
    assert m["np_margin"] is None and m["roas"] is None and m["tacos"] is None
    assert m["aov"] is None and m["pct_refunds"] is None


def test_exclusive_store_sales_include_tax_but_net_sales_do_not():
    c = Components(gross=D("100"), output_tax=D("7"), tax_exclusive_sales=D("7"))
    assert pnl.sales(c) == D("107")
    assert pnl.cm_lines(c)["net_sales"] == D("100")
    inclusive = Components(gross=D("118"), output_tax=D("18"))
    assert pnl.sales(inclusive) == D("118") and pnl.cm_lines(inclusive)["net_sales"] == D("100")


def _rate(i, base, quote, day, rate, own=True):
    return {
        "id": i,
        "base": base,
        "quote": quote,
        "rate_date": date.fromisoformat(day),
        "rate": D(rate),
        "own": own,
    }


FX = report.Fx(
    [
        _rate(1, "GBP", "INR", "2026-09-01", "106.5"),
        _rate(2, "GBP", "INR", "2026-10-01", "107.0"),
        _rate(3, "USD", "INR", "2026-10-01", "84.0"),
        _rate(4, "EUR", "INR", "2026-10-01", "90.0", own=False),
        _rate(5, "EUR", "INR", "2026-10-01", "91.0"),
    ]
)


@pytest.mark.parametrize(
    ("base", "quote", "day", "rate", "ids"),
    [
        ("INR", "INR", "2026-10-05", D(1), []),
        ("GBP", "INR", "2026-09-30", D("106.5"), [1]),  # latest on or before the day
        ("GBP", "INR", "2026-10-05", D("107.0"), [2]),
        ("INR", "GBP", "2026-10-05", D(1) / D("107.0"), [2]),  # inverse
        ("GBP", "USD", "2026-10-05", D("107.0") * (D(1) / D("84.0")), [2, 3]),  # INR pivot
        ("EUR", "INR", "2026-10-05", D("91.0"), [5]),  # workspace rate wins a tie
    ],
)
def test_fx_paths(base, quote, day, rate, ids):
    assert FX.rate(base, quote, date.fromisoformat(day)) == (rate, ids)


def test_fx_missing_rate_is_none():
    assert FX.rate("GBP", "INR", date(2026, 8, 1)) is None
    assert FX.rate("JPY", "INR", date(2026, 10, 5)) is None


def test_fx_round_trip_is_identity_within_precision():
    rate, _ = FX.rate("GBP", "INR", date(2026, 10, 5))
    back, _ = FX.rate("INR", "GBP", date(2026, 10, 5))
    assert abs(D("123.45") * rate * back - D("123.45")) < D("1e-20")


def test_periods_are_resolved_server_side():
    today = date(2026, 3, 31)
    assert report.resolve_period("today", today, None) == (today, today)
    assert report.resolve_period("mtd", today, None) == (date(2026, 3, 1), today)
    assert report.resolve_period("last_month", today, None) == (date(2026, 2, 1), date(2026, 2, 28))
    assert report.resolve_period("all", today, date(2025, 1, 5)) == (date(2025, 1, 5), today)
    assert report.resolve_period("custom", today, None, date(2026, 1, 1), date(2026, 1, 9)) == (
        date(2026, 1, 1),
        date(2026, 1, 9),
    )
    assert report.shift_month(date(2026, 3, 31), -1) == date(2026, 2, 28)  # same elapsed days


def test_tiles_compare_same_elapsed_days_and_forecast_scales():
    today = date(2026, 10, 12)

    def cell(day, gross):
        return report.Cell({"channel_kind": "d2c"}, day, None, Components(gross=D(gross)))

    book = report.Book(
        "INR",
        [
            cell(date(2026, 10, 12), "200"),
            cell(date(2026, 10, 11), "100"),
            cell(date(2026, 9, 12), "50"),
            cell(date(2026, 9, 13), "999"),
        ],
    )
    tiles = {t["key"]: t for t in report.tiles(book, today)}
    assert list(tiles) == ["today", "yesterday", "mtd", "forecast", "last_month"]
    assert pnl.sales(tiles["today"]["components"]) == D("200")
    assert tiles["mtd"]["prior"] == {"from": date(2026, 9, 1), "to": date(2026, 9, 12)}
    assert pnl.sales(tiles["mtd"]["prior_components"]) == D("50")  # 13 Sept excluded
    assert tiles["forecast"]["scale"] == (12, 31)
    assert tiles["last_month"]["prior"] is None


def test_fx_converted_amounts_do_not_raise_a_false_mode_mismatch():
    """Regression (M4 browser check): GBP view of INR amounts via 1/106.5 made compat and CM
    sums differ in the 28th digit; the identity holds at storage precision (4 dp)."""
    inverse = D(1) / D("106.5")
    rng = random.Random(4)
    for _ in range(200):
        c = _random_components(rng)
        for name in (
            "gross",
            "promo",
            "output_tax",
            "refunded",
            "refunded_tax",
            "ad_spend",
            "cogs",
        ):
            setattr(c, name, getattr(c, name) * inverse)
        c.payment_fees *= inverse
        c.unclassified_fees *= inverse
        assert "PL_MODE_MISMATCH" not in pnl.metrics(c)["flags"]
    assert not pnl.same_at_storage_precision(D("1.0000"), D("1.0001"))
    assert pnl.same_at_storage_precision(None, None) and not pnl.same_at_storage_precision(
        D(1), None
    )


@pytest.mark.parametrize(
    ("frequency", "day", "expected"),
    [
        ("one_time", date(2026, 1, 31), D("310")),
        ("one_time", date(2026, 2, 1), D(0)),
        ("daily", date(2026, 2, 3), D("310")),
        ("weekly", date(2026, 2, 7), D("310")),
        ("weekly", date(2026, 2, 8), D(0)),
        ("monthly", date(2026, 2, 28), D("310")),  # 31st clamps to the month end
        ("monthly", date(2026, 3, 30), D(0)),
        ("monthly", date(2026, 3, 31), D("310")),
        ("monthly_amortized", date(2026, 3, 15), D("10")),  # 310 / 31 days
        ("daily", date(2026, 1, 30), D(0)),
        ("daily", date(2026, 6, 1), D(0)),  # outside window
    ],
)
def test_recognition_schedule(frequency, day, expected):
    assert (
        calcs.recognized_on(frequency, D("310"), date(2026, 1, 31), date(2026, 5, 31), day)
        == expected
    )


def test_expense_lines_and_advertising_composition():
    c = Components(
        gross=D("1000"),
        output_tax=D("0"),
        ad_spend=D("50"),
        ad_expenses=D("5"),
        variable_expenses=D("20"),
        indirect_expenses=D("30"),
        cogs=D("400"),
    )
    compat, cm, m = pnl.compat_lines(c), pnl.cm_lines(c), pnl.metrics(c)
    assert compat["advertising"] == D("-55") and compat["expenses"] == D("-50")
    assert compat["net_profit"] == compat["gross_profit"] - D("50") == D("495")
    assert cm["contribution_before_ads"] == D("580") and cm["contribution_after_ads"] == D("525")
    assert cm["net_profit"] == D("495") and m["ad_cost"] == D("55") and m["expenses"] == D("50")
