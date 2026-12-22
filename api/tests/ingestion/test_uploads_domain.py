"""Marketplace upload parser (WP-23, REQ-186, SCR-138): pure, no database."""

from decimal import Decimal

import pytest
from app.ingestion.domain import uploads as dom

ORDERS_HEADER = ",".join(dom.COLUMNS["orders"])
ROW = (
    "SYNTH-ORDER-001,LINE-1,2026-12-01,SKU-GF-17L,Gravity Filter 17 L,2,10000.00,500.00,"
    "1710.00,4000.00,150.00,20.00,50.00,no,INR,SYNTH-SETTLEMENT-001,11210.00"
)


def parse(report_type, text, currency="INR"):
    headers, rows = dom.read_file(text, report_type)
    return [dom.normalize(cells, headers, report_type, currency) for _, cells in rows]


@pytest.mark.req("REQ-186")
def test_templates_have_exact_columns_and_synthetic_examples():
    name, blank = dom.template("orders", example=False)
    assert name == "marketplace-orders-template.csv"
    assert blank.strip() == ORDERS_HEADER
    _, example = dom.template("fees", example=True)
    header, row = example.strip().split("\n")
    assert header == ",".join(dom.COLUMNS["fees"]) + ",category"
    assert row.startswith("SYNTH-FEE-001,SYNTH-ORDER-001")
    for kind in dom.REPORT_TYPES:  # every example row parses against its own template
        _, text = dom.template(kind, example=True)
        assert len(parse(kind, text)) == 1


@pytest.mark.req("REQ-186")
def test_orders_row_normalises_money_to_4dp_and_keeps_optional_blanks():
    (r,) = parse("orders", f"\ufeff{ORDERS_HEADER}\r\n{ROW}\r\n\r\n")
    assert r["gross_ex_tax"] == "10000.0000" and r["ads"] == "20.0000"
    assert r["quantity"] == "2" and r["fees_complete"] == "no"
    assert dom.record_key("orders", r) == "SYNTH-ORDER-001|LINE-1"
    blank_costs = ROW.replace("4000.00,150.00,20.00,50.00", ",,,")
    (r2,) = parse("orders", f"{ORDERS_HEADER}\n{blank_costs}")
    assert r2["cogs"] is None and r2["shipping"] is None
    assert "missing or unconfirmed costs" in dom.warnings("orders", [r2])[0]


@pytest.mark.req("REQ-186")
def test_tsv_header_checks_and_limits():
    tsv = ORDERS_HEADER.replace(",", "\t") + "\n" + ROW.replace(",", "\t")
    assert len(parse("orders", tsv)) == 1
    with pytest.raises(dom.UploadError) as missing:
        dom.read_file("order_id,line_id\nA,B", "orders")
    assert missing.value.code == "IMPORT_COLUMNS" and "Missing columns: date" in str(missing.value)
    with pytest.raises(dom.UploadError) as unknown:
        dom.read_file(ORDERS_HEADER + ",extra\n" + ROW + ",1", "orders")
    assert "Unsupported columns: extra" in str(unknown.value)
    with pytest.raises(dom.UploadError) as dup:
        dom.read_file(ORDERS_HEADER + ",order_id\n" + ROW + ",x", "orders")
    assert dup.value.code == "IMPORT_COLUMNS"
    with pytest.raises(dom.UploadError) as rows:
        dom.read_file(ORDERS_HEADER + ("\n" + ROW) * (dom.MAX_ROWS + 1), "orders")
    assert rows.value.code == "IMPORT_TOO_LARGE"
    with pytest.raises(dom.UploadError) as size:
        dom.read_file("x" * (dom.MAX_BYTES + 1), "orders")
    assert size.value.code == "IMPORT_TOO_LARGE"


@pytest.mark.parametrize(
    ("change", "field", "code"),
    [
        (("SKU-GF-17L", "=SUM(A1)"), "*", "FORMULA_REJECTED"),
        (("INR", "USD"), "currency", "IMPORT_CURRENCY"),
        (("2026-12-01", "01/12/2026"), "date", "INVALID_DATE"),
        (("500.00", "20000.00"), "discount_ex_tax", "INVALID_AMOUNT"),
        ((",no,", ",maybe,"), "fees_complete", "INVALID_FLAG"),
        (("SYNTH-SETTLEMENT-001,11210.00", ",11210.00"), "settlement_id", "SETTLEMENT_LINK"),
        (("11210.00", "-5.00"), "settlement_amount", "INVALID_AMOUNT"),
        ((",2,", ",0,"), "quantity", "INVALID_QUANTITY"),
    ],
)
@pytest.mark.req("REQ-186")
def test_order_row_errors(change, field, code):
    headers = dom.COLUMNS["orders"]
    cells = ROW.replace(*change).split(",")
    with pytest.raises(dom.RowError) as err:
        dom.normalize(cells, list(headers), "orders", "INR")
    assert (err.value.field, err.value.code) == (field, code)
    with pytest.raises(dom.RowError) as short:
        dom.normalize(cells[:-1], list(headers), "orders", "INR")
    assert short.value.code == "IMPORT_FORMAT"


@pytest.mark.req("REQ-186")
def test_refund_and_fee_rules():
    refunds = ",".join(dom.COLUMNS["refunds"])
    (r,) = parse("refunds", refunds + "\nR1,O1,L1,2026-12-03,4750.00,855.00,1,2000.00,INR,,")
    assert r["returned_quantity"] == "1" and r["settlement_id"] is None
    with pytest.raises(dom.RowError, match="must reverse"):
        parse("refunds", refunds + "\nR1,O1,L1,2026-12-03,0,0,1,,INR,,")
    with pytest.raises(dom.RowError, match="non-positive"):
        parse("refunds", refunds + "\nR1,O1,L1,2026-12-03,10,0,0,0,INR,S1,5.00")
    fees = ",".join(dom.COLUMNS["fees"])
    (f,) = parse("fees", fees + "\nF1,O1,L1,2026-12-02,450.00,Referral fee,INR,,")
    assert f["category"] == "Marketplace" and dom.fee_code(f["description"]) == "referral_fee"
    (adv,) = parse(
        "fees", fees + ",category\nF2,O1,L1,2026-12-02,-10.00,Sponsored,INR,,,advertising"
    )
    assert adv["category"] == "Advertising"
    with pytest.raises(dom.RowError, match="non-zero"):
        parse("fees", fees + "\nF1,O1,L1,2026-12-02,0,Referral fee,INR,,")
    assert "Advertising category" in dom.warnings("fees", [f | {"description": "Sponsored ads"}])[0]


@pytest.mark.req("REQ-186")
def test_link_checks_are_cumulative_against_active_records():
    order = parse("orders", f"{ORDERS_HEADER}\n{ROW}")[0]
    links = dom.Links(
        orders={("SYNTH-ORDER-001", "LINE-1"): order},
        refunds={("SYNTH-ORDER-001", "LINE-1"): (Decimal("9000"), 1)},
        ad_days={"2026-12-02": Decimal("5")},
        order_dates={"SYNTH-ORDER-001": "2026-12-01"},
    )
    refund = {
        "order_id": "SYNTH-ORDER-001", "line_id": "LINE-1", "date": "2026-12-03",
        "refund_ex_tax": "600.0000", "returned_quantity": "2",
    }  # fmt: skip
    errors = dom.check_links("refunds", [(2, refund)], links)
    assert "exceed the original net sale" in errors[2] and "returned quantity" in errors[2]
    early = refund | {"date": "2026-11-30", "refund_ex_tax": "1.0000", "returned_quantity": "0"}
    assert dom.check_links("refunds", [(2, early)], links) == {
        2: "Adjustment date precedes its order date."
    }
    missing = refund | {"line_id": "LINE-9"}
    assert "Import orders first" in dom.check_links("refunds", [(2, missing)], links)[2]
    reversal = {
        "order_id": "SYNTH-ORDER-001", "line_id": "LINE-1", "date": "2026-12-02",
        "category": "Advertising", "fee_amount": "-6.0000",
    }  # fmt: skip
    assert "advertising reversals" in dom.check_links("fees", [(2, reversal)], links)[2]
    second_line = order | {"line_id": "LINE-2", "date": "2026-12-02"}
    assert "same order date" in dom.check_links("orders", [(3, second_line)], links)[3]


@pytest.mark.req("REQ-186")
def test_order_facts_follow_the_store_tax_basis():
    order = parse("orders", f"{ORDERS_HEADER}\n{ROW}")[0]
    (exclusive,) = dom.order_facts(
        {"SYNTH-ORDER-001": [order]}, "Asia/Kolkata", "exclusive", "INR", "imported"
    )
    (inclusive,) = dom.order_facts(
        {"SYNTH-ORDER-001": [order]}, "Asia/Kolkata", "inclusive", "INR", "imported"
    )
    assert exclusive.lines[0].item_price == Decimal("10000") and exclusive.lines[
        0
    ].item_tax == Decimal("1710")
    assert inclusive.lines[0].item_price == Decimal("11710") and inclusive.lines[
        0
    ].promo_discount == Decimal("500")
    assert exclusive.order_total == inclusive.order_total == Decimal("11210")
    assert exclusive.order_ts.isoformat() == "2026-12-01T00:00:00+05:30"
    (undone,) = dom.order_facts(
        {"SYNTH-ORDER-001": [order]}, "Asia/Kolkata", "inclusive", "INR", "undone"
    )
    assert undone.status == "undone" and undone.lines[0].qty == 0 and undone.order_total == 0
    fees = dom.cost_fees([order], "Asia/Kolkata", "INR", "abcd1234", reverse=False)
    assert [(f.fee_code, f.amount) for f in fees] == [
        ("shipping_charge", Decimal("-150")),
        ("overhead", Decimal("-50")),
    ]
    undo = dom.cost_fees([order], "Asia/Kolkata", "INR", "abcd1234", reverse=True)
    assert sum(f.amount for f in fees + undo) == 0 and undo[0].external_event_id.endswith("~undo")
    assert dom.ad_dates("orders", [order]) == {"2026-12-01"}
