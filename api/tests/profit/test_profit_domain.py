"""Profit domain invariants and FX / period helpers (WP-07 / WP-08). No database.
Invariants are Hypothesis properties over the pure domain (money as 4-dp Decimals, never floats)."""

import operator
from dataclasses import replace
from datetime import date
from decimal import Decimal
from functools import partial, reduce
from uuid import uuid4

import pytest
from app.profit.domain import calcs, pnl
from app.profit.domain.pnl import Components
from app.profit.service import report
from hypothesis import example, given
from hypothesis import strategies as st

D = Decimal
money = partial(st.decimals, places=4, allow_nan=False, allow_infinity=False)


@st.composite
def components(draw, nullable: bool = False) -> Components:
    """One P&L bucket; `nullable` lets COGS and the profile / expense estimates be unknown."""
    m = lambda hi: draw(money(min_value=0, max_value=hi))  # noqa: E731
    maybe = lambda hi: draw(st.none() | money(min_value=0, max_value=hi)) if nullable else m(hi)  # noqa: E731
    tax, refunded_tax, exclusive = m(50000), m(5000), draw(st.booleans())
    return Components(
        gross=m(500000),
        promo=m(20000),
        shipping_charged=m(3000),
        output_tax=tax,
        refunded=m(30000),
        refunded_tax=refunded_tax,
        payment_fees=-m(9000),
        unclassified_fees=-m(500),
        other_fees=-m(300),
        ad_spend=m(40000),
        shipping_costs=maybe(3000),
        pick_pack=maybe(1000),
        return_costs=maybe(2000),
        cogs=maybe(200000),
        orders=draw(st.integers(0, 50)),
        units=draw(st.integers(0, 90)),
        returned_units=draw(st.integers(0, 5)),
        ad_expenses=m(4000),
        variable_expenses=maybe(6000),
        indirect_expenses=m(9000),
        tax_exclusive_sales=tax if exclusive else D(0),
        tax_exclusive_refunds=refunded_tax if exclusive else D(0),
    )


@given(components(nullable=True))
def test_invariant_compat_equals_cm_net_profit(c):
    """GV-074: the compat and CM stacks regroup the same lines; net profit is identical."""
    assert pnl.compat_lines(c)["net_profit"] == pnl.cm_lines(c)["net_profit"]
    assert "PL_MODE_MISMATCH" not in pnl.metrics(c)["flags"]


@given(components(nullable=True), components(nullable=True))
def test_invariant_null_propagation(c, other):
    """GV-018: missing COGS is null + COGS_MISSING through every dependent metric, never 0."""
    c.cogs = None
    m = pnl.metrics(c)
    assert m["cogs"] is None and m["gross_profit"] is None and m["net_profit"] is None
    assert m["np_margin"] is None and m["roi"] is None and m["poas"] is None
    assert m["sales"] == pnl.sales(c)  # still known
    assert m["roas"] == calcs.roas(m["sales"], m["ad_cost"])
    assert "COGS_MISSING" in m["flags"] and m["status"] == "incomplete"
    assert (c + other).cogs is None and (other + c).cogs is None  # unknown stays unknown


@given(components(nullable=True), components(nullable=True))
def test_invariant_ratio_of_sums(a, b):
    """GV-017: the combined margin is the ratio of summed profit to summed net sales."""
    ma, mb = pnl.metrics(a), pnl.metrics(b)
    expected = calcs.ratio(
        calcs.total([ma["net_profit"], mb["net_profit"]]), ma["net_sales"] + mb["net_sales"]
    )
    assert pnl.metrics(a + b)["np_margin"] == expected


@given(
    money(min_value=-1000, max_value=1000),
    st.lists(st.decimals(min_value=0, max_value=1000, places=2), min_size=1, max_size=12),
)
def test_invariant_allocation_conservation(amount, weights):
    """CALC-023: the quantized parts always sum back to the amount."""
    parts = calcs.allocate(amount, weights, D("0.0001"))
    if sum(weights) == 0:
        assert parts == []
    else:
        assert sum(parts) == amount and len(parts) == len(weights)


@example(D("-1"), [D(1), D(1), D(1), D(0)])
@given(
    money(min_value=-1000, max_value=1000),
    st.lists(st.decimals(min_value=0, max_value=1000, places=2), min_size=2, max_size=12),
)
def test_invariant_allocation_zero_weight_gets_nothing(amount, weights):
    """CALC-023: a row with zero weight receives no share of the amount."""
    parts = calcs.allocate(amount, weights, D("0.0001"))
    assert all(p == 0 for p, w in zip(parts, weights, strict=False) if w == 0)


@given(st.lists(components(nullable=True), min_size=1, max_size=6))
def test_invariant_channel_sum_equals_account(channels):
    """Channel buckets add up to the account: every stack line of the sum is the sum of lines."""
    account = reduce(operator.add, channels)
    for stack in (pnl.compat_lines, pnl.cm_lines):
        whole = stack(account)
        for line, value in whole.items():
            assert value == calcs.total(stack(c)[line] for c in channels), line


@given(components(nullable=True), money(min_value=0, max_value=30000))
def test_invariant_refund_single_count(c, extra):
    """Rule 12 (GV-074, GV-090): refunded principal is deducted exactly once, in both stacks."""
    more = replace(c, refunded=c.refunded + extra)
    assert pnl.sales(c) - pnl.sales(more) == extra
    for stack in (pnl.compat_lines, pnl.cm_lines):
        before, after = stack(c)["net_profit"], stack(more)["net_profit"]
        assert before is None and after is None or before - after == extra


@given(
    st.lists(st.tuples(st.sampled_from("ABCDE"), money(min_value=-5000, max_value=5000))),
    st.sets(st.sampled_from("ABCDE")),
    components(),
    money(min_value=-500, max_value=0),
)
def test_invariant_unclassified_included_in_totals(fees, known, c, unclassified):
    """GV-011: unknown fee codes are Unclassified and stay in the totals."""
    fee_total, unclassified_total = calcs.fees_by_taxonomy(fees, known)
    assert fee_total == sum((a for _, a in fees), D(0))
    assert unclassified_total == sum((a for code, a in fees if code not in known), D(0))
    with_fee = replace(c, unclassified_fees=c.unclassified_fees + unclassified)
    for stack in (pnl.compat_lines, pnl.cm_lines):
        assert stack(with_fee)["net_profit"] - stack(c)["net_profit"] == unclassified
    assert ("UNCLASSIFIED_FEE" in pnl.metrics(with_fee)["flags"]) == bool(
        with_fee.unclassified_fees
    )


@given(
    money(min_value=-(10**12), max_value=10**12),
    st.decimals(min_value=D("0.0001"), max_value=10**6, places=10),
)
def test_invariant_fx_round_trip(amount, rate):
    """CALC-026: converting with a rate and back with its inverse is the identity at 4 dp."""
    back = calcs.fx(calcs.fx(amount, rate), D(1) / rate)
    assert back.quantize(D("0.0001")) == amount
    assert calcs.fx(None, rate) is None and calcs.fx(amount, None) is None


@given(
    st.none() | money(min_value=0, max_value=10**6), st.none() | money(min_value=0, max_value=10**6)
)
def test_invariant_actual_xor_estimate(actual, estimate):
    """Rule 15 (CALC-022 / CALC-105): an actual replaces its estimate, never both."""
    value, source = calcs.actual_or_estimate(actual, estimate)
    assert (value, source) == ((actual, "actual") if actual is not None else (estimate, "estimate"))


@given(
    money(min_value=0, max_value=10**6),
    st.lists(
        st.tuples(
            st.sampled_from(["ads", "fba", "refund", "mystery"]),
            money(min_value=-(10**5), max_value=10**5),
        )
    ),
    st.sampled_from(["connector", "settlement"]),
)
def test_invariant_ad_spend_single_source(connector_spend, settlement, spend_source):
    """CALC-079 / GV-155: each ad account's spend counts from exactly one source; the other is
    an excluded memo; every other settlement amount is kept (unmapped -> unclassified)."""
    mapping = {"ads": "advertising", "fba": "fees", "refund": "refunds"}  # "mystery" unmapped
    out = calcs.split_ad_spend(connector_spend, settlement, mapping, spend_source)
    settled_ads = sum((a for code, a in settlement if code == "ads"), D(0))
    counted, memo = (
        (connector_spend, settled_ads)
        if spend_source == "connector"
        else (settled_ads, connector_spend)
    )
    assert out["advertising"] == counted and out["excluded"] == memo
    others = sum((v for k, v in out.items() if k not in ("advertising", "excluded")), D(0))
    assert others == sum((a for code, a in settlement if code != "ads"), D(0))
    assert sum((a for code, a in settlement if code == "mystery"), D(0)) == out.get(
        "unclassified", D(0)
    )


@given(
    st.dictionaries(
        st.sampled_from(["IN", "UK", "US"]),
        st.dictionaries(
            st.sampled_from(["amazon", "shopify", "b2b", "b2b_intercompany"]),
            money(min_value=-(10**6), max_value=10**6),
            min_size=1,
        ),
        min_size=1,
    )
)
def test_invariant_intercompany_eliminated_once(entities):
    """CALC-100 / CALC-101 (GV-114): entity totals keep their intercompany sales; the
    consolidated view removes them exactly once."""
    out = calcs.consolidate(entities)
    for name, channels in entities.items():
        assert out["entity_totals"][name] == sum(channels.values(), D(0))
    intercompany = sum((ch.get("b2b_intercompany", D(0)) for ch in entities.values()), D(0))
    external = sum(
        (v for ch in entities.values() for k, v in ch.items() if k != "b2b_intercompany"), D(0)
    )
    assert out["eliminated"] == intercompany and out["consolidated"] == external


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


@given(components())
def test_fx_converted_amounts_do_not_raise_a_false_mode_mismatch(c):
    """Regression (M4 browser check): GBP view of INR amounts via 1/106.5 made compat and CM
    sums differ in the 28th digit; the identity holds at storage precision (4 dp)."""
    inverse = D(1) / D("106.5")
    for name in ("gross", "promo", "output_tax", "refunded", "refunded_tax", "ad_spend", "cogs"):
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


@pytest.mark.req("REQ-015")
def test_mer_is_unknown_without_d2c_sales():
    """CALC-059 MER on a marketplace-only scope (no D2C sales): null, never 0.0000."""
    spent = Components(gross=D("500"), ad_spend=D("100"))  # e.g. Amazon: d2c_sales stays 0
    assert pnl.metrics(spent)["mer"] is None
    spent.d2c_sales = D("500")
    assert pnl.metrics(spent)["mer"] == D("5")


@pytest.mark.req("REQ-014")
def test_store_level_refund_reaches_the_unallocated_row():
    """A refund with no line and no units (a qty-0 marketplace refund, a shipping-only refund)
    is store-level: it cannot be allocated to a product, so it shows as Unallocated and the
    product rows still sum to the total (CALC-023 conservation)."""
    store = {"id": uuid4(), "name": "SYNTH", "channel": "amazon", "channel_kind": "marketplace"}
    variant, day = uuid4(), date(2026, 11, 3)
    book = report.Book(
        "GBP",
        [
            report.Cell(store, day, variant, Components(gross=D("100"), units=1), 1),
            report.Cell(store, day, None, Components(refunded=D("30"), refunded_tax=D("5"))),
        ],
    )
    rows = {r["key"]: r for r in report.products(book, "sku")}
    assert rows["unallocated"]["components"].refunded == D("30")
    assert sum((pnl.sales(r["components"]) for r in rows.values()), D(0)) == D("70")


@pytest.mark.req("REQ-035")
def test_gateway_specific_fee_rule_applies_only_to_its_gateway():
    """CALC-022: a rule naming a gateway beats the general one for that gateway and never
    applies to another gateway's orders (a PayPal order does not take the Shopify Payments
    rule)."""
    from app.profit.service import fulfilment

    day = date(2026, 11, 3)
    base = {"store_id": None, "payment_method": "any", "mode": "rule", "platform_pct": D(0),
            "fixed_fee": D(0), "currency": "GBP", "starts_on": date(2026, 1, 1),
            "ends_on": None}  # fmt: skip
    rules = [
        base | {"gateway": None, "gateway_pct": D("0.05")},
        base | {"gateway": "shopify_payments", "gateway_pct": D("0.015")},
    ]
    store = {"id": uuid4()}
    convert = lambda amount, cur, d, c: amount  # noqa: E731
    head = lambda gw: {"payment_method": "prepaid", "payment_gateway": gw, "order_total": D("100"), "currency": "GBP"}  # noqa: E731,E501
    est = lambda gw: fulfilment.fee_estimate(rules, store, head(gw), day, convert, Components())  # noqa: E731,E501
    assert est("shopify_payments") == D("1.5")
    assert est("paypal") == D("5")  # the general rule, not the Shopify Payments one
    assert est(None) == D("5")
    only = [rules[1]]
    assert fulfilment.fee_estimate(only, store, head("paypal"), day, convert, Components()) is None
