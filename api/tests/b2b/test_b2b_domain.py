# ruff: noqa: E501
"""Pure B2B / GST rules (WP-31; CALC-093, CALC-094, CALC-100, CALC-102). Invariants run over a
seeded random sample (Hypothesis is not an approved dependency yet)."""

import random
from datetime import date
from decimal import Decimal

import pytest
from app.b2b.domain.documents import (
    LineIn,
    allocate,
    compute,
    dedup_status,
    internal_doc_no,
    normalise_ref,
    principal_rate,
    taxable,
)
from app.tax.domain.gst import (
    Rate,
    cn_deadline,
    compliance_flags,
    gstin_valid,
    india_fy,
    resolve_rate,
    supply_type,
)

RNG = random.Random(31)
SUPPLIES = ("intra_state", "inter_state", "sez_lut", "sez_igst")


def _lines(n):
    return [
        LineIn(
            Decimal(RNG.randint(1, 50)),
            Decimal(RNG.randint(1, 999999)) / 100,
            Decimal(RNG.choice((0, 5, 10, 12.5))) / 100,
            Decimal(RNG.choice((0, 5, 12, 18, 28))) / 100,
            RNG.random() < 0.1,
        )
        for _ in range(n)
    ]


@pytest.mark.req("REQ-107")
def test_invariant_cgst_equals_sgst():
    for _ in range(300):
        lines = _lines(RNG.randint(1, 6))
        values = sum(
            (ln.qty * ln.list_price * (1 - ln.disc_pct) for ln in lines if not ln.foc), Decimal(0)
        )
        discount = (values * Decimal(RNG.randint(0, 30)) / 100).quantize(Decimal("0.01"))
        freight = Decimal(RNG.randint(0, 2000))
        supply = RNG.choice(SUPPLIES)
        for posting in (False, True):
            t = compute(lines, discount, freight, supply, posting)
            assert t.cgst_total == t.sgst_total
            assert all(o.cgst == o.sgst for o in t.lines)
            assert all(o.igst == 0 or (o.cgst == 0 and o.sgst == 0) for o in t.lines)
            assert t.grand_total == t.taxable_total + t.cgst_total + t.sgst_total + t.igst_total
            if supply == "sez_lut":
                assert t.cgst_total == t.igst_total == 0
            if posting:  # the legal document foots: every stored amount is in whole paise
                assert all(o.taxable == o.taxable.quantize(Decimal("0.01")) for o in t.lines)


def test_invariant_allocation_conservation():
    for _ in range(300):
        weights = [Decimal(RNG.randint(0, 10_000)) for _ in range(RNG.randint(1, 8))]
        amount = Decimal(RNG.randint(0, 99_999)) / 100
        parts = allocate(amount, weights)
        if sum(weights) == 0:
            assert parts == [0] * len(weights)
        else:
            assert sum(parts) == amount


def test_taxable_rules_and_freight_principal_rate():
    lines = [
        LineIn(Decimal(2), Decimal(100), Decimal(0), Decimal("0.05")),
        LineIn(Decimal(1), Decimal(300), Decimal(0), Decimal("0.18")),
    ]
    assert taxable(lines, Decimal(0))[1] == 500
    with pytest.raises(ValueError):
        taxable(lines, Decimal(501))
    assert principal_rate(lines, [Decimal(200), Decimal(300)]) == Decimal("0.18")
    tie = [
        LineIn(Decimal(1), Decimal(100), Decimal(0), r) for r in (Decimal("0.12"), Decimal("0.18"))
    ]
    assert principal_rate(tie, [Decimal(100), Decimal(100)]) == Decimal("0.18")
    free = compute(
        [LineIn(Decimal(3), Decimal(400), Decimal(0), Decimal("0.18"), True)],
        Decimal(0),
        Decimal(0),
        "intra_state",
    )
    assert free.taxable_total == 0 and free.grand_total == 0  # FOC never in Sales (GV-109)


def test_gst_masters_rules():
    assert india_fy(date(2027, 3, 31)) == "2026-27" and india_fy(date(2026, 4, 1)) == "2026-27"
    assert gstin_valid("33SYNTH0001A1ZQ", "33") and not gstin_valid("33SYNTH0001A1ZQ", "29")
    assert not gstin_valid("33SYNTH0001A1Z") and not gstin_valid("33synth0001a1zq")
    assert (
        supply_type("33", "33", None) == "intra_state"
        and supply_type("33", "29", None) == "inter_state"
    )
    assert supply_type("33", "33", "sez_lut") == "sez_lut"
    with pytest.raises(ValueError):
        supply_type("33", None, None)
    rates = [
        Rate("a", "8421", Decimal("0.18"), date(2026, 1, 1), date(2026, 9, 30), True),
        Rate("b", "8421", Decimal("0.12"), date(2026, 10, 1), None, True),
        Rate("c", "842121", Decimal("0.05"), date(2026, 1, 1), None, False),  # pending: unusable
    ]
    assert resolve_rate("842121", date(2026, 9, 30), rates).id == "a"  # boundary day inclusive
    assert resolve_rate("842121", date(2026, 10, 1), rates).id == "b"
    assert resolve_rate("9999", date(2026, 10, 1), rates) is None
    assert cn_deadline(date(2026, 10, 5)) == date(2027, 11, 30)
    assert cn_deadline(date(2027, 2, 5)) == date(2027, 11, 30)


def test_flags_unknown_aato_and_numbers():
    f = compliance_flags(
        None, None, date(2026, 8, 1), date(2026, 9, 5), Decimal(60000), Decimal(50000)
    )
    assert f["irn_required"] == "UNKNOWN" and f["ewb_required"] is True and f["ewb_missing"] is True
    small = compliance_flags(
        Decimal(3),
        None,
        date(2026, 8, 1),
        date(2026, 9, 5),
        Decimal(1),
        Decimal(50000),
        hsn_codes=("8421",),
    )
    assert (
        small["irn_required"] is False
        and small["irn_late"] is False
        and small["hsn_digits_ok"] is True
    )
    assert normalise_ref(" do - 1001 ") == "DO-1001" and normalise_ref("  ") is None
    assert dedup_status("do-1001", {"DO-1001"}, set()) == "BLOCKED_DUPLICATE"
    assert dedup_status(None, {"DO-1001"}, set()) == "CLEAR"
    assert internal_doc_no("B2B/26-27/", 4, 7) == "B2B/26-27/0007"
    with pytest.raises(ValueError):
        internal_doc_no("B2B/2026-2027/", 5, 1)  # > 16 characters (Rule 46)
