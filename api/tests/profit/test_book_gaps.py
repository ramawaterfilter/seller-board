# ruff: noqa: E501
"""LLD gaps of the profit book build (docs/lld/profit-book-build.md §7): B2B free-of-charge units
with unknown cost (CALC-095 / CALC-096, GV-018), store-timezone day bucketing in LOCAL_DAY
(spec §3 time rules), the 93-day daily P&L limit and the YoY 29 Feb mapping (REQ-118).
Synthetic data against PostgreSQL 16; the views are called directly inside one read
transaction, exactly as profit/api/common.py::run does, so the dicts are the wire bodies."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from app.b2b.service import invoices, workflow
from app.b2b.service.demo import seed_b2b
from app.errors import AppError
from app.inventory.service.demo import seed_inventory
from app.ledger.service.demo_seed import seed_demo
from app.platform.http.report_query import Filters
from app.profit.repo import read
from app.profit.service import periods, views
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
AS_OF = date(2026, 10, 20)
FOC_DAY = date(2026, 10, 15)
pytestmark = pytest.mark.db

# Orders just across local midnight, after the seeded window (no other sales on these days).
# Kolkata (UTC+05:30): 00:15 local on 11 Nov is still 10 Nov in UTC.
# New York (UTC-05:00 in November): 23:50 local on 10 Nov is already 11 Nov in UTC.
TZ_ORDERS = {
    "IN": (datetime(2026, 11, 11, 0, 15, tzinfo=ZoneInfo("Asia/Kolkata")), date(2026, 11, 11)),
    "US": (
        datetime(2026, 11, 10, 23, 50, tzinfo=ZoneInfo("America/New_York")),
        date(2026, 11, 10),
    ),
}


@pytest.fixture(scope="module")
def db():
    url = os.environ.get("RCI_TEST_DATABASE_URL")
    if not url:
        pytest.skip("RCI_TEST_DATABASE_URL not configured; needs real PostgreSQL")
    assert make_url(url).host in {"localhost", "127.0.0.1"}
    old = os.environ.get("RCI_DATABASE_URL")
    os.environ["RCI_DATABASE_URL"] = url
    try:
        command.upgrade(Config(str(ROOT / "api/alembic.ini")), "head")
    finally:
        if old is None:
            os.environ.pop("RCI_DATABASE_URL", None)
        else:
            os.environ["RCI_DATABASE_URL"] = old
    engine = create_engine(make_url(url), hide_parameters=True)
    ws, role = uuid4(), uuid4()
    users = {name: uuid4() for name in ("maker", "checker", "reader")}
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name) VALUES (:id,'SYNTH book gaps')"), {"id": ws}
        )
        c.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": ws},
        )
        for name, uid in users.items():
            c.execute(
                text(
                    "INSERT INTO ws.\"user\"(id,email,display_name,password_hash) VALUES (:id,:e,:n,'x')"
                ),
                {"id": uid, "e": f"{name}-{uid}@example.test", "n": f"SYNTH {name}"},
            )
        c.execute(
            text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                    product_scope,market_scope) VALUES (:ws,:u,:r,'profit.read','*','*')"""),
            {"ws": ws, "u": users["reader"], "r": role},
        )
        seed_demo(c, ws, AS_OF, days=60)  # candle COGS would start on day 90: never, here
        seed_inventory(c, ws, AS_OF, days=60)
        seeded = seed_b2b(c, ws, users["maker"], users["checker"])
        ref = c.execute(
            text("""SELECT (SELECT id FROM cost.product_variant WHERE workspace_id=:ws AND variant_sku='SKU-GF-17L'),
                           (SELECT id FROM cost.product_variant WHERE workspace_id=:ws AND variant_sku='SKU-CANDLE-2'),
                           (SELECT id FROM inv.warehouse WHERE workspace_id=:ws AND code='WH-IN-FACTORY')"""),
            {"ws": ws},
        ).one()
        paid, candle, wh = ref
        # one posted invoice: a paid line with known cost + a free sample whose cost is unknown
        inv = invoices.create_draft(
            c,
            ws,
            users["maker"],
            {
                "customer_id": seeded["customers"]["C-001"],
                "doc_date": FOC_DAY,
                "lines": [
                    {
                        "variant_id": paid,
                        "warehouse_id": wh,
                        "hsn": "842121",
                        "qty": Decimal(2),
                        "list_price": Decimal("4200"),
                        "disc_pct": Decimal("0"),
                    },
                    {
                        "variant_id": candle,
                        "warehouse_id": wh,
                        "hsn": "842199",
                        "qty": Decimal(3),
                        "list_price": Decimal("900"),
                        "disc_pct": Decimal("0"),
                        "foc": True,
                    },
                ],
                "external_ref_type": "customer_po",
                "external_ref": "SYNTH-PO-FOC",
            },
        )
        workflow.approve(c, ws, users["checker"], inv["id"], 1)
        workflow.post(c, ws, users["checker"], inv["id"], 2, None)
        # timezone orders: copies of a counted seeded order of each store, re-stamped
        stores = dict(
            c.execute(
                text(
                    "SELECT market, id FROM ws.store WHERE workspace_id=:ws AND channel='shopify'"
                ),
                {"ws": ws},
            ).all()
        )
        tz_orders = {}
        for market, (ts, _) in TZ_ORDERS.items():
            template = c.execute(
                text(f"""SELECT h.id FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id
                        WHERE h.workspace_id = :ws AND h.store_id = :store AND NOT {read.EXCLUDED}
                        ORDER BY h.order_ts DESC LIMIT 1"""),
                {"ws": ws, "store": stores[market]},
            ).scalar_one()
            new = uuid4()
            c.execute(
                text("""INSERT INTO ledger.order_header
                        SELECT (jsonb_populate_record(h, jsonb_build_object(
                            'id', CAST(:id AS uuid), 'external_order_id', CAST(:ext AS text),
                            'order_ts', CAST(:ts AS timestamptz), 'processed_ts', CAST(:ts AS timestamptz)))).*
                        FROM ledger.order_header h WHERE h.id = :tmpl"""),
                {"id": new, "ext": f"SYNTH-TZ-{market}", "ts": ts, "tmpl": template},
            )
            c.execute(
                text("""INSERT INTO ledger.order_line
                        SELECT (jsonb_populate_record(l, jsonb_build_object(
                            'id', gen_random_uuid(), 'order_id', CAST(:id AS uuid)))).*
                        FROM ledger.order_line l WHERE l.order_id = :tmpl"""),
                {"id": new, "tmpl": template},
            )
            units = c.execute(
                text("SELECT sum(qty_ordered) FROM ledger.order_line WHERE order_id = :id"),
                {"id": new},
            ).scalar_one()
            tz_orders[market] = {"store": stores[market], "units": int(units)}
    yield {
        "engine": engine,
        "ws": ws,
        "user": {"id": users["reader"]},
        "candle": candle,
        "b2b_store": seeded["store"],
        "tz": tz_orders,
    }
    engine.dispose()


def _view(db, fn, *args, **filters):
    with db["engine"].begin() as c:
        c.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(db["ws"])})
        return fn(c, db["ws"], db["user"], Filters(**filters), *args)


def _day(db, view, day: date, **filters):
    return _view(db, view, period="custom", start=day, end=day, **filters)


FOC = {"channel": "b2b", "currency": "INR"}


@pytest.mark.req("REQ-112")
def test_b2b_foc_with_unknown_cost_is_flagged_cogs_missing(db):
    """Preconditions of the bug test below, and what already holds: the free sample has no cost
    batch on the document day, the book flags COGS_MISSING, the status is incomplete, and the
    paid line is still shown as a sale (CALC-095: FOC units are never Sales)."""
    with db["engine"].connect() as c:
        known = c.execute(
            text("""SELECT count(*) FROM cost.cost_batch WHERE workspace_id = :ws AND variant_id = :v
                    AND currency = 'INR' AND deleted_at IS NULL AND receipt_date <= :d"""),
            {"ws": db["ws"], "v": db["candle"], "d": FOC_DAY},
        ).scalar_one()
    assert known == 0
    m = _day(db, views.summary, FOC_DAY, **FOC)["metrics"]
    assert "COGS_MISSING" in m["flags"] and m["status"] == "incomplete"
    assert m["units"] == 2 and m["orders"] == 1  # the 3 free units are not sold units
    assert Decimal(m["net_sales"]["amount"]) == Decimal("8400")  # 2 x 4200; FOC not in Sales


@pytest.mark.xfail(
    strict=True,
    reason=(
        "BUG: profit/service/book.py::add_b2b sets variable_expenses = ZERO (not None) for B2B "
        "FOC units with unknown cost and only adds COGS_MISSING; Components.variable_expenses is "
        "never None and pnl.compat_lines / cm_lines / metrics sum it as 0, and "
        "report_query.money only nulls on value None or FX_MISSING, so 'expenses' goes out as "
        "'0.0000' and net_profit as a number (GV-018: missing cost -> null, never a silent zero)"
    ),
)
@pytest.mark.req("REQ-112")
def test_b2b_foc_with_unknown_cost_is_null_on_the_wire_never_zero(db):
    body = _day(db, views.summary, FOC_DAY, **FOC)
    m = body["metrics"]
    assert "COGS_MISSING" in m["flags"]
    assert m["expenses"] is None  # the free-goods cost is unknown, not 0
    assert m["net_profit"] is None and m["roi"] is None
    cm = _view(
        db, views.pnl_table, "day", "cm", "none", period="custom", start=FOC_DAY, end=FOC_DAY, **FOC
    )
    rows = {r["line"]: r["total"] for r in cm["rows"]}
    assert rows["variable_expenses"] is None and rows["net_profit"] is None


@pytest.mark.req("REQ-013")
@pytest.mark.req("REQ-004")
@pytest.mark.parametrize("market", ["IN", "US"])
def test_order_near_local_midnight_lands_on_the_store_local_day(db, market):
    ts, local_day = TZ_ORDERS[market]
    utc_day = ts.astimezone(UTC).date()
    assert utc_day != local_day  # the fixture really straddles the UTC date line
    order = db["tz"][market]
    store = {"store": str(order["store"])}
    on_local = _day(db, views.summary, local_day, **store)["metrics"]
    on_utc = _day(db, views.summary, utc_day, **store)["metrics"]
    assert (on_local["orders"], on_local["units"]) == (1, order["units"])
    assert (on_utc["orders"], on_utc["units"]) == (0, 0)  # period filter boundary is local
    assert Decimal(on_local["sales"]["amount"]) > 0
    # P&L by day: the sale sits in the store-local day's column, none in the UTC day's
    first, last = sorted((local_day, utc_day))
    table = _view(
        db,
        views.pnl_table,
        "day",
        "compat",
        "none",
        period="custom",
        start=first,
        end=last,
        **store,
    )
    sales = next(r for r in table["rows"] if r["line"] == "sales")
    by_day = dict(zip(table["columns"], sales["values"], strict=True))
    assert Decimal(by_day[local_day.isoformat()]["amount"]) == Decimal(on_local["sales"]["amount"])
    assert utc_day.isoformat() not in by_day or Decimal(by_day[utc_day.isoformat()]["amount"]) == 0


@pytest.mark.req("REQ-013")
def test_daily_pnl_is_limited_to_93_days(db):
    store = {"store": str(db["tz"]["IN"]["store"])}
    ok = _view(
        db, views.pnl_table, "day", "compat", "none", period="custom",
        start=date(2026, 8, 1), end=date(2026, 11, 1), **store,
    )  # fmt: skip
    assert len(ok["columns"]) <= 93
    with pytest.raises(AppError) as err:
        _view(
            db, views.pnl_table, "day", "compat", "none", period="custom",
            start=date(2026, 8, 1), end=date(2026, 11, 2), **store,
        )  # fmt: skip
    assert err.value.code == "VALIDATION_ERROR" and err.value.status == 400


@pytest.mark.req("REQ-118")
def test_yoy_maps_29_february_to_28_february():
    assert periods.compare_range(date(2028, 2, 1), date(2028, 2, 29), "yoy") == (
        date(2027, 2, 1),
        date(2027, 2, 28),
    )
    assert periods.compare_range(date(2028, 2, 29), date(2028, 3, 1), "yoy") == (
        date(2027, 2, 28),
        date(2027, 3, 1),
    )
    assert periods.compare_range(date(2026, 3, 1), date(2026, 3, 3), "previous") == (
        date(2026, 2, 26),
        date(2026, 2, 28),
    )
