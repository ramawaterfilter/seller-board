# ruff: noqa: E501
"""Pure B2B / GST rules (WP-31; CALC-093, CALC-094, CALC-100, CALC-102). Invariants are
Hypothesis properties (money as Decimals, never floats)."""

from datetime import date
from decimal import Decimal
from functools import partial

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
    gst_split,
    gstin_valid,
    india_fy,
    resolve_rate,
    supply_type,
    tax_split,
)
from hypothesis import given
from hypothesis import strategies as st

SUPPLIES = ("intra_state", "inter_state", "sez_lut", "sez_igst")
CENT = Decimal("0.01")
money = partial(st.decimals, places=4, allow_nan=False, allow_infinity=False)

lines_st = st.lists(
    st.builds(
        LineIn,
        st.integers(1, 50).map(Decimal),
        money(min_value=CENT, max_value=Decimal("9999.99")),
        st.sampled_from([Decimal(0), Decimal("0.05"), Decimal("0.10"), Decimal("0.125")]),
        st.sampled_from([Decimal(r) / 100 for r in (0, 5, 12, 18, 28)]),
        st.booleans(),
    ),
    min_size=1,
    max_size=6,
)


@pytest.mark.req("REQ-107")
@given(
    lines_st,
    st.integers(0, 30),
    money(min_value=0, max_value=2000),
    st.sampled_from(SUPPLIES),
)
def test_invariant_cgst_equals_sgst(lines, discount_pct, freight, supply):
    values = sum(
        (ln.qty * ln.list_price * (1 - ln.disc_pct) for ln in lines if not ln.foc), Decimal(0)
    )
    discount = (values * discount_pct / 100).quantize(CENT)
    for posting in (False, True):
        t = compute(lines, discount, freight, supply, posting)
        assert t.cgst_total == t.sgst_total
        assert all(o.cgst == o.sgst for o in t.lines)
        assert all(o.igst == 0 or (o.cgst == 0 and o.sgst == 0) for o in t.lines)
        assert t.grand_total == t.taxable_total + t.cgst_total + t.sgst_total + t.igst_total
        assert t.vat_total == 0 and all(o.vat == 0 for o in t.lines)  # GST documents carry no VAT
        if supply == "sez_lut":
            assert t.cgst_total == t.igst_total == 0
        if posting:  # the legal document foots: every stored amount is in whole paise
            assert all(o.taxable == o.taxable.quantize(CENT) for o in t.lines)


@pytest.mark.req("REQ-107")
@given(lines_st, st.integers(0, 30), money(min_value=0, max_value=2000))
def test_invariant_vat_document_foots(lines, discount_pct, freight):
    """CC-002: a VAT_SELLER document carries its whole tax as VAT; the GST heads stay 0 and the
    grand total is taxable + VAT (quantised per line at posting)."""
    values = sum(
        (ln.qty * ln.list_price * (1 - ln.disc_pct) for ln in lines if not ln.foc), Decimal(0)
    )
    discount = (values * discount_pct / 100).quantize(CENT)
    for posting in (False, True):
        t = compute(lines, discount, freight, "vat", posting)
        assert t.cgst_total == t.sgst_total == t.igst_total == 0
        assert all(o.cgst == o.sgst == o.igst == 0 for o in t.lines)
        assert t.grand_total == t.taxable_total + t.vat_total
        assert t.vat_total == sum((o.vat for o in t.lines), Decimal(0)) + t.freight_tax[3]
        if posting:
            assert all(o.vat == o.vat.quantize(CENT) for o in t.lines)


def test_tax_split_vat_single_bucket_and_gst_split_refuses_vat():
    assert tax_split(Decimal("100"), Decimal("0.2"), "vat") == (0, 0, 0, Decimal("20.0"))
    assert tax_split(Decimal("100"), Decimal("0.18"), "intra_state") == (
        Decimal("9.00"),
        Decimal("9.00"),
        0,
        0,
    )
    with pytest.raises(ValueError):
        gst_split(Decimal("100"), Decimal("0.2"), "vat")


@given(
    money(min_value=0, max_value=Decimal("999.99")),
    st.lists(st.integers(0, 10_000).map(Decimal), min_size=1, max_size=8),
)
def test_invariant_allocation_conservation(amount, weights):
    parts = allocate(amount, weights)
    if sum(weights) == 0:
        assert parts == [0] * len(weights)
    else:
        assert sum(parts) == amount


@given(
    st.text(alphabet="AB12-/ ", min_size=1, max_size=12),
    st.sets(st.text(alphabet="AB12-/", min_size=1, max_size=12), max_size=5),
    st.booleans(),
    st.booleans(),
)
def test_invariant_b2b_sale_counted_once(ref, others, on_shopify, case_and_spacing):
    """CALC-100 (GV-113): a B2B document whose reference is already a Shopify draft order or an
    Amazon Business order is blocked, whatever its case or spacing, so the sale counts once."""
    norm = normalise_ref(ref)
    variant = " ".join(ref.lower()) if case_and_spacing else ref
    existing = others | {variant}
    shopify, amazon = (existing, set()) if on_shopify else (set(), existing)
    expected_blocked = norm is not None
    assert (dedup_status(ref, shopify, amazon) == "BLOCKED_DUPLICATE") == expected_blocked
    unrelated = {r for r in others if normalise_ref(r) != norm}
    assert dedup_status(ref, unrelated, set()) == "CLEAR"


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


@pytest.mark.req("REQ-110")
def test_tds_quarter_and_certificate_status():
    """F-M05 (owner decision 2026-12-17): Indian FY quarters (Apr-Jun = Q1) and the certificate
    status per customer x quarter: EXPECTED without one, RECEIVED when it equals the TDS withheld,
    MISMATCH (with the difference) otherwise; pre-change per-receipt references still clear."""
    from app.b2b.domain.receivables import india_fy_quarter, tds_quarter_status

    assert [india_fy_quarter(date(2026, m, 15)) for m in (4, 6, 7, 9, 10, 12)] == [
        ("2026-27", 1),
        ("2026-27", 1),
        ("2026-27", 2),
        ("2026-27", 2),
        ("2026-27", 3),
        ("2026-27", 3),
    ]
    assert india_fy_quarter(date(2027, 1, 1)) == ("2026-27", 4)
    assert india_fy_quarter(date(2100, 3, 31)) == ("2099-00", 4)
    d = Decimal
    assert tds_quarter_status(d("20"), None, False) == ("EXPECTED", None)
    assert tds_quarter_status(d("20"), None, True) == ("RECEIVED", None)
    assert tds_quarter_status(d("20.0000"), d("20"), False) == ("RECEIVED", d(0))
    assert tds_quarter_status(d("20"), d("19.5"), True) == ("MISMATCH", d("-0.5"))
    assert tds_quarter_status(d(0), d("3"), False) == ("MISMATCH", d("3"))


@pytest.mark.req("REQ-115")
def test_commission_basis_invoiced_or_collected():
    """CALC-103 (GV-116, audit 2026-12-22): the performance view and the vector share this."""
    from app.b2b.domain.receivables import commission

    assert commission(Decimal("0.025"), "collected", Decimal("99999"), Decimal("40000")) == Decimal(
        "1000.000"
    )
    assert commission(Decimal("0.02"), "invoiced", Decimal("50000"), Decimal("0")) == Decimal(
        "1000.00"
    )
    with pytest.raises(ValueError):
        commission(Decimal("0.02"), "gross", Decimal(1), Decimal(1))
