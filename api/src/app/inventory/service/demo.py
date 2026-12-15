"""Synthetic inventory for the demo / test workspaces (replica M6b). Deterministic and
idempotent; derived from the already-seeded sales ledger so stock, velocity, stock-outs and
reconciliation agree: physical stock falls by the units sold each day and rises on
replenishment receipts. Two deliberate demo effects: SKU-CANDLE-2 in the UK 3PL is
re-ordered late (a few stock-out days -> missed profit) and 3 units of SKU-GF-17L go missing
in the factory on one day (reconciliation shows SHRINKAGE_OR_ERROR). Sales beyond physical
stock on a stock-out day are booked as a signed 'adjust' movement so the books still close.
"""

import math
from collections import defaultdict
from datetime import date, timedelta
from uuid import NAMESPACE_URL, uuid5

from sqlalchemy import text

NS = uuid5(NAMESPACE_URL, "rci:synthetic:inventory")
WAREHOUSES = {  # market -> (code, name, kind)
    "IN": ("WH-IN-FACTORY", "Rama Factory (SYNTH)", "factory"),
    "UK": ("WH-UK-3PL", "UK 3PL (SYNTH)", "3pl"),
    "US": ("WH-US-3PL", "US 3PL (SYNTH)", "3pl"),
    "EU": ("WH-EU-3PL", "EU 3PL (SYNTH)", "3pl"),
}


def _id(workspace, *parts) -> str:
    return str(uuid5(NS, ":".join([str(workspace), *map(str, parts)])))


def seed_inventory(conn, workspace, as_of: date, days: int = 365) -> int:
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace)})
    start = as_of - timedelta(days=days - 1)
    stores = conn.execute(
        text("SELECT id, market FROM ws.store WHERE workspace_id = :ws"), {"ws": workspace}
    ).all()
    variants = dict(
        conn.execute(
            text("SELECT id, variant_sku FROM cost.product_variant WHERE workspace_id = :ws"),
            {"ws": workspace},
        ).all()
    )
    wh_of_store = {}
    for store_id, market in stores:
        code, name, kind = WAREHOUSES[market]
        wh = _id(workspace, "warehouse", code)
        conn.execute(
            text("""INSERT INTO inv.warehouse (id, workspace_id, code, name, kind)
                    VALUES (:id, :ws, :code, :name, :kind) ON CONFLICT DO NOTHING"""),
            {"id": wh, "ws": workspace, "code": code, "name": name, "kind": kind},
        )
        conn.execute(
            text("""INSERT INTO inv.fulfilment_source (store_id, workspace_id, warehouse_id)
                    VALUES (:s, :ws, :wh) ON CONFLICT DO NOTHING"""),
            {"s": store_id, "ws": workspace, "wh": wh},
        )
        wh_of_store[store_id] = wh
    factory = _id(workspace, "warehouse", "WH-IN-FACTORY")
    for source, location in (("shopify_location", "Rama Factory"), ("b2b_warehouse", "Factory")):
        conn.execute(
            text("""INSERT INTO inv.location_map (id, workspace_id, source, location, warehouse_id)
                    VALUES (:id, :ws, :src, :loc, :wh) ON CONFLICT DO NOTHING"""),
            {
                "id": _id(workspace, "map", source, location),
                "ws": workspace,
                "src": source,
                "loc": location,
                "wh": factory,
            },
        )
    sold: dict = defaultdict(int)
    for store_id, variant, day, units in conn.execute(
        text("""SELECT h.store_id, l.variant_id, ((h.order_ts) AT TIME ZONE s.timezone)::date,
                       sum(l.qty_ordered)
                FROM ledger.order_header h JOIN ledger.order_line l ON l.order_id = h.id
                JOIN ws.store s ON s.id = h.store_id
                WHERE h.workspace_id = :ws AND l.variant_id IS NOT NULL
                GROUP BY 1, 2, 3"""),
        {"ws": workspace},
    ):
        if store_id in wh_of_store and start <= day <= as_of:
            sold[(wh_of_store[store_id], variant, day)] += int(units)
    snapshots, movements = [], []
    span = [start + timedelta(days=i) for i in range((as_of - start).days + 1)]
    for wh in set(wh_of_store.values()):
        for variant, sku in variants.items():
            daily = [sold[(wh, variant, d)] for d in span]
            mean = max(sum(daily) / len(daily), 0.1)
            late = wh == _id(workspace, "warehouse", "WH-UK-3PL") and sku == "SKU-CANDLE-2"
            reorder_at, lead = (18 if late else 30) * mean, 25
            stock, pending = math.ceil(45 * mean), None
            for i, day in enumerate(span):
                if pending and pending[0] == day:
                    stock += pending[1]
                    movements.append(
                        (
                            _id(workspace, "recv", wh, variant, day),
                            wh,
                            variant,
                            day,
                            "received",
                            pending[1],
                            "SYNTH replenishment",
                        )
                    )
                    pending = None
                stock -= daily[i]
                if stock < 0:  # sold beyond tracked stock: book it so the movement closes
                    movements.append(
                        (
                            _id(workspace, "adj", wh, variant, day),
                            wh,
                            variant,
                            day,
                            "adjust",
                            -stock,
                            "SYNTH backorder from untracked stock",
                        )
                    )
                    stock = 0
                if wh == factory and sku == "SKU-GF-17L" and i == 200 and stock >= 3:
                    stock -= 3  # unexplained loss: reconciliation shows it
                if pending is None and stock <= reorder_at:
                    pending = (day + timedelta(days=lead), math.ceil(60 * mean))
                reserved = min(stock, math.ceil(mean))
                damaged = 2 if wh == factory and sku == "SKU-CANDLE-2" else 0
                snapshots.append(
                    {
                        "ws": workspace,
                        "wh": wh,
                        "v": variant,
                        "day": day,
                        "available": stock - reserved,
                        "reserved": reserved,
                        "damaged": damaged,
                    }
                )
    if snapshots:
        conn.execute(
            text("""INSERT INTO inv.stock_snapshot (workspace_id, warehouse_id, variant_id, day,
                      available, reserved, damaged, source)
                    VALUES (:ws, :wh, :v, :day, :available, :reserved, :damaged, 'synthetic')
                    ON CONFLICT DO NOTHING"""),
            snapshots,
        )
    if movements:
        conn.execute(
            text("""INSERT INTO inv.stock_movement (id, workspace_id, warehouse_id, variant_id,
                      day, kind, qty, reference)
                    VALUES (:id, :ws, :wh, :v, :day, :kind, :qty, :ref) ON CONFLICT DO NOTHING"""),
            [
                {
                    "id": m[0],
                    "ws": workspace,
                    "wh": m[1],
                    "v": m[2],
                    "day": m[3],
                    "kind": m[4],
                    "qty": m[5],
                    "ref": m[6],
                }
                for m in movements
            ],
        )
    _suppliers_and_orders(conn, workspace, variants, as_of)
    return len(snapshots)


def _suppliers_and_orders(conn, workspace, variants: dict, as_of: date) -> None:
    by_sku = {sku: v for v, sku in variants.items()}
    filters = _id(workspace, "supplier", "filters")
    candles = _id(workspace, "supplier", "candles")
    for sid, name, mfg, ship in (
        (filters, "SYNTH Filters Pvt Ltd", 30, 10),
        (candles, "SYNTH Candle Works", 20, 7),
    ):
        conn.execute(
            text("""INSERT INTO inv.supplier (id, workspace_id, name, currency, mfg_days, ship_days,
                      payment_terms)
                    VALUES (:id, :ws, :name, 'INR', :mfg, :ship, '30 days net')
                    ON CONFLICT DO NOTHING"""),
            {"id": sid, "ws": workspace, "name": name, "mfg": mfg, "ship": ship},
        )
    if "SKU-CANDLE-2" in by_sku:
        conn.execute(
            text("""INSERT INTO inv.product_setting (workspace_id, variant_id, supplier_id,
                      mfg_days,
                      ship_days, buffer_days, target_days, moq, carton)
                    VALUES (:ws, :v, :s, 20, 7, 5, 60, 48, 24) ON CONFLICT DO NOTHING"""),
            {"ws": workspace, "v": by_sku["SKU-CANDLE-2"], "s": candles},
        )
    orders = (
        ("PO-SYNTH-001", filters, "WH-IN-FACTORY", "ordered", [("SKU-GF-22L", 200, "1500", 0, 0)]),
        ("PO-SYNTH-002", candles, "WH-UK-3PL", "shipped", [("SKU-CANDLE-2", 120, "180", 120, 80)]),
    )
    for number, supplier, code, status, lines in orders:
        po = _id(workspace, "po", number)
        conn.execute(
            text("""INSERT INTO inv.purchase_order (id, workspace_id, number, supplier_id,
                      warehouse_id, status, currency, freight, ordered_on, expected_on, shipped_on)
                    VALUES (:id, :ws, :n, :s, :wh, :status, 'INR', 2400, :ordered, :expected,
                      CASE WHEN :status = 'shipped' THEN CAST(:ordered AS date) + 20 END)
                    ON CONFLICT DO NOTHING"""),
            {
                "id": po,
                "ws": workspace,
                "n": number,
                "s": supplier,
                "wh": _id(workspace, "warehouse", code),
                "status": status,
                "ordered": as_of - timedelta(days=24),
                "expected": as_of + timedelta(days=14),
            },
        )
        for sku, qty, price, shipped, received in lines:
            if sku in by_sku:
                conn.execute(
                    text("""INSERT INTO inv.purchase_order_line (id, workspace_id,
                              purchase_order_id,
                              variant_id, qty, unit_price, shipped_qty, received_qty)
                            VALUES (:id, :ws, :po, :v, :q, :p, :sh, :rc) ON CONFLICT DO NOTHING"""),
                    {
                        "id": _id(workspace, "po-line", number, sku),
                        "ws": workspace,
                        "po": po,
                        "v": by_sku[sku],
                        "q": qty,
                        "p": price,
                        "sh": shipped,
                        "rc": received,
                    },
                )
