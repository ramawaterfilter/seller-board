"""Spend-only ad alerts (WP-17, REQ-069): the findings of AD_SPEND_MISSING / AD_SPEND_SPIKE from
daily rows, without a database."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from app.alerts.service.checks import ad_spend_findings

TODAY = date(2026, 11, 20)
ACTIVE = {
    "AD_SPEND_MISSING": {"params": {"days": 3}},
    "AD_SPEND_SPIKE": {"params": {"multiple": "2"}},
}


def rows(acc, spends: dict[int, str]):
    """{days before today: spend} -> (account, store, day, spend) rows."""
    return [(acc, "store", TODAY - timedelta(days=back), Decimal(v)) for back, v in spends.items()]


@pytest.mark.req("REQ-069")
def test_missing_uses_the_rule_window_and_treats_a_cleared_zero_as_none():
    # spent 2 days ago (inside days=3), nothing yesterday -> missing
    assert [f["rule_type"] for f in ad_spend_findings(rows("a", {2: "10"}), TODAY, ACTIVE)] == [
        "AD_SPEND_MISSING"
    ]
    # last spend 6 days ago: outside the 3-day window -> quiet (the old check looked back 15)
    assert ad_spend_findings(rows("a", {6: "10"}), TODAY, ACTIVE) == []
    # a month cleared to 0 rows is "none yesterday", not spend
    found = ad_spend_findings(rows("a", {2: "10", 1: "0"}), TODAY, ACTIVE)
    assert [f["rule_type"] for f in found] == ["AD_SPEND_MISSING"]
    assert "last 3 days" in found[0]["description"]
    # spend yesterday: nothing missing; 2x the mean of the earlier days with spend -> spike
    found = ad_spend_findings(rows("a", {3: "10", 2: "10", 1: "30"}), TODAY, ACTIVE)
    assert [f["rule_type"] for f in found] == ["AD_SPEND_SPIKE"]
    assert ad_spend_findings(rows("a", {3: "10", 2: "10", 1: "15"}), TODAY, ACTIVE) == []
    # a disabled rule raises nothing
    assert ad_spend_findings(rows("a", {2: "10"}), TODAY, {"AD_SPEND_SPIKE": {"params": {}}}) == []
