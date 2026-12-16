"""Inventory planner and stock reconciliation (WP-15; SCR-060, SCR-064). Units from the
inventory snapshots, sales units from the ledger, prices and profit per unit from the profit
engine (trailing 30 days, same allocation as the product table), COGS from the latest batch.
ponytail: computed on read per request; materialize per day when volume grows."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from app.inventory.domain import planner as calc
from app.inventory.repo import read
from app.profit.domain import pnl
from app.profit.service import report

STALE_DAYS = 2  # a snapshot older than this is flagged STALE


def visible_warehouses(conn, workspace, stores: list[dict], warehouse: str = "") -> list[dict]:
    ids = {s["id"] for s in stores}
    return [
        w
        for w in read.warehouses(conn, workspace)
        if (not w["stores"] or ids & set(w["stores"]))
        and (not warehouse or str(w["id"]) == warehouse)
    ]


def _unit_economics(conn, workspace, stores_by_id, wh, today, currency) -> dict:
    """Variant -> (price per unit incl. tax, net profit per unit) over the trailing 30 days for
    the stores this warehouse fulfils; None when there were no sales or COGS is missing."""
    stores = [stores_by_id[s] for s in wh["stores"] if s in stores_by_id]
    if not stores:
        return {}
    book = report.build_book(conn, workspace, stores, today - timedelta(days=29), today, currency)
    out = {}
    for row in report.products(book, "sku"):
        c, units = row["components"], row["components"].units
        if row["key"] in ("unallocated", "unmapped") or not units or "FX_MISSING" in c.flags:
            continue
        np = pnl.compat_lines(c)["net_profit"]
        out[row["key"]] = (pnl.sales(c) / units, None if np is None else np / units)
    return out


def planner(conn, workspace, stores: list[dict], currency: str, today: date, warehouse: str = ""):
    whs = visible_warehouses(conn, workspace, stores, warehouse)
    ids = [w["id"] for w in whs]
    if not ids:
        return [], whs
    stores_by_id = {s["id"]: s for s in stores}
    fx = report.fx_table(conn, workspace)
    since = today - timedelta(days=max(calc.WINDOWS) - 1)
    sold: dict = defaultdict(int)
    for r in read.units_sold(conn, workspace, ids, since, today):
        sold[(r["warehouse_id"], r["variant_id"], r["day"])] += int(r["units"])
    oos: dict = defaultdict(set)
    for r in read.oos_days(conn, workspace, ids, since, today):
        oos[(r["warehouse_id"], r["variant_id"])].add(r["day"])
    pipe = {(r["warehouse_id"], r["variant_id"]): r for r in read.pipeline(conn, workspace, ids)}
    settings = read.settings(conn, workspace)
    costs: dict = {}
    for r in read.unit_costs(conn, workspace, today):
        costs[(r["variant_id"], r["store_id"])] = r
    rows = []
    for wh in whs:
        econ = _unit_economics(conn, workspace, stores_by_id, wh, today, currency)
        for s in [x for x in read.latest_stock(conn, workspace, [wh["id"]], today)]:
            key = (wh["id"], s["variant_id"])
            st = settings.get(s["variant_id"], {})
            mfg, ship = st.get("mfg_days", 30), st.get("ship_days", 10)
            buffer, target = st.get("buffer_days", 5), st.get("target_days", 60)
            weights = [Decimal(w) for w in st.get("weights") or calc.DEFAULT_WEIGHTS]
            windows = []
            for days in calc.WINDOWS:
                span = [today - timedelta(days=i) for i in range(days)]
                units = sum(sold[(wh["id"], s["variant_id"], d)] for d in span)
                out = sum(1 for d in span if d in oos[key])
                windows.append((days, units, days - out))
            season = Decimal(st.get("season", 1))
            velocity = calc.weighted_velocity(windows, weights, season)
            growth = Decimal(st.get("growth_pct", 0))
            p = pipe.get(key, {})
            ordered, incoming = int(p.get("ordered", 0)), int(p.get("incoming", 0))
            available, reserved = s["available"], s["reserved"]
            cover = calc.days_of_cover(available, reserved, velocity)
            next_order = calc.days_until_next_order(
                available,
                reserved,
                incoming,
                ordered,
                velocity,
                mfg,
                ship,
                buffer,
                pipeline=st.get("pipeline_basis", False),
            )
            lead = mfg + ship + buffer
            reorder = 0
            if velocity:
                raw = calc.reorder_raw(
                    velocity,
                    lead + target,
                    available + reserved + incoming + ordered,
                    st.get("safety_stock", 0),
                    growth,
                )
                reorder = calc.round_up(raw, st.get("carton"), st.get("moq"))
            batch = next(
                (
                    costs[(s["variant_id"], sid)]
                    for sid in wh["stores"]
                    if (s["variant_id"], sid) in costs
                ),
                costs.get((s["variant_id"], None)),
            )
            unit_cost = None
            if batch:
                found = fx.rate(batch["currency"], currency, today)
                unit_cost = None if found is None else Decimal(batch["unit_cost"]) * found[0]
            price, profit = econ.get(str(s["variant_id"]), (None, None))
            on_hand = available + reserved
            value = calc.stock_value(on_hand, unit_cost, price, profit)
            risk = calc.at_risk(reorder, unit_cost, velocity, price, profit, lead, cover)
            oos_90 = sum(1 for d in oos[key] if d > today - timedelta(days=90))
            if not velocity:
                status = "NO_SALES"
            elif next_order is not None and next_order <= 0:
                status = "REORDER_NOW"
            elif next_order is not None and next_order <= 14:
                status = "REORDER_SOON"
            else:
                status = "OK"
            flags = ["STALE"] if (today - s["day"]).days > STALE_DAYS else []
            rows.append(
                {
                    "warehouse_id": wh["id"],
                    "warehouse": wh["code"],
                    "variant_id": s["variant_id"],
                    "sku": s["sku"],
                    "title": s["title"],
                    "as_of": s["day"],
                    "available": available,
                    "reserved": reserved,
                    "damaged": s["damaged"],
                    "prep": s["prep"],
                    "incoming": incoming,
                    "ordered": ordered,
                    "velocity": velocity,
                    "days_of_cover": cover,
                    "days_until_next_order": next_order,
                    "lead_days": lead,
                    "target_days": target,
                    "reorder_qty": reorder,
                    "status": status,
                    "unit_cost": unit_cost,
                    "price": price,
                    "profit_per_unit": profit,
                    **value,
                    **risk,
                    "oos_days_90": oos_90,
                    "missed_profit": calc.missed_profit(oos_90, velocity, profit),
                    "profit_forecast_30": calc.profit_forecast(velocity, available, profit),
                    "supplier": st.get("supplier"),
                    "flags": flags,
                }
            )
    order = {"REORDER_NOW": 0, "REORDER_SOON": 1, "OK": 2, "NO_SALES": 3}
    rows.sort(
        key=lambda r: (order[r["status"]], r["days_until_next_order"] or Decimal(10**6), r["sku"])
    )
    return rows, whs


def reconciliation(conn, workspace, warehouses: list[dict], start: date, end: date) -> list[dict]:
    """CALC-040 per warehouse and product over [start, end]: the stock count at the close
    before `start` + received − shipped (ledger units) − removed ± adjustments vs the
    reported close. Without a count before the period, it starts from the first count
    inside it (that day's close) and counts flows after it."""
    ids = [w["id"] for w in warehouses]
    if not ids:
        return []
    opening = {
        (r["warehouse_id"], r["variant_id"]): r
        for r in read.on_hand_at(conn, workspace, ids, start - timedelta(days=1))
    }
    for r in read.first_counts(conn, workspace, ids, start, end):
        opening.setdefault((r["warehouse_id"], r["variant_id"]), r)
    closing = {
        (r["warehouse_id"], r["variant_id"]): r for r in read.on_hand_at(conn, workspace, ids, end)
    }
    moved: dict = defaultdict(int)
    for r in read.movements(conn, workspace, ids, start, end):
        o = opening.get((r["warehouse_id"], r["variant_id"]))
        if o is None or r["day"] > o["day"]:
            moved[(r["warehouse_id"], r["variant_id"], r["kind"])] += int(r["qty"])
    shipped: dict = defaultdict(int)
    for r in read.units_sold(conn, workspace, ids, start, end):
        key = (r["warehouse_id"], r["variant_id"])
        o = opening.get(key)
        if o is None or r["day"] > o["day"]:
            shipped[key] += int(r["units"])
    labels = read.variant_labels(conn, workspace)
    codes = {w["id"]: w["code"] for w in warehouses}
    out = []
    for key in sorted(
        set(opening) | set(closing), key=lambda k: (codes[k[0]], labels[k[1]]["sku"])
    ):
        wh, v = key
        open_, close = opening.get(key), closing.get(key)
        flows = {k: moved[(wh, v, k)] for k in ("received", "removed", "adjust")}
        reported = close["on_hand"] if close and open_ and close["day"] >= open_["day"] else None
        res = calc.reconcile(
            open_["on_hand"] if open_ else 0,
            flows["received"],
            shipped[key],
            flows["removed"],
            flows["adjust"],
            reported,
        )
        out.append(
            {
                "warehouse": codes[wh],
                "warehouse_id": wh,
                "variant_id": v,
                "sku": labels[v]["sku"],
                "title": labels[v]["title"],
                "open": open_["on_hand"] if open_ else 0,
                "opened_on": open_["day"] if open_ else None,
                **flows,
                "shipped": shipped[key],
                "close_reported": reported,
                **res,
            }
        )
    return out


def warehouses(conn, workspace) -> list[dict]:
    return read.warehouses(conn, workspace)


def snapshots(conn, workspace, warehouse_id, variant_id, since: date, until: date):
    return read.snapshots(conn, workspace, warehouse_id, variant_id, since, until)


# --- request use cases (one transaction each; the router maps the result to the wire) -------
async def _run(db, workspace, fn):
    async with db.transaction(workspace) as session:
        return await session.run_sync(fn)


def _scope(conn, workspace, user_id, f):
    """f: report filters (entity, channel, store, currency, period, start, end)."""
    return report.context(conn, workspace, user_id, f.entity, f.channel, f.store, f.currency)


async def planner_page(db, workspace, user_id, f, warehouse: str):
    """SCR-060 rows and visible warehouses with the report currency and business day."""

    def build(conn):
        stores, currency, today = _scope(conn, workspace, user_id, f)
        rows, whs = planner(conn, workspace, stores, currency, today, warehouse)
        return rows, whs, currency, today

    return await _run(db, workspace, build)


async def history_page(db, workspace, user_id, f, warehouse: str, variant: str):
    """SCR-064: (from, to, reconciliation rows, daily series, visible warehouses); the series
    only when both a warehouse and a product are given."""

    def build(conn):
        stores, _, today = _scope(conn, workspace, user_id, f)
        first = report.first_day(conn, workspace, stores)
        start, end = report.resolve_period(f.period, today, first, f.start, f.end)
        whs = visible_warehouses(conn, workspace, stores, warehouse)
        rows = reconciliation(conn, workspace, whs, start, end)
        series = []
        if warehouse and variant and whs:
            series = snapshots(conn, workspace, whs[0]["id"], variant, start, end)
        return start, end, rows, series, whs

    return await _run(db, workspace, build)


async def warehouse_list(db, workspace) -> list[dict]:
    return await _run(db, workspace, lambda conn: warehouses(conn, workspace))
