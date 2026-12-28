# ruff: noqa: E501
"""B2B invoice drafts, reads and the duplicate check (WP-31; F-M02, CALC-093/094/100).
Drafts keep exact amounts and may lack a rate (shown as missing); approval resolves rates,
quantises the legal amounts and checks duplicates (workflow.py). SQL in repo/invoices.py."""

from datetime import timedelta
from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from app.b2b.domain.documents import LineIn, compute, normalise_ref, window_match
from app.b2b.repo import customers
from app.b2b.repo import invoices as repo
from app.b2b.repo.invoices import totals_params, write_lines
from app.b2b.service import masters
from app.b2b.service.common import dec, guarded, line_rates, load, unique_violation
from app.errors import AppError
from app.tax.domain.gst import VAT, supply_type
from app.tax.service import masters as tax

ZERO = Decimal(0)
SEZ = {"sez_lut", "sez_igst"}
EXPORT = {"export_lut", "export_igst"}


def _customer(conn, workspace, customer_id) -> dict:
    row = customers.get(conn, workspace, customer_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Customer was not found.")
    if row["status"] != "active":
        raise AppError(422, "CUSTOMER_INACTIVE", "This customer is on hold or archived.")
    return dict(row)


def _context(conn, workspace, customer: dict, body: dict) -> dict:
    """Seller store, supplier state, place of supply and supply type for a document. A VAT_SELLER
    entity (CC-002) invoices in its B2B store's currency with one VAT bucket and no GST fields."""
    entity = customer["legal_entity_id"]
    store = repo.b2b_store(conn, workspace, entity)
    if store is None:
        raise AppError(
            422, "B2B_STORE_MISSING", "Add a B2B store for this entity in Account settings first."
        )
    export_mode = body.get("export_mode")
    if export_mode not in (None, *SEZ, *EXPORT):
        raise AppError(400, "VALIDATION_ERROR", "Unknown supply type.")
    if tax.entity_regime(conn, entity) == "VAT_SELLER":
        if export_mode is not None:
            raise AppError(400, "VALIDATION_ERROR", "A VAT entity has no GST export or SEZ mode.")
        return {
            "legal_entity_id": entity,
            "store_id": store["id"],
            "supplier_state_code": None,
            "place_of_supply": None,
            "supply_type": VAT,
            "doc_type": "invoice",
            "currency": store["currency"],
            "fx_rate": Decimal(1),
            "lut_mode": False,
        }
    state = repo.supplier_state(conn, entity)
    if state is None:
        raise AppError(
            422, "SUPPLIER_STATE_MISSING", "Set the entity's GST state in Tax masters first."
        )
    if export_mode in EXPORT:  # CALC-099: foreign currency at the document rate, no place of supply
        currency = body.get("currency") or customer["currency"]
        rate = (
            dec(body["fx_rate"])
            if body.get("fx_rate")
            else (Decimal(1) if currency == "INR" else None)
        )
        if rate is None or rate <= 0:
            raise AppError(422, "FX_RATE_REQUIRED", "Enter the rate to INR on the invoice date.")
        pos, doc_type = None, "export_invoice"
    else:
        currency, rate, doc_type = "INR", Decimal(1), "invoice"
        pos = (
            body.get("place_of_supply")
            or customer["place_of_supply_default"]
            or customer["state_code"]
        )
        if pos is None:
            raise AppError(422, "PLACE_OF_SUPPLY_REQUIRED", "Choose the place of supply.")
    supply = supply_type(state, pos, export_mode)
    return {
        "legal_entity_id": entity,
        "store_id": store["id"],
        "supplier_state_code": state,
        "place_of_supply": pos,
        "supply_type": supply,
        "doc_type": doc_type,
        "currency": currency,
        "fx_rate": rate,
        "lut_mode": supply in ("sez_lut", "export_lut"),
    }


def _lines(conn, workspace, raw: list[dict], supply: str) -> list[dict]:
    if not raw:
        raise AppError(422, "LINES_REQUIRED", "Add at least one line.")
    if len(raw) > 200:
        raise AppError(400, "VALIDATION_ERROR", "At most 200 lines per document.")
    known = repo.known_variants_and_warehouses(conn, workspace)
    variants, warehouses = set(known[0] or []), set(known[1] or [])
    for ln in raw:
        if str(ln["variant_id"]) not in variants or str(ln["warehouse_id"]) not in warehouses:
            raise AppError(400, "VALIDATION_ERROR", "Unknown product or warehouse on a line.")
        if supply == VAT:  # CC-002: the tax code keys the rate; HSN is not recorded
            if not ln.get("tax_code"):
                raise AppError(422, "TAX_CODE_REQUIRED", "Every line of a VAT invoice needs a tax code.")
            ln["hsn"] = None
        elif ln.get("tax_code"):
            raise AppError(400, "VALIDATION_ERROR", "Tax codes apply only to VAT entities; use HSN.")
        elif not ln.get("hsn"):
            raise AppError(400, "VALIDATION_ERROR", "Every line of a GST invoice needs an HSN.")
    return raw


def _fill_prices(conn, workspace, customer: dict, ctx: dict, doc_date, lines: list[dict]):
    """F-M01: a line without a list price takes the customer's price-list tier for its product
    and quantity on the document date (explicit prices win). Returns the price list used and the
    numbers (1-based) of lines whose discount is above that tier's max_disc_pct."""
    used, over = None, []
    for n, ln in enumerate(lines, start=1):
        empty = ln.get("list_price") in (None, "")
        hit = masters.quote(
            conn, workspace, customer, ln["variant_id"], dec(ln["qty"]), doc_date, ctx["currency"]
        )
        if empty and hit is None:
            raise AppError(
                422,
                "LIST_PRICE_REQUIRED",
                "No price-list price applies to a line on this date; enter the list price.",
            )
        if empty:
            ln["list_price"], used = hit["list_price"], hit["price_list_id"]
        if (
            hit is not None
            and hit["max_disc_pct"] is not None
            and dec(ln.get("disc_pct") or 0) > hit["max_disc_pct"]
        ):
            over.append(n)
    return used, over


def _discount_reason(body: dict, over: list[int]) -> str | None:
    """Owner decision 2026-12-17: a discount above the list maximum is accepted only with a typed
    reason (one per document); the checker sees it at approval. No excess -> no reason stored."""
    if not over:
        return None
    reason = (body.get("discount_reason") or "").strip()
    if len(reason) < 3:
        raise AppError(
            422,
            "DISCOUNT_REASON_REQUIRED",
            "A line discount is above the price list's maximum; enter the reason for it.",
            {"lines": over},
        )
    return reason


def _totals(conn, workspace, doc_date, lines: list[dict], body: dict, supply: str, required: bool, entity=None):
    rates, pcts = line_rates(conn, workspace, lines, doc_date, required, supply, entity)
    ins = [
        LineIn(
            dec(ln["qty"]),
            dec(ln["list_price"]),
            dec(ln.get("disc_pct") or 0),
            pct if pct is not None else ZERO,
            bool(ln.get("foc")),
        )
        for ln, pct in zip(lines, pcts, strict=True)
    ]
    try:
        totals = compute(
            ins,
            dec(body.get("invoice_discount") or 0),
            dec(body.get("freight_charged") or 0),
            supply,
            posting=required,
        )
    except ValueError as exc:
        raise AppError(422, "DISCOUNT_EXCEEDS_VALUE", str(exc)) from exc
    return rates, ins, totals


def create_draft(conn, workspace, user_id, body: dict, source: str = "manual", batch=None) -> dict:
    customer = _customer(conn, workspace, body["customer_id"])
    ctx = _context(conn, workspace, customer, body)
    lines = _lines(conn, workspace, body["lines"], ctx["supply_type"])
    price_list, over = _fill_prices(conn, workspace, customer, ctx, body["doc_date"], lines)
    reason = _discount_reason(body, over)
    rates, ins, totals = _totals(
        conn, workspace, body["doc_date"], lines, body, ctx["supply_type"], False, ctx["legal_entity_id"]
    )
    ref = normalise_ref(body.get("external_ref"))
    params = {
        "ws": workspace,
        "cust": customer["id"],
        "u": user_id,
        "d": body["doc_date"],
        "terms": customer["credit_terms_days"],
        "due": body["doc_date"] + timedelta(days=customer["credit_terms_days"]),
        "disc": dec(body.get("invoice_discount") or 0),
        "fc_in": dec(body.get("freight_charged") or 0),
        "fb": dec(body.get("freight_borne") or 0),
        "ic": customer["counterparty_legal_entity_id"],
        "is_ic": customer["counterparty_legal_entity_id"] is not None,
        "rt": body.get("external_ref_type") if ref else None,
        "ref": ref,
        "src": source,
        "batch": batch,
        "sp": customer["salesperson_id"],
        "ter": customer["territory_id"],
        "notes": body.get("notes"),
        "pl": price_list,
        "dr": reason,
        **ctx,
        **totals_params(totals),
    }
    try:
        with conn.begin_nested():
            invoice_id = repo.insert(conn, params)
            repo.set_totals(conn, invoice_id, totals)
            write_lines(conn, workspace, invoice_id, lines, rates, ins, totals, ctx["currency"])
    except IntegrityError as exc:
        if unique_violation(exc):
            raise AppError(
                409, "B2B_DUPLICATE_REF", f"Another live invoice already uses reference {ref}."
            ) from exc
        raise
    return {"id": invoice_id, "revision": 1, "discount_reason": reason}


def update_draft(conn, workspace, user_id, invoice_id, body: dict) -> dict:
    inv = load(conn, workspace, "invoice", invoice_id, body["revision"])
    if inv["status"] != "draft":
        raise AppError(409, "B2B_DOC_IMMUTABLE", "Only drafts can be edited; reopen it first.")
    customer = _customer(conn, workspace, body["customer_id"])
    ctx = _context(conn, workspace, customer, body)
    lines = _lines(conn, workspace, body["lines"], ctx["supply_type"])
    price_list, over = _fill_prices(conn, workspace, customer, ctx, body["doc_date"], lines)
    reason = _discount_reason(body, over)
    rates, ins, totals = _totals(
        conn, workspace, body["doc_date"], lines, body, ctx["supply_type"], False, ctx["legal_entity_id"]
    )
    ref = normalise_ref(body.get("external_ref"))
    try:
        with guarded(conn):
            write_lines(conn, workspace, invoice_id, lines, rates, ins, totals, ctx["currency"])
            repo.update_draft(
                conn,
                {
                    "id": invoice_id,
                    "ws": workspace,
                    "cust": customer["id"],
                    "d": body["doc_date"],
                    "terms": customer["credit_terms_days"],
                    "due": body["doc_date"] + timedelta(days=customer["credit_terms_days"]),
                    "disc": dec(body.get("invoice_discount") or 0),
                    "fc_in": dec(body.get("freight_charged") or 0),
                    "fb": dec(body.get("freight_borne") or 0),
                    "ic": customer["counterparty_legal_entity_id"],
                    "is_ic": customer["counterparty_legal_entity_id"] is not None,
                    "rt": body.get("external_ref_type") if ref else None,
                    "ref": ref,
                    "sp": customer["salesperson_id"],
                    "ter": customer["territory_id"],
                    "notes": body.get("notes"),
                    "pl": price_list,
                    "dr": reason,
                    **ctx,
                    **totals_params(totals),
                },
            )
    except IntegrityError as exc:
        if unique_violation(exc):
            raise AppError(
                409, "B2B_DUPLICATE_REF", f"Another live invoice uses reference {ref}."
            ) from exc
        raise
    return {"id": invoice_id, "revision": inv["revision"] + 1, "discount_reason": reason}


def delete_draft(conn, workspace, invoice_id, revision: int) -> None:
    inv = load(conn, workspace, "invoice", invoice_id, revision)
    if inv["status"] != "draft":
        raise AppError(409, "B2B_DOC_IMMUTABLE", "Only drafts can be deleted.")
    repo.soft_delete(conn, workspace, invoice_id)


def check_duplicates(conn, workspace, inv: dict) -> str:
    """CALC-100 at approval and posting: exact reference -> blocked; amount within 1.00 and
    date within 3 days -> warning (the maker acknowledges). Checks are recorded."""
    rows = repo.dedup_candidates(
        conn,
        workspace,
        inv["legal_entity_id"],
        inv["external_ref"] or "",
        inv["doc_date"] - timedelta(days=4),
        inv["doc_date"] + timedelta(days=4),
    )
    status = "clear"
    for r in rows:
        exact = (
            inv["external_ref"] and normalise_ref(r["external_reference"]) == inv["external_ref"]
        )
        near = r["order_total"] is not None and window_match(
            inv["grand_total"], inv["doc_date"], r["order_total"], r["day"]
        )
        if not (exact or near):
            continue
        outcome = "blocked" if exact else "warning"
        repo.record_dedup(
            conn,
            workspace,
            inv["id"],
            r["src"],
            r["id"],
            "external_ref_exact" if exact else "amount_date_window",
            outcome,
        )
        status = "blocked" if exact or status == "blocked" else "warning"
    return status


def list_invoices(conn, workspace, status: str = "") -> list[dict]:
    return repo.list_invoices(conn, workspace, status)


def detail(conn, workspace, invoice_id) -> dict:
    head = repo.head(conn, workspace, invoice_id)
    if head is None:
        raise AppError(404, "NOT_FOUND", "Invoice was not found.")
    lines, notes, checks = repo.detail_parts(conn, invoice_id)
    return dict(head) | {
        "lines": lines,
        "credit_notes": notes,
        "dedup_checks": checks,
        "rate_missing": any(
            ln["hsn_rate_id"] is None and ln["vat_rate_id"] is None for ln in lines
        ),
    }
