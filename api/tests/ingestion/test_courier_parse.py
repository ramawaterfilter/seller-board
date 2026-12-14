"""CON-32 canonical courier file parsing and matching rules (REQ-092, REQ-183; spec §3.8)."""

from decimal import Decimal

import pytest
from app.ingestion.connectors.courier import parse as courier

HEADER = "awb,order_ref,invoice_no,invoice_date,forward_charge,rto_charge,consignee_name,phone\n"


@pytest.mark.req("REQ-092")
def test_consignee_columns_are_dropped_and_values_normalised():
    parsed = courier.parse(
        HEADER + "ab-12 34,#synth-in-1,INV1,2026-10-05,80,0,SYNTH Person,0000\n", "INR"
    )
    assert parsed.errors == []
    assert parsed.dropped_columns == ["consignee_name", "phone"]
    row = parsed.rows[0]
    assert row["awb"] == "AB1234" and row["order_ref"] == "SYNTH-IN-1"
    assert row["forward_charge"] == Decimal("80") and row["currency"] == "INR"
    assert "consignee_name" not in row and "phone" not in row


def test_row_errors_reject_and_name_the_line():
    parsed = courier.parse(HEADER + ",,INV1,2026-13-01,8.12345,0,,\n", "INR")
    assert any(e.startswith("Line 2:") and "invoice_date" in e for e in parsed.errors)
    assert any("forward_charge" in e for e in parsed.errors)
    assert any("awb or order_ref" in e for e in parsed.errors)
    assert courier.parse("awb,invoice_no\nX,1\n", "INR").errors == [
        "Missing required column invoice_date."
    ]


def test_footing_and_line_hash():
    assert courier.footing(Decimal("100.50"), Decimal("100")) == ("balanced", Decimal("0.50"))
    assert courier.footing(Decimal("102"), Decimal("100"))[0] == "unbalanced"
    assert courier.footing(Decimal("1"), None) == ("no_header_total", None)
    row = courier.parse(HEADER + "A1,,INV1,2026-10-05,80,0,,\n", "INR").rows[0]
    assert courier.line_hash(row) == courier.line_hash(dict(row))
    assert courier.line_hash(row) != courier.line_hash({**row, "forward_charge": Decimal("81")})


@pytest.mark.req("REQ-183")
def test_match_rules():
    assert courier.match({"o1"}, set()) == ("matched", "awb", "o1")
    assert courier.match(set(), {"o1"}) == ("matched", "order_ref", "o1")
    assert courier.match({"o1"}, {"o1"}) == ("matched", "awb_and_order_ref", "o1")
    assert courier.match({"o1"}, {"o2"}) == ("ambiguous", None, None)  # never applied
    assert courier.match({"o1", "o2"}, set()) == ("ambiguous", None, None)
    assert courier.match(set(), set()) == ("unmatched", None, None)
