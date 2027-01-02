# ruff: noqa: E501, F811
"""CC-002 (owner decision 2026-12-28): B2B documents of a VAT_SELLER entity against PostgreSQL 16.
A GB entity invoices in its B2B store's currency (GBP) with one VAT rate per line from the
effective-dated tax.vat_rate master; CGST/SGST/IGST stay 0; the Indian GST path is untouched
(test_b2b_api.py). Synthetic data only (SYNTH Water UK, SYNTH Dealer Ltd, @example.test users).
Reuses the module fixture and helpers of test_b2b_api.py (pytest prepends this directory)."""

from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_b2b_api import DAY, call, code, env  # noqa: F401  (env: the module fixture)

pytestmark = pytest.mark.db
RATE_NOTE = "Synthetic UK standard rate - not accountant-confirmed"


@pytest.fixture(scope="module")
def uk(env):
    """A GB legal entity with a GBP B2B store (SQL), its VAT regime and invoice series (API) and
    one unregistered dealer customer (API). Returned ids are strings."""
    entity, store = uuid4(), uuid4()
    with env["engine"].begin() as conn:
        conn.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])}
        )
        conn.execute(
            text("INSERT INTO ws.legal_entity (id, workspace_id, name, country) VALUES (:id, :ws, 'SYNTH Water UK', 'GB')"),
            {"id": entity, "ws": env["workspace"]},
        )
        conn.execute(
            text("""INSERT INTO ws.store (id, workspace_id, name, channel, market, currency, timezone, legal_entity_id, tax_basis)
                    VALUES (:id, :ws, 'B2B UK (SYNTH)', 'b2b', 'GB', 'GBP', 'Europe/London', :e, 'exclusive')"""),
            {"id": store, "ws": env["workspace"], "e": entity},
        )
    settings = call(env, "maker", "GET", "/tax/masters", 200).json()["settings"]
    mine = next(s for s in settings if str(s["legal_entity_id"]) == str(entity))
    assert mine["tax_regime"] == "GST_SELLER"  # the default until the owner sets the regime
    call(
        env,
        "maker",
        "PUT",
        f"/tax/entity-settings/{entity}",
        200,
        json={"revision": mine["revision"], "tax_regime": "VAT_SELLER", "vat_number": "GB SYNTH 123"},
    )
    call(
        env,
        "maker",
        "POST",
        "/tax/doc-series",
        201,
        json={"legal_entity_id": str(entity), "fy": "2026-27", "doc_type": "invoice", "prefix": "SYN/26-27/", "numbering_mode": "external"},
    )
    call(
        env,
        "maker",
        "POST",
        "/tax/doc-series",
        201,
        json={"legal_entity_id": str(entity), "fy": "2026-27", "doc_type": "credit_note", "prefix": "SYNCN/", "numbering_mode": "internal"},
    )
    customer = call(
        env,
        "maker",
        "POST",
        "/b2b/customers",
        201,
        json={
            "legal_entity_id": str(entity),
            "customer_code": "UK-D-001",
            "legal_name": "SYNTH Dealer Ltd",
            "customer_type": "dealer",
            "gst_registration_type": "unregistered",
            "country": "GB",
            "currency": "GBP",
            "vat_number": "GB SYNTH 456",
            "credit_terms_days": 30,
        },
    ).json()["id"]
    return {"entity": str(entity), "store": str(store), "customer": str(customer)}


def vat_rate(env, uk, code_="STD", rate="0.2", **extra):
    body = {"legal_entity_id": uk["entity"], "code": code_, "rate": rate, "effective_from": "2026-04-01", "source_note": RATE_NOTE} | extra
    return call(env, "maker", "POST", "/tax/vat-rates", json=body)


@pytest.mark.req("REQ-113")
def test_vat_rate_master_maker_checker_and_regime(env, uk):
    r = vat_rate(env, uk)
    assert r.status_code == 201, r.text
    rate_id = r.json()["id"]
    listed = next(v for v in call(env, "maker", "GET", "/tax/masters", 200).json()["vat_rates"] if v["id"] == rate_id)
    assert listed["code"] == "STD" and listed["checker_id"] is None and listed["entity"] == "SYNTH Water UK"
    # the maker cannot approve their own rate; the checker can
    r = call(env, "maker", "POST", f"/tax/vat-rates/{rate_id}/approve", json={"revision": 1})
    assert r.status_code == 403 and code(r) == "MAKER_CHECKER_VIOLATION"
    call(env, "checker", "POST", f"/tax/vat-rates/{rate_id}/approve", 200, json={"revision": 1})
    r = call(env, "checker", "POST", f"/tax/vat-rates/{rate_id}/approve", json={"revision": 2})
    assert r.status_code == 409 and code(r) == "ALREADY_APPROVED"
    # the same start date for the same entity x code is refused; another code is fine
    r = vat_rate(env, uk, rate="0.05")
    assert r.status_code == 409 and code(r) == "VAT_RATE_OVERLAP"
    zero = vat_rate(env, uk, code_="ZERO", rate="0").json()["id"]
    # a LATER rate supersedes the open-ended one: it ends the day before (no dead end behind the
    # exclusion constraint); the new rate still needs its own checker
    r = vat_rate(env, uk, code_="ZERO", rate="0.01", effective_from="2030-01-01")
    assert r.status_code == 201 and r.json()["supersedes"] == zero, r.text
    rates = {v["id"]: v for v in call(env, "maker", "GET", "/tax/masters", 200).json()["vat_rates"]}
    assert rates[zero]["effective_to"] == "2029-12-31" and rates[r.json()["id"]]["effective_to"] is None
    r = vat_rate(env, uk, code_="ZERO", rate="0", effective_from="2031-01-01", effective_to="2030-01-01")
    assert r.status_code == 400 and code(r) == "VALIDATION_ERROR"
    # the regime is on the settings row and in the B2B lookups
    settings = call(env, "maker", "GET", "/tax/masters", 200).json()["settings"]
    mine = next(s for s in settings if str(s["legal_entity_id"]) == uk["entity"])
    assert mine["tax_regime"] == "VAT_SELLER" and mine["vat_number"] == "GB SYNTH 123"
    entities = call(env, "maker", "GET", "/b2b/lookups", 200).json()["entities"]
    assert next(e for e in entities if str(e["id"]) == uk["entity"])["tax_regime"] == "VAT_SELLER"
    assert all(e["tax_regime"] == "GST_SELLER" for e in entities if str(e["id"]) != uk["entity"])
    # compliance flags (IRN / e-way bill) never look at the VAT entity
    flags = call(env, "maker", "GET", "/tax/compliance-flags", 200).json()["items"]
    assert all(f["customer"] != "SYNTH Dealer Ltd" for f in flags)


def vat_invoice_body(env, uk, **extra):
    line = {"variant_id": env["variant"], "warehouse_id": env["warehouse"], "tax_code": "STD"}
    return {
        "customer_id": uk["customer"],
        "doc_date": DAY,
        "lines": [line | {"qty": "2", "list_price": "50"}],
    } | extra


def vat_draft(env, uk, expect=201, **extra):
    return call(env, "maker", "POST", "/b2b/invoices", expect, json=vat_invoice_body(env, uk, **extra))


def approve(env, inv, expect=200):
    return call(env, "checker", "POST", f"/b2b/invoices/{inv['id']}/approve", expect, json={"revision": inv["revision"]})


@pytest.mark.req("REQ-107")
@pytest.mark.req("REQ-180")
def test_vat_entity_invoice_draft_approve_post(env, uk):
    # a draft tolerates a tax code without an approved rate; approval does not (never a default rate)
    red = vat_draft(env, uk, lines=[vat_invoice_body(env, uk)["lines"][0] | {"tax_code": "RED"}]).json()
    d = call(env, "maker", "GET", f"/b2b/invoices/{red['id']}", 200).json()
    assert d["rate_missing"] is True and d["supply_type"] == "vat" and d["currency"] == "GBP"
    r = approve(env, red, None)
    assert r.status_code == 422 and code(r) == "VAT_RATE_MISSING", r.text
    # STD 0.20 (approved in the master test): 2 x 50.00 ex VAT -> 100.00 + 20.00 = 120.00 GBP
    inv = vat_draft(env, uk).json()
    a = approve(env, inv).json()
    posted = call(env, "checker", "POST", f"/b2b/invoices/{inv['id']}/post", 200, json={"revision": a["revision"], "doc_no": "SYN/26-27/01"}).json()
    assert posted["doc_no"] == "SYN/26-27/01"
    d = call(env, "maker", "GET", f"/b2b/invoices/{inv['id']}", 200).json()
    assert d["status"] == "posted" and d["currency"] == "GBP" and d["fx_rate"] == "1.0000"
    assert (d["taxable_total"], d["vat_total"], d["grand_total"]) == ("100.0000", "20.0000", "120.0000")
    assert d["cgst_total"] == d["sgst_total"] == d["igst_total"] == "0.0000"
    assert d["supplier_state_code"] is None and d["place_of_supply"] is None
    ln = d["lines"][0]
    assert ln["tax_code"] == "STD" and ln["hsn"] is None and ln["vat"] == "20.0000" and ln["vat_rate_id"]
    # the VAT entity refuses GST export modes and lines without a tax code
    r = vat_draft(env, uk, None, export_mode="export_lut")
    assert r.status_code == 400 and code(r) == "VALIDATION_ERROR"
    r = vat_draft(env, uk, None, lines=[{"variant_id": env["variant"], "warehouse_id": env["warehouse"], "hsn": "842121", "qty": "1", "list_price": "10"}])
    assert r.status_code == 422 and code(r) == "TAX_CODE_REQUIRED"
    # a GST entity refuses a tax code
    gst = {"customer_id": str(env["customers"]["C-001"]), "doc_date": DAY, "lines": [{"variant_id": env["variant"], "warehouse_id": env["warehouse"], "hsn": "842121", "tax_code": "STD", "qty": "1", "list_price": "10"}]}
    r = call(env, "maker", "POST", "/b2b/invoices", json=gst)
    assert r.status_code == 400 and code(r) == "VALIDATION_ERROR"


@pytest.mark.req("REQ-108")
def test_vat_credit_note_negates_vat_in_sales_fact(env, uk):
    inv = vat_draft(env, uk, lines=[vat_invoice_body(env, uk)["lines"][0] | {"qty": "4", "list_price": "25"}]).json()
    a = approve(env, inv).json()
    call(env, "checker", "POST", f"/b2b/invoices/{inv['id']}/post", 200, json={"revision": a["revision"], "doc_no": "SYN/26-27/02"})
    line = call(env, "maker", "GET", f"/b2b/invoices/{inv['id']}", 200).json()["lines"][0]
    # 1 of 4 units back: 25.00 taxable, 5.00 VAT, 30.00 GBP
    cn = call(env, "maker", "POST", "/b2b/credit-notes", 201, json={"invoice_id": inv["id"], "doc_date": DAY, "reason": "sales_return", "lines": [{"invoice_line_id": line["id"], "qty": "1"}]}).json()
    assert cn["grand_total"] == "30.0000"
    a = call(env, "checker", "POST", f"/b2b/credit-notes/{cn['id']}/approve", 200, json={"revision": cn["revision"]}).json()
    call(env, "checker", "POST", f"/b2b/credit-notes/{cn['id']}/post", 200, json={"revision": a["revision"]})
    listed = next(n for n in call(env, "maker", "GET", "/b2b/invoices", 200).json()["credit_notes"] if n["id"] == cn["id"])
    assert (listed["taxable_total"], listed["vat_total"], listed["cgst_total"], listed["currency"]) == ("25.0000", "5.0000", "0.0000", "GBP")
    # the bound trigger still holds on VAT documents
    r = call(env, "maker", "POST", "/b2b/credit-notes", json={"invoice_id": inv["id"], "doc_date": DAY, "reason": "sales_return", "lines": [{"invoice_line_id": line["id"], "qty": "4"}]})
    assert r.status_code == 422 and code(r) == "CN_EXCEEDS_INVOICE"
    with env["engine"].begin() as conn:
        conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])})
        rows = conn.execute(
            text("""SELECT doc_kind, taxable, vat, cgst + sgst + igst, region_key, currency
                    FROM b2b.v_posted_sales_fact WHERE doc_id IN (:i, :n) ORDER BY doc_kind, taxable DESC"""),
            {"i": inv["id"], "n": cn["id"]},
        ).all()
    assert [tuple(map(str, r)) for r in rows] == [
        ("credit_note", "-25.0000", "-5.0000", "0.0000", "GB", "GBP"),
        ("invoice", "100.0000", "20.0000", "0.0000", "GB", "GBP"),
    ]


@pytest.mark.req("REQ-106")
def test_vat_customer_without_gstin(env, uk):
    cust = next(c for c in call(env, "maker", "GET", "/b2b/customers", 200).json()["items"] if str(c["id"]) == uk["customer"])
    assert (cust["currency"], cust["vat_number"], cust["gstin"], cust["country"]) == ("GBP", "GB SYNTH 456", None, "GB")
    # the credit limit is kept in the customer's currency, and the number is editable
    r = call(env, "maker", "PATCH", f"/b2b/customers/{uk['customer']}", 200, json={"revision": cust["revision"], "credit_limit": "5000", "vat_number": "GB SYNTH 789"}).json()
    cust = next(c for c in call(env, "maker", "GET", "/b2b/customers", 200).json()["items"] if str(c["id"]) == uk["customer"])
    assert (cust["credit_limit"], cust["credit_limit_currency"], cust["vat_number"], cust["revision"]) == ("5000.0000", "GBP", "GB SYNTH 789", r["revision"])


WINDOW = {"period": "custom", "from": "2026-10-01", "to": "2026-10-31", "channel": "b2b"}


@pytest.mark.req("REQ-112")
def test_vat_invoice_in_gbp_profit_without_inr_round_trip(env, uk):
    # posted so far: 100.00 + 20.00 VAT, 100.00 + 20.00 VAT, credit note -25.00 / -5.00 (GBP)
    gbp = call(env, "maker", "GET", "/profit/summary", 200, params=WINDOW | {"entity": uk["entity"], "currency": "GBP"}).json()["metrics"]
    # Sales is tax-inclusive net of the credit note: 240.00 - 30.00; net sales excludes VAT: 200.00 - 25.00
    assert gbp["sales"] == {"amount": "210.0000", "currency": "GBP"}, gbp["sales"]
    assert gbp["net_sales"]["amount"] == "175.0000" and gbp["orders"] == 2
    assert "FX_MISSING" not in gbp["flags"]
    # the INR view converts through a manual GBP -> INR rate (lineage ids), or is unknown without
    # one (null money + FX_MISSING); the GBP figure is never shown as INR by name
    body = call(env, "maker", "GET", "/profit/summary", 200, params=WINDOW | {"entity": uk["entity"], "currency": "INR"}).json()
    inr = body["metrics"]
    if "FX_MISSING" in inr["flags"]:
        assert inr["sales"]["amount"] is None
    else:
        assert body["fx_rate_ids"] and inr["sales"]["currency"] == "INR"
        assert Decimal(inr["sales"]["amount"]) != Decimal("210")
    # sales performance keeps the GBP rows apart from INR rows
    perf = call(env, "maker", "GET", "/b2b/performance", 200, params={"from": "2026-10-01", "to": "2026-10-31", "group": "customer"}).json()
    mine = next(r for r in perf["items"] if str(r["key"]) == uk["customer"])
    assert mine["currency"] == "GBP" and mine["net_sales"] == "175.0000"


@pytest.mark.req("REQ-110")
def test_vat_receivable_receipt_in_gbp(env, uk):
    # the receipt takes the customer's currency; GBP is the entity's base, so no rate is needed
    r = call(env, "maker", "POST", "/b2b/receipts", 201, json={"customer_id": uk["customer"], "receipt_date": "2026-10-20", "mode": "bank_transfer", "amount_received": "120"}).json()
    assert r["unallocated"] == "0.0000" and len(r["allocations"]) == 1
    # an INR receipt against a GBP entity needs the rate to GBP
    r = call(env, "maker", "POST", "/b2b/receipts", json={"customer_id": uk["customer"], "receipt_date": "2026-10-20", "mode": "bank_transfer", "amount_received": "100", "currency": "INR"})
    assert r.status_code == 422 and code(r) == "FX_RATE_REQUIRED"
    # a zero rate is refused up front (never a 500 from the fx_rate > 0 CHECK)
    r = call(env, "maker", "POST", "/b2b/receipts", json={"customer_id": uk["customer"], "receipt_date": "2026-10-20", "mode": "bank_transfer", "amount_received": "100", "currency": "INR", "fx_rate": "0"})
    assert r.status_code == 400 and code(r) == "VALIDATION_ERROR", r.text
    # s.194Q TDS is Indian law: a VAT entity's receipt or certificate never enters the INR TDS pool
    r = call(env, "maker", "POST", "/b2b/receipts", json={"customer_id": uk["customer"], "receipt_date": "2026-10-20", "mode": "bank_transfer", "amount_received": "10", "tds_withheld": "1"})
    assert r.status_code == 400 and code(r) == "VALIDATION_ERROR", r.text
    r = call(env, "maker", "POST", "/b2b/tds-certificates", json={"customer_id": uk["customer"], "fy": "2026-27", "quarter": 3, "certificate_no": "SYNTHUK1", "certificate_date": "2027-01-15", "amount": "1"})
    assert r.status_code == 400 and code(r) == "VALIDATION_ERROR", r.text
    out = call(env, "maker", "GET", "/b2b/receivables", 200, params={"as_of": "2026-10-25"}).json()
    rows = [i for i in out["invoices"] if str(i["customer_id"]) == uk["customer"]]
    assert rows and all(i["base_currency"] == "GBP" and i["expected_tds"] == "0.0000" for i in rows)
    open_ = next(i for i in rows if i["doc_no"] == "SYN/26-27/02")
    assert (open_["outstanding"], open_["outstanding_base"], open_["currency"]) == ("90.0000", "90.0000", "GBP")
    cust = next(c for c in out["customers"] if str(c["customer_id"]) == uk["customer"])
    assert cust["base_currency"] == "GBP" and cust["outstanding"] == "90.0000"
    assert out["by_currency"]["GBP"]["outstanding"] == "90.0000" and out["base_currency"] == "INR"
    assert "GBP" not in (out["outstanding"], out["ecl"])  # INR totals never absorb GBP


SHEET_HEADER = "Dealer Name,Invioce Number,Date,Month,SKU,Category,Selling Price,Quantity,Total,Currency,Month\n"


def sheet_import(env, uk, mode, content, expect=200, **extra):
    body = {"mode": mode, "file_name": "dealers.csv", "content": content, "legal_entity_id": uk["entity"],
            "warehouse_code": "WH-IN-FACTORY", "tax_code": "STD"} | extra
    return call(env, "maker", "POST", "/b2b/import", expect, json=body)


@pytest.mark.req("REQ-109")
@pytest.mark.req("REQ-182")
def test_dealer_sheet_imports_drafts_for_gb_entity(env, uk):
    sheet = SHEET_HEADER + (
        "SYNTH Dealer Ltd,SYN/2026-27/11,7/10/2026,26-Oct,SKU-GF-17L,Filter,50,2,100,GBP,Oct'26\n"
        "SYNTH Dealer Ltd,,,26-Oct,SKU-GF-17L,Filter,50,1,50,GBP,Oct'26\n"
        "SYNTH Dealer Ltd,,,26-Oct,Shipping Charges,,,,12.5,GBP,Oct'26\n"
        "SYNTH Dealer Ltd,SYN/2026-27/12,22-10-2026,26-Oct,SKU-GF-17L,Filter,50,4,200,GBP,Oct'26\n"
    )
    r = sheet_import(env, uk, "validate_only", sheet, 422, legal_entity_id=None)
    assert code(r) == "IMPORT_DEFAULTS_REQUIRED"
    out = sheet_import(env, uk, "validate_only", sheet).json()
    assert out["errors"] == [] and out["duplicates"] == [] and out["documents"] == 2 and out["rows"] == 4
    bad = sheet_import(env, uk, "validate_only", SHEET_HEADER + "Nobody Ltd,SYN/2026-27/13,7/10/2026,26-Oct,SKU-GF-17L,Filter,50,2,90,EUR,Oct'26\n").json()
    assert {e["code"] for e in bad["errors"]} == {"UNKNOWN_CUSTOMER", "IMPORT_CURRENCY", "TOTAL_MISMATCH"}
    done = sheet_import(env, uk, "commit", sheet).json()
    assert done["documents"] == 2 and done["already_committed"] is False
    assert sheet_import(env, uk, "commit", sheet).json()["already_committed"] is True
    items = call(env, "maker", "GET", "/b2b/invoices", 200, params={"status": "draft"}).json()["items"]
    mine = [i for i in items if i["external_ref"] in ("SYN/2026-27/11", "SYN/2026-27/12")]
    assert len(mine) == 2 and {i["supply_type"] for i in mine} == {"vat"} and {i["currency"] for i in mine} == {"GBP"}
    first = next(i for i in mine if i["external_ref"] == "SYN/2026-27/11")
    detail = call(env, "maker", "GET", f"/b2b/invoices/{first['id']}", 200).json()
    assert len(detail["lines"]) == 2 and all(ln["tax_code"] == "STD" and ln["hsn"] is None for ln in detail["lines"])
    assert Decimal(detail["freight_taxable"]) == Decimal("12.5") and detail["doc_date"] == "2026-10-07"
    # STD 0.20 approved in the master test: taxable 150 + freight 12.5 = 162.5; VAT 32.5; grand 195
    # (sheet prices ex-VAT: UNVERIFIED, CA)
    assert detail["rate_missing"] is False
    assert Decimal(detail["taxable_total"]) == Decimal("162.5") and Decimal(detail["vat_total"]) == Decimal("32.5")
    assert Decimal(detail["grand_total"]) == Decimal("195")
    # the same number again is a duplicate (CALC-100), never a second sale
    dup = sheet_import(env, uk, "validate_only", SHEET_HEADER + "SYNTH Dealer Ltd,SYN/2026-27/11,7/10/2026,26-Oct,SKU-GF-17L,Filter,50,2,100,GBP,Oct'26\n").json()
    assert dup["duplicates"] and dup["duplicates"][0]["external_ref"] == "SYN/2026-27/11"


@pytest.mark.req("REQ-109")
def test_import_template_vat_lines(env, uk):
    header = "invoice_key,customer_code,doc_date,place_of_supply,external_ref_type,external_ref,sku,hsn,qty,list_price,disc_pct,warehouse_code,foc,invoice_discount,freight_charged,tax_code\n"
    content = header + "T1,UK-D-001,2026-10-09,,,,SKU-GF-17L,,3,50,0,WH-IN-FACTORY,false,0,0,STD\n"
    out = call(env, "maker", "POST", "/b2b/import", 200, json={"mode": "validate_only", "file_name": "t.csv", "content": content, "legal_entity_id": uk["entity"]}).json()
    assert out["errors"] == [] and out["documents"] == 1
    # without the entity the customer code is still found (all entities), hsn blank is fine with a tax code
    out = call(env, "maker", "POST", "/b2b/import", 200, json={"mode": "validate_only", "file_name": "t.csv", "content": content}).json()
    assert out["errors"] == []
    # a GST customer with a tax code (and no HSN) is a row error at validation, so commit never fails on it
    gst = header + "T2,C-001,2026-10-09,33,,,SKU-GF-17L,,3,50,0,WH-IN-FACTORY,false,0,0,STD\n"
    out = call(env, "maker", "POST", "/b2b/import", 200, json={"mode": "validate_only", "file_name": "g.csv", "content": gst}).json()
    assert {e["code"] for e in out["errors"]} == {"TAX_CODE_NOT_ALLOWED", "INVALID_HSN"}
    assert code(call(env, "maker", "POST", "/b2b/import", 422, json={"mode": "commit", "file_name": "g.csv", "content": gst})) == "IMPORT_HAS_ERRORS"


@pytest.mark.req("REQ-107")
def test_other_regimes_are_refused_by_b2b(env, uk):
    """The b2b context knows GST_SELLER and VAT_SELLER; the other canonical regimes are refused with one
    code instead of half-following two predicates (INR invoices, store-currency receivables)."""
    entity, store = uuid4(), uuid4()
    with env["engine"].begin() as conn:
        conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])})
        conn.execute(
            text("INSERT INTO ws.legal_entity (id, workspace_id, name, country) VALUES (:id, :ws, 'SYNTH Water JP', 'JP')"),
            {"id": entity, "ws": env["workspace"]},
        )
        conn.execute(
            text("""INSERT INTO ws.store (id, workspace_id, name, channel, market, currency, timezone, legal_entity_id, tax_basis)
                    VALUES (:id, :ws, 'B2B JP (SYNTH)', 'b2b', 'JP', 'JPY', 'Asia/Tokyo', :e, 'exclusive')"""),
            {"id": store, "ws": env["workspace"], "e": entity},
        )
    settings = call(env, "maker", "GET", "/tax/masters", 200).json()["settings"]
    mine = next(s for s in settings if str(s["legal_entity_id"]) == str(entity))
    call(env, "maker", "PUT", f"/tax/entity-settings/{entity}", 200, json={"revision": mine["revision"], "tax_regime": "CONSUMPTION_TAX"})
    cust = call(env, "maker", "POST", "/b2b/customers", 201, json={"legal_entity_id": str(entity), "customer_code": "JP-D-001", "legal_name": "SYNTH Dealer KK",
        "customer_type": "dealer", "gst_registration_type": "unregistered", "country": "JP", "currency": "JPY"}).json()["id"]
    r = call(env, "maker", "POST", "/b2b/invoices", json={"customer_id": str(cust), "doc_date": DAY,
        "lines": [{"variant_id": env["variant"], "warehouse_id": env["warehouse"], "tax_code": "STD", "qty": "1", "list_price": "10"}]})
    assert r.status_code == 422 and code(r) == "REGIME_MISMATCH", r.text
    r = call(env, "maker", "POST", "/b2b/receipts", json={"customer_id": str(cust), "receipt_date": "2026-10-20", "mode": "cash", "amount_received": "10"})
    assert r.status_code == 422 and code(r) == "REGIME_MISMATCH", r.text
    assert call(env, "maker", "GET", "/b2b/receivables", 200, params={"as_of": "2026-10-25"}).json()["invoices"]


@pytest.mark.req("REQ-108")
def test_partial_credit_notes_never_credit_more_tax_than_the_invoice_line(env, uk):
    # 0.57 @ 20 % -> VAT 0.114 -> 0.11 at posting. Two notes of 0.28 and 0.29 would round to 0.06 + 0.06:
    # the first takes 0.06, the one that completes the line takes exactly the 0.05 left.
    inv = vat_draft(env, uk, lines=[vat_invoice_body(env, uk)["lines"][0] | {"qty": "1", "list_price": "0.57"}]).json()
    a = approve(env, inv).json()
    call(env, "checker", "POST", f"/b2b/invoices/{inv['id']}/post", 200, json={"revision": a["revision"], "doc_no": "SYN/26-27/03"})
    d = call(env, "maker", "GET", f"/b2b/invoices/{inv['id']}", 200).json()
    assert (d["vat_total"], d["grand_total"]) == ("0.1100", "0.6800")
    line = d["lines"][0]
    notes = []
    for taxable in ("0.28", "0.29"):
        cn = call(env, "maker", "POST", "/b2b/credit-notes", 201, json={"invoice_id": inv["id"], "doc_date": DAY, "reason": "price_adjustment",
            "lines": [{"invoice_line_id": line["id"], "taxable": taxable}]}).json()
        ap = call(env, "checker", "POST", f"/b2b/credit-notes/{cn['id']}/approve", 200, json={"revision": cn["revision"]}).json()
        call(env, "checker", "POST", f"/b2b/credit-notes/{cn['id']}/post", 200, json={"revision": ap["revision"]})
        notes.append(cn["grand_total"])
    assert notes == ["0.3400", "0.3400"]  # 0.28 + 0.06 and 0.29 + 0.05: together exactly the invoice
    listed = {n["id"]: n for n in call(env, "maker", "GET", "/b2b/invoices", 200).json()["credit_notes"]}
    assert sum(Decimal(n["vat_total"]) for n in listed.values() if n["linked_invoice_id"] == inv["id"]) == Decimal("0.11")
    out = call(env, "maker", "GET", "/b2b/receivables", 200, params={"as_of": "2026-10-25"}).json()
    row = next((i for i in out["invoices"] if i["id"] == inv["id"]), None)
    assert row is None or row["outstanding"] == "0.0000"  # never -0.01


@pytest.mark.req("REQ-109")
def test_import_validation_matches_commit(env, uk):
    """Every rule create_draft applies is a row error at validate_only: an explicit price, one date and
    reference per invoice, tax codes only on VAT entities (and required there), at most 200 lines."""
    header = "invoice_key,customer_code,doc_date,place_of_supply,external_ref_type,external_ref,sku,hsn,qty,list_price,disc_pct,warehouse_code,foc,invoice_discount,freight_charged,tax_code\n"
    rows = [
        "T1,UK-D-001,2026-10-09,,,,SKU-GF-17L,,3,,0,WH-IN-FACTORY,false,0,0,STD",  # 2: blank price
        "T2,UK-D-001,2026-10-09,,,,SKU-GF-17L,,1,50,0,WH-IN-FACTORY,false,0,0,STD",
        "T2,UK-D-001,2026-10-10,,,,SKU-GF-17L,,1,50,0,WH-IN-FACTORY,false,0,0,STD",  # 4: second date
        "T3,C-001,2026-10-09,,,,SKU-GF-17L,842121,1,50,0,WH-IN-FACTORY,false,0,0,STD",  # 5: GST + tax code
        "T4,UK-D-001,2026-10-09,,,,SKU-GF-17L,,1,50,0,WH-IN-FACTORY,false,0,0,",  # 6: VAT without tax code
    ] + ["T5,UK-D-001,2026-10-09,,,,SKU-GF-17L,,1,50,0,WH-IN-FACTORY,false,0,0,STD"] * 201  # 7..207
    out = call(env, "maker", "POST", "/b2b/import", 200, json={"mode": "validate_only", "file_name": "t.csv", "content": header + "\n".join(rows) + "\n"}).json()
    assert {(e["row"], e["field"], e["code"]) for e in out["errors"]} == {
        (2, "list_price", "REQUIRED"),
        (4, "doc_date", "MIXED_INVOICE"),
        (5, "tax_code", "TAX_CODE_NOT_ALLOWED"),
        (6, "tax_code", "TAX_CODE_REQUIRED"),
        (207, "invoice_key", "TOO_MANY_LINES"),
    }, out["errors"]
    assert out["documents"] == 5


@pytest.mark.req("REQ-112")
def test_cost_batch_in_another_currency_is_converted_not_ignored(env, uk):
    """CALC-096 / CALC-026: the GBP entity's invoices cost at the variant's INR batch converted
    at the manual INR -> GBP rate (lineage); before, a batch in another currency than the
    document's base left COGS null (COGS_MISSING)."""
    with env["engine"].begin() as c:
        c.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])})
        c.execute(
            text("""INSERT INTO cost.cost_batch(workspace_id, variant_id, method, receipt_date, unit_cost, currency)
                    VALUES (:ws, :v, 'period', '2026-09-01', 1000, 'INR')"""),
            {"ws": env["workspace"], "v": env["variant"]},
        )
        c.execute(
            text("""INSERT INTO ws.currency_rate(workspace_id, base, quote, rate_date, rate, source)
                    VALUES (:ws, 'INR', 'GBP', '2026-10-01', 0.01, 'manual') ON CONFLICT DO NOTHING"""),
            {"ws": env["workspace"]},
        )
    gbp = call(env, "maker", "GET", "/profit/summary", 200, params=WINDOW | {"entity": uk["entity"], "currency": "GBP"}).json()
    m = gbp["metrics"]
    assert "COGS_MISSING" not in m["flags"] and m["cogs"] is not None, m["flags"]
    # 4 units invoiced minus 1 unit credited back sellable... at 1000 INR x 0.01 = 10.00 GBP a unit
    assert Decimal(m["cogs"]["amount"]) > 0 and m["cogs"]["currency"] == "GBP"
    assert gbp["fx_rate_ids"]
