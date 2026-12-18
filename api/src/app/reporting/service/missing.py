"""Missing data panel behind the SCR-130 bar (F-B14, REQ-081): the products and orders behind
the COGS, courier and payment-fee checks, for the bar's scope and period. Read-only; built from
one profit book at order grain so every row matches a flag on screen."""

from app.costing.service.merges import merged_variant_ids
from app.costing.service.products import hidden_variant_ids
from app.profit.service import report
from app.profit.service.refunds import order_label
from app.reporting.repo import quality as quality_repo
from app.reporting.service.quality import is_estimated_shipping, lacks_cogs

LIMIT = 500  # rows returned per list; `total` is the full count


def cogs_rows(cells, excluded: dict, labels: dict) -> tuple[int, list[dict], list[dict]]:
    """One row per variant sold without COGS: units and first / last sale day. Hidden / merged
    variants (left out of the bar's count, owner decision 2026-12-17) and order lines without a
    product match come back separately as `others` (note: hidden | merged | unmapped), so every
    COGS_MISSING flag on a figure is explained."""
    found: dict = {}
    for c in cells:
        unmapped = c.variant is None and (
            "COGS_MISSING" in c.c.flags or (c.c.cogs is None and c.c.units)
        )
        if not (lacks_cogs(c) or unmapped):
            continue
        key = c.variant or ("unmapped", c.store["id"])
        row = found.setdefault(
            key,
            {
                "variant_id": str(c.variant) if c.variant else f"unmapped-{c.store['id']}",
                "sku": labels.get(c.variant, {}).get("sku"),
                "title": labels.get(c.variant, {}).get("title"),
                "store": c.store["name"],
                "currency": c.store["currency"],
                "units": 0,
                "first_day": c.day,
                "last_day": c.day,
                "note": "unmapped" if unmapped else excluded.get(c.variant),
            },
        )
        row["units"] += c.c.units
        row["first_day"] = min(row["first_day"], c.day)
        row["last_day"] = max(row["last_day"], c.day)
    ordered = sorted(found.values(), key=lambda r: (-r["units"], r["sku"] or ""))
    rows = [r for r in ordered if not r["note"]]
    others = [r for r in ordered if r["note"]]
    for r in rows:
        del r["note"]
    return len(rows), rows[:LIMIT], others[:LIMIT]


def order_rows(cells, kind: str) -> tuple[int, list[dict]]:
    """Orders whose shipping / return cost has no courier charge ('missing': no profile either,
    'estimated': from profiles), or whose payment fee is a rule estimate."""
    found: dict = {}
    for c in cells:
        if not c.detail:
            continue
        if kind == "courier":
            if "COURIER_PARTIAL" in c.c.flags:
                issue = "missing"
            elif is_estimated_shipping(c):
                issue = "estimated"
            else:
                continue
            row = {"issue": issue}
        elif c.c.payment_fees and "PAYMENT_FEE_ESTIMATE" in c.c.flags:
            # converted money is unknown without a rate, never a partial figure (CALC-026)
            row = {"fee": None if "FX_MISSING" in c.c.flags else c.c.payment_fees}
        else:
            continue
        found.setdefault(
            c.detail, {"order_id": c.detail, "store": c.store["name"], "day": c.day} | row
        )
    rows = sorted(found.values(), key=lambda r: (r["day"], r["order_id"]))
    return len(rows), rows[:LIMIT]


def missing_items(conn, workspace, stores: list[dict], currency, start, end, kind) -> dict:
    """{"total", "items"} for one kind; fees stay Decimal (formatted by the API)."""
    if not stores:
        return {"total": 0, "items": []}
    book = report.build_book(conn, workspace, stores, start, end, currency, "order")
    if kind == "cogs":
        excluded = dict.fromkeys(merged_variant_ids(conn, workspace), "merged")
        excluded |= dict.fromkeys(hidden_variant_ids(conn, workspace), "hidden")
        total, rows, others = cogs_rows(book.cells, excluded, book.labels)
        names = {s["id"]: s["name"] for s in stores}
        params = {"ws": workspace, "stores": [s["id"] for s in stores], "from": start, "to": end}
        unmapped = [
            r | {"store_id": str(r["store_id"]), "store": names.get(r["store_id"])}
            for r in quality_repo.unmapped_skus(conn, params)
        ]
        others = [r for r in others if r["note"] != "unmapped"]  # listed per SKU in `unmapped`
        return {"total": total, "items": rows, "others": others, "unmapped": unmapped}
    total, rows = order_rows(book.cells, kind)
    heads = report.order_headers(conn, workspace, [r["order_id"] for r in rows])
    for r in rows:
        h = heads.get(r["order_id"], {})
        r["order_ref"] = order_label(h.get("order_name"), h.get("external_order_id"))
    return {"total": total, "items": rows}


async def data_quality_items(db, workspace, user_id, f, kind: str) -> dict:
    """Same scope and period as /data-quality."""

    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user_id, f.entity, f.channel, f.store, f.currency
        )
        first = report.first_day(conn, workspace, stores)
        start, end = report.resolve_period(f.period, today, first, f.start, f.end)
        found = missing_items(conn, workspace, stores, currency, start, end, kind)
        found["stores"] = [{"id": str(s["id"]), "name": s["name"]} for s in stores]
        return {"kind": kind, "from": start, "to": end, "currency": currency} | found

    async with db.transaction(workspace) as session:
        return await session.run_sync(build)
