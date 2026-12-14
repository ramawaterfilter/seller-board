"""Raw-first ledger writer and synthetic demo seed against real PostgreSQL (WP-06/07/37)."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ledger.domain.facts import Order, OrderLine, SpendDay
from app.ledger.service.demo_seed import seed_demo
from app.ledger.service.writer import StoreRef, ingest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError

ROOT = Path(__file__).resolve().parents[3]
pytestmark = pytest.mark.db
AS_OF = date(2026, 10, 20)  # 20-day window 2026-10-01..20 includes the 15th (unknown fee day)


@pytest.fixture(scope="module")
def engine():
    dsn = os.environ.get("RCI_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("RCI_TEST_DATABASE_URL is not configured; needs real PostgreSQL 16")
    url = make_url(dsn)
    assert url.host in {"localhost", "127.0.0.1"} and url.database.startswith("rci_test")
    old = os.environ.get("RCI_DATABASE_URL")
    os.environ["RCI_DATABASE_URL"] = dsn
    try:
        command.upgrade(Config(str(ROOT / "api/alembic.ini")), "head")
        engine = create_engine(url, hide_parameters=True)
        yield engine
        engine.dispose()
    finally:
        if old is None:
            os.environ.pop("RCI_DATABASE_URL", None)
        else:
            os.environ["RCI_DATABASE_URL"] = old


@pytest.fixture
def seeded(engine):
    """A fresh demo workspace seeded for 20 days inside a rolled-back transaction."""
    with engine.connect() as conn:
        tx = conn.begin()
        workspace = uuid4()
        conn.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH Demo test',true)"),
            {"id": workspace},
        )
        result = seed_demo(conn, workspace, AS_OF, days=20)
        try:
            yield conn, workspace, result
        finally:
            tx.rollback()


def counts(conn, workspace):
    return {
        table: conn.execute(
            text(f"SELECT count(*) FROM {table} WHERE workspace_id=:ws"), {"ws": workspace}
        ).scalar_one()
        for table in (
            "ing.raw_payload",
            "ledger.revision",
            "ledger.order_header",
            "ledger.order_line",
            "ledger.refund_event",
            "ledger.fee_event",
            "ads.ad_spend_day",
            "ws.currency_rate",
            "cost.cost_batch",
        )
    }


def test_seed_builds_four_stores_with_orders_fees_spend_and_fx(seeded):
    conn, workspace, result = seeded
    c = counts(conn, workspace)
    assert c["ledger.order_header"] > 40 and c["ledger.order_line"] >= c["ledger.order_header"]
    assert c["ads.ad_spend_day"] == 4 * 20
    assert c["ws.currency_rate"] == 3  # GBP, USD, EUR -> INR for October
    currencies = conn.execute(
        text("""SELECT s.market, array_agg(DISTINCT h.currency) FROM ledger.order_header h
        JOIN ws.store s ON s.id=h.store_id WHERE h.workspace_id=:ws GROUP BY s.market"""),
        {"ws": workspace},
    ).all()
    assert dict(currencies) == {"IN": ["INR"], "UK": ["GBP"], "US": ["USD"], "EU": ["EUR"]}
    assert result.unmapped_skus == set()


def test_invariant_ingest_idempotent(seeded):
    conn, workspace, _ = seeded
    before = counts(conn, workspace)
    again = seed_demo(conn, workspace, AS_OF, days=20)
    assert again.raw_written == 0 and again.duplicates > 0
    assert counts(conn, workspace) == before


@pytest.mark.req("REQ-175")
def test_every_ledger_row_has_raw_and_revision_lineage(seeded):
    conn, workspace, _ = seeded
    for table in ("ledger.order_header", "ledger.refund_event", "ledger.fee_event"):
        orphans = conn.execute(
            text(f"""
            SELECT count(*) FROM {table} t
            WHERE t.workspace_id=:ws AND (
              NOT EXISTS (SELECT 1 FROM ing.raw_payload r WHERE r.id=t.raw_payload_id)
              OR NOT EXISTS (SELECT 1 FROM ledger.revision v WHERE v.id=t.revision_id))"""),
            {"ws": workspace},
        ).scalar_one()
        assert orphans == 0, table
    lines = conn.execute(
        text("""SELECT count(*) FROM ledger.order_line l
        WHERE l.workspace_id=:ws
          AND NOT EXISTS (SELECT 1 FROM ledger.revision v WHERE v.id=l.revision_id)"""),
        {"ws": workspace},
    ).scalar_one()
    assert lines == 0


@pytest.mark.req("REQ-164")
def test_unknown_fee_code_is_unclassified_and_stays_in_totals(seeded):
    conn, workspace, result = seeded
    assert result.unclassified_fee_codes == {"PlatformAdjustmentFee"}
    rows = conn.execute(
        text("""SELECT t.pnl_line, count(*) FROM ledger.fee_event f
        JOIN ledger.fee_taxonomy t ON t.id=f.taxonomy_id
        WHERE f.workspace_id=:ws GROUP BY t.pnl_line"""),
        {"ws": workspace},
    ).all()
    assert dict(rows)["unclassified"] == 4  # one adjustment per store on the 15th
    unlinked = conn.execute(
        text(
            "SELECT count(*) FROM ledger.fee_event WHERE workspace_id=:ws AND taxonomy_id IS NULL"
        ),
        {"ws": workspace},
    ).scalar_one()
    assert unlinked == 0
    # Totals: ledger fee sum equals the sum of the raw fee bodies (nothing dropped).
    ledger_sum, raw_sum = conn.execute(
        text("""SELECT
        (SELECT sum(amount) FROM ledger.fee_event WHERE workspace_id=:ws),
        (SELECT sum((body->>'amount')::numeric) FROM ing.raw_payload
          WHERE workspace_id=:ws AND object_type='synthetic_fee')"""),
        {"ws": workspace},
    ).one()
    assert ledger_sum == raw_sum and ledger_sum < 0


def test_late_candle_cogs_leaves_early_sales_without_a_batch(seeded):
    conn, workspace, _ = seeded
    covered = conn.execute(
        text("""SELECT count(*) FROM cost.cost_batch b
        JOIN cost.product_variant v ON v.id=b.variant_id
        WHERE b.workspace_id=:ws AND v.variant_sku='SKU-CANDLE-2' AND b.receipt_date <= :as_of"""),
        {"ws": workspace, "as_of": AS_OF},
    ).scalar_one()
    assert covered == 0  # cogs_missing for candles in this window (GV-018), never zero cost
    others = conn.execute(
        text("""SELECT count(DISTINCT v.variant_sku) FROM cost.cost_batch b
        JOIN cost.product_variant v ON v.id=b.variant_id
        WHERE b.workspace_id=:ws AND b.receipt_date <= :as_of AND b.currency='INR'"""),
        {"ws": workspace, "as_of": AS_OF},
    ).scalar_one()
    assert others == 3


def _store(conn, workspace, market="IN") -> StoreRef:
    row = conn.execute(
        text("""SELECT s.id, s.legal_entity_id, c.id FROM ws.store s
        JOIN ing.connector c ON c.store_id=s.id WHERE s.workspace_id=:ws AND s.market=:m"""),
        {"ws": workspace, "m": market},
    ).one()
    return StoreRef(row[0], workspace, "shopify", row[1], row[2])


def test_changed_order_writes_a_new_revision_superseding_the_old(seeded):
    conn, workspace, _ = seeded
    store = _store(conn, workspace)
    ts = datetime(2026, 10, 20, 6, 0, tzinfo=UTC)
    line = OrderLine("X-L1", "SKU-GF-17L", 1, Decimal("5999.00"), Decimal("915.10"))
    ingest(conn, store, [Order("SYNTH-IN-X", "paid", ts, "INR", (line,), Decimal("5999.00"))])
    ingest(
        conn,
        store,
        [Order("SYNTH-IN-X", "refunded", ts, "INR", (line,), Decimal("5999.00"))],
        cause="restatement",
    )
    rows = conn.execute(
        text("""SELECT r.revision_no, r.cause, r.supersedes_revision_id IS NOT NULL, h.status
        FROM ledger.order_header h JOIN ledger.revision r ON r.entity_id=h.id
        WHERE h.workspace_id=:ws AND h.external_order_id='SYNTH-IN-X' ORDER BY r.revision_no"""),
        {"ws": workspace},
    ).all()
    assert rows == [(1, "ingest", False, "refunded"), (2, "restatement", True, "refunded")]
    stored = conn.execute(
        text("""SELECT item_tax FROM ledger.order_line l
        JOIN ledger.order_header h ON h.id=l.order_id
        WHERE h.workspace_id=:ws AND h.external_order_id='SYNTH-IN-X'"""),
        {"ws": workspace},
    ).scalar_one()
    assert stored == Decimal("915.1000")  # exact NUMERIC(18,4), no float


@pytest.mark.req("REQ-117")
def test_api_spend_supersedes_csv_and_csv_never_overrides_api(seeded):
    conn, workspace, _ = seeded
    store = _store(conn, workspace, "UK")
    day = date(2026, 10, 3)

    def spend(amount, source):
        return SpendDay("meta_ads", "SYNTH-ADS-UK", day, Decimal(amount), "GBP", source)

    ingest(conn, store, [spend("99.00", "api")])
    ingest(conn, store, [spend("12.00", "csv_upload")])
    row = conn.execute(
        text("""SELECT spend, source, restated_at IS NOT NULL FROM ads.ad_spend_day
        WHERE workspace_id=:ws AND store_id=:store AND day=:day"""),
        {"ws": workspace, "store": store.id, "day": day},
    ).one()
    assert row == (Decimal("99.0000"), "api", True)


def test_revisions_and_fee_events_are_append_only(seeded):
    conn, workspace, _ = seeded
    for statement in (
        "UPDATE ledger.revision SET cause='replay' WHERE workspace_id=:ws",
        "DELETE FROM ledger.fee_event WHERE workspace_id=:ws",
    ):
        savepoint = conn.begin_nested()
        with pytest.raises(DBAPIError):
            conn.execute(text(statement), {"ws": workspace})
        savepoint.rollback()


def test_row_security_hides_another_workspace(seeded):
    conn, workspace, _ = seeded
    savepoint = conn.begin_nested()
    conn.execute(text("SET LOCAL ROLE app_rw"))
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(uuid4())})
    for table in (
        "ledger.order_header",
        "ledger.order_line",
        "ledger.fee_event",
        "cost.product",
        "ads.ad_spend_day",
    ):
        assert conn.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0, table
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace)})
    assert conn.execute(text("SELECT count(*) FROM ledger.order_header")).scalar_one() > 0
    assert conn.execute(text("SELECT count(*) FROM ws.channel")).scalar_one() == 7
    savepoint.rollback()
