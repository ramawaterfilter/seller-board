# ruff: noqa: E501
"""Shopify raw -> ledger (WP-12 / WP-35, M9): pure mapping of allow-listed raw bodies, and the
normaliser, reconciliation, store link and HMAC webhooks against PostgreSQL 16. Synthetic only
(SYNTH shop, @example.test users, made-up gids); no network: the Shopify client is never called."""

import base64
import hashlib
import hmac
import json
import os
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ingestion.domain.shopify_map import map_order, payment_method
from app.ingestion.service import credentials
from app.ingestion.service.shopify import safe_record
from app.main import create_app
from app.settings import Settings
from app.workspace.service.auth import PASSWORDS
from app.workspace.service.auth_secrets import AuthSecrets
from app.workspace.service.totp import totp_code
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
PASSWORD = "synthetic-password-for-tests"
WEBHOOK_SECRET = "synthetic-webhook-secret"


def m(amount, currency="INR"):
    return {"shopMoney": {"amount": amount, "currencyCode": currency}}


def order_node(
    n,
    *,
    created="2026-10-05T10:00:00+05:30",
    updated=None,
    cancelled=None,
    refunds=(),
    gateway="razorpay",
    discount="150",
):
    return {
        "id": f"gid://shopify/Order/{n}",
        "createdAt": created,
        "updatedAt": updated or created,
        "processedAt": created,
        "cancelledAt": cancelled,
        "displayFinancialStatus": "PAID",
        "displayFulfillmentStatus": "FULFILLED",
        "currencyCode": "INR",
        "presentmentCurrencyCode": "INR",
        "tags": ["wholesale"],
        "customer": {"id": f"gid://shopify/Customer/{n}"},
        "email": "dropped@example.test",
        "shippingAddress": {"city": "dropped"},
        "totalPriceSet": m("2349.00"),
        "subtotalPriceSet": m("2250.00"),
        "totalTaxSet": m("358.00"),
        "currentTotalDiscountsSet": m(discount),
        "totalShippingPriceSet": m("99.00"),
        "currentTotalPriceSet": m("2349.00"),
        "totalRefundedSet": m("0"),
        "taxLines": [{"title": "IGST", "rate": 0.18, "priceSet": m("358.00")}],
        "transactions": [
            {
                "id": f"gid://shopify/OrderTransaction/{n}",
                "kind": "SALE",
                "status": "SUCCESS",
                "gateway": gateway,
                "processedAt": created,
                "amountSet": m("2349.00"),
            }
        ],
        "refunds": [
            {
                "id": r["id"],
                "createdAt": r["at"],
                "totalRefundedSet": m(r["total"]),
                "refundLineItems": {
                    "nodes": [
                        {
                            "quantity": 1,
                            "restockType": "RETURN",
                            "lineItem": {"id": f"gid://shopify/LineItem/{n}1"},
                            "subtotalSet": m(r["line"]),
                            "totalTaxSet": m("0"),
                        }
                    ],
                    "pageInfo": {"hasNextPage": False},
                },
            }
            for r in refunds
        ],
    }


def line_nodes(n, sku_a="SYNTH-SKU-A", sku_b="SYNTH-SKU-B"):
    return [
        {
            "id": f"gid://shopify/LineItem/{n}1",
            "sku": sku_a,
            "quantity": 2,
            "variant": {"id": "gid://shopify/ProductVariant/1"},
            "originalUnitPriceSet": m("1000.00"),
            "discountedTotalSet": m("1900.00"),
            "taxLines": [{"priceSet": m("289.83")}],
        },
        {
            "id": f"gid://shopify/LineItem/{n}2",
            "sku": sku_b,
            "quantity": 1,
            "variant": {"id": "gid://shopify/ProductVariant/2"},
            "originalUnitPriceSet": m("400.00"),
            "discountedTotalSet": m("400.00"),
            "taxLines": [{"priceSet": m("53.56")}],
        },
    ]


def body(kind, node, parent=None, salt="salt"):
    return json.loads(json.dumps(safe_record(kind, node, parent, salt=salt)))


# --- pure mapping -------------------------------------------------------------------------
@pytest.mark.req("REQ-123")
def test_map_order_discounts_tax_shipping_and_identity():
    raw = body("order", order_node(1))
    assert (
        "email" not in raw and "shippingAddress" not in raw and "customer" not in raw
    )  # L2 never stored
    lines = [body("order_line", ln, "gid://shopify/Order/1") for ln in line_nodes(1)]
    order, refunds, flags = map_order(raw, lines)
    a, b = order.lines
    assert (a.item_price, a.promo_discount, b.item_price, b.promo_discount) == (
        Decimal("2000.0000"),
        Decimal("141.3043"),
        Decimal("400.0000"),
        Decimal("8.6957"),
    )
    assert sum(ln.promo_discount for ln in order.lines) == Decimal(
        "150"
    )  # line 100 + order-level 50 split by line value 1900 : 400
    assert (a.shipping_price, a.shipping_tax, a.item_tax + b.item_tax + a.shipping_tax) == (
        Decimal("99.0000"),
        Decimal("14.6100"),
        Decimal("358.0000"),
    )
    assert (
        order.order_total == Decimal("2349.0000")
        and order.status == "paid"
        and order.payment_method == "prepaid"
    )
    assert (
        order.customer_id and order.sales_channel_detail is None and order.ship_region is None
    )  # unknowns stay unknown
    assert order.tags == ("wholesale",) and not refunds and not flags


def test_map_order_cod_cancelled_refunds_and_missing_sku():
    raw = body(
        "order",
        order_node(
            2,
            cancelled="2026-10-06T09:00:00+05:30",
            gateway="Cash on Delivery (COD)",
            refunds=[
                {
                    "id": "gid://shopify/Refund/9",
                    "at": "2026-10-07T10:00:00+05:30",
                    "total": "1049.00",
                    "line": "950.00",
                }
            ],
        ),
    )
    lines = [body("order_line", ln, "gid://shopify/Order/2") for ln in line_nodes(2, sku_b="")]
    order, refunds, flags = map_order(raw, lines)
    assert order.status == "cancelled" and order.payment_method == "cod"
    assert "SKU_MISSING" in flags and order.lines[1].channel_sku == "gid://shopify/ProductVariant/2"
    line_refund, rest = refunds
    assert (line_refund.qty, line_refund.refunded_amount, line_refund.return_condition) == (
        1,
        Decimal("950.0000"),
        "SELLABLE",
    )
    assert (rest.external_line_id, rest.refunded_shipping) == (
        None,
        Decimal("99.0000"),
    )  # shipping refunded without a line
    assert payment_method([]) == "unknown"
    with pytest.raises(ValueError):
        map_order(raw, [])


@pytest.mark.req("REQ-123")
def test_map_order_removed_units_refund_gaps_and_missing_refund_date():
    """Units an order edit removed never shipped (qty, price and the line's discount share go
    with them); refunded units stay on the line because the refund rows deduct them. Refunds
    beyond the query cap and a refund without a date are flagged, never guessed."""
    nodes = line_nodes(3)
    nodes[0]["currentQuantity"], nodes[1]["currentQuantity"] = 1, 1  # one of two units removed
    lines = [body("order_line", ln, "gid://shopify/Order/3") for ln in nodes]
    order, refunds, flags = map_order(body("order", order_node(3, discount="50")), lines)
    assert "LINE_UNITS_REMOVED" in flags
    assert (order.lines[0].qty, order.lines[0].item_price, order.lines[0].promo_discount) == (
        1,
        Decimal("1000.00"),
        Decimal("50.0000"),
    )
    refund = {
        "id": "gid://shopify/Refund/31",
        "at": "2026-10-07T10:00:00+05:30",
        "total": "1000.00",
        "line": "1000.00",
    }
    node = order_node(3, refunds=[refund])
    node["totalRefundedSet"] = m("1000.00")  # the unit is refunded, not removed
    order, refunds, flags = map_order(body("order", node), lines)
    assert "LINE_UNITS_REMOVED" not in flags and "REFUND_TOTAL_MISMATCH" not in flags
    assert order.lines[0].qty == 2 and [r.qty for r in refunds] == [1]
    node = order_node(3, refunds=[refund])
    node["totalRefundedSet"] = m("1500.00")  # a 6th refund the query did not return
    node["transactions"] = node["transactions"] * 10
    order, refunds, flags = map_order(body("order", node), lines)
    assert {"REFUND_TOTAL_MISMATCH", "TRANSACTIONS_AT_CAP"} <= flags
    assert order.lines[0].qty == 2  # removed units cannot be told apart: nothing is dropped
    node = order_node(3, refunds=[refund])
    node["totalRefundedSet"] = m("1000.00")
    node["refunds"][0]["createdAt"] = None
    order, refunds, flags = map_order(body("order", node), lines)
    assert "REFUND_DATE_MISSING" in flags and refunds == [] and order.lines[0].qty == 2


# --- PostgreSQL ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def env():
    url = os.environ.get("RCI_TEST_DATABASE_URL")
    if not url:
        pytest.skip("RCI_TEST_DATABASE_URL not configured; needs real PostgreSQL and Redis")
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
    ws, user, role, entity, store, uk_store, connector, wh = (uuid4() for _ in range(8))
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH shopify',false)"),
            {"id": ws},
        )
        c.execute(
            text(
                "INSERT INTO ws.\"user\"(id,email,display_name,password_hash) VALUES (:id,:e,'SYNTH',:h)"
            ),
            {"id": user, "e": f"shop-{user}@example.test", "h": PASSWORDS.hash(PASSWORD)},
        )
        c.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        c.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'ops')"),
            {"id": role, "ws": ws},
        )
        for fn in ("connectors.manage", "profit.read", "inventory.write", "costing.write"):
            c.execute(
                text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,product_scope,market_scope)
                              VALUES (:ws,:u,:r,:f,'*','*')"""),
                {"ws": ws, "u": user, "r": role, "f": fn},
            )
        c.execute(
            text(
                "INSERT INTO ws.legal_entity(id,workspace_id,name,country) VALUES (:id,:ws,'SYNTH India','IN')"
            ),
            {"id": entity, "ws": ws},
        )
        for sid, name, market in (
            (store, "SYNTH Shopify IN", "IN"),
            (uk_store, "SYNTH Shopify UK", "GB"),
        ):
            c.execute(
                text("""INSERT INTO ws.store(id,workspace_id,name,channel,market,currency,timezone,legal_entity_id,tax_basis)
                              VALUES (:id,:ws,:n,'shopify',:m,'INR','Asia/Kolkata',:e,'inclusive')"""),
                {"id": sid, "ws": ws, "n": name, "m": market, "e": entity},
            )
        c.execute(
            text("""INSERT INTO ing.connector(id,workspace_id,connector_code,status,api_version,config,credential_ref)
                          VALUES (:id,:ws,'CON-05','connected','2026-07',CAST(:cfg AS jsonb),:ref)"""),
            {
                "id": connector,
                "ws": ws,
                "ref": f"devfile:shopify/{connector}",
                "cfg": json.dumps(
                    {
                        "shop_domain": "synth-in.myshopify.com",
                        "country": "IN",
                        "auth_mode": "client_credentials",
                        "currency": "INR",
                    }
                ),
            },
        )
        c.execute(
            text(
                "INSERT INTO inv.warehouse(id,workspace_id,code,name,kind) VALUES (:id,:ws,'WH-SYNTH','SYNTH factory','factory')"
            ),
            {"id": wh, "ws": ws},
        )
        c.execute(
            text(
                "INSERT INTO inv.location_map(workspace_id,source,location,warehouse_id) VALUES (:ws,'shopify_location','SYNTH Location',:w)"
            ),
            {"ws": ws, "w": wh},
        )
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{ws}", 50000)) as client:
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": f"shop-{user}@example.test", "password": PASSWORD, "method": "totp"},
        )
        verified = client.post(
            "/api/v1/auth/mfa/verify",
            json={
                "challenge_id": challenge.json()["challenge_id"],
                "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
            },
        )
        assert verified.status_code == 200, verified.text
        headers = {"X-Workspace-Id": str(ws), "X-CSRF-Token": verified.json()["csrf_token"]}
        yield {
            "client": client,
            "headers": headers,
            "engine": engine,
            "ws": ws,
            "connector": connector,
            "store": store,
            "uk_store": uk_store,
            "wh": wh,
        }
    engine.dispose()


def raw(env, kind, node, parent=None, received=None):
    b = body(kind, node, parent, salt=str(env["connector"]))
    content = json.dumps(b, sort_keys=True)
    digest = hashlib.sha256(content.encode()).hexdigest()
    with env["engine"].begin() as c:
        c.execute(
            text("""INSERT INTO ing.raw_payload(workspace_id,connector_id,object_type,external_id,external_version,
                          idempotency_key,received_at,source_ts,content_hash,body)
                          VALUES (:ws,:c,:k,:e,:v,:i,:r,:s,:h,CAST(:b AS jsonb))"""),
            {
                "ws": env["ws"],
                "c": env["connector"],
                "k": kind,
                "e": b["id"],
                "v": b.get("updatedAt"),
                "i": f"{kind}:{b['id']}:{digest}:{uuid4()}",
                "r": received or datetime.now(UTC),
                "s": None,
                "h": digest,
                "b": content,
            },
        )


def call(env, method, path, **kw):
    return env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kw)


@pytest.mark.db
@pytest.mark.req("REQ-123")
def test_normalize_orders_catalogue_inventory_and_replay(env):
    cid = env["connector"]
    r = call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    assert r.status_code == 409 and r.json()["error"]["code"] == "CONNECTOR_NOT_LINKED"
    conn = call(env, "GET", "/connectors/shopify").json()["connections"][0]
    r = call(
        env,
        "POST",
        f"/connectors/shopify/{cid}/store",
        json={"store_id": str(env["uk_store"]), "revision": conn["revision"]},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "STORE_MARKET_MISMATCH"
    linked = call(
        env,
        "POST",
        f"/connectors/shopify/{cid}/store",
        json={"store_id": str(env["store"]), "revision": conn["revision"]},
    ).json()
    assert linked["store_id"] == str(env["store"])
    for gid, title in (
        ("gid://shopify/Product/1", "SYNTH Filter"),
        ("gid://shopify/Product/2", "SYNTH Candle"),
    ):
        raw(
            env,
            "product",
            {"id": gid, "title": title, "status": "ACTIVE", "updatedAt": "2026-10-01T00:00:00Z"},
        )
    for n, sku in ((1, "SYNTH-SKU-A"), (2, "SYNTH-SKU-B")):
        raw(
            env,
            "variant",
            {
                "id": f"gid://shopify/ProductVariant/{n}",
                "sku": sku,
                "title": "Default Title",
                "updatedAt": "2026-10-01T00:00:00Z",
                "product": {"id": f"gid://shopify/Product/{n}"},
                "inventoryItem": {"id": f"gid://shopify/InventoryItem/{n}"},
            },
        )
    raw(
        env,
        "inventory_level",
        {
            "id": "gid://shopify/InventoryLevel/1",
            "location": {"id": "gid://shopify/Location/1", "name": "SYNTH Location"},
            "quantities": [
                {"name": "available", "quantity": 37},
                {"name": "committed", "quantity": 3},
            ],
        },
        "gid://shopify/InventoryItem/1",
    )
    raw(
        env,
        "inventory_level",
        {
            "id": "gid://shopify/InventoryLevel/2",
            "location": {"id": "gid://shopify/Location/2", "name": "Unmapped Shop"},
            "quantities": [{"name": "available", "quantity": 5}],
        },
        "gid://shopify/InventoryItem/2",
    )
    for n in (1, 2):
        raw(
            env,
            "order",
            order_node(
                n,
                created=f"2026-10-0{n + 4}T10:00:00+05:30",
                gateway="Cash on Delivery (COD)" if n == 2 else "razorpay",
            ),
        )
        for ln in line_nodes(n):
            raw(env, "order_line", ln, f"gid://shopify/Order/{n}")
    first = call(env, "POST", f"/connectors/shopify/{cid}/normalize").json()
    assert first["orders"]["orders_written"] == 2 and first["catalogue"]["sku_maps_added"] == 2
    assert first["inventory"]["snapshots"] == 1 and first["inventory"]["unmapped_locations"] == [
        "Unmapped Shop"
    ]
    with env["engine"].connect() as c:
        head = c.execute(
            text("""SELECT count(*), sum(order_total), count(*) FILTER (WHERE payment_method = 'cod')
                                 FROM ledger.order_header WHERE store_id = :s"""),
            {"s": env["store"]},
        ).one()
        mapped = c.execute(
            text("""SELECT count(*) FILTER (WHERE l.variant_id IS NOT NULL), count(*) FROM ledger.order_line l
                                   JOIN ledger.order_header h ON h.id = l.order_id WHERE h.store_id = :s"""),
            {"s": env["store"]},
        ).one()
        stock = c.execute(
            text("SELECT available, reserved FROM inv.stock_snapshot WHERE warehouse_id = :w"),
            {"w": env["wh"]},
        ).one()
    assert (
        tuple(head) == (2, Decimal("4698.0000"), 1)
        and tuple(mapped) == (4, 4)
        and tuple(stock) == (37, 3)
    )
    again = call(env, "POST", f"/connectors/shopify/{cid}/normalize").json()
    assert (
        again["orders"]["orders_written"] == 0 and again["orders"]["orders_unchanged"] == 2
    )  # replay is a no-op
    # a restated order (refund issued later) becomes a new ledger revision, refunds land once
    raw(
        env,
        "order",
        order_node(
            1,
            created="2026-10-05T10:00:00+05:30",
            updated="2026-10-08T10:00:00+05:30",
            refunds=[
                {
                    "id": "gid://shopify/Refund/77",
                    "at": "2026-10-08T10:00:00+05:30",
                    "total": "1049.00",
                    "line": "950.00",
                }
            ],
        ),
    )
    third = call(env, "POST", f"/connectors/shopify/{cid}/normalize").json()
    assert third["orders"]["orders_written"] == 1 and third["orders"]["refund_rows"] == 2
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    with env["engine"].connect() as c:
        refunds = c.execute(
            text(
                "SELECT count(*), sum(refunded_amount + refunded_shipping) FROM ledger.refund_event WHERE store_id = :s"
            ),
            {"s": env["store"]},
        ).one()
        revisions = c.execute(
            text("""SELECT max(r.revision_no) FROM ledger.order_header h JOIN ledger.revision r ON r.id = h.revision_id
                                      WHERE h.store_id = :s"""),
            {"s": env["store"]},
        ).scalar_one()
    assert tuple(refunds) == (2, Decimal("1049.0000")) and revisions == 2
    recon = call(env, "GET", f"/connectors/shopify/{cid}/reconciliation").json()
    assert recon["days"] and all(d["matched"] for d in recon["days"]) and recon["summary"]["orders"]
    summary = call(
        env,
        "GET",
        "/profit/summary",
        params={
            "store": str(env["store"]),
            "period": "custom",
            "from": "2026-10-01",
            "to": "2026-10-31",
            "currency": "INR",
        },
    ).json()["metrics"]
    assert summary["orders"] == 2 and summary["units"] == 6


@pytest.mark.db
@pytest.mark.req("REQ-056")
def test_mapping_a_location_brings_its_levels_in_and_a_feed_takes_over(env):
    """WP-15: map the unmapped Shopify location in the app; the next normalize writes its stock
    and the data-quality count drops; once a stock feed covers the warehouse, Shopify is skipped."""
    cid = env["connector"]
    locs = call(env, "GET", "/inventory/locations").json()["locations"]
    assert {
        "source": "shopify_location",
        "location": "Unmapped Shop",
        "mapped": False,
        "warehouse_id": None,
        "revision": None,
    } in locs
    wh = call(
        env,
        "POST",
        "/inventory/warehouses",
        json={"code": "WH-SYNTH-SHOP", "name": "SYNTH shop", "kind": "store"},
    ).json()
    r = call(
        env,
        "PUT",
        "/inventory/locations",
        json={"source": "shopify_location", "location": "Unmapped Shop", "warehouse_id": wh["id"]},
    )
    assert r.status_code == 200, r.text
    out = call(env, "POST", f"/connectors/shopify/{cid}/normalize").json()["inventory"]
    assert out["unmapped_locations"] == [] and out["snapshots"] == 2

    def shop_rows():
        with env["engine"].connect() as c:
            return c.execute(
                text("SELECT count(*) FROM inv.stock_snapshot WHERE warehouse_id = :w"),
                {"w": wh["id"]},
            ).scalar_one()

    assert shop_rows() == 1
    # the data-quality UNMAPPED_LOCATION check counts names without a location_map row
    locs = call(env, "GET", "/inventory/locations").json()["locations"]
    assert not [x for x in locs if x["source"] == "shopify_location" and not x["mapped"]]
    with env["engine"].begin() as c:
        c.execute(text("DELETE FROM inv.stock_snapshot WHERE warehouse_id = :w"), {"w": wh["id"]})
        c.execute(
            text("""INSERT INTO inv.stock_feed(workspace_id,name,url,created_by)
                          VALUES (:ws,'SYNTH sheet','https://feeds.example.test/s.csv',:u)"""),
            {"ws": env["ws"], "u": uuid4()},
        )
    feed_map = call(
        env,
        "PUT",
        "/inventory/locations",
        json={"source": "3pl_file", "location": "SYNTH Shop Shelf", "warehouse_id": wh["id"]},
    )
    assert feed_map.status_code == 200
    again = call(env, "POST", f"/connectors/shopify/{cid}/normalize").json()["inventory"]
    assert again["snapshots"] == 1 and shop_rows() == 0  # the feed counts this warehouse now


def sign(payload: bytes, secret=WEBHOOK_SECRET) -> str:
    return base64.b64encode(hmac.new(secret.encode(), payload, hashlib.sha256).digest()).decode()


@pytest.mark.db
@pytest.mark.req("REQ-123")
def test_webhooks_hmac_dedupe_gdpr_and_uninstall(env, monkeypatch):
    monkeypatch.setattr(
        credentials, "load_credentials", lambda settings, c: {"client_secret": WEBHOOK_SECRET}
    )
    cid, client = env["connector"], env["client"]
    payload = b'{"id": 1, "email": "never-stored@example.test"}'

    def post(topic, wid, signature=None, data=payload):
        return client.post(
            f"/api/v1/webhooks/shopify/{cid}",
            content=data,
            headers={
                "X-Shopify-Topic": topic,
                "X-Shopify-Webhook-Id": wid,
                "X-Shopify-Hmac-SHA256": signature or sign(data),
            },
        )

    assert post("orders/updated", "w-1", signature=sign(payload, "wrong")).status_code == 401
    assert (
        client.post(
            f"/api/v1/webhooks/shopify/{uuid4()}",
            content=payload,
            headers={
                "X-Shopify-Topic": "orders/updated",
                "X-Shopify-Webhook-Id": "w-x",
                "X-Shopify-Hmac-SHA256": sign(payload),
            },
        ).status_code
        == 401
    )
    assert post("not a topic", "w-1").status_code == 400
    assert post("orders/updated", "w-1").json() == {"received": True, "duplicate": False}
    assert post("orders/updated", "w-1").json()["duplicate"] is True  # retried delivery
    assert call(env, "GET", "/connectors/shopify").json()["connections"][0]["sync_due"] is True
    post("customers/redact", "w-2")
    items = call(env, "GET", f"/connectors/shopify/{cid}/gdpr").json()["items"]
    assert [i["topic"] for i in items] == ["customers/redact"] and items[0]["handled_at"] is None
    call(
        env,
        "POST",
        f"/connectors/shopify/{cid}/gdpr/{items[0]['id']}/handled",
        json={"notes": "only hashed ids held; nothing to erase"},
    )
    assert (
        call(env, "GET", f"/connectors/shopify/{cid}/gdpr").json()["items"][0]["handled_at"]
        is not None
    )
    with env["engine"].connect() as c:
        stored = (
            c.execute(
                text(
                    "SELECT topic FROM ing.webhook_receipt WHERE connector_id = :c ORDER BY topic"
                ),
                {"c": cid},
            )
            .scalars()
            .all()
        )
    assert stored == ["customers/redact", "orders/updated"]  # topic and id only, never the body
    post("app/uninstalled", "w-3")
    assert call(env, "GET", "/connectors/shopify").json()["connections"][0]["status"] == "revoked"


class FakeClient:
    """Scripted Shopify answers keyed by operation; records each orders search string."""

    def __init__(self, orders):
        self.orders, self.searches = orders, []

    async def query(self, operation, variables):
        from app.ingestion.connectors.shopify import queries

        done = {"hasNextPage": False, "endCursor": None}
        if operation == queries.PRODUCTS:
            return {
                "products": {
                    "nodes": [
                        {
                            "id": "gid://shopify/Product/9",
                            "title": "SYNTH Sync Product",
                            "status": "ACTIVE",
                            "updatedAt": "2026-12-01T00:00:00Z",
                        }
                    ],
                    "pageInfo": done,
                }
            }
        if operation == queries.VARIANTS:
            return {
                "productVariants": {
                    "nodes": [
                        {
                            "id": "gid://shopify/ProductVariant/9",
                            "sku": "SYNTH-SYNC-9",
                            "title": "Default Title",
                            "updatedAt": "2026-12-01T00:00:00Z",
                            "product": {"id": "gid://shopify/Product/9"},
                            "inventoryItem": {"id": "gid://shopify/InventoryItem/9"},
                        }
                    ],
                    "pageInfo": done,
                }
            }
        if operation == queries.INVENTORY:
            return {"inventoryItems": {"nodes": [], "pageInfo": done}}
        if operation == queries.ORDERS:
            self.searches.append(variables["query"])
            return {"orders": {"nodes": self.orders, "pageInfo": done}}
        if operation == queries.LINES:
            n = variables["id"].rsplit("/", 1)[1]
            return {
                "order": {
                    "lineItems": {
                        "nodes": [dict(line_nodes(int(n))[0], sku="SYNTH-SYNC-9")],
                        "pageInfo": done,
                    }
                }
            }
        raise AssertionError("unexpected operation")


@pytest.mark.db
@pytest.mark.req("REQ-123")
def test_sync_first_window_then_cursor_and_auto_normalize(env, monkeypatch):
    from app.ingestion.service import shopify as svc

    store, cid = uuid4(), uuid4()
    with env["engine"].begin() as c:
        c.execute(
            text("""INSERT INTO ws.store(id,workspace_id,name,channel,market,currency,timezone,legal_entity_id,tax_basis)
                          SELECT :id, workspace_id, 'SYNTH Shopify IN sync', 'shopify', 'IN', 'INR', 'Asia/Kolkata', legal_entity_id, 'inclusive'
                          FROM ws.store WHERE id = :s"""),
            {"id": store, "s": env["store"]},
        )
        c.execute(
            text("""INSERT INTO ing.connector(id,workspace_id,connector_code,status,api_version,config,credential_ref,store_id)
                          VALUES (:id,:ws,'CON-05','connected','2026-07',CAST(:cfg AS jsonb),:ref,:s)"""),
            {
                "id": cid,
                "ws": env["ws"],
                "ref": f"devfile:shopify/{cid}",
                "s": store,
                "cfg": json.dumps(
                    {
                        "shop_domain": "synth-sync.myshopify.com",
                        "country": "IN",
                        "auth_mode": "offline_token",
                    }
                ),
            },
        )
    client = FakeClient(
        [order_node(91, created="2026-12-10T10:00:00+05:30", updated="2026-12-11T09:30:00+05:30")]
    )

    async def fake_probe(settings, connector):
        return client, {
            "shop_name": "SYNTH sync",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
            "scopes": ["read_orders"],
        }

    monkeypatch.setattr(svc, "probe", fake_probe)
    assert (
        call(env, "POST", f"/connectors/shopify/{cid}/sync").status_code == 202
    )  # background task runs before return
    jobs = call(env, "GET", f"/connectors/shopify/{cid}/jobs").json()["jobs"]
    assert jobs[0]["state"] == "succeeded" and jobs[0]["error_code"] is None
    assert client.searches[0].startswith(
        "created_at:>="
    )  # first run: the 60-day window read_orders allows
    with env["engine"].connect() as c:
        row = c.execute(
            text("SELECT sync_cursor, normalized_at FROM ing.connector WHERE id = :c"), {"c": cid}
        ).one()
        orders = c.execute(
            text("SELECT count(*) FROM ledger.order_header WHERE store_id = :s"), {"s": store}
        ).scalar_one()
    assert (
        row.sync_cursor.isoformat().startswith("2026-12-11T04:00")
        and row.normalized_at is not None
        and orders == 1
    )
    call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert (
        client.searches[1] == "updated_at:>='2026-12-11T04:00:00+00:00'"
    )  # later runs: changes since the cursor
    call(env, "POST", f"/connectors/shopify/{cid}/sync?full=true")
    full = client.searches[2]  # full: the 60-day window AND changes since the cursor
    assert full.startswith("created_at:>=") and full.endswith(
        "OR updated_at:>='2026-12-11T04:00:00+00:00'"
    )
    call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert client.searches[3] == "updated_at:>='2026-12-11T04:00:00+00:00'"  # flag cleared

    async def all_orders_probe(settings, connector):
        _, meta = await fake_probe(settings, connector)
        return client, meta | {"scopes": [*meta["scopes"], "read_all_orders"]}

    monkeypatch.setattr(svc, "probe", all_orders_probe)
    call(env, "POST", f"/connectors/shopify/{cid}/sync?full=true")
    assert client.searches[4].startswith("created_at:>=2006-01-01 OR")  # read_all_orders: all


@pytest.mark.db
@pytest.mark.req("REQ-123")
def test_mapping_an_unmatched_sku_rematches_past_orders(env):
    """Owner request 2026-12-18: a line whose SKU matches no product (e.g. a subscription app's
    renewal line) is mapped by a person; the store's past orders carrying it are replayed from raw
    so the line gets the product (revision 'replay'), and the SKU cannot be mapped twice."""
    cid = env["connector"]
    order = order_node(9101, created="2026-11-20T10:00:00+05:30")
    line = line_nodes(9101)[0] | {"sku": "SYNTH-APPSTLE-1", "variant": None}
    raw(env, "order", order)
    raw(env, "order_line", line, parent=order["id"])
    assert call(env, "POST", f"/connectors/shopify/{cid}/normalize").status_code == 200

    line_sql = """SELECT l.variant_id FROM ledger.order_line l JOIN ledger.order_header h
                  ON h.id = l.order_id WHERE h.workspace_id = :ws AND l.channel_sku = :k"""
    with env["engine"].connect() as c:
        assert c.execute(text(line_sql), {"ws": env["ws"], "k": "SYNTH-APPSTLE-1"}).all() == [
            (None,)
        ]
        target = c.execute(
            text("SELECT id FROM cost.product_variant WHERE workspace_id = :ws LIMIT 1"),
            {"ws": env["ws"]},
        ).scalar_one()
    body = {"store_id": str(env["store"]), "channel_sku": "SYNTH-APPSTLE-1"}
    r = call(env, "POST", "/products/sku-map", json=body | {"variant_id": str(target)})
    assert r.status_code == 201, r.text
    assert r.json()["orders_rematched"] == 1
    with env["engine"].connect() as c:
        assert c.execute(text(line_sql), {"ws": env["ws"], "k": "SYNTH-APPSTLE-1"}).all() == [
            (target,)
        ]
        causes = c.execute(
            text("""SELECT r.cause FROM ledger.revision r JOIN ledger.order_header h
                    ON h.id = r.entity_id WHERE h.external_order_id = :e"""),
            {"e": order["id"]},
        ).scalars()
        assert "replay" in set(causes)
    again = call(env, "POST", "/products/sku-map", json=body | {"variant_id": str(target)})
    assert again.status_code == 409 and again.json()["error"]["code"] == "SKU_ALREADY_MAPPED"
    missing = call(env, "POST", "/products/sku-map", json=body | {"variant_id": str(uuid4())})
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "NOT_FOUND"


def fee_node(n, amount, kind="processing_fee"):
    return {
        "id": f"gid://shopify/TransactionFee/{n}",
        "type": kind,
        "amount": {"amount": amount, "currencyCode": "INR"},
        "taxAmount": {"amount": "0.0", "currencyCode": "INR"},
        "rate": "0.015",  # not kept
    }


def test_order_transaction_fees_are_kept_in_the_raw_record():
    node = order_node(1)
    node["transactions"][0]["fees"] = [fee_node(1, "35.48")]
    fees = body("order", node)["transactions"][0]["fees"]
    assert fees == [
        {
            "id": "gid://shopify/TransactionFee/1",
            "type": "processing_fee",
            "amount": {"shopMoney": {"amount": "35.4800", "currencyCode": "INR"}},
            "taxAmount": {"shopMoney": {"amount": "0.0000", "currencyCode": "INR"}},
        }
    ]


@pytest.mark.db
@pytest.mark.req("REQ-123")
def test_shopify_payments_fees_replace_the_estimate_per_order(env):
    """CALC-022: the processing fee on a successful order transaction becomes the order's payment
    fee (negative, `payment_fee` line); a failed transaction's fee and zero fees are skipped;
    another fee type stays in totals as Unclassified; re-normalizing writes nothing twice."""
    cid = env["connector"]
    order = order_node(9201, created="2026-11-21T10:00:00+05:30")
    sale = order["transactions"][0]
    sale["fees"] = [fee_node(1, "35.48"), fee_node(2, "4.00", "currency_conversion_fee")]
    failed = sale | {"id": "gid://shopify/OrderTransaction/92012", "status": "FAILURE"}
    failed["fees"] = [fee_node(3, "9.99")]
    zero = sale | {"id": "gid://shopify/OrderTransaction/92013", "fees": [fee_node(4, "0.00")]}
    order["transactions"] = [sale, failed, zero]
    raw(env, "order", order)
    for ln in line_nodes(9201):
        raw(env, "order_line", ln, parent=order["id"])
    out = call(env, "POST", f"/connectors/shopify/{cid}/normalize").json()["payment_fees"]
    assert out["fees_written"] == 2
    assert out["unclassified_fee_codes"] == ["SHOPIFY_PAYMENTS_CURRENCY_CONVERSION_FEE"]
    with env["engine"].connect() as c:
        rows = c.execute(
            text("""SELECT f.fee_code, f.amount, t.pnl_line, h.external_order_id
                    FROM ledger.fee_event f JOIN ledger.fee_taxonomy t ON t.id = f.taxonomy_id
                    LEFT JOIN ledger.order_header h ON h.id = f.order_id
                    WHERE f.store_id = :s AND f.event_group = 'ShopifyPayments'
                    ORDER BY f.fee_code"""),
            {"s": env["store"]},
        ).all()
    assert [tuple(r) for r in rows] == [
        (
            "SHOPIFY_PAYMENTS_CURRENCY_CONVERSION_FEE",
            Decimal("-4.0000"),
            "unclassified",
            order["id"],
        ),
        ("SHOPIFY_PAYMENTS_FEE", Decimal("-35.4800"), "payment_fee", order["id"]),
    ]
    again = call(env, "POST", f"/connectors/shopify/{cid}/normalize").json()["payment_fees"]
    assert again["fees_written"] == 0 and again["fees_unchanged"] == 2


def test_blank_sku_cannot_be_mapped(env):
    r = call(
        env,
        "POST",
        "/products/sku-map",
        json={"store_id": str(env["store"]), "channel_sku": "   ", "variant_id": str(uuid4())},
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


STORE_SQL = """SELECT s.id, s.name, s.market, s.currency, s.timezone, s.tax_basis, s.channel,
       s.shipping_policy, s.legal_entity_id, le.name AS entity_name, c.kind AS channel_kind
FROM ws.store s LEFT JOIN ws.legal_entity le ON le.id = s.legal_entity_id
JOIN ws.channel c ON c.code = s.channel WHERE s.id = :s"""


def month_payment_fees(env, start, end):
    from app.profit.service.book import build_book
    from app.profit.service.cells import total

    with env["engine"].begin() as c:
        c.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["ws"])})
        store = dict(c.execute(text(STORE_SQL), {"s": env["store"]}).mappings().one())
        return total(build_book(c, env["ws"], [store], start, end, "INR").cells).payment_fees


@pytest.mark.db
@pytest.mark.req("REQ-174")
def test_late_actual_fee_leaves_the_closed_month_and_reverses_its_estimate(env):
    """An actual fee recorded after its order's month closed: the closed month keeps its rule
    estimate; the first open month gets the actual plus the estimate's reversal (actual once)."""
    from datetime import date

    cid = env["connector"]
    with env["engine"].begin() as c:
        c.execute(
            text("UPDATE ing.connector SET store_id = :s WHERE id = :c AND store_id IS NULL"),
            {"s": env["store"], "c": cid},
        )
        c.execute(
            text("""INSERT INTO cost.payment_fee_rule(workspace_id,store_id,name,mode,gateway_pct,currency,starts_on)
                    VALUES (:ws,:s,'SYNTH 2%','rule',0.02,'INR','2026-01-01')"""),
            {"ws": env["ws"], "s": env["store"]},
        )
    created = "2026-03-10T10:00:00+05:30"
    v1 = order_node(9401, created=created)
    raw(env, "order", v1)
    for ln in line_nodes(9401):
        raw(env, "order_line", ln, parent=v1["id"])
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    march = (date(2026, 3, 1), date(2026, 3, 31))
    april = (date(2026, 4, 1), date(2026, 4, 30))
    before = month_payment_fees(env, *march)
    assert before == Decimal("-46.98")  # 2 % of 2349.00
    with env["engine"].begin() as c:
        c.execute(
            text("""INSERT INTO ws.period(workspace_id,store_id,grain,period_key,starts_at,ends_at,is_closed,closed_at,close_hash)
                    VALUES (:ws,:s,'month','2026-03','2026-02-28T18:30:00Z','2026-03-31T18:30:00Z',true,now(),'synth')"""),
            {"ws": env["ws"], "s": env["store"]},
        )
    v2 = order_node(9401, created=created, updated="2026-12-18T10:00:00+05:30")
    v2["transactions"][0]["fees"] = [fee_node(9401, "40.00")]
    raw(env, "order", v2)
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    assert month_payment_fees(env, *march) == before  # closed month unchanged
    assert month_payment_fees(env, *april) == Decimal("6.98")  # -40.00 actual + 46.98 reversal


@pytest.mark.db
@pytest.mark.req("REQ-123")
def test_mapping_a_sku_never_skips_a_newer_raw_versions_refund(env):
    """A newer raw version (with a refund) arrives before normalize; mapping its SKU must not mark
    the order as written: the next normalize writes the refund and the mapped product."""
    cid = env["connector"]
    with env["engine"].begin() as c:
        c.execute(
            text("UPDATE ing.connector SET store_id = :s WHERE id = :c AND store_id IS NULL"),
            {"s": env["store"], "c": cid},
        )
    created = "2026-12-01T10:00:00+05:30"
    v1 = order_node(9301, created=created)
    lines = line_nodes(9301, sku_a="SYNTH-AUDIT-UNMAPPED")
    lines[0]["variant"] = None
    raw(env, "order", v1)
    for ln in lines:
        raw(env, "order_line", ln, parent=v1["id"])
    assert call(env, "POST", f"/connectors/shopify/{cid}/normalize").status_code == 200
    refund = {
        "id": "gid://shopify/Refund/93011",
        "at": "2026-12-05T10:00:00+05:30",
        "total": "1000.00",
        "line": "1000.00",
    }
    v2 = order_node(9301, created=created, updated="2026-12-05T10:00:00+05:30", refunds=[refund])
    raw(env, "order", v2)
    with env["engine"].connect() as c:
        target = c.execute(
            text("SELECT id FROM cost.product_variant WHERE workspace_id = :ws LIMIT 1"),
            {"ws": env["ws"]},
        ).scalar_one()
    body = {"store_id": str(env["store"]), "channel_sku": "SYNTH-AUDIT-UNMAPPED"}
    r = call(env, "POST", "/products/sku-map", json=body | {"variant_id": str(target)})
    assert r.status_code == 201 and r.json()["orders_rematched"] == 0  # newer raw: normalize's job
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    with env["engine"].connect() as c:
        refunds = c.execute(
            text("""SELECT count(*) FROM ledger.refund_event r JOIN ledger.order_header h
                    ON h.id = r.order_id WHERE h.external_order_id = :e AND h.workspace_id = :ws"""),
            {"e": v1["id"], "ws": env["ws"]},
        ).scalar_one()
        variant = c.execute(
            text("""SELECT l.variant_id FROM ledger.order_line l JOIN ledger.order_header h
                    ON h.id = l.order_id WHERE h.external_order_id = :e
                    AND l.channel_sku = 'SYNTH-AUDIT-UNMAPPED' AND h.workspace_id = :ws"""),
            {"e": v1["id"], "ws": env["ws"]},
        ).scalar_one()
    assert refunds == 1 and variant == target


@pytest.mark.db
@pytest.mark.req("REQ-123")
def test_a_fee_waits_for_its_order_and_is_then_linked(env):
    """An order whose lines are not synced yet is not written; its fee is not written either (no
    unlinked fee next to a later estimate). Once the lines arrive, the fee is linked to it."""
    cid = env["connector"]
    with env["engine"].begin() as c:
        c.execute(
            text("UPDATE ing.connector SET store_id = :s WHERE id = :c AND store_id IS NULL"),
            {"s": env["store"], "c": cid},
        )
    order = order_node(9501, created="2026-11-22T10:00:00+05:30")
    order["transactions"][0]["fees"] = [fee_node(9501, "12.00")]
    raw(env, "order", order)  # lines not synced yet
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    fee_sql = """SELECT h.external_order_id FROM ledger.fee_event f
                 LEFT JOIN ledger.order_header h ON h.id = f.order_id
                 WHERE f.store_id = :s AND f.external_event_id = :id"""
    params = {"s": env["store"], "id": "gid://shopify/TransactionFee/9501"}
    with env["engine"].connect() as c:
        assert c.execute(text(fee_sql), params).all() == []
    for ln in line_nodes(9501):
        raw(env, "order_line", ln, parent=order["id"])
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    with env["engine"].connect() as c:
        assert c.execute(text(fee_sql), params).all() == [(order["id"],)]


@pytest.mark.db
@pytest.mark.req("REQ-056")
def test_stock_counts_active_listings_of_a_shared_sku_only(env):
    """Owner decision 2026-12-19: listings sharing a SKU each carry a stock count; only ACTIVE
    listings count (summed); an archived copy's count is ignored."""
    cid = env["connector"]
    with env["engine"].begin() as c:
        c.execute(
            text("UPDATE ing.connector SET store_id = :s WHERE id = :c AND store_id IS NULL"),
            {"s": env["store"], "c": cid},
        )
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")  # SKU-A: 37 from its own listing
    for n, status, qty in ((31, "ACTIVE", 5), (32, "ARCHIVED", 100)):
        raw(
            env,
            "product",
            {
                "id": f"gid://shopify/Product/{n}",
                "title": f"SYNTH copy {n}",
                "status": status,
                "updatedAt": "2026-12-01T00:00:00Z",
            },
        )
        raw(
            env,
            "variant",
            {
                "id": f"gid://shopify/ProductVariant/{n}",
                "sku": "SYNTH-SKU-A",
                "title": "Default Title",
                "updatedAt": "2026-12-01T00:00:00Z",
                "product": {"id": f"gid://shopify/Product/{n}"},
                "inventoryItem": {"id": f"gid://shopify/InventoryItem/{n}"},
            },
        )
        raw(
            env,
            "inventory_level",
            {
                "id": f"gid://shopify/InventoryLevel/{n}",
                "location": {"id": "gid://shopify/Location/1", "name": "SYNTH Location"},
                "quantities": [{"name": "available", "quantity": qty}],
            },
            f"gid://shopify/InventoryItem/{n}",
        )
    out = call(env, "POST", f"/connectors/shopify/{cid}/normalize").json()["inventory"]
    assert out["inactive_listings"] >= 1
    with env["engine"].connect() as c:
        available = c.execute(
            text("""SELECT s.available FROM inv.stock_snapshot s
                    JOIN cost.sku_map m ON m.variant_id = s.variant_id AND m.store_id = :st
                    WHERE s.warehouse_id = :w AND m.channel_sku = 'SYNTH-SKU-A'
                    ORDER BY s.day DESC LIMIT 1"""),
            {"w": env["wh"], "st": env["store"]},
        ).scalar_one()
    assert available == 42  # 37 + 5 (active copy); the archived copy's 100 is not stock


def test_custom_item_name_is_kept_only_for_lines_without_a_variant():
    custom = body("order_line", {"id": "gid://shopify/LineItem/1", "sku": None, "name": " WFS02 ",
                                 "quantity": 1, "variant": None}, "gid://shopify/Order/1")  # fmt: skip
    listed = body("order_line", {"id": "gid://shopify/LineItem/2", "sku": "A", "name": "Filter",
                                 "quantity": 1, "variant": {"id": "gid://shopify/ProductVariant/1"}},
                  "gid://shopify/Order/1")  # fmt: skip
    assert custom["customName"] == "WFS02" and "customName" not in listed and "name" not in listed


@pytest.mark.db
@pytest.mark.req("REQ-123")
def test_custom_line_is_rekeyed_by_its_name_and_matches_an_existing_sku(env):
    """A custom item (no variant, no SKU) first synced without its name is keyed by its line id;
    once its line arrives with the name (an existing SKU code), normalize re-keys the order once
    and the line gets that product."""
    cid = env["connector"]
    with env["engine"].begin() as c:
        c.execute(
            text("UPDATE ing.connector SET store_id = :s WHERE id = :c AND store_id IS NULL"),
            {"s": env["store"], "c": cid},
        )
    order = order_node(9601, created="2026-12-02T10:00:00+05:30")
    lines = line_nodes(9601)
    lines[1] = lines[1] | {"sku": None, "variant": None}  # the custom item
    raw(env, "order", order)
    for ln in lines:
        raw(env, "order_line", ln, parent=order["id"])
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    line_sql = """SELECT l.channel_sku, l.variant_id IS NOT NULL FROM ledger.order_line l
                  JOIN ledger.order_header h ON h.id = l.order_id
                  WHERE h.external_order_id = :e AND h.workspace_id = :ws
                    AND l.external_line_id = :l"""
    params = {"e": order["id"], "ws": env["ws"], "l": lines[1]["id"]}
    with env["engine"].connect() as c:
        assert c.execute(text(line_sql), params).one() == (lines[1]["id"], False)
    raw(env, "order_line", lines[1] | {"name": "SYNTH-SKU-B"}, parent=order["id"])
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    with env["engine"].connect() as c:
        assert c.execute(text(line_sql), params).one() == ("SYNTH-SKU-B", True)


@pytest.mark.db
@pytest.mark.req("REQ-174")
def test_closed_month_order_normalizes_once_and_its_order_level_refund_row_once(env):
    """A closed-month order read from a newer raw keeps its frozen lines, but the header records
    that raw: the next normalize reports it unchanged and the shipping (order-level) refund row,
    whose line id is NULL, is not inserted again (CALC-004)."""
    cid = env["connector"]
    created = "2026-02-10T10:00:00+05:30"
    v1 = order_node(9501, created=created)
    raw(env, "order", v1)
    for ln in line_nodes(9501):
        raw(env, "order_line", ln, parent=v1["id"])
    call(env, "POST", f"/connectors/shopify/{cid}/normalize")
    with env["engine"].begin() as c:
        c.execute(
            text("""INSERT INTO ws.period(workspace_id,store_id,grain,period_key,starts_at,ends_at,
                      is_closed,closed_at,close_hash)
                    VALUES (:ws,:s,'month','2026-02','2026-01-31T18:30:00Z','2026-02-28T18:30:00Z',
                      true,now(),'synth')"""),
            {"ws": env["ws"], "s": env["store"]},
        )
    refund = {
        "id": "gid://shopify/Refund/95011",
        "at": "2026-12-05T10:00:00+05:30",
        "total": "1100.00",  # 100 beyond its line: an order-level (shipping) refund row
        "line": "1000.00",
    }
    v2 = order_node(9501, created=created, updated="2026-12-05T10:00:00+05:30", refunds=[refund])
    raw(env, "order", v2)
    runs = [
        call(env, "POST", f"/connectors/shopify/{cid}/normalize").json()["orders"]
        for _ in range(3)
    ]
    with env["engine"].connect() as c:
        rows = c.execute(
            text("""SELECT r.external_refund_id, count(*) FROM ledger.refund_event r
                    JOIN ledger.order_header h ON h.id = r.order_id
                    WHERE h.external_order_id = :e AND h.workspace_id = :ws
                    GROUP BY r.external_refund_id ORDER BY 1"""),
            {"e": v1["id"], "ws": env["ws"]},
        ).all()
        at_latest, gateway = c.execute(
            text("""SELECT h.raw_payload_id = (SELECT id FROM ing.raw_payload WHERE external_id = :e
                      AND workspace_id = :ws ORDER BY received_at DESC LIMIT 1), h.payment_gateway
                    FROM ledger.order_header h WHERE h.external_order_id = :e AND h.workspace_id = :ws"""),
            {"e": v1["id"], "ws": env["ws"]},
        ).one()
    assert [tuple(r) for r in rows] == [
        ("gid://shopify/Refund/95011#0", 1),
        ("gid://shopify/Refund/95011#order", 1),
    ]
    assert at_latest and runs[0]["orders_written"] == 1
    assert gateway == "razorpay"  # the successful transaction's gateway (CALC-022 rules)
    assert all(r["orders_unchanged"] >= 1 for r in runs[1:])  # other tests' orders count too
    assert [r["orders_written"] for r in runs[1:]] == [0, 0]
