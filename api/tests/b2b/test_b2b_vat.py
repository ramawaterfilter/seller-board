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
    # overlapping dates for the same entity x code are refused; another code is fine
    r = vat_rate(env, uk, rate="0.05", effective_from="2026-06-01")
    assert r.status_code == 409 and code(r) == "VAT_RATE_OVERLAP"
    assert vat_rate(env, uk, code_="ZERO", rate="0").status_code == 201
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
    out = call(env, "maker", "GET", "/b2b/receivables", 200, params={"as_of": "2026-10-25"}).json()
    rows = [i for i in out["invoices"] if str(i["customer_id"]) == uk["customer"]]
    assert rows and all(i["base_currency"] == "GBP" and i["expected_tds"] == "0.0000" for i in rows)
    open_ = next(i for i in rows if i["doc_no"] == "SYN/26-27/02")
    assert (open_["outstanding"], open_["outstanding_base"], open_["currency"]) == ("90.0000", "90.0000", "GBP")
    cust = next(c for c in out["customers"] if str(c["customer_id"]) == uk["customer"])
    assert cust["base_currency"] == "GBP" and cust["outstanding"] == "90.0000"
    assert out["by_currency"]["GBP"]["outstanding"] == "90.0000" and out["base_currency"] == "INR"
    assert "GBP" not in (out["outstanding"], out["ecl"])  # INR totals never absorb GBP
