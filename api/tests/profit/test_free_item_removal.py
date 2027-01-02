# ruff: noqa: E501
"""Free-item removals are not returns (CALC-053 % refunds, CALC-077, CALC-009). Shopify records
taking a zero-priced line (gift, subscription placeholder) off an order as a refund line that
moves no money; it stays in the ledger but is not a returned unit. A paid item returned with no
money (an exchange) still counts. Synthetic data against PostgreSQL 16."""

import os
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ledger.service.demo_seed import seed_demo
from app.profit.repo import read, refunds
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]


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
    ws = uuid4()
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name) VALUES (:id,'SYNTH free items')"), {"id": ws}
        )
        seed_demo(c, ws, date(2026, 11, 20), days=30)
        line = (
            c.execute(
                text("""SELECT l.*, h.store_id, h.order_ts FROM ledger.order_line l
                        JOIN ledger.order_header h ON h.id = l.order_id
                        WHERE l.workspace_id = :ws AND l.item_price > 0
                        ORDER BY h.order_ts DESC LIMIT 1"""),
                {"ws": ws},
            )
            .mappings()
            .one()
        )
        template = c.execute(
            text(
                "SELECT raw_payload_id, revision_id FROM ledger.refund_event WHERE workspace_id = :ws LIMIT 1"
            ),
            {"ws": ws},
        ).one()
        free = uuid4()
        c.execute(
            text("""INSERT INTO ledger.order_line(id, workspace_id, order_id, external_line_id, channel_sku,
                      qty_ordered, item_price, currency, revision_id)
                    VALUES (:id, :ws, :order, 'SYNTH-FREE-LINE', 'SYNTH-FREE-GIFT', 1, 0, :ccy, :rev)"""),
            {
                "id": free,
                "ws": ws,
                "order": line["order_id"],
                "ccy": line["currency"],
                "rev": line["revision_id"],
            },
        )
        ids = {}
        for key, line_id, condition in (
            ("free", free, "UNSELLABLE"),  # free gift taken off the order: not a return
            ("exchange", line["id"], "SELLABLE"),  # paid item back, no money: still a return
        ):
            ids[key] = c.execute(
                text("""INSERT INTO ledger.refund_event(workspace_id, store_id, order_id, order_line_id,
                          external_refund_id, posted_ts, qty, refunded_amount, currency, return_condition,
                          raw_payload_id, revision_id)
                        VALUES (:ws, :store, :order, :line, :ext, :ts, 1, 0, :ccy, :cond, :raw, :rev)
                        RETURNING id"""),
                {
                    "ws": ws,
                    "store": line["store_id"],
                    "order": line["order_id"],
                    "line": line_id,
                    "ext": f"SYNTH-REFUND-{key}",
                    "ts": line["order_ts"],
                    "ccy": line["currency"],
                    "cond": condition,
                    "raw": template.raw_payload_id,
                    "rev": template.revision_id,
                },
            ).scalar_one()
    yield {
        "engine": engine,
        "ws": ws,
        "store": line["store_id"],
        "order": line["order_id"],
        "ids": ids,
    }
    engine.dispose()


@pytest.mark.req("REQ-031")
def test_free_item_removal_is_not_a_returned_unit(db):
    with db["engine"].connect() as c:
        rows = refunds.refund_rows(
            c, db["ws"], [db["store"]], date(2026, 10, 1), date(2026, 11, 30)
        )
        listed = {r["id"] for r in rows}
        assert db["ids"]["exchange"] in listed  # an exchange of a paid item still counts
        assert db["ids"]["free"] not in listed  # the removed free gift does not
        returns = read.return_lines(
            c, db["ws"], [db["store"]], date(2026, 10, 1), date(2026, 11, 30)
        )
        mine = [r for r in returns if r["order_id"] == db["order"]]
        assert sum(r["items"] for r in mine) >= 1
        aggregates = read.refund_aggregates(
            c, db["ws"], [db["store"]], date(2026, 10, 1), date(2026, 11, 30)
        )
        # the free line has no variant: had it been counted it would appear as a null-variant row
        assert not [a for a in aggregates if a["variant_id"] is None and a["qty"]]


@pytest.mark.req("REQ-031")
def test_the_removed_free_unit_is_not_sold_and_carries_no_cogs(db):
    """The placeholder never shipped: it leaves units (CALC-009) and COGS (CALC-005) as well as
    the returns, and a line with nothing shipped is not a missing cost."""
    period = (date(2026, 10, 1), date(2026, 11, 30))
    with db["engine"].connect() as c:
        lines = read.line_aggregates(c, db["ws"], [db["store"]], *period)
        free = [r for r in lines if r["channel_sku"] == "SYNTH-FREE-GIFT"]
        assert free and all(r["units"] == 0 and r["cogs_missing"] == 0 for r in free)
        costs = read.order_cost_lines(c, db["ws"], [db["store"]], *period)
        mine = [r for r in costs if r["order_id"] == db["order"]]
        assert 0 in {r["qty"] for r in mine}  # the free line
        assert any(r["qty"] > 0 for r in mine)  # the paid line still ships
        # the refunds report's units sold (CALC-053 denominator) use the same shipped units
        sold = refunds.units_sold(c, db["ws"], [db["store"]], *period)
        assert sold == sum(r["units"] for r in lines)


@pytest.mark.req("REQ-031")
def test_the_free_removal_stays_in_the_ledger(db):
    with db["engine"].connect() as c:
        kept = c.execute(
            text("SELECT count(*) FROM ledger.refund_event WHERE id = :id"),
            {"id": db["ids"]["free"]},
        ).scalar_one()
    assert kept == 1  # evidence is never deleted; only the projection leaves it out


@pytest.mark.req("REQ-081")
def test_lineage_sources_do_not_count_the_free_removal(db):
    from app.profit.repo import lineage

    period = (date(2026, 10, 1), date(2026, 11, 30))
    with db["engine"].connect() as c:
        listed = refunds.refund_rows(c, db["ws"], [db["store"]], *period)
        counted = lineage.sources(c, db["ws"], [{"id": db["store"]}], *period)["refunds"]
    # the drawer counts the same refund rows the report lists: the exchange, not the free gift
    assert counted == len({r["id"] for r in listed})


@pytest.mark.req("REQ-031")
@pytest.mark.parametrize(
    ("name", "external_id", "label"),
    [
        ("#1001", "gid://shopify/Order/5501", "#1001"),  # stored order name wins
        (None, "gid://shopify/Order/5501", "#5501"),  # no name stored: the gid's numeric tail
        (None, "SYNTH-IN-20261001-01", "SYNTH-IN-20261001-01"),  # readable ids stay as they are
        (None, None, None),  # refund without an order
    ],
)
def test_refunds_show_an_order_reference_not_a_gid(name, external_id, label):
    from app.profit.service.refunds import order_label

    assert order_label(name, external_id) == label


@pytest.mark.req("REQ-031")
def test_refund_rows_carry_the_order_reference_next_to_the_id(db):
    from app.profit.service.refunds import order_label

    period = (date(2026, 10, 1), date(2026, 11, 30))
    with db["engine"].connect() as c, c.begin() as tx:
        c.execute(
            text("""UPDATE ledger.order_header SET external_order_id = 'gid://shopify/Order/5501'
                    WHERE id = :id"""),
            {"id": db["order"]},
        )
        row = next(
            r
            for r in refunds.refund_rows(c, db["ws"], [db["store"]], *period)
            if r["id"] == db["ids"]["exchange"]
        )
        assert row["external_order_id"] == "gid://shopify/Order/5501"  # kept for lineage
        assert order_label(row["order_name"], row["external_order_id"]) == "#5501"  # no name yet
        c.execute(
            text("UPDATE ledger.order_header SET order_name = '#1001' WHERE id = :id"),
            {"id": db["order"]},
        )
        named = next(
            r
            for r in refunds.refund_rows(c, db["ws"], [db["store"]], *period)
            if r["id"] == db["ids"]["exchange"]
        )
        assert order_label(named["order_name"], named["external_order_id"]) == "#1001"
        tx.rollback()
