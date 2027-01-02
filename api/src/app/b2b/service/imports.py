# ruff: noqa: E501
"""B2B invoice import (WP-31; F-M04, REQ-109): validate_only returns row errors and duplicates
and writes nothing; commit re-runs the same validation and writes DRAFTS only (never approves
or posts), idempotent by file SHA-256. Uploads are untrusted data: size, row and field limits,
no formulas, every value parsed against a whitelist. SQL in repo/imports.py."""

import csv
import hashlib
import io
from collections import OrderedDict
from datetime import date
from decimal import Decimal, InvalidOperation

from app.b2b.domain import dealer_sheet
from app.b2b.domain.documents import normalise_ref
from app.b2b.repo import customers as customer_repo
from app.b2b.repo import imports as repo
from app.b2b.repo import invoices as invoice_repo
from app.b2b.service.common import b2b_regime
from app.b2b.service.invoices import create_draft
from app.errors import AppError

MAX_BYTES = 1_000_000
MAX_ROWS = 2000
COLUMNS = (
    "invoice_key",
    "customer_code",
    "doc_date",
    "place_of_supply",
    "external_ref_type",
    "external_ref",
    "sku",
    "hsn",
    "qty",
    "list_price",
    "disc_pct",
    "warehouse_code",
    "foc",
    "invoice_discount",
    "freight_charged",
)
OPTIONAL = ("tax_code",)  # CC-002: VAT entities key the rate by tax code; hsn may then be blank
REF_TYPES = {
    "customer_po",
    "shopify_draft_order",
    "amazon_business_order",
    "legacy_invoice",
    "other",
}
TEMPLATE = (
    ",".join(COLUMNS)
    + "\nINV-1,C-001,2026-10-05,33,customer_po,PO-77,SKU-GF-17L,842121,10,4200,0.05,WH-IN-FACTORY,false,0,500\n"
)


def _num(value: str, field: str, errors: list, row: int, lo=Decimal(0), hi=None) -> Decimal | None:
    try:
        out = Decimal(value or "0")
    except InvalidOperation:
        out = None
    if out is None or not out.is_finite() or out < lo or (hi is not None and out > hi):
        errors.append(
            {
                "row": row,
                "field": field,
                "code": "INVALID_NUMBER",
                "message": f"{field} is not a valid amount.",
            }
        )
        return None
    return out


def _read(conn, workspace, content: str, defaults: dict) -> tuple[list[tuple[int, dict]], list[dict], int]:
    """Template CSV, or the owner's dealer sheet converted to template rows (CC-002). Returns
    ((row number, template row) ..., conversion errors, row count)."""
    if len(content.encode()) > MAX_BYTES:
        raise AppError(422, "IMPORT_TOO_LARGE", "Files up to 1 MB are accepted.")
    reader = csv.DictReader(io.StringIO(content.lstrip("﻿")))
    if dealer_sheet.is_sheet(reader.fieldnames):
        entity = defaults.get("legal_entity_id")
        if entity is None or not defaults.get("warehouse_code") or not defaults.get("tax_code"):
            raise AppError(422, "IMPORT_DEFAULTS_REQUIRED", "The dealer sheet needs the selling entity, a warehouse code and a tax code.")
        store = invoice_repo.b2b_store(conn, workspace, entity)
        if store is None:
            raise AppError(422, "B2B_STORE_MISSING", "Add a B2B store for this entity in Account settings first.")
        sheet = [{k.strip().lower(): v for k, v in raw.items() if k} for raw in reader]
        if len(sheet) > MAX_ROWS:
            raise AppError(422, "IMPORT_TOO_LARGE", f"At most {MAX_ROWS} rows per file.")
        rows, errors = dealer_sheet.to_template(
            sheet,
            warehouse_code=defaults["warehouse_code"],
            tax_code=defaults["tax_code"],
            currency=store["currency"],
            customers=customer_repo.active_names(conn, workspace, entity),
        )
        return rows, errors, len(sheet)
    if reader.fieldnames is None or set(COLUMNS) - set(reader.fieldnames):
        raise AppError(422, "IMPORT_COLUMNS", f"Columns must be: {', '.join(COLUMNS)} (optional: {', '.join(OPTIONAL)}).")
    rows = []
    for n, raw in enumerate(reader, start=2):
        if len(rows) >= MAX_ROWS:
            raise AppError(422, "IMPORT_TOO_LARGE", f"At most {MAX_ROWS} rows per file.")
        row = {k: (raw.get(k) or "").strip() for k in COLUMNS + OPTIONAL}
        row["warehouse_code"] = row["warehouse_code"] or defaults.get("warehouse_code") or ""
        row["tax_code"] = row["tax_code"] or defaults.get("tax_code") or ""
        rows.append((n, row))
    return rows, [], len(rows)


def parse(conn, workspace, content: str, defaults: dict | None = None) -> dict:
    defaults = defaults or {}
    table, errors, rows = _read(conn, workspace, content, defaults)
    customers = customer_repo.active_codes(conn, workspace, defaults.get("legal_entity_id"))
    variants, warehouses, states = repo.code_ids(conn, workspace)
    docs: OrderedDict[str, dict] = OrderedDict()
    entities: dict = {}

    def vat_entity(entity) -> bool:
        """Entity-level checks create_draft makes, made once per entity here so that a clean
        validation is never followed by a failing commit (same codes: REGIME_MISMATCH,
        B2B_STORE_MISSING, SUPPLIER_STATE_MISSING)."""
        if entity not in entities:
            vat = b2b_regime(conn, entity) == "VAT_SELLER"
            if invoice_repo.b2b_store(conn, workspace, entity) is None:
                raise AppError(422, "B2B_STORE_MISSING", "Add a B2B store for this entity in Account settings first.")
            if not vat and invoice_repo.supplier_state(conn, entity) is None:
                raise AppError(422, "SUPPLIER_STATE_MISSING", "Set the entity's GST state in Tax masters first.")
            entities[entity] = vat
        return entities[entity]

    for n, row in table:
        if any(v and v[0] in "=+@" for v in row.values()):
            errors.append(
                {
                    "row": n,
                    "field": "*",
                    "code": "FORMULA_REJECTED",
                    "message": "Cells may not start with = + or @.",
                }
            )
            continue

        def bad(field, code, message, n=n):
            errors.append({"row": n, "field": field, "code": code, "message": message})

        cust = customers.get(row["customer_code"])
        vat = None if cust is None else vat_entity(cust["legal_entity_id"])
        if cust is None:
            bad("customer_code", "UNKNOWN_CUSTOMER", "No active customer with this code.")
        elif vat and not row["tax_code"]:
            bad("tax_code", "TAX_CODE_REQUIRED", "Every line of a VAT invoice needs a tax code.")
        elif not vat and row["tax_code"]:
            bad("tax_code", "TAX_CODE_NOT_ALLOWED", "Tax codes apply only to VAT entities; use HSN.")
        if cust is not None and not vat and not (
            row["place_of_supply"] or cust["place_of_supply_default"] or cust["state_code"]
        ):
            bad("place_of_supply", "REQUIRED", "Choose the place of supply.")
        if row["sku"] not in variants:
            bad("sku", "UNKNOWN_SKU", "No product with this SKU.")
        if row["warehouse_code"] not in warehouses:
            bad("warehouse_code", "UNKNOWN_WAREHOUSE", "No warehouse with this code.")
        if row["place_of_supply"] and row["place_of_supply"] not in states:
            bad("place_of_supply", "UNKNOWN_STATE", "Use the 2-digit GST state code.")
        if vat or (vat is None and row["tax_code"] and not row["hsn"]):
            pass  # a VAT line: the tax code keys the rate; HSN is not recorded
        elif not (row["hsn"].isdigit() and len(row["hsn"]) in (4, 6, 8)):
            bad("hsn", "INVALID_HSN", "HSN must be 4, 6 or 8 digits.")
        try:
            day = date.fromisoformat(row["doc_date"])
        except ValueError:
            day = None
            bad("doc_date", "INVALID_DATE", "Use YYYY-MM-DD.")
        ref = normalise_ref(row["external_ref"])
        if ref and row["external_ref_type"] not in REF_TYPES:
            bad("external_ref_type", "INVALID_REF_TYPE", "Unknown reference type.")
        qty = _num(row["qty"], "qty", errors, n, Decimal("0.0001"))
        foc = row["foc"].lower() in ("true", "1", "yes")
        if row["list_price"] or foc:
            price = _num(row["list_price"], "list_price", errors, n)
        else:  # ponytail: imports take no price-list fill; a blank price was a silent zero line
            price = None
            bad("list_price", "REQUIRED", "Enter the list price; imports do not fill it from price lists.")
        disc = _num(row["disc_pct"], "disc_pct", errors, n, hi=Decimal(1))
        if not row["invoice_key"]:
            bad("invoice_key", "REQUIRED", "Rows of one invoice share an invoice_key.")
            continue
        doc = docs.setdefault(
            row["invoice_key"],
            {
                "rows": [],
                "customer_code": row["customer_code"],
                "doc_date": day,
                "place_of_supply": row["place_of_supply"] or None,
                "external_ref_type": row["external_ref_type"] or None,
                "external_ref": ref,
                "invoice_discount": _num(row["invoice_discount"], "invoice_discount", errors, n),
                "freight_charged": _num(row["freight_charged"], "freight_charged", errors, n),
            },
        )
        doc["rows"].append(n)
        if row["customer_code"] != doc["customer_code"]:
            bad("customer_code", "MIXED_INVOICE", "All rows of one invoice need the same customer.")
        if day != doc["doc_date"]:
            bad("doc_date", "MIXED_INVOICE", "All rows of one invoice need the same date.")
        if ref != doc["external_ref"]:
            bad("external_ref", "MIXED_INVOICE", "All rows of one invoice need the same reference.")
        doc.setdefault("lines", []).append(
            {
                "variant_id": variants.get(row["sku"]),
                "hsn": row["hsn"] or None,
                **({"tax_code": row["tax_code"]} if row["tax_code"] else {}),
                "qty": qty,
                "list_price": price,
                "disc_pct": disc,
                "warehouse_id": warehouses.get(row["warehouse_code"]),
                "foc": foc,
            }
        )
    for key, doc in docs.items():
        if len(doc.get("lines", ())) > 200:  # the same cap create_draft applies
            errors.append({"row": doc["rows"][200], "field": "invoice_key", "code": "TOO_MANY_LINES",
                           "message": f"At most 200 lines per document; {key} has {len(doc['lines'])}."})
    duplicates = _duplicates(conn, workspace, docs)
    return {
        "rows": rows,
        "errors": errors,
        "duplicates": duplicates,
        "documents": len(docs),
        "docs": docs,
        "customers": customers,
    }


def _duplicates(conn, workspace, docs) -> list[dict]:
    """Exact references already used by a live invoice or a channel order (CALC-100)."""
    refs = {d["external_ref"]: key for key, d in docs.items() if d["external_ref"]}
    if not refs:
        return []
    found = repo.duplicate_refs(conn, workspace, list(refs))
    return [{"invoice_key": refs[r.ref], "external_ref": r.ref, "source": r.source} for r in found]


def run(conn, workspace, user_id, file_name: str, content: str, mode: str, defaults: dict | None = None) -> dict:
    sha = hashlib.sha256(content.encode()).hexdigest()
    if mode == "commit":
        done = repo.committed_batch(conn, workspace, sha)
        if done:  # the same file again: no-op
            return {
                "batch_id": done.id,
                "rows": done.row_count,
                "documents": done.documents,
                "errors": [],
                "duplicates": [],
                "already_committed": True,
            }
    result = parse(conn, workspace, content, defaults)
    public = {k: result[k] for k in ("rows", "errors", "duplicates", "documents")}
    if mode == "validate_only":
        return public
    if result["errors"] or result["duplicates"]:
        raise AppError(
            422, "IMPORT_HAS_ERRORS", "Fix the listed rows and duplicates, then validate again."
        )
    batch = repo.insert_batch(
        conn, workspace, user_id, file_name[:200], sha, result["rows"], result["documents"]
    )
    for doc in result["docs"].values():
        create_draft(
            conn,
            workspace,
            user_id,
            {"customer_id": result["customers"][doc["customer_code"]]["id"], **doc},
            source="import",
            batch=batch,
        )
    return public | {"batch_id": batch, "already_committed": False}


def history(conn, workspace) -> list[dict]:
    return repo.history(conn, workspace)
