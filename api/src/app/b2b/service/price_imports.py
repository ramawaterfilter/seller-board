"""B2B price-list CSV import (WP-31; F-M01, REQ-106; owner decision 2026-12-17). Same pattern as
the invoice and cost imports: validate_only returns row errors and writes nothing (not even
audit); commit re-runs the validation, creates missing lists and puts the tiers (a live tier with
the same list + SKU + min qty + valid_from is retired and replaced), one audit row, idempotent per
selling entity x file SHA-256. Uploads are untrusted data: 1 MB / 5,000 rows, no formulas, every
cell parsed against a whitelist, at most 200 errors returned. Prices are ex-GST only."""

import csv
import hashlib
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy.exc import IntegrityError

from app.b2b.repo import imports as import_repo
from app.b2b.repo import masters as repo
from app.errors import AppError

MAX_BYTES = 1_000_000
MAX_ROWS = 5000
MAX_ERRORS = 200
REQUIRED = ("list_code", "list_name", "sku", "min_qty", "price", "currency", "valid_from")
OPTIONAL = ("valid_to", "max_disc_pct", "tax_inclusive")
CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,19}$")
TEMPLATE = (
    ",".join(REQUIRED + OPTIONAL[:2])
    + "\nPL-DIST,Distributor list,SKU-GF-17L,10,900,INR,2026-04-01,,0.05\n"
)


def _number(value: str, places: int, hi: Decimal) -> Decimal | None:
    """A non-negative decimal with at most `places` decimals below `hi`, else None."""
    try:
        out = Decimal(value)
    except InvalidOperation:
        return None
    if not out.is_finite() or out < 0 or out >= hi or out.as_tuple().exponent < -places:
        return None
    return out


def _day(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def parse(conn, workspace, entity_id, content: str) -> dict:
    if len(content.encode()) > MAX_BYTES:
        raise AppError(422, "IMPORT_TOO_LARGE", "Files up to 1 MB are accepted.")
    if not repo.entity_exists(conn, workspace, entity_id):
        raise AppError(404, "NOT_FOUND", "Selling entity was not found.")
    reader = csv.DictReader(io.StringIO(content.lstrip("﻿")))
    if set(REQUIRED) - set(reader.fieldnames or ()):
        raise AppError(
            422,
            "IMPORT_COLUMNS",
            f"Columns must include {', '.join(REQUIRED)}; optional: {', '.join(OPTIONAL)}.",
        )
    variants = import_repo.code_ids(conn, workspace)[0]
    lists = repo.lists_by_code(conn, workspace, entity_id)
    errors: list[dict] = []
    new: dict[str, dict] = {}  # code -> {name, currency, valid_from} of lists to create
    tiers: list[dict] = []
    seen: dict[tuple, int] = {}
    rows = 0
    for n, raw in enumerate(reader, start=2):
        rows += 1
        if rows > MAX_ROWS:
            raise AppError(422, "IMPORT_TOO_LARGE", f"At most {MAX_ROWS:,} rows per file.")
        row = {k: (raw.get(k) or "").strip() for k in REQUIRED + OPTIONAL}

        def bad(field, code, message, n=n):
            errors.append({"row": n, "field": field, "code": code, "message": message})

        if any(v[:1] in ("=", "+", "@") for v in row.values() if v):
            bad("*", "FORMULA_REJECTED", "Cells may not start with = + or @.")
            continue
        ok = True
        if row["tax_inclusive"].lower() in ("true", "1", "yes", "y"):
            bad("tax_inclusive", "TAX_INCLUSIVE_REJECTED", "B2B list prices are ex-GST.")
            ok = False
        code = row["list_code"].upper()
        existing = lists.get(code)
        if not CODE.match(code):
            bad("list_code", "INVALID_CODE", "Use up to 20 letters, digits or hyphens.")
            ok = False
        elif existing is not None and existing["deleted_at"] is not None:
            bad("list_code", "PRICE_LIST_DELETED", "This list was deleted; use a new code.")
            ok = False
        if len(row["list_name"]) > 80:
            bad("list_name", "INVALID_NAME", "List names have at most 80 characters.")
            ok = False
        variant = variants.get(row["sku"])
        if variant is None:
            bad("sku", "UNKNOWN_SKU", "No product with this SKU.")
            ok = False
        qty = _number(row["min_qty"] or "1", 4, Decimal(10) ** 10)
        if qty is None or qty == 0:
            bad(
                "min_qty", "INVALID_NUMBER", "Minimum quantity is above zero with up to 4 decimals."
            )
            ok = False
        price = _number(row["price"], 4, Decimal(10) ** 14)
        if price is None:
            bad("price", "INVALID_AMOUNT", "Price is a non-negative amount with up to 4 decimals.")
            ok = False
        disc = None
        if row["max_disc_pct"]:
            disc = _number(row["max_disc_pct"], 6, Decimal("1.0000001"))
            if disc is None:
                bad("max_disc_pct", "INVALID_PERCENT", "Use a fraction from 0 to 1, e.g. 0.05.")
                ok = False
        currency = row["currency"]
        if not (len(currency) == 3 and currency.isalpha() and currency.isupper()):
            bad("currency", "INVALID_CURRENCY", "Use a 3-letter code such as INR.")
            ok = False
        start, end = _day(row["valid_from"]), None
        if start is None:
            bad("valid_from", "INVALID_DATE", "Use YYYY-MM-DD.")
            ok = False
        if row["valid_to"]:
            end = _day(row["valid_to"])
            if end is None or (start and end < start):
                bad("valid_to", "INVALID_DATE", "Use YYYY-MM-DD, on or after valid_from.")
                ok = False
        if not ok:
            continue
        if existing is not None:
            if currency != existing["currency"]:
                bad("currency", "CURRENCY_MISMATCH", f"List {code} is in {existing['currency']}.")
                continue
            if start < existing["valid_from"] or (
                existing["valid_to"] and start > existing["valid_to"]
            ):
                bad("valid_from", "OUTSIDE_LIST_DATES", f"Starts outside the dates of list {code}.")
                continue
        else:
            head = new.setdefault(
                code, {"code": code, "name": "", "currency": currency, "valid_from": start}
            )
            if currency != head["currency"]:
                bad("currency", "CURRENCY_MISMATCH", f"Rows of list {code} use one currency.")
                continue
            head["name"] = head["name"] or row["list_name"]
            head["valid_from"] = min(head["valid_from"], start)
            head.setdefault("rows", []).append(n)
        key = (code, variant, qty, start)
        if key in seen:
            bad("sku", "DUPLICATE_ROW", f"Row {seen[key]} already sets this price.")
            continue
        seen[key] = n
        tiers.append(
            {
                "code": code,
                "variant_id": variant,
                "min_qty": qty,
                "list_price": price,
                "max_disc_pct": disc,
                "valid_from": start,
                "valid_to": end,
            }
        )
    for head in new.values():
        if not head["name"]:
            errors += [
                {
                    "row": n,
                    "field": "list_name",
                    "code": "LIST_NAME_REQUIRED",
                    "message": f"New list {head['code']} needs a name.",
                }
                for n in head["rows"]
            ]
    live = repo.live_tier_keys(conn, workspace, entity_id)
    replaced = sum(
        1
        for t in tiers
        if t["code"] in lists
        and (lists[t["code"]]["id"], t["variant_id"], t["min_qty"], t["valid_from"]) in live
    )
    errors.sort(key=lambda e: e["row"])
    return {
        "rows": rows,
        "valid_rows": len(tiers),
        "lists_created": len(new),
        "replaced": replaced,
        "errors": errors,
        "new": new,
        "tiers": tiers,
        "lists": lists,
    }


def run(conn, workspace, user_id, entity_id, file_name: str, content: str, mode: str) -> dict:
    sha = hashlib.sha256(content.encode()).hexdigest()
    if mode == "commit":
        done = repo.committed_price_import(conn, workspace, entity_id, sha)
        if done:  # the same file again for this entity: no-op
            return {
                "id": done["id"],
                "rows": done["row_count"],
                "valid_rows": done["tiers"],
                "lists_created": done["lists_created"],
                "replaced": done["replaced"],
                "errors": [],
                "already_committed": True,
            }
    result = parse(conn, workspace, entity_id, content)
    public = {k: result[k] for k in ("rows", "valid_rows", "lists_created", "replaced")}
    public["errors"] = result["errors"][:MAX_ERRORS]
    if mode == "validate_only":
        return public
    if result["errors"]:
        raise AppError(
            422,
            "IMPORT_HAS_ERRORS",
            "Fix the listed rows, then validate again.",
            {"fields": public["errors"]},
        )
    ids, currency = {}, {}
    for code, row in result["lists"].items():
        if any(t["code"] == code for t in result["tiers"]):
            repo.live_price_list(conn, workspace, row["id"], lock=True)  # serialise with editors
            repo.touch_price_list(conn, workspace, row["id"])
            ids[code], currency[code] = row["id"], row["currency"]
    for code, head in result["new"].items():
        try:
            with conn.begin_nested():
                ids[code] = repo.insert_price_list(
                    conn, workspace, user_id, {"legal_entity_id": entity_id, **head}
                )
        except IntegrityError as exc:
            raise AppError(409, "PRICE_LIST_EXISTS", f"List {code} was just created.") from exc
        currency[code] = head["currency"]
    replaced = sum(
        repo.put_tier(conn, workspace, ids[t["code"]], currency[t["code"]], t)
        for t in result["tiers"]
    )
    try:
        with conn.begin_nested():
            batch = repo.insert_price_import(
                conn,
                {
                    "ws": workspace,
                    "e": entity_id,
                    "f": file_name[:200],
                    "sha": sha,
                    "rows": result["rows"],
                    "lists": len(result["new"]),
                    "tiers": len(result["tiers"]),
                    "replaced": replaced,
                    "u": user_id,
                },
            )
    except IntegrityError as exc:
        raise AppError(409, "FILE_ALREADY_IMPORTED", "This file was just imported.") from exc
    return public | {"id": batch, "replaced": replaced, "already_committed": False}


def history(conn, workspace) -> list[dict]:
    return repo.price_import_history(conn, workspace)
