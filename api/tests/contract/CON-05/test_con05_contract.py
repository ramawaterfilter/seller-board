"""CON-05 contract (REQ-123, WP-12): replay the recorded, post-processed GraphQL cassette through
the real ShopifyClient (only the HTTP opener is faked; no socket is opened) and `run_sync`, then
check the raw payloads and, for a store-linked connection, the normalised ledger rows.
PostgreSQL 16; synthetic data only (synth-contract shop, invented gids, @example.test user)."""

import asyncio
import io
import json
import os
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ingestion.connectors.shopify import client as client_mod
from app.ingestion.connectors.shopify.client import ShopifyClient
from app.ingestion.service import shopify as svc
from app.platform.database import Database
from app.settings import Settings
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

pytestmark = [pytest.mark.db, pytest.mark.req("REQ-123")]
ROOT = Path(__file__).resolve().parents[4]
CASSETTE = json.loads((Path(__file__).parent / "cassettes/sync_small_shop.json").read_text())
SYNTH_CREDS = {"auth_mode": "offline_token", "access_token": "synthetic-not-a-token"}


@pytest.fixture(scope="module")
def env():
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
    yield {"engine": engine, "settings": Settings(_env_file=None, env="test", database_url=url)}
    engine.dispose()


def shop(env, *, linked):
    """A workspace with one CON-05 connection to the cassette's shop (optionally store-linked)."""
    ws, user, role, entity, store, wh, cid = (uuid4() for _ in range(7))
    cfg = {"shop_domain": CASSETTE["shop_domain"], "country": "IN", "auth_mode": "offline_token"}
    with env["engine"].begin() as c:
        run = c.execute
        run(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH CON-05',false)"),
            {"id": ws},
        )
        run(
            text("""INSERT INTO ws."user"(id,email,display_name,password_hash)
                    VALUES (:id,:e,'SYNTH','not-a-login')"""),
            {"id": user, "e": f"con05-{user}@example.test"},
        )
        run(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'ops')"),
            {"id": role, "ws": ws},
        )
        run(
            text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                      product_scope,market_scope)
                    VALUES (:ws,:u,:r,'connectors.manage','*','*')"""),
            {"ws": ws, "u": user, "r": role},
        )
        run(
            text("""INSERT INTO ws.legal_entity(id,workspace_id,name,country)
                    VALUES (:id,:ws,'SYNTH India','IN')"""),
            {"id": entity, "ws": ws},
        )
        run(
            text("""INSERT INTO ws.store(id,workspace_id,name,channel,market,currency,timezone,
                      legal_entity_id,tax_basis) VALUES (:id,:ws,'SYNTH CON-05 store','shopify',
                      'IN','INR','Asia/Kolkata',:e,'inclusive')"""),
            {"id": store, "ws": ws, "e": entity},
        )
        run(
            text("""INSERT INTO inv.warehouse(id,workspace_id,code,name,kind)
                    VALUES (:id,:ws,'WH-CON05','SYNTH contract warehouse','factory')"""),
            {"id": wh, "ws": ws},
        )
        run(
            text("""INSERT INTO inv.location_map(workspace_id,source,location,warehouse_id)
                    VALUES (:ws,'shopify_location','SYNTH Contract WH',:w)"""),
            {"ws": ws, "w": wh},
        )
        run(
            text("""INSERT INTO ing.connector(id,workspace_id,connector_code,status,api_version,
                      config,credential_ref,store_id) VALUES (:id,:ws,'CON-05','connected',
                      :v,CAST(:cfg AS jsonb),:ref,:s)"""),
            {
                "id": cid,
                "ws": ws,
                "v": CASSETTE["api_version"],
                "cfg": json.dumps(cfg),
                "ref": f"devfile:shopify/{cid}",
                "s": store if linked else None,
            },
        )
    return {"ws": ws, "user": user, "store": store, "wh": wh, "cid": cid}


class Response(io.BytesIO):
    def __init__(self, body: dict):
        super().__init__(json.dumps(body).encode())
        self.headers = {"X-Shopify-API-Version": CASSETTE["api_version"]}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def replay(monkeypatch):
    """Serve each cassette interaction once, keyed by operation name, id and page cursor."""
    tape = {
        (i["operation"], i["variables"].get("id"), i["variables"].get("after")): i["response"]
        for i in CASSETTE["interactions"]
    }
    seen = {"urls": set(), "queries": [], "unexpected": []}

    class Opener:
        def open(self, request, timeout):
            sent = json.loads(request.data)
            op = re.search(r"query (\w+)", sent["query"]).group(1)
            seen["urls"].add(request.full_url)
            seen["queries"].append(sent["query"])
            key = (op, sent["variables"].get("id"), sent["variables"].get("after"))
            if key not in tape:
                seen["unexpected"].append(key)
                raise AssertionError(f"no recorded response for {key}")
            return Response(tape.pop(key))

    async def cassette_probe(settings, row):
        client = ShopifyClient(row["config"]["shop_domain"], SYNTH_CREDS, row["api_version"])
        found, scopes = await client.probe()
        return client, {
            "shop_name": found["name"],
            "currency": found["currencyCode"],
            "timezone": found["ianaTimezone"],
            "scopes": scopes,
        }

    monkeypatch.setattr(client_mod, "build_opener", lambda *handlers: Opener())
    monkeypatch.setattr(svc, "probe", cassette_probe)
    seen["left"] = tape
    return seen


def sync(env, s):
    job = uuid4()
    with env["engine"].begin() as c:
        c.execute(
            text("""INSERT INTO ing.sync_job(id,workspace_id,connector_id,trace_id)
                    VALUES (:id,:ws,:c,'synthetic-trace')"""),
            {"id": job, "ws": s["ws"], "c": s["cid"]},
        )

    async def go():
        database = Database(env["settings"].database_url.get_secret_value())
        try:
            await svc.run_sync(
                database, env["settings"], s["ws"], s["user"], s["cid"], job, "synthetic-trace"
            )
        finally:
            await database.close()

    asyncio.run(go())
    with env["engine"].connect() as c:
        return c.execute(text("SELECT * FROM ing.sync_job WHERE id=:id"), {"id": job}).one()


@pytest.mark.parametrize("linked", [True, False], ids=["store-linked", "unlinked"])
def test_con05_cassette_replays_into_raw_and_ledger(env, replay, linked):
    s = shop(env, linked=linked)
    job = sync(env, s)
    assert (job.state, job.error_code) == ("succeeded", None)
    assert replay["unexpected"] == [] and replay["left"] == {}  # every recording used once
    assert replay["urls"] == {
        f"https://{CASSETTE['shop_domain']}/admin/api/{CASSETTE['api_version']}/graphql.json"
    }
    assert not any("mutation" in q for q in replay["queries"])  # CON-05 is read-only
    with env["engine"].connect() as c:
        kinds = dict(
            c.execute(
                text("""SELECT object_type, count(*) FROM ing.raw_payload
                        WHERE connector_id=:c GROUP BY object_type"""),
                {"c": s["cid"]},
            ).all()
        )
        order = c.execute(
            text("SELECT body FROM ing.raw_payload WHERE connector_id=:c AND object_type='order'"),
            {"c": s["cid"]},
        ).scalar_one()
        conn = c.execute(
            text("SELECT config, sync_cursor, normalized_at FROM ing.connector WHERE id=:c"),
            {"c": s["cid"]},
        ).one()
        header = c.execute(
            text("""SELECT external_order_id, order_name, order_total, currency, payment_method
                    FROM ledger.order_header WHERE store_id=:s"""),
            {"s": s["store"]},
        ).all()
        lines = c.execute(
            text("""SELECT l.channel_sku, l.qty_ordered, l.item_price, l.variant_id IS NOT NULL
                    FROM ledger.order_line l JOIN ledger.order_header h ON h.id = l.order_id
                    WHERE h.store_id=:s ORDER BY l.channel_sku"""),
            {"s": s["store"]},
        ).all()
        barcodes = c.execute(
            text("""SELECT channel_sku, ean, upc FROM cost.sku_map
                    WHERE store_id=:s ORDER BY channel_sku"""),
            {"s": s["store"]},
        ).all()
        variant_raw = (
            c.execute(
                text("""SELECT body->>'barcode' FROM ing.raw_payload
                    WHERE connector_id=:c AND object_type='variant' ORDER BY external_id"""),
                {"c": s["cid"]},
            )
            .scalars()
            .all()
        )
        stock = c.execute(
            text("SELECT available, reserved FROM inv.stock_snapshot WHERE warehouse_id=:w"),
            {"w": s["wh"]},
        ).all()
    assert kinds == {
        "product": 2,
        "variant": 2,
        "inventory_item": 2,
        "inventory_level": 1,
        "order": 1,
        "order_line": 2,
    }
    assert job.produced_raw_count == 10
    # Raw-write allow-list: money as 4-dp strings, customer only as a salted hash.
    assert order["totalPriceSet"] == {"shopMoney": {"amount": "1300.0000", "currencyCode": "INR"}}
    assert "customer" not in order and len(order["customerHash"]) == 64
    assert order["name"] == "#1001"  # Order.name is kept at raw-write (an order number, not PII)
    assert variant_raw == ["0000000000017", "000000000024"]  # ProductVariant.barcode kept too
    assert any(" name " in q and "RciOrders" in q for q in replay["queries"])
    assert any("barcode" in q and "RciVariants" in q for q in replay["queries"])
    assert conn.config["shop_name"] == "SYNTH Contract Shop"
    assert conn.config["scopes"] == [
        "read_inventory",
        "read_locations",
        "read_orders",
        "read_products",
    ]
    assert conn.sync_cursor == datetime(2026, 12, 10, 6, 0, tzinfo=UTC)  # newest updatedAt
    if not linked:  # an unlinked connection keeps its raw for later
        assert conn.normalized_at is None and header == [] and stock == []
        return
    assert conn.normalized_at is not None
    assert header == [("gid://shopify/Order/5501", "#1001", Decimal("1300.0000"), "INR", "prepaid")]
    # 13 digits -> EAN, 12 digits -> UPC (CALC-087 identifiers on the store's SKU map)
    assert barcodes == [
        ("SYNTH-CON05-A", "0000000000017", None),
        ("SYNTH-CON05-B", None, "000000000024"),
    ]
    assert lines == [
        ("SYNTH-CON05-A", 2, Decimal("1000.0000"), True),
        ("SYNTH-CON05-B", 1, Decimal("300.0000"), True),
    ]
    assert stock == [(12, 2)]  # one mapped location; committed -> reserved
