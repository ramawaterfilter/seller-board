"""Marketplace upload parser (WP-23, REQ-186, SCR-138): pure, no database."""

from decimal import Decimal

import pytest
from app.ingestion.domain import amazon_report, amazon_transaction
from app.ingestion.domain import uploads as dom

ORDERS_HEADER = ",".join(dom.COLUMNS["orders"])
ROW = (
    "SYNTH-ORDER-001,LINE-1,2026-12-01,SKU-GF-17L,Gravity Filter 17 L,2,10000.00,500.00,"
    "1710.00,4000.00,150.00,20.00,50.00,no,INR,SYNTH-SETTLEMENT-001,11210.00"
)


def parse(report_type, text, currency="INR"):
    headers, rows, _ = dom.read_file(text, report_type)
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
    assert r["return_condition"] == "SELLABLE"  # blank + units back: resalable (unchanged)
    (none,) = parse("refunds", refunds + "\nR2,O1,L1,2026-12-03,10,0,0,,INR,,")
    assert none["return_condition"] == "UNKNOWN"
    (pending,) = parse(
        "refunds", refunds + ",return_condition\nR3,O1,L1,2026-12-03,10,0,1,,INR,,,pending"
    )
    assert pending["return_condition"] == "PENDING"
    with pytest.raises(dom.RowError, match="SELLABLE"):  # only a resalable return restores cost
        parse("refunds", refunds + ",return_condition\nR3,O1,L1,2026-12-03,10,0,1,5,INR,,,PENDING")
    with pytest.raises(dom.RowError, match="choose"):
        parse("refunds", refunds + ",return_condition\nR3,O1,L1,2026-12-03,10,0,1,,INR,,,LOST")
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
    credit = {
        "order_id": "SYNTH-ORDER-001", "line_id": "LINE-1", "date": "2026-12-02",
        "category": "Advertising", "fee_amount": "-6.0000",
    }  # fmt: skip
    assert dom.check_links("fees", [(2, credit)], links) == {}  # credits net per month (service)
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


# ---- Amazon "All Orders" report adapter (owner request 2026-12-24) --------------------------
AMZ_HEADER = (
    "Account,Date,amazon-order-id,merchant-order-id,purchase-date,last-updated-date,order-status,"
    "fulfillment-channel,sales-channel,order-channel,url,ship-service-level,product-name,sku,asin,"
    "item-status,quantity,currency,item-price,item-tax,shipping-price,shipping-tax,gift-wrap-price,"
    "gift-wrap-tax,item-promotion-discount,ship-promotion-discount,ship-city,ship-state,"
    "ship-postal-code,ship-country,promotion-ids,is-business-order"
)


def amz(account, status, price="199", tax="33.17", ship="", ship_tax="", promo="", sku="SKU-A",
        order="SYNTH-AMZ-001", purchased="2026-10-01T23:30:00+00:00"):
    return (
        f"{account},1-Oct-26,{order},{order},{purchased},2026-10-02T02:40:50+00:00,{status},"
        f"Amazon,Amazon.co.uk,,,Expedited,Gravity Filter 6 L,{sku},B0SYNTH001,{status},1,"
        f"{'GBP' if price else ''},{price},{tax},{ship},{ship_tax},,,{promo},,"
        "SYNTH Town,,SY1 1AA,GB,,FALSE"
    )


@pytest.mark.req("REQ-186")
def test_amazon_all_orders_report_maps_shipped_lines_of_the_chosen_account():
    text = "\n".join([
        AMZ_HEADER,
        amz("PWF", "Shipped"),
        amz("PWF", "Pending", order="SYNTH-AMZ-002").replace("Pending,1", "Unshipped,1"),
        amz("PWF", "Cancelled", price="", tax="", order="SYNTH-AMZ-003"),
        amz("RPW", "Shipped", order="SYNTH-AMZ-004"),
    ])
    headers, rows, notes = dom.read_file(text, "orders", tz="Europe/London", account="PWF")
    assert headers == list(dom.COLUMNS["orders"]) == list(amazon_report.ORDER_COLUMNS)
    assert [n for n, _ in rows] == [2]
    r = dom.normalize(rows[0][1], headers, "orders", "GBP")
    assert r["order_id"] == "SYNTH-AMZ-001" and r["line_id"] == "SKU-A" and r["sku"] == "SKU-A"
    assert r["date"] == "2026-10-02"  # 23:30 UTC is already the next day in London (BST)
    assert r["gross_ex_tax"] == "165.8300" and r["tax"] == "33.1700"
    assert r["discount_ex_tax"] == "0.0000" and r["fees_complete"] == "no"
    assert r["cogs"] is None and r["settlement_id"] is None
    assert any("1 shipped" in n and "1 pending" in n and "1 cancelled" in n for n in notes)
    assert any("PWF" in n for n in notes)


@pytest.mark.req("REQ-186")
def test_amazon_report_shipping_charged_joins_sales_and_promotions_are_taken_ex_tax():
    text = "\n".join([AMZ_HEADER, amz("PWF", "Shipped", price="120", tax="20", ship="6",
                                       ship_tax="1", promo="12")])
    headers, rows, _ = dom.read_file(text, "orders", tz="Europe/London", account="PWF")
    r = dom.normalize(rows[0][1], headers, "orders", "GBP")
    assert r["gross_ex_tax"] == "105.0000" and r["tax"] == "21.0000"
    assert r["discount_ex_tax"] == "10.0000"  # 12 x 105 / 126


@pytest.mark.req("REQ-186")
def test_amazon_report_with_two_accounts_needs_the_account_for_this_store():
    text = "\n".join([AMZ_HEADER, amz("PWF", "Shipped"), amz("RPW", "Shipped", order="X")])
    with pytest.raises(dom.UploadError) as exc:
        dom.read_file(text, "orders", tz="Europe/London")
    assert exc.value.code == "IMPORT_FORMAT" and "PWF" in exc.value.message
    with pytest.raises(dom.UploadError) as exc:
        dom.read_file(text, "orders", tz="Europe/London", account="NOPE")
    assert exc.value.code == "IMPORT_FORMAT"
    with pytest.raises(dom.UploadError) as exc:  # only the orders report has an Amazon form
        dom.read_file(text, "refunds", tz="Europe/London", account="PWF")
    assert exc.value.code == "IMPORT_COLUMNS"


# ---- Amazon "Date Range" transaction report (owner request 2026-12-26) ---------------------
TXN_HEADER = (
    '"date/time","settlement id","type","order id","sku","description","quantity","marketplace",'
    '"fulfilment","order city","order state","order postal","tax collection model",'
    '"product sales","product sales tax","postage credits","shipping credits tax",'
    '"gift wrap credits","giftwrap credits tax","promotional rebates","promotional rebates tax",'
    '"marketplace withheld tax","selling fees","fba fees","other transaction fees","other",'
    '"total","Transaction status","Transaction Release Date"'
)
TXN_PREAMBLE = (
    '"Includes Amazon Marketplace, Fulfilment by Amazon (FBA), and Amazon Webstore transactions"\n'
    '"All amounts in GBP, unless specified"\n"Definitions:"\n'
    '"Other: Includes non-order transaction amounts. See the ""Type"" column."\n'
)


def txn(kind, order="", sku="", desc="Gravity Filter 8 L", qty="", sales="0", tax="0",
        postage="0", postage_tax="0", promo="0", promo_tax="0", withheld="0", selling="0",
        fba="0", other_tf="0", other="0", total="0", when="1 Nov 2026 23:30:00 UTC",
        settlement="SYNTH-STL-T1"):
    return (
        f'"{when}","{settlement}","{kind}","{order}","{sku}","{desc}","{qty}","amazon.co.uk",'
        f'"Amazon","SYNTH Town","","SY1 1AA","","{sales}","{tax}","{postage}","{postage_tax}",'
        f'"0","0","{promo}","{promo_tax}","{withheld}","{selling}","{fba}","{other_tf}","{other}",'
        f'"{total}","Released","9 Nov 2026 19:10:51 UTC"'
    )


TXN_REPORT = TXN_PREAMBLE + "\n".join([
    TXN_HEADER,
    txn("Order", "SYNTH-AMZ-T1", "SKU-A", qty="1", sales="237.50", tax="47.50", postage="0.31",
        postage_tax="0.06", selling="-42.75", fba="-5.00", total="237.62"),
    txn("Order", "SYNTH-AMZ-T1", "SKU-A", qty="1", sales="100", tax="20", selling="-15",
        total="105"),
    txn("Order", "SYNTH-AMZ-T2", "SKU-B", qty="1", sales="239.05", tax="47.81", promo="-47.81",
        promo_tax="-9.56", withheld="-38.25", selling="-20", total="171.24"),
    txn("Order", "SYNTH-AMZ-T2", "SKU-C", qty="1", sales="10", tax="2", total="12",
        when="3 Nov 2026 09:00:00 UTC"),  # second SKU shipped two days later
    txn("Refund", "SYNTH-AMZ-T1", "SKU-A", qty="1", sales="-38.25", tax="-7.65", selling="6.61",
        other_tf="0.17", total="-39.12", when="12 Nov 2026 08:00:00 UTC"),
    txn("Service Fee", desc="Cost of Advertising", other_tf="-272.22", other="-54.44",
        total="-326.66"),
    txn("Fulfilment by Amazon (FBA) transaction fees",
        desc="Fulfilment by Amazon (FBA) Inventory Storage Fee", fba="-402.08", total="-402.08"),
    txn("Transfer", desc="To account ending with: 000", other="-4,113.97", total="-4,113.97",
        when="15 Nov 2026 10:00:00 UTC", settlement="SYNTH-STL-T2"),
]) + "\n"  # fmt: skip


def txn_rows(report_type, currency="GBP"):
    headers, rows, notes = dom.read_file(TXN_REPORT, report_type, tz="Europe/London",
                                         currency=currency)
    return [dom.normalize(c, headers, report_type, currency) for _, c in rows], notes


@pytest.mark.req("REQ-186")
def test_transaction_report_orders_sum_split_lines_and_net_facilitator_tax():
    rows, notes = txn_rows("orders")
    assert [r["order_id"] for r in rows] == ["SYNTH-AMZ-T1", "SYNTH-AMZ-T2", "SYNTH-AMZ-T2"]
    t1, t2, t2c = rows
    assert t2c["line_id"] == "SKU-C" and t2c["date"] == t2["date"] == "2026-11-01"  # one date
    assert t1["line_id"] == "SKU-A" and t1["quantity"] == "2" and t1["date"] == "2026-11-01"
    assert t1["gross_ex_tax"] == "337.8100" and t1["tax"] == "67.5600"
    assert (t1["settlement_id"], t1["settlement_amount"]) == ("SYNTH-STL-T1", "342.6200")
    assert t2["gross_ex_tax"] == "239.0500" and t2["discount_ex_tax"] == "47.8100"
    assert t2["tax"] == "0.0000"  # 47.81 - 9.56 promo tax - 38.25 withheld (CALC-113)
    assert t1["fees_complete"] == "no" and t1["cogs"] is None
    assert any("4 order, 1 refund, 2 fee or adjustment, 1 transfer" in n for n in notes)
    assert any("1 split order lines" in n for n in notes)


@pytest.mark.req("REQ-186")
def test_transaction_report_refunds_fees_and_settlements():
    (r,), _ = txn_rows("refunds")
    assert r["refund_id"] == "AMZ-REFUND|SYNTH-AMZ-T1|SKU-A|2026-11-12"
    assert r["refund_ex_tax"] == "38.2500" and r["tax_reversal"] == "7.6500"
    assert r["returned_quantity"] == "1" and r["cogs_reversal"] is None
    assert r["return_condition"] == "PENDING"  # units came back, resalable unknown
    assert (r["settlement_id"], r["settlement_amount"]) == ("SYNTH-STL-T1", "-39.1200")

    fees, _ = txn_rows("fees")
    by_desc = {}
    for f in fees:
        by_desc.setdefault((f["order_id"], f["description"]), []).append(f["fee_amount"])
    assert by_desc[("SYNTH-AMZ-T1", "Selling fees")] == ["42.7500", "15.0000", "-6.6100"]
    assert by_desc[("SYNTH-AMZ-T1", "FBA fees")] == ["5.0000"]
    assert by_desc[("SYNTH-AMZ-T1", "Other transaction fees")] == ["-0.1700"]
    assert by_desc[("SYNTH-AMZ-T2", "Selling fees")] == ["20.0000"]  # SKU-C line has no fees
    ads = next(f for f in fees if f["description"] == "Cost of Advertising")
    assert ads["order_id"] is None and ads["line_id"] is None
    assert ads["fee_amount"] == "326.6600" and ads["category"] == "Advertising"
    assert (ads["settlement_id"], ads["settlement_amount"]) == ("SYNTH-STL-T1", "-326.6600")
    storage = next(f for f in fees if "Storage" in f["description"])
    assert storage["fee_amount"] == "402.0800" and storage["category"] == "Marketplace"
    line_fee = next(f for f in fees if f["order_id"] == "SYNTH-AMZ-T1")
    assert line_fee["settlement_id"] is None  # the order row's settlement_amount nets line fees
    linked = sum(Decimal(r["settlement_amount"]) for rows in (txn_rows("orders")[0],
                 txn_rows("refunds")[0], fees) for r in rows if r["settlement_id"])
    assert linked == Decimal("342.62") + Decimal("171.24") + Decimal("12") - Decimal("39.12") \
        - Decimal("326.66") - Decimal("402.08")  # every settled line once: reconciles to a deposit
    assert len({f["fee_id"] for f in fees}) == len(fees) == 8
    assert dom.reference("fees", ads) == ads["fee_id"]
    # store-level fees need no order; line fees still do (check_links)
    links = dom.Links({("SYNTH-AMZ-T1", "SKU-A"): {"date": "2026-11-01"}}, {}, {})
    bad = dom.check_links("fees", list(enumerate(fees, start=2)), links)
    assert set(bad) == {n for n, f in enumerate(fees, start=2) if f["order_id"] == "SYNTH-AMZ-T2"}
    _, numbered, _ = dom.read_file(TXN_REPORT, "fees", tz="Europe/London", currency="GBP")
    assert [n for n, _ in numbered] == list(range(2, 10))  # unique per batch (upload_record key)

    (s,), _ = txn_rows("settlements")
    assert (s["settlement_id"], s["date"]) == ("SYNTH-STL-T2", "2026-11-15")
    assert s["deposit"] == "4113.9700"  # the report's "-4,113.97" transfer, thousands separator


@pytest.mark.req("REQ-186")
def test_transaction_report_takes_its_currency_from_the_preamble():
    _, rows, _ = dom.read_file(TXN_REPORT, "orders", tz="Europe/London", currency="INR")
    with pytest.raises(dom.RowError) as exc:
        dom.normalize(rows[0][1], list(dom.COLUMNS["orders"]), "orders", "INR")
    assert exc.value.code == "IMPORT_CURRENCY"  # the report says GBP; an INR store refuses it
    with pytest.raises(dom.UploadError) as exc:
        dom.read_file(TXN_PREAMBLE + TXN_HEADER + "\n" + txn("Transfer", total="-1") + "\n",
                      "orders", tz="Europe/London")
    assert exc.value.code == "IMPORT_FORMAT"


@pytest.mark.req("REQ-186")
def test_transaction_report_zone_abbreviations_a_to_z_refunds_and_bad_numbers():
    # U2: Amazon prints BST / PDT / IST stamps outside winter; they land on the store day
    day = amazon_transaction._day
    assert day("1 Jun 2026 00:30:00 BST", "Europe/London") == "2026-06-01"
    assert day("31 May 2026 23:30:00 UTC", "Europe/London") == "2026-06-01"
    assert day("1 Jun 2026 23:30:00 PDT", "America/Los_Angeles") == "2026-06-01"
    assert day("1 Jun 2026 01:00:00 IST", "Asia/Kolkata") == "2026-06-01"
    assert day("not a stamp", "Europe/London") == "not a stamp"  # INVALID_DATE later
    report = TXN_PREAMBLE + "\n".join([
        TXN_HEADER,
        txn("Order", "SYNTH-AMZ-Z1", "SKU-A", qty="1", sales="120", total="120",
            when="1 Jun 2026 23:30:00 XYZ"),
        txn("A-to-z Guarantee Refund", "SYNTH-AMZ-Z1", "SKU-A", sales="-120", selling="10",
            total="-110", when="5 Jun 2026 10:00:00 BST"),
    ]) + "\n"  # fmt: skip
    _, rows, notes = dom.read_file(report, "orders", tz="Europe/London", currency="GBP")
    assert rows[0][1][2] == "2026-06-01"  # unknown zone: read as store time, named in the notes
    assert any("XYZ" in n and "Europe/London" in n for n in notes)
    # U9: an A-to-z Guarantee Refund is a refund of its order, not a store-level fee
    _, refunds, _ = dom.read_file(report, "refunds", tz="Europe/London", currency="GBP")
    assert [(c[1], c[3], c[4], c[6]) for _, c in refunds] == [
        ("SYNTH-AMZ-Z1", "2026-06-05", "120.0000", "0")
    ]
    _, fees, _ = dom.read_file(report, "fees", tz="Europe/London", currency="GBP")
    assert [(c[1], c[4]) for _, c in fees] == [("SYNTH-AMZ-Z1", "-10.0000")]  # fee reversed
    # U7: a locale or N/A number refuses the file naming the line; thousands separators are fine
    for bad in ("N/A", "1.234,56"):
        with pytest.raises(dom.UploadError) as exc:
            dom.read_file(
                TXN_PREAMBLE + TXN_HEADER + "\n"
                + txn("Order", "SYNTH-AMZ-Z1", "SKU-A", qty="1", sales=bad, total="1") + "\n",
                "orders", tz="Europe/London", currency="GBP",
            )  # fmt: skip
        assert exc.value.code == "IMPORT_FORMAT"
        assert "Line 6, product sales" in exc.value.message and bad in exc.value.message
    assert amazon_transaction._dec("1,199.00") == Decimal("1199.00")
    assert amazon_report._dec("1,199.00") == Decimal("1199.00")
    with pytest.raises(amazon_report.FileError):
        amazon_report.check_numbers(3, "N/A", "item-price")


@pytest.mark.req("REQ-186")
def test_transaction_report_derives_vat_from_the_entity_rate_when_the_report_has_none():
    """U1: a UK seller's report shows VAT-inclusive amounts and empty tax columns; with the
    entity's approved STD rate the tax is split out (CALC-113 VAT_SELLER), lines that report
    tax keep it, and without a rate the lines are named and left as they are."""
    report = TXN_PREAMBLE + "\n".join([
        TXN_HEADER,
        txn("Order", "SYNTH-AMZ-V1", "SKU-A", qty="1", sales="120", promo="-12", total="108"),
        txn("Order", "SYNTH-AMZ-V2", "SKU-A", qty="1", sales="120", tax="20", total="140"),
        txn("Refund", "SYNTH-AMZ-V1", "SKU-A", qty="1", sales="-60", total="-60",
            when="3 Nov 2026 10:00:00 UTC"),
    ]) + "\n"  # fmt: skip
    rate = Decimal("0.20")
    headers, rows, notes = dom.read_file(
        report, "orders", tz="Europe/London", currency="GBP", rate_on=lambda day: rate
    )
    v1, v2 = [dom.normalize(c, headers, "orders", "GBP") for _, c in rows]
    assert (v1["gross_ex_tax"], v1["discount_ex_tax"], v1["tax"]) == (
        "100.0000", "10.0000", "18.0000"
    )  # 108 incl. VAT = 90 net + 18 VAT
    assert (v2["gross_ex_tax"], v2["tax"]) == ("120.0000", "20.0000")  # reported tax kept
    assert any(n.startswith("1 lines carried no tax") and "STD" in n for n in notes)
    headers, rows, _ = dom.read_file(
        report, "refunds", tz="Europe/London", currency="GBP", rate_on=lambda day: rate
    )
    (r,) = [dom.normalize(c, headers, "refunds", "GBP") for _, c in rows]
    assert (r["refund_ex_tax"], r["tax_reversal"]) == ("50.0000", "10.0000")
    _, _, notes = dom.read_file(
        report, "orders", tz="Europe/London", currency="GBP", rate_on=lambda day: None
    )
    assert any("no approved STD VAT rate" in n for n in notes)
    headers, rows, notes = dom.read_file(report, "orders", tz="Europe/London", currency="GBP")
    assert not any("tax" in n.lower() and "STD" in n for n in notes)  # not a VAT entity
    assert dom.normalize(rows[0][1], headers, "orders", "GBP")["tax"] == "0.0000"
    # the All Orders report derives the same way
    header = ("amazon-order-id,purchase-date,item-status,sku,product-name,quantity,currency,"
              "item-price,item-tax,shipping-price,shipping-tax,gift-wrap-price,gift-wrap-tax,"
              "item-promotion-discount,ship-promotion-discount")
    line = ("SYNTH-AMZ-V3,2026-11-05T10:00:00+00:00,Shipped,SKU-A,Filter,1,GBP,120,,,,,,,")
    headers, rows, notes = dom.read_file(
        f"{header}\n{line}\n", "orders", tz="Europe/London", currency="GBP",
        rate_on=lambda day: rate,
    )  # fmt: skip
    v3 = dom.normalize(rows[0][1], headers, "orders", "GBP")
    assert (v3["gross_ex_tax"], v3["tax"]) == ("100.0000", "20.0000")
    assert any("derived" in n for n in notes)
