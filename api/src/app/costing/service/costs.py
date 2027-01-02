# ruff: noqa: E501
"""Products & COGS completion (WP-09; SCR-022..025, replica M11a). Sync functions over a SQLAlchemy
session (run_sync), SQL in repo/, plus the async use cases behind api/costs.py. Landed-cost elements derive a batch's unit cost (CALC-008); bundles get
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

from app.costing.domain.rules import bundle_unit_cost, landed_unit, match_master
from app.costing.repo import batches as batch_repo
from app.costing.repo import bundles as bundle_repo
from app.costing.repo import imports as import_repo
from app.costing.service import records
from app.costing.service.stores import workspace_today
from app.errors import AppError
from app.workspace.domain.periods import last_day, next_key
from app.workspace.service.periods import closed_months

Q4 = Decimal("0.0001")
ELEMENTS = ("purchase", "freight", "duty", "insurance", "inbound", "other")
COLUMNS = ("sku", "ean", "upc", "receipt_date", "unit_cost", "currency", "comment")
KEYS = ("sku", "ean", "upc")  # a row names its product by any of these (ean / upc optional)
MAX_BYTES = 1_000_000


def q4(value: Decimal) -> Decimal:
    return value.quantize(Q4, rounding=ROUND_HALF_EVEN)


# ---- landed cost (SCR-022) ----------------------------------------------------------------
def landed_batches(conn, workspace) -> list[dict]:
    rows = batch_repo.landed(conn, workspace)
    elements: dict = defaultdict(list)
    for e in batch_repo.elements(conn, workspace):
        elements[e["batch_id"]].append(dict(e))
    return [dict(r) | {"elements": elements.get(r["id"], [])} for r in rows]


def set_elements(conn, workspace, user_id, batch_id, body: dict) -> dict:
    batch = batch_repo.lock_any(conn, workspace, batch_id)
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
    batch_repo.retire_elements(conn, batch_id)
    for e in body["elements"]:
        batch_repo.insert_element(
            conn,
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
    batch_repo.set_landed(
        conn,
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
    return bundle_repo.cost_at(conn, workspace, variant, day)


def recompute_bundle(conn, workspace, bundle_variant) -> int:
    """Derived period batches for a bundle: one per date any component's cost changes, at Σ
    component cost x units. A date where a component has no cost yet, or costs differ in
    currency, gets no batch (the bundle's COGS stays unknown there, never a partial sum).
    Dates in or before the last closed month of any store are left as they are (REQ-174): a
    component cost cannot change there either, and the period guard refuses every write."""
    closed = closed_months(conn, workspace)
    through = last_day(closed[-1]) if closed else None
    bundle_repo.retire_derived(conn, workspace, bundle_variant, after=through)
    parts = bundle_repo.components(conn, workspace, bundle_variant)
    if not parts:
        return 0
    days = bundle_repo.cost_days(conn, workspace, [p[0] for p in parts])
    made = 0
    for day in days:
        if through is not None and day <= through:
            continue
        found = [_cost_at(conn, workspace, v, day) for v, _ in parts]
        currencies = {f[1] for f in found if f}
        cost = bundle_unit_cost(
            [(f[0] if f else None, units) for f, (_, units) in zip(found, parts, strict=True)]
        )
        if cost is None or len(currencies) != 1:
            continue
        bundle_repo.insert_derived(
            conn,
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
    bundles = bundle_repo.bundles_containing(conn, workspace, component_variant)
    return sum(recompute_bundle(conn, workspace, b) for b in bundles)


def list_bundles(conn, workspace, today: date) -> list[dict]:
    rows = bundle_repo.all_components(conn, workspace)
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
        raise AppError(400, "VALIDATION_ERROR", "List each component once.")
    known = set(
        map(
            str,
            bundle_repo.known_variants(
                conn, workspace, [bundle_variant, *[c["variant_id"] for c in components]]
            ),
        )
    )
    if str(bundle_variant) not in known or not ids <= known:
        raise AppError(404, "NOT_FOUND", "A product in this bundle was not found.")
    nested = bundle_repo.any_bundle(conn, workspace, [c["variant_id"] for c in components])
    if nested:
        raise AppError(
            422, "BUNDLE_NESTED", "Components must be single products, not other bundles."
        )
    bundle_repo.clear_components(conn, workspace, bundle_variant)
    for c in components:
        bundle_repo.insert_component(
            conn,
            {
                "ws": workspace,
                "b": bundle_variant,
                "c": c["variant_id"],
                "u": Decimal(c["units"]),
                "by": user_id,
            },
        )
    bundle_repo.flag_bundle(conn, workspace, bundle_variant, bool(components))
    return {
        "variant_id": bundle_variant,
        "derived_batches": recompute_bundle(conn, workspace, bundle_variant),
    }


# ---- import / export (SCR-023) and feeds (SCR-025) ----------------------------------------
def _unguard(value: str) -> str:
    """Undo the export's formula guard (a leading apostrophe) so an exported file round-trips;
    a cell that then starts with = + or @ is still refused below."""
    return value[1:] if value[:1] == "'" and value[1:2] in ("=", "+", "-", "@") else value


def _cell(value) -> str:
    text_ = "" if value is None else str(value)
    return (
        "'" + text_ if text_[:1] in ("=", "+", "-", "@") else text_
    )  # no spreadsheet formulas in exports


def export_csv(conn, workspace) -> str:
    rows = import_repo.export_rows(conn, workspace)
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
    """CALC-087 masters indexed by identifier value: {value: [{"id": variant, kind: value}]}.
    The index only narrows the candidates; domain match_master decides (one, none, ambiguous)."""
    ids: dict = defaultdict(list)
    for kind, value, variant in import_repo.identifiers(conn, workspace):
        ids[value].append({"id": variant, kind: value})
    return ids


def _match(ids: dict, row: dict):
    """The `sku` cell may hold an internal / channel SKU or a Shopify variant gid."""
    incoming = {"sku": row["sku"], "variant_gid": row["sku"], "ean": row["ean"], "upc": row["upc"]}
    candidates = [m for k in KEYS if row[k] for m in ids.get(row[k], ())]
    return match_master(candidates, incoming)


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
    head = set(reader.fieldnames or ())
    if {"receipt_date", "unit_cost", "currency"} - head or not head & set(KEYS):
        raise AppError(
            422,
            "IMPORT_COLUMNS",
            "Columns must include sku (or ean / upc), receipt_date, unit_cost and currency.",
        )
    if mode != "validate_only":
        # One commit at a time per workspace, so a concurrent commit of the same file sees
        # already_applied and two files cannot both add a batch on the same product and date.
        import_repo.lock_commits(conn, workspace)
    ids = _variants(conn, workspace)
    errors, good, read = [], [], 0
    for n, raw in enumerate(reader, start=2):
        read += 1
        if n > 5001:
            raise AppError(422, "IMPORT_TOO_LARGE", "At most 5,000 rows per file.")
        row = {k: _unguard((raw.get(k) or "").strip()) for k in COLUMNS}

        def bad(field, code, msg, n=n):
            errors.append({"row": n, "field": field, "code": code, "message": msg})

        if any(v[:1] in ("=", "+", "@") for v in row.values() if v):
            bad("*", "FORMULA_REJECTED", "Cells may not start with = + or @.")
            continue
        found = _match(ids, row)
        key = next((k for k in KEYS if row[k]), "sku")
        if found is None:
            bad(key, "UNMATCHED_IDENTIFIER", "No product with this SKU, Shopify id, EAN or UPC.")
        elif found == "AMBIGUOUS_MATCH":
            bad(key, "AMBIGUOUS_MATCH", "This identifier points at more than one product.")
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
        if found not in (None, "AMBIGUOUS_MATCH") and day and cost is not None:
            good.append((n, found, day, cost, row["currency"], row["comment"][:200] or None))
    # One batch per product and start date (same rule as manual entry, BATCH_EXISTS): a repeated
    # row in the file is an error; an existing batch with the same cost is an unchanged re-send
    # (recurring feeds resend old rows) and is skipped; a different cost on that date is an error.
    existing = import_repo.batches_on(conn, workspace, {g[1] for g in good})
    closed = closed_months(conn, workspace)
    if closed:  # REQ-174: a batch dated in or before a closed month would change its COGS;
        # a row that repeats the batch already there (a recurring feed re-sends its history)
        # changes nothing and is counted as unchanged below
        through, suggested = last_day(closed[-1]), next_key(closed[-1])
        message = f"Closed through {closed[-1]}; date it {suggested} or later."

        def frozen(g) -> bool:
            return g[2] <= through and existing.get((g[1], g[2])) != (g[3], g[4])

        errors += [
            {"row": g[0], "field": "receipt_date", "code": "PERIOD_CLOSED", "message": message}
            for g in good
            if frozen(g)
        ]
        good = [g for g in good if not frozen(g)]
    fresh, unchanged, first_row = [], 0, {}
    for n, variant, day, cost, cur, comment in good:
        key = (variant, day)
        if key in first_row:
            errors.append(
                {
                    "row": n,
                    "field": "receipt_date",
                    "code": "DUPLICATE_ROW",
                    "message": f"Row {first_row[key]} already sets this product's cost on this date.",
                }
            )
            continue
        first_row[key] = n
        if key in existing:
            if existing[key] == (cost, cur):
                unchanged += 1
                continue
            errors.append(
                {
                    "row": n,
                    "field": "receipt_date",
                    "code": "BATCH_EXISTS",
                    "message": "A cost batch already starts on this date with a different cost."
                    " Edit it on COGS batches or use a new date.",
                }
            )
            continue
        fresh.append((variant, day, cost, cur, comment))
    errors.sort(key=lambda e: e["row"])
    sha = hashlib.sha256(content.encode()).hexdigest()
    result = {
        "rows": read,
        "valid_rows": len(fresh) + unchanged,
        "unchanged": unchanged,
        "errors": errors[:200],
    }
    if mode == "validate_only":
        return result
    if errors:
        raise AppError(
            422,
            "IMPORT_HAS_ERRORS",
            "Fix the listed rows, then validate again.",
            {"fields": result["errors"]},
        )
    done = import_repo.applied_batches(conn, workspace, sha)
    if done is not None:
        return result | {"batches": done, "already_applied": True}
    variants = set()
    for variant, day, cost, cur, comment in fresh:
        import_repo.insert_batch(
            conn,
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
    import_repo.record_import(
        conn,
        {
            "ws": workspace,
            "src": source,
            "f": feed_id,
            "n": file_name[:200],
            "s": sha,
            "r": result["rows"],
            "b": len(fresh),
            "u": user_id,
        },
    )
    return result | {"batches": len(fresh), "already_applied": False}


def import_history(conn, workspace) -> list[dict]:
    return [dict(r) for r in import_repo.history(conn, workspace)]


# ---- use cases behind the costing routers (one transaction each) --------------------------
async def landed(db, workspace) -> list[dict]:
    async with db.transaction(workspace) as session:
        return await session.run_sync(lambda c: landed_batches(c, workspace))


async def put_elements(db, workspace, actor, trace_id, batch_id, data: dict) -> dict:
    return await records.write(
        db,
        workspace,
        actor,
        trace_id,
        lambda c: set_elements(c, workspace, actor, batch_id, data),
        "cost_batch.landed_elements_set",
        "cost_batch",
        batch_id,
        after={"elements": len(data["elements"])},
    )


async def bundles(db, workspace) -> list[dict]:
    async with db.transaction(workspace) as session:
        today = await workspace_today(session, workspace)
        return await session.run_sync(lambda c: list_bundles(c, workspace, today))


async def put_bundle(db, workspace, actor, trace_id, variant_id, comps: list[dict]) -> dict:
    return await records.write(
        db,
        workspace,
        actor,
        trace_id,
        lambda c: set_bundle(c, workspace, actor, variant_id, comps),
        "bundle.components_set",
        "product_variant",
        variant_id,
        after={"components": len(comps)},
    )


async def imports(db, workspace) -> list[dict]:
    async with db.transaction(workspace) as session:
        return await session.run_sync(lambda c: import_history(c, workspace))


async def import_file(db, workspace, actor, trace_id, file_name, content, mode) -> dict:
    if mode == "validate_only":  # writes nothing, not even audit
        async with db.transaction(workspace) as session:
            return await session.run_sync(
                lambda c: run_import(c, workspace, actor, file_name, content, mode)
            )
    return await records.write(
        db,
        workspace,
        actor,
        trace_id,
        lambda c: run_import(c, workspace, actor, file_name, content, mode),
        "cost_import.committed",
        "workspace",
        workspace,
        after={"file": file_name},
    )


async def export(db, workspace) -> str:
    async with db.transaction(workspace) as session:
        return await session.run_sync(lambda c: export_csv(c, workspace))
