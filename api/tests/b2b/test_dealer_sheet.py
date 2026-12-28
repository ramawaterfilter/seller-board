# ruff: noqa: E501
"""CC-002 (REQ-109): the owner's UK dealer sheet -> B2B import template rows. Pure domain tests;
synthetic names and numbers only (SYNTH Dealer Ltd, SYN/2026-27/01)."""

from decimal import Decimal

import pytest
from app.b2b.domain.dealer_sheet import is_sheet, parse_day, to_template

HEADERS = ["Dealer Name", "Invioce Number", "Date", "Month", "SKU", "Category", "Selling Price", "Quantity", "Total", "Currency", "Month"]
CUSTOMERS = {"synth dealer ltd": "UK-D-001", "synth water trade": "UK-D-002"}
KW = {"warehouse_code": "UK-WH", "tax_code": "STD", "currency": "GBP", "customers": CUSTOMERS}


def row(dealer="SYNTH Dealer Ltd", number="", day="", sku="PKC2", price="21.9", qty="330", total="7227", currency="GBP"):
    return {"dealer name": dealer, "invioce number": number, "date": day, "month": "26-Oct", "sku": sku, "category": "Carbon",
            "selling price": price, "quantity": qty, "total": total, "currency": currency}


def test_sheet_is_detected_by_header():
    assert is_sheet(HEADERS) and is_sheet([h.upper() + " " for h in HEADERS[:10]])
    assert not is_sheet(["invoice_key", "customer_code"]) and not is_sheet(None)


def test_sheet_parses_both_date_formats():
    assert parse_day("7/10/2026").isoformat() == "2026-10-07"
    assert parse_day("22-10-2026").isoformat() == "2026-10-22"
    assert parse_day("2026-10-22").isoformat() == "2026-10-22"
    assert parse_day("10/22/2026") is None


@pytest.mark.req("REQ-109")
def test_sheet_carries_invoice_number_down():
    rows, errors = to_template(
        [row(number="SYN/2026-27/01", day="7/10/2026"), row(sku="P17C2D2", price="68.9", qty="48", total="3307.2"),
         row(number="SYN/2026-27/02", day="22-10-2026", dealer="SYNTH Water Trade", qty="10", total="219"), row(qty="1", total="21.9")],
        **KW,
    )
    assert errors == []
    assert [(n, t["invoice_key"], t["customer_code"], t["doc_date"], t["sku"]) for n, t in rows] == [
        (2, "SYN/2026-27/01", "UK-D-001", "2026-10-07", "PKC2"),
        (3, "SYN/2026-27/01", "UK-D-001", "2026-10-07", "P17C2D2"),
        (4, "SYN/2026-27/02", "UK-D-002", "2026-10-22", "PKC2"),
        (5, "SYN/2026-27/02", "UK-D-002", "2026-10-22", "PKC2"),
    ]
    first = rows[0][1]
    assert first["external_ref_type"] == "legacy_invoice" and first["external_ref"] == "SYN/2026-27/01"
    assert first["tax_code"] == "STD" and first["hsn"] == "" and first["warehouse_code"] == "UK-WH"
    assert first["list_price"] == "21.9" and first["qty"] == "330" and first["disc_pct"] == "0" and first["foc"] == "false"


@pytest.mark.req("REQ-109")
def test_sheet_freight_rows_become_freight_charged():
    rows, errors = to_template(
        [row(number="SYN/2026-27/01", day="7/10/2026"), row(sku="Shipping Charges", price="", qty="", total="12.5"),
         row(number="SYN/2026-27/02", day="8/10/2026", qty="1", total="21.9")],
        **KW,
    )
    assert errors == []
    assert [t["freight_charged"] for _, t in rows] == ["12.5", "0"]


def test_sheet_total_mismatch_is_an_error():
    _, errors = to_template([row(number="SYN/2026-27/01", day="7/10/2026", total="7000")], **KW)
    assert [(e["row"], e["field"], e["code"]) for e in errors] == [(2, "total", "TOTAL_MISMATCH")]
    _, ok = to_template([row(number="SYN/2026-27/01", day="7/10/2026", total="7227.005")], **KW)
    assert ok == []  # within 0.01


def test_sheet_unknown_dealer_names_the_dealer():
    _, errors = to_template([row(number="SYN/2026-27/01", day="7/10/2026", dealer="Nobody Ltd")], **KW)
    assert errors[0]["code"] == "UNKNOWN_CUSTOMER" and "Nobody Ltd" in errors[0]["message"] and errors[0]["row"] == 2


def test_sheet_freight_before_first_line_is_an_error():
    _, errors = to_template(
        [row(number="SYN/2026-27/01", day="7/10/2026", sku="Freight Charges", price="", qty="", total="9"),
         row(number="SYN/2026-27/02", day="7/10/2026"), row(sku="Shipping Charges", price="5", qty="", total="5")],
        **KW,
    )
    assert [(e["row"], e["code"]) for e in errors] == [(2, "FREIGHT_ROW"), (4, "FREIGHT_ROW")]


def test_sheet_first_row_without_number_and_bad_date():
    _, errors = to_template([row(), row(number="SYN/2026-27/01", day="31/31/2026")], **KW)
    assert [(e["row"], e["code"]) for e in errors] == [(2, "REQUIRED"), (3, "INVALID_DATE")]


def test_sheet_currency_must_match_store():
    _, errors = to_template([row(number="SYN/2026-27/01", day="7/10/2026", currency="EUR")], **KW)
    assert [e["code"] for e in errors] == ["IMPORT_CURRENCY"]


def test_sheet_formula_cells_rejected_and_blank_rows_skipped():
    rows, errors = to_template([row(number="SYN/2026-27/01", day="7/10/2026"), {k: "" for k in row()}, row(sku="=cmd()")], **KW)
    assert len(rows) == 1 and [e["code"] for e in errors] == ["FORMULA_REJECTED"]
    assert Decimal(rows[0][1]["freight_charged"]) == 0
