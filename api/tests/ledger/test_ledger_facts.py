"""Ledger facts: strict money/time validation and lossless canonical bodies (WP-06)."""

import json
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from functools import partial

import pytest
from app.ledger.domain.facts import (
    Fee,
    Order,
    OrderLine,
    Refund,
    SpendDay,
    external_id,
    from_body,
    to_body,
)
from app.ledger.service.demo_seed import MARKETS, _facts
from hypothesis import given
from hypothesis import strategies as st

TS = datetime(2026, 10, 12, 9, 30, tzinfo=timezone(timedelta(hours=5, minutes=30)))
LINE = OrderLine("L1", "SKU-GF-17L", 2, Decimal("11998.00"), Decimal("1830.20"), Decimal("0"))
ORDER = Order("SYNTH-IN-1", "fulfilled", TS, "INR", (LINE,), Decimal("11998.00"))


@pytest.mark.parametrize(
    "fact",
    [
        ORDER,
        Refund("R1", "SYNTH-IN-1", "L1", TS, 1, Decimal("5999.00"), "INR", Decimal("915.10")),
        Fee(
            "F1",
            "SYNTH-IN-1",
            "ShopifyPaymentsFee",
            "ShopifyPaymentsFee",
            TS,
            Decimal("-239.96"),
            "INR",
        ),
        SpendDay("meta_ads", "SYNTH-ADS-IN", date(2026, 10, 12), Decimal("1234.56"), "INR"),
    ],
)
def test_canonical_body_round_trips_and_never_uses_json_numbers_for_money(fact):
    kind = {Order: "order", Refund: "refund", Fee: "fee", SpendDay: "spend_day"}[type(fact)]
    body = json.loads(json.dumps(to_body(fact)))
    assert from_body(kind, body) == fact
    money_fields = [
        v for k, v in body.items() if k in {"order_total", "refunded_amount", "amount", "spend"}
    ]
    assert money_fields and all(isinstance(v, str) for v in money_fields)
    assert external_id(kind, fact)


def test_order_totals_are_exact_sums_of_lines():
    second = OrderLine(
        "L2",
        "SKU-CARBON-4",
        1,
        Decimal("2299"),
        Decimal("350.69"),
        Decimal("229.90"),
        Decimal("99"),
        Decimal("15.10"),
    )
    order = Order("O", "fulfilled", TS, "INR", (LINE, second), Decimal("0"))
    assert order.subtotal == Decimal("14297.00")
    assert order.tax_total == Decimal("2195.99")
    assert order.shipping_total == Decimal("99")
    assert order.discount_total == Decimal("229.90")


@pytest.mark.parametrize(
    "bad",
    [
        lambda: OrderLine("L", "S", 1, 12.5),  # float money
        lambda: OrderLine("L", "S", 1, Decimal("1.23456")),  # > 4 dp
        lambda: OrderLine("L", "S", -1, Decimal("1")),  # negative qty
        lambda: Order("O", "x", datetime(2026, 1, 1), "INR", (LINE,), Decimal("1")),  # noqa: DTZ001 naive
        lambda: Order("O", "x", TS, "inr", (LINE,), Decimal("1")),  # currency code
        lambda: Order("O", "x", TS, "INR", (), Decimal("1")),  # no lines
        lambda: Order("O", "x", TS, "INR", (LINE,), Decimal("1"), "card"),  # payment method
        lambda: SpendDay("meta_ads", "A", date(2026, 1, 1), Decimal("-1"), "INR"),
        lambda: SpendDay("meta_ads", "A", date(2026, 1, 1), Decimal("1"), "INR", "scraped"),
        lambda: Fee("F", None, "g", "c", TS, Decimal("NaN"), "INR"),
        lambda: Refund("R", "O", None, TS, 1, Decimal("1"), "INR", return_condition="LOST"),
    ],
)
def test_invalid_facts_are_rejected(bad):
    with pytest.raises(ValueError):
        bad()


def test_demo_generator_is_deterministic_per_day_and_uses_only_synthetic_ids():
    market = next(m for m in MARKETS if m.key == "UK")
    first = list(_facts(market, 7, date(2026, 10, 1), date(2026, 10, 10)))
    again = list(_facts(market, 7, date(2026, 10, 1), date(2026, 10, 10)))
    # A later top-up reproduces the earlier days exactly.
    longer = list(_facts(market, 7, date(2026, 10, 1), date(2026, 10, 12)))
    assert first == again and longer[: len(first)] == first
    orders = [f for f in first if isinstance(f, Order)]
    assert orders and all(o.external_order_id.startswith("SYNTH-UK-") for o in orders)
    assert all(o.currency == "GBP" and o.order_ts.tzinfo is not None for o in orders)
    assert sum(isinstance(f, SpendDay) for f in first) == 10  # one spend row per day
    for o in orders:  # fees are costs (negative) in the order currency
        fee = next(
            f for f in first if isinstance(f, Fee) and f.external_order_id == o.external_order_id
        )
        assert fee.amount < 0 and fee.currency == "GBP"
    assert all(o.order_ts.astimezone(UTC).tzinfo is UTC for o in orders)


def test_seed_cutoff_drops_events_after_now():
    from app.ledger.service.demo_seed import _not_after

    market = next(m for m in MARKETS if m.key == "US")
    facts = list(_facts(market, 7, date(2026, 10, 1), date(2026, 10, 2)))
    cutoff = datetime(2026, 10, 2, 12, 0, tzinfo=UTC)
    kept = list(_not_after(facts, cutoff))
    stamps = [getattr(f, "order_ts", None) or getattr(f, "posted_ts", None) for f in kept]
    assert all(s is None or s <= cutoff for s in stamps) and len(kept) < len(facts)
    assert list(_not_after(facts, None)) == facts


money = partial(st.decimals, places=4, allow_nan=False, allow_infinity=False)
aware = st.datetimes(  # Hypothesis takes naive bounds; every drawn value carries an offset
    min_value=datetime(2000, 1, 1),  # noqa: DTZ001
    max_value=datetime(2100, 1, 1),  # noqa: DTZ001
    timezones=st.integers(-12 * 60, 14 * 60).map(lambda m: timezone(timedelta(minutes=m))),
)
ids = st.text(min_size=1, max_size=20)
currency = st.sampled_from(["INR", "GBP", "USD", "EUR"])
facts = st.one_of(
    st.builds(
        Fee,
        ids,
        st.none() | ids,
        ids,
        ids,
        aware,
        money(min_value=-(10**9), max_value=10**9),
        currency,
        st.none() | money(min_value=-(10**6), max_value=10**6),
    ),
    st.builds(
        Order,
        ids,
        st.sampled_from(["fulfilled", "cancelled"]),
        aware,
        currency,
        st.lists(
            st.builds(
                OrderLine,
                ids,
                ids,
                st.integers(0, 50),
                money(min_value=0, max_value=10**6),
                money(min_value=0, max_value=10**5),
                money(min_value=0, max_value=10**5),
            ),
            min_size=1,
            max_size=4,
        ).map(tuple),
        money(min_value=0, max_value=10**7),
        tags=st.lists(ids, max_size=3).map(tuple),
    ),
)


@given(facts)
def test_invariant_raw_replay_lossless(fact):
    """Ingest idempotency / replay from raw (spec §3.2): the canonical body rebuilds the same
    fact and re-serialises byte-identically, so a re-ingest hashes to the same content."""
    kind = "fee" if isinstance(fact, Fee) else "order"
    body = json.loads(json.dumps(to_body(fact)))
    again = from_body(kind, body)
    assert again == fact
    assert json.dumps(to_body(again), sort_keys=True) == json.dumps(body, sort_keys=True)
