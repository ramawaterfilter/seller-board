# ruff: noqa: E501
"""Products & COGS completion (WP-09; SCR-022..025, replica M11a). Sync functions over a SQLAlchemy
session (run_sync). Landed-cost elements derive a batch's unit cost (CALC-008); bundles get
derived period batches from their components (CALC-005), refreshed whenever a component's
batches change; product cost files are validated then applied once (F-C06, matched per
CALC-087); recurring feeds reuse the same import (F-C07). Unit costs are stored at 4 dp
(the storage boundary); everything before that is exact."""

import csv
import hashlib
import io
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation

from app.costing.domain.rules import bundle_unit_cost, landed_unit
from app.errors import AppError
from sqlalchemy import text

Q4 = Decimal("0.0001")
ELEMENTS = ("purchase", "freight", "duty", "insurance", "inbound", "other")
COLUMNS = ("sku", "receipt_date", "unit_cost", "currency", "comment")
MAX_BYTES = 1_000_000


def q4(value: Decimal) -> Decimal:
    return value.quantize(Q4, rounding=ROUND_HALF_EVEN)


# ---- landed cost (SCR-022) ----------------------------------------------------------------
def landed_batches(conn, workspace) -> list[dict]:
    rows = (
        conn.execute(
            text("""
        SELECT b.id, b.variant_id, v.variant_sku AS sku, p.title, b.receipt_date, b.unit_cost, b.currency,
               b.units_received, b.landed, b.duty_policy, b.cost_status, b.revision, b.source
        FROM cost.cost_batch b JOIN cost.product_variant v ON v.id = b.variant_id JOIN cost.product p ON p.id = v.product_id
        WHERE b.workspace_id = :ws AND b.deleted_at IS NULL AND b.source <> 'bundle'
        ORDER BY b.receipt_date DESC, v.variant_sku LIMIT 300"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    )
    elements: dict = defaultdict(list)
    for e in conn.execute(
        text("""SELECT id, batch_id, element, amount, currency, element_date, final, note FROM cost.batch_element
                WHERE workspace_id = :ws AND deleted_at IS NULL ORDER BY element_date, element"""),
        {"ws": workspace},
    ).mappings():
        elements[e["batch_id"]].append(dict(e))
    return [dict(r) | {"elements": elements.get(r["id"], [])} for r in rows]


def set_elements(conn, workspace, user_id, batch_id, body: dict) -> dict:
    batch = (
        conn.execute(
            text(
                "SELECT * FROM cost.cost_batch WHERE id = :id AND workspace_id = :ws AND deleted_at IS NULL FOR UPDATE"
            ),
            {"id": batch_id, "ws": workspace},
        )
        .mappings()
        .first()
    )
    if batch is None:
        raise AppError(404, "NOT_FOUND", "Batch was not found.")
    if batch["revision"] != body["revision"]:
        raise AppError(409, "REVISION_CONFLICT", "The batch changed; reload and try again.")
    if batch["source"] == "bundle":
        raise AppError(422, "BUNDLE_BATCH_DERIVED", "Bundle costs come from their components.")
    sums = {k: Decimal(0) for k in ELEMENTS}
    for e in body["elements"]:
        if e["currency"] != batch["currency"]:
            raise AppError(
                422,
                "CURRENCY_MISMATCH",
                f"Enter elements in the batch currency ({batch['currency']}).",
            )
        sums[e["element"]] += Decimal(e["amount"])
    unit = landed_unit(sums, Decimal(body["units_received"]), body["duty_policy"])
    if unit is None:
        raise AppError(422, "UNITS_REQUIRED", "Enter the units received to work out a unit cost.")
    if unit < 0:
        raise AppError(422, "LANDED_COST_NEGATIVE", "Credits exceed the costs of this batch.")
    conn.execute(
        text(
            "UPDATE cost.batch_element SET deleted_at = now(), revision = revision + 1 WHERE batch_id = :b AND deleted_at IS NULL"
        ),
        {"b": batch_id},
    )
    for e in body["elements"]:
        conn.execute(
            text("""INSERT INTO cost.batch_element (workspace_id, batch_id, element, amount, currency, element_date, final, note, created_by)
                    VALUES (:ws, :b, :el, :amt, :cur, :d, :f, :n, :u)"""),
            {
                "ws": workspace,
                "b": batch_id,
                "el": e["element"],
                "amt": Decimal(e["amount"]),
                "cur": e["currency"],
                "d": e["element_date"],
                "f": bool(e.get("final")),
                "n": e.get("note"),
                "u": user_id,
            },
        )
    final = bool(body["elements"]) and all(e.get("final") for e in body["elements"])
    conn.execute(
        text("""UPDATE cost.cost_batch SET unit_cost = :c, units_received = :u, landed = true, duty_policy = :d,
                cost_status = :s, updated_at = now(), revision = revision + 1 WHERE id = :id"""),
        {
            "c": q4(unit),
            "u": Decimal(body["units_received"]),
            "d": body["duty_policy"],
            "s": "actual" if final else "estimate",
            "id": batch_id,
        },
    )
    refresh_bundles_for(conn, workspace, batch["variant_id"])
    return {
        "id": batch_id,
        "revision": batch["revision"] + 1,
        "unit_cost": q4(unit),
        "cost_status": "actual" if final else "estimate",
    }


# ---- bundles (SCR-024) --------------------------------------------------------------------
def _cost_at(conn, workspace, variant, day):
    return conn.execute(
        text("""SELECT unit_cost, currency FROM cost.cost_batch WHERE workspace_id = :ws AND variant_id = :v
                AND store_id IS NULL AND deleted_at IS NULL AND receipt_date <= :d ORDER BY receipt_date DESC LIMIT 1"""),
        {"ws": workspace, "v": variant, "d": day},
    ).first()


def recompute_bundle(conn, workspace, bundle_variant) -> int:
    """Derived period batches for a bundle: one per date any component's cost changes, at Σ
    component cost x units. A date where a component has no cost yet, or costs differ in
    currency, gets no batch (the bundle's COGS stays unknown there, never a partial sum)."""
    conn.execute(
        text("""UPDATE cost.cost_batch SET deleted_at = now(), revision = revision + 1
                WHERE workspace_id = :ws AND bundle_of = :b AND source = 'bundle' AND deleted_at IS NULL"""),
        {"ws": workspace, "b": bundle_variant},
    )
    parts = conn.execute(
        text(
            "SELECT component_variant_id, units FROM cost.bundle_component WHERE workspace_id = :ws AND bundle_variant_id = :b"
        ),
        {"ws": workspace, "b": bundle_variant},
    ).all()
    if not parts:
        return 0
    days = (
        conn.execute(
            text("""SELECT DISTINCT receipt_date FROM cost.cost_batch WHERE workspace_id = :ws AND store_id IS NULL
                AND deleted_at IS NULL AND variant_id = ANY(:vs) ORDER BY 1"""),
            {"ws": workspace, "vs": [p[0] for p in parts]},
        )
        .scalars()
        .all()
    )
    made = 0
    for day in days:
        found = [_cost_at(conn, workspace, v, day) for v, _ in parts]
        currencies = {f[1] for f in found if f}
        cost = bundle_unit_cost(
            [(f[0] if f else None, units) for f, (_, units) in zip(found, parts, strict=True)]
        )
        if cost is None or len(currencies) != 1:
            continue
        conn.execute(
            text("""INSERT INTO cost.cost_batch (workspace_id, variant_id, method, receipt_date, unit_cost, currency, source,
                    bundle_of, comment) VALUES (:ws, :b, 'period', :d, :c, :cur, 'bundle', :b, 'Derived from components')"""),
            {
                "ws": workspace,
                "b": bundle_variant,
                "d": day,
                "c": q4(cost),
                "cur": currencies.pop(),
            },
        )
        made += 1
    return made


def refresh_bundles_for(conn, workspace, component_variant) -> int:
    bundles = (
        conn.execute(
            text(
                "SELECT DISTINCT bundle_variant_id FROM cost.bundle_component WHERE workspace_id = :ws AND component_variant_id = :v"
            ),
            {"ws": workspace, "v": component_variant},
        )
        .scalars()
        .all()
    )
    return sum(recompute_bundle(conn, workspace, b) for b in bundles)


def list_bundles(conn, workspace, today: date) -> list[dict]:
    rows = (
        conn.execute(
            text("""
        SELECT c.bundle_variant_id, bv.variant_sku AS bundle_sku, bp.title AS bundle_title, c.component_variant_id,
               cv.variant_sku AS component_sku, cp.title AS component_title, c.units
        FROM cost.bundle_component c
        JOIN cost.product_variant bv ON bv.id = c.bundle_variant_id JOIN cost.product bp ON bp.id = bv.product_id
        JOIN cost.product_variant cv ON cv.id = c.component_variant_id JOIN cost.product cp ON cp.id = cv.product_id
        WHERE c.workspace_id = :ws ORDER BY bv.variant_sku, cv.variant_sku"""),
            {"ws": workspace},
        )
        .mappings()
        .all()
    )
    out: dict = {}
    for r in rows:
        b = out.setdefault(
            r["bundle_variant_id"],
            {
                "variant_id": r["bundle_variant_id"],
                "sku": r["bundle_sku"],
                "title": r["bundle_title"],
                "components": [],
            },
        )
        cost = _cost_at(conn, workspace, r["component_variant_id"], today)
        b["components"].append(
            {
                "variant_id": r["component_variant_id"],
                "sku": r["component_sku"],
                "title": r["component_title"],
                "units": r["units"],
                "unit_cost": cost[0] if cost else None,
                "currency": cost[1] if cost else None,
            }
        )
    for b in out.values():
        currencies = {c["currency"] for c in b["components"] if c["currency"]}
        total = bundle_unit_cost([(c["unit_cost"], c["units"]) for c in b["components"]])
        b["unit_cost"] = total if total is not None and len(currencies) == 1 else None
        b["currency"] = currencies.pop() if len(currencies) == 1 else None
    return list(out.values())


def set_bundle(conn, workspace, user_id, bundle_variant, components: list[dict]) -> dict:
    ids = {str(c["variant_id"]) for c in components}
    if str(bundle_variant) in ids:
        raise AppError(422, "BUNDLE_SELF_REFERENCE", "A bundle cannot contain itself.")
    if len(ids) != len(components):
        raise AppError(422, "VALIDATION_ERROR", "List each component once.")
    known = set(
        map(
            str,
            conn.execute(
                text(
                    "SELECT id FROM cost.product_variant WHERE workspace_id = :ws AND id = ANY(:ids) AND deleted_at IS NULL"
                ),
                {"ws": workspace, "ids": [bundle_variant, *[c["variant_id"] for c in components]]},
            )
            .scalars()
            .all(),
        )
    )
    if str(bundle_variant) not in known or not ids <= known:
        raise AppError(404, "NOT_FOUND", "A product in this bundle was not found.")
    nested = conn.execute(
        text(
            "SELECT 1 FROM cost.bundle_component WHERE workspace_id = :ws AND bundle_variant_id = ANY(:ids) LIMIT 1"
        ),
        {"ws": workspace, "ids": [c["variant_id"] for c in components]},
    ).first()
    if nested:
        raise AppError(
            422, "BUNDLE_NESTED", "Components must be single products, not other bundles."
        )
    conn.execute(
        text(
            "DELETE FROM cost.bundle_component WHERE workspace_id = :ws AND bundle_variant_id = :b"
        ),
        {"ws": workspace, "b": bundle_variant},
    )
    for c in components:
        conn.execute(
            text("""INSERT INTO cost.bundle_component (workspace_id, bundle_variant_id, component_variant_id, units, updated_by)
                    VALUES (:ws, :b, :c, :u, :by)"""),
            {
                "ws": workspace,
                "b": bundle_variant,
                "c": c["variant_id"],
                "u": Decimal(c["units"]),
                "by": user_id,
            },
        )
    conn.execute(
        text("""UPDATE cost.product SET is_bundle = :is_b, updated_at = now(), revision = revision + 1
                WHERE id = (SELECT product_id FROM cost.product_variant WHERE id = :b) AND workspace_id = :ws"""),
        {"is_b": bool(components), "b": bundle_variant, "ws": workspace},
    )
    return {
        "variant_id": bundle_variant,
        "derived_batches": recompute_bundle(conn, workspace, bundle_variant),
    }


# ---- import / export (SCR-023) and feeds (SCR-025) ----------------------------------------
def _cell(value) -> str:
    text_ = "" if value is None else str(value)
    return (
        "'" + text_ if text_[:1] in ("=", "+", "-", "@") else text_
    )  # no spreadsheet formulas in exports


def export_csv(conn, workspace) -> str:
    rows = conn.execute(
        text("""
        SELECT v.variant_sku, p.title, b.receipt_date, b.unit_cost, b.currency
        FROM cost.product_variant v JOIN cost.product p ON p.id = v.product_id
        LEFT JOIN LATERAL (SELECT receipt_date, unit_cost, currency FROM cost.cost_batch WHERE variant_id = v.id
          AND store_id IS NULL AND deleted_at IS NULL ORDER BY receipt_date DESC LIMIT 1) b ON true
        WHERE v.workspace_id = :ws AND v.deleted_at IS NULL ORDER BY v.variant_sku"""),
        {"ws": workspace},
    ).all()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(("sku", "title", "receipt_date", "unit_cost", "currency", "comment"))
    for sku, title, day, cost, cur in rows:
        w.writerow(
            (
                _cell(sku),
                _cell(title),
                day or "",
                "" if cost is None else format(cost, "f"),
                cur or "",
                "",
            )
        )
    return out.getvalue()


def _variants(conn, workspace) -> dict:
    """CALC-087: identifiers that point at one product (internal SKU, channel SKU, Shopify id)."""
    ids: dict = defaultdict(set)
    for key, variant in conn.execute(
        text("""SELECT variant_sku, id FROM cost.product_variant WHERE workspace_id = :ws AND deleted_at IS NULL
                UNION ALL SELECT channel_sku, variant_id FROM cost.sku_map WHERE workspace_id = :ws
                UNION ALL SELECT shopify_variant_gid, variant_id FROM cost.sku_map WHERE workspace_id = :ws AND shopify_variant_gid IS NOT NULL"""),
        {"ws": workspace},
    ).all():
        ids[key].add(variant)
    return ids


def run_import(
    conn,
    workspace,
    user_id,
    file_name: str,
    content: str,
    mode: str,
    source: str = "upload",
    feed_id=None,
) -> dict:
    if len(content.encode()) > MAX_BYTES:
        raise AppError(422, "IMPORT_TOO_LARGE", "Files up to 1 MB are accepted.")
    reader = csv.DictReader(io.StringIO(content.lstrip("﻿")))
    if reader.fieldnames is None or {"sku", "receipt_date", "unit_cost", "currency"} - set(
        reader.fieldnames
    ):
        raise AppError(
            422, "IMPORT_COLUMNS", "Columns must include sku, receipt_date, unit_cost and currency."
        )
    ids = _variants(conn, workspace)
    errors, good = [], []
    for n, raw in enumerate(reader, start=2):
        if n > 5001:
            raise AppError(422, "IMPORT_TOO_LARGE", "At most 5,000 rows per file.")
        row = {k: (raw.get(k) or "").strip() for k in COLUMNS}

        def bad(field, code, msg, n=n):
            errors.append({"row": n, "field": field, "code": code, "message": msg})

        if any(v[:1] in ("=", "+", "@") for v in row.values() if v):
            bad("*", "FORMULA_REJECTED", "Cells may not start with = + or @.")
            continue
        found = ids.get(row["sku"], set())
        if not found:
            bad("sku", "UNMATCHED_IDENTIFIER", "No product with this SKU or Shopify id.")
        elif len(found) > 1:
            bad("sku", "AMBIGUOUS_MATCH", "This identifier points at more than one product.")
        try:
            day = date.fromisoformat(row["receipt_date"])
        except ValueError:
            day = None
            bad("receipt_date", "INVALID_DATE", "Use YYYY-MM-DD.")
        try:
            cost = Decimal(row["unit_cost"])
            if not cost.is_finite() or cost < 0 or cost.as_tuple().exponent < -4:
                raise InvalidOperation
        except InvalidOperation:
            cost = None
            bad(
                "unit_cost",
                "INVALID_AMOUNT",
                "Unit cost must be a non-negative amount with up to 4 decimals.",
            )
        if (
            len(row["currency"]) != 3
            or not row["currency"].isalpha()
            or not row["currency"].isupper()
        ):
            bad("currency", "INVALID_CURRENCY", "Use a 3-letter code such as INR.")
        if found and len(found) == 1 and day and cost is not None:
            good.append(
                (next(iter(found)), day, cost, row["currency"], row["comment"][:200] or None)
            )
    sha = hashlib.sha256(content.encode()).hexdigest()
    result = {
        "rows": len(good) + len({e["row"] for e in errors}),
        "valid_rows": len(good),
        "errors": errors[:200],
    }
    if mode == "validate_only":
        return result
    if errors:
        raise AppError(422, "IMPORT_HAS_ERRORS", "Fix the listed rows, then validate again.")
    done = conn.execute(
        text("SELECT batches FROM cost.import_batch WHERE workspace_id = :ws AND file_sha256 = :s"),
        {"ws": workspace, "s": sha},
    ).scalar_one_or_none()
    if done is not None:
        return result | {"batches": done, "already_applied": True}
    variants = set()
    for variant, day, cost, cur, comment in good:
        conn.execute(
            text("""INSERT INTO cost.cost_batch (workspace_id, variant_id, method, receipt_date, unit_cost, currency, source, comment)
                    VALUES (:ws, :v, 'period', :d, :c, :cur, :src, :cm)"""),
            {
                "ws": workspace,
                "v": variant,
                "d": day,
                "c": cost,
                "cur": cur,
                "src": "feed" if source == "feed" else "import",
                "cm": comment,
            },
        )
        variants.add(variant)
    for v in variants:
        refresh_bundles_for(conn, workspace, v)
    conn.execute(
        text("""INSERT INTO cost.import_batch (workspace_id, source, feed_id, file_name, file_sha256, row_count, batches, created_by)
                VALUES (:ws, :src, :f, :n, :s, :r, :b, :u)"""),
        {
            "ws": workspace,
            "src": source,
            "f": feed_id,
            "n": file_name[:200],
            "s": sha,
            "r": result["rows"],
            "b": len(good),
            "u": user_id,
        },
    )
    return result | {"batches": len(good), "already_applied": False}


def import_history(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""SELECT id, source, file_name, row_count, batches, created_at FROM cost.import_batch
                WHERE workspace_id = :ws ORDER BY created_at DESC LIMIT 50"""),
            {"ws": workspace},
        ).mappings()
    ]
