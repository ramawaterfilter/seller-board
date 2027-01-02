# ruff: noqa: E501
"""Period close per store (WP-07; REQ-174, F-D09; CALC-024, GV-025; spec §4.3, §6.2 /periods;
owner decisions 2026-12-17).

Synthetic demo ledger (orders 2026-06-22..2026-10-20, stores IN and UK) against PostgreSQL 16. The
API tests run in file order and share one workspace: UK July is closed while India July stays
open -> late facts -> restatement delta -> cost / expense / settings / B2B guards -> drift ->
per-store reopen."""

import os
import random
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from app.b2b.service.common import require_open_period
from app.errors import AppError
from app.ledger.domain.facts import Fee, Order, OrderLine, Refund
from app.ledger.repo import demo
from app.ledger.service.demo_seed import seed_demo
from app.ledger.service.writer import (
    StoreRef,
    WriteResult,
    ingest,
    restatement_delta,
    write_order,
)
from app.main import create_app
from app.profit.repo.read import line_aggregates
from app.settings import Settings
from app.workspace.domain import periods as rules
from app.workspace.service.auth import PASSWORDS
from app.workspace.service.auth_secrets import AuthSecrets
from app.workspace.service.totp import totp_code
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
PASSWORD = "synthetic-password-for-tests"
IST = ZoneInfo("Asia/Kolkata")
LONDON = ZoneInfo("Europe/London")
JULY = {"period": "custom", "from": "2026-07-01", "to": "2026-07-31"}
AUGUST = {"period": "custom", "from": "2026-08-01", "to": "2026-08-31"}
FUNCTIONS = {
    "finance": (
        "profit.read",
        "costing.read",
        "costing.write",
        "finance.period.close",
        "finance.period.reopen",
        "alerts.manage",
    ),
    "closer": ("profit.read", "finance.period.close"),
}


def _url():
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
    return url


def _login(client, email):
    challenge = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD, "method": "totp"}
    )
    verified = client.post(
        "/api/v1/auth/mfa/verify",
        json={
            "challenge_id": challenge.json()["challenge_id"],
            "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
        },
    )
    assert verified.status_code == 200, verified.text
    return verified.json()["csrf_token"]


def _store(conn, workspace, market):
    row = conn.execute(
        text("""SELECT s.id, s.channel, s.legal_entity_id, c.id AS connector FROM ws.store s
                JOIN ing.connector c ON c.store_id = s.id
                WHERE s.workspace_id = :ws AND s.market = :m AND s.channel = 'shopify'"""),
        {"ws": workspace, "m": market},
    ).one()
    return StoreRef(row.id, workspace, row.channel, row.legal_entity_id, row.connector)


def _july_line(conn, store):
    """A fulfilled, untagged, unrefunded July order line of the store with a known unit cost."""
    return conn.execute(
        text("""SELECT h.external_order_id, l.external_line_id, l.channel_sku, l.id, l.variant_id,
                       l.qty_ordered, l.item_price, l.item_tax, l.promo_discount,
                       l.shipping_price, l.shipping_tax, h.order_ts
                FROM ledger.order_header h JOIN ledger.order_line l ON l.order_id = h.id
                WHERE h.store_id = :s AND h.order_ts >= '2026-07-05' AND h.order_ts < '2026-07-25'
                  AND h.status = 'fulfilled' AND cardinality(h.tags) = 0 AND l.variant_id IS NOT NULL
                  AND (SELECT count(*) FROM ledger.order_line x WHERE x.order_id = h.id) = 1
                  AND NOT EXISTS (SELECT 1 FROM ledger.refund_event r WHERE r.order_id = h.id)
                  AND EXISTS (SELECT 1 FROM cost.cost_batch b WHERE b.variant_id = l.variant_id
                              AND b.receipt_date <= '2026-07-05' AND b.deleted_at IS NULL)
                ORDER BY h.order_ts LIMIT 1"""),
        {"s": store.id},
    ).one()


@pytest.fixture(scope="module")
def env():
    url = _url()
    engine = create_engine(make_url(url), hide_parameters=True)
    workspace, role = uuid4(), uuid4()
    users = {name: uuid4() for name in FUNCTIONS}
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH periods',false)"),
            {"id": workspace},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for name, uid in users.items():
            conn.execute(
                text(
                    'INSERT INTO ws."user"(id,email,display_name,password_hash) VALUES (:id,:e,:n,:h)'
                ),
                {
                    "id": uid,
                    "e": f"{name}-{uid}@example.test",
                    "n": f"SYNTH {name}",
                    "h": PASSWORDS.hash(PASSWORD),
                },
            )
            conn.execute(
                text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
                {"u": uid, "s": secrets.encrypt(SECRET)},
            )
            for function in FUNCTIONS[name]:
                conn.execute(
                    text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                            product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"""),
                    {"ws": workspace, "u": uid, "r": role, "f": function},
                )
        seed_demo(conn, workspace, date(2026, 10, 20), days=120)
        uk, india = _store(conn, workspace, "UK"), _store(conn, workspace, "IN")
        july_line = _july_line(conn, uk)
        variant = conn.execute(
            text(
                "SELECT id FROM cost.product_variant WHERE workspace_id=:ws AND variant_sku='SKU-GF-17L'"
            ),
            {"ws": workspace},
        ).scalar_one()
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{workspace}", 50001)) as client:
        clients = {}  # one client (one event loop); each user's session cookies swapped in
        for name in FUNCTIONS:
            client.cookies.clear()
            csrf = _login(client, f"{name}-{users[name]}@example.test")
            clients[name] = (
                client,
                {"X-Workspace-Id": str(workspace), "X-CSRF-Token": csrf},
                dict(client.cookies),
            )
        yield {
            "clients": clients,
            "engine": engine,
            "workspace": workspace,
            "users": users,
            "store": uk,
            "india": india,
            "july_line": july_line,
            "variant": variant,
            "state": {},
        }
    engine.dispose()


def call(env, method, path, who="finance", **kwargs):
    client, headers, cookies = env["clients"][who]
    client.cookies.clear()
    client.cookies.update(cookies)
    headers = {**headers, **kwargs.pop("headers", {})}
    return client.request(method, f"/api/v1{path}", headers=headers, **kwargs)


def metrics(env, window, store=None, currency="GBP"):
    store = store or env["store"]
    params = {**window, "currency": currency, "store": str(store.id)}
    body = call(env, "GET", "/profit/summary", params=params)
    assert body.status_code == 200, body.text
    return body.json()["metrics"]


def india(env, window):
    return metrics(env, window, env["india"], "INR")


def amount(money) -> Decimal:
    return Decimal(money["amount"])


def period(env, key, store=None):
    store = store or env["store"]
    rows = call(env, "GET", "/periods", params={"store": str(store.id)}).json()["periods"]
    return next(p for p in rows if p["period_key"] == key)


def closed_error(response, month="2026-07", store=None, env=None):
    """422 PERIOD_CLOSED naming the month and the UK store (details)."""
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "PERIOD_CLOSED"
    assert error["details"]["closed_period"] == month
    if store is not None:
        assert error["details"]["store_id"] == str(store.id)
        assert error["details"]["store_name"] == "Shopify UK (SYNTH)"
    return error


def late_facts(env, suffix: str):
    """A UK July order first seen now, a refund now on an existing UK July order and a UK July fee;
    an India July order first seen now."""
    line = env["july_line"]
    order = Order(
        f"SYNTH-LATE-{suffix}",
        "fulfilled",
        datetime(2026, 7, 15, 11, tzinfo=LONDON),
        "GBP",
        (OrderLine("L1", line.channel_sku, 1, Decimal("118.00")),),
        Decimal("118.00"),
    )
    refund = Refund(
        f"SYNTH-LATE-R-{suffix}",
        line.external_order_id,
        line.external_line_id,
        datetime(2026, 7, 20, 12, tzinfo=LONDON),
        1,
        Decimal("50.00"),
        "GBP",
    )
    fee = Fee(
        f"SYNTH-LATE-F-{suffix}",
        None,
        "Adjustment",
        "ShopifyPaymentsFee",
        datetime(2026, 7, 21, 12, tzinfo=LONDON),
        Decimal("-2.50"),
        "GBP",
    )
    in_order = Order(
        f"SYNTH-LATE-IN-{suffix}",
        "fulfilled",
        datetime(2026, 7, 15, 11, tzinfo=IST),
        "INR",
        (OrderLine("L1", line.channel_sku, 1, Decimal("1180.00")),),
        Decimal("1180.00"),
    )
    with env["engine"].begin() as conn:
        result = ingest(conn, env["store"], [order, refund, fee])
        assert ingest(conn, env["india"], [in_order]).raw_written == 1
    assert result.raw_written == 3


@pytest.mark.req("REQ-174")
def test_close_is_per_store_and_validates(env):
    uk, india_store = env["store"], env["india"]
    assert (
        call(
            env, "POST", "/periods", json={"period_key": "2026-13", "store_id": str(uk.id)}
        ).status_code
        == 400
    )
    assert call(env, "POST", "/periods", json={"period_key": "2026-07"}).status_code == 400
    unknown = call(
        env, "POST", "/periods", json={"period_key": "2026-07", "store_id": str(uuid4())}
    )
    assert unknown.status_code == 404
    july = call(env, "POST", "/periods", json={"period_key": "2026-07", "store_id": str(uk.id)})
    assert july.status_code == 201, july.text
    again = call(env, "POST", "/periods", json={"period_key": "2026-07", "store_id": str(uk.id)})
    assert again.json()["id"] == july.json()["id"]  # idempotent materialization
    body = july.json()
    assert body["store_id"] == str(uk.id) and body["store_name"] == "Shopify UK (SYNTH)"
    assert datetime.fromisoformat(body["starts_at"]) == datetime(2026, 7, 1, tzinfo=LONDON)
    in_july = call(
        env, "POST", "/periods", json={"period_key": "2026-07", "store_id": str(india_store.id)}
    ).json()
    assert in_july["id"] != body["id"]  # one month per store
    assert datetime.fromisoformat(in_july["starts_at"]) == datetime(2026, 7, 1, tzinfo=IST)
    future = call(
        env, "POST", "/periods", json={"period_key": "2099-01", "store_id": str(uk.id)}
    ).json()
    early = call(env, "POST", f"/periods/{future['id']}/close", json={"revision": 1})
    assert early.status_code == 422 and early.json()["error"]["code"] == "PERIOD_NOT_ENDED"
    env["state"]["july_before"] = metrics(env, JULY)
    env["state"]["august_before"] = metrics(env, AUGUST)
    env["state"]["india_july_before"] = india(env, JULY)
    stale = call(env, "POST", f"/periods/{body['id']}/close", json={"revision": 9})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    closed = call(
        env, "POST", f"/periods/{body['id']}/close", headers={"If-Match": '"rev-1"'}, json={}
    )
    assert closed.status_code == 200, closed.text
    body = closed.json()
    assert body["is_closed"] and len(body["close_hash"]) == 64 and body["revision"] == 2
    twice = call(env, "POST", f"/periods/{body['id']}/close", json={"revision": 2})
    assert twice.status_code == 409 and twice.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    drift = call(env, "GET", f"/periods/{body['id']}/drift").json()
    assert drift["drift"] is False and drift["current_hash"] == body["close_hash"]
    assert drift["store_id"] == str(uk.id)
    listed = call(env, "GET", "/periods", params={"store": str(uk.id)}).json()["periods"]
    assert {p["store_id"] for p in listed} == {str(uk.id)}
    assert period(env, "2026-07", india_store)["is_closed"] is False  # India July stays open
    with env["engine"].begin() as conn:
        audit = conn.execute(
            text("""SELECT after FROM platform.audit_log WHERE workspace_id = :ws
                    AND action = 'period.closed'"""),
            {"ws": env["workspace"]},
        ).scalar_one()
    assert audit == {
        "period_key": "2026-07",
        "store_id": str(uk.id),
        "close_hash": body["close_hash"],
    }


@pytest.mark.req("REQ-174")
def test_late_facts_post_to_the_store_s_open_month_with_lineage(env):
    """GV-025 per store: UK July is unchanged and UK August gets the amounts; India July is open,
    so its late order stays in India July."""
    late_facts(env, "1")
    assert metrics(env, JULY) == env["state"]["july_before"]  # closed_period_delta 0
    august = metrics(env, AUGUST)
    before = env["state"]["august_before"]
    assert amount(august["sales"]) - amount(before["sales"]) == Decimal("68.0000")  # 118 - 50
    assert august["units"] == before["units"] + 1
    in_july = india(env, JULY)
    assert in_july["units"] == env["state"]["india_july_before"]["units"] + 1
    env["state"]["august_late"] = august
    body = call(env, "GET", "/periods").json()
    assert body["late_postings"] == [
        {
            "store_id": str(env["store"].id),
            "store_name": "Shopify UK (SYNTH)",
            "posted_period_key": "2026-08",
            "original_period_key": "2026-07",
            "lineage": "ORIGINAL:2026-07",
            "orders": 1,
            "restatements": 0,
            "refunds": 1,
            "fees": 1,
        }
    ]
    other = call(env, "GET", "/periods", params={"store": str(env["india"].id)}).json()
    assert other["late_postings"] == []
    july = period(env, "2026-07")
    assert call(env, "GET", f"/periods/{july['id']}/drift").json()["drift"] is False


def _variant_cogs(conn, env, variant) -> Decimal:
    """The variant's COGS in UK August from the book's read model (source currency, no FX)."""
    rows = line_aggregates(
        conn, env["workspace"], [env["store"].id], date(2026, 8, 1), date(2026, 8, 31)
    )
    return sum((r["cogs"] or Decimal(0) for r in rows if r["variant_id"] == variant), Decimal(0))


def _restated(line, extra_price: Decimal, extra_qty: int) -> Order:
    return Order(
        line.external_order_id,
        "fulfilled",
        line.order_ts,
        "GBP",
        (
            OrderLine(
                line.external_line_id,
                line.channel_sku,
                line.qty_ordered + extra_qty,
                line.item_price + extra_price,
                line.item_tax,
                line.promo_discount,
                line.shipping_price,
                line.shipping_tax,
            ),
        ),
        line.item_price + extra_price + line.shipping_price - line.promo_discount,
    )


@pytest.mark.req("REQ-174")
def test_restated_order_posts_the_difference_to_the_open_month(env):
    """Owner decision 2026-12-17: the closed month keeps its figures (byte-identical summary and
    close hash); the first open month moves by exactly new minus old, lineage ORIGINAL:<month>."""
    line = env["july_line"]
    with env["engine"].begin() as conn:
        cogs_before = _variant_cogs(conn, env, line.variant_id)
        result = ingest(conn, env["store"], [_restated(line, Decimal("9.90"), 1)])
        frozen = conn.execute(
            text("SELECT qty_ordered, item_price FROM ledger.order_line WHERE id = :id"),
            {"id": line.id},
        ).one()
        rows = conn.execute(
            text("""SELECT qty, item_price, item_tax, promo_discount, shipping_price, currency
                    FROM ledger.order_restatement WHERE order_id = (
                      SELECT order_id FROM ledger.order_line WHERE id = :id)"""),
            {"id": line.id},
        ).all()
        unit_cost = conn.execute(
            text("""SELECT b.unit_cost FROM cost.cost_batch b WHERE b.variant_id = :v
                      AND b.deleted_at IS NULL AND (b.store_id IS NULL OR b.store_id = :s)
                      AND b.receipt_date <= (CAST(:ts AS timestamptz) AT TIME ZONE 'Europe/London')::date
                    ORDER BY (b.store_id IS NULL), b.receipt_date DESC, b.created_at DESC, b.id DESC
                    LIMIT 1"""),
            {"v": line.variant_id, "s": env["store"].id, "ts": line.order_ts},
        ).scalar_one()
        again = ingest(conn, env["store"], [_restated(line, Decimal("9.90"), 1)])
        replay = WriteResult()  # the normaliser's path: same raw id, nothing new to post
        raw = conn.execute(
            text(
                "SELECT raw_payload_id FROM ledger.order_restatement WHERE order_id = (SELECT "
                "order_id FROM ledger.order_line WHERE id = :id) LIMIT 1"
            ),
            {"id": line.id},
        ).scalar_one()
        write_order(conn, env["store"], _restated(line, Decimal("9.90"), 1), raw, "replay", replay)
        count = conn.execute(
            text("SELECT count(*) FROM ledger.order_restatement WHERE workspace_id = :ws"),
            {"ws": env["workspace"]},
        ).scalar_one()
    assert result.restated_as_delta == {line.external_order_id}
    assert (frozen.qty_ordered, frozen.item_price) == (line.qty_ordered, line.item_price)
    assert rows == [(1, Decimal("9.9000"), Decimal(0), Decimal(0), Decimal(0), "GBP")]
    assert again.duplicates == 1 and replay.restated_as_delta == set() and count == 1  # idempotent
    july = period(env, "2026-07")
    assert metrics(env, JULY) == env["state"]["july_before"]
    assert call(env, "GET", f"/periods/{july['id']}/drift").json()["drift"] is False
    august, late = metrics(env, AUGUST), env["state"]["august_late"]
    assert amount(august["sales"]) - amount(late["sales"]) == Decimal("9.9000")
    assert august["units"] == late["units"] + 1
    with env["engine"].begin() as conn:  # COGS effect: one more unit at the July unit cost
        assert _variant_cogs(conn, env, line.variant_id) - cogs_before == unit_cost
    lineage = call(env, "GET", "/periods").json()["late_postings"]
    assert [(r["lineage"], r["restatements"]) for r in lineage] == [("ORIGINAL:2026-07", 1)]
    # GV-074 still holds with a posted difference in the month: compat net profit == CM
    params = {
        **AUGUST,
        "currency": "GBP",
        "grain": "month",
        "store": str(env["store"].id),
    }
    nets = []
    for basis in ("compat", "cm"):
        body = call(env, "GET", "/profit/pnl", params={**params, "basis": basis})
        assert body.status_code == 200, body.text
        nets.append(next(r for r in body.json()["rows"] if r["line"] == "net_profit"))
    assert nets[0]["total"] == nets[1]["total"] and nets[0]["values"] == nets[1]["values"]


def test_restatement_delta_reverses_a_remapped_line():
    """A variant change reverses the counted line under its old key and books the new one."""
    old = {
        "external_line_id": "L1",
        "channel_sku": "S",
        "variant_id": "v1",
        "currency": "GBP",
        "qty": 2,
        "item_price": Decimal("20"),
        "item_tax": Decimal("0"),
        "promo_discount": Decimal("1"),
        "shipping_price": Decimal("0"),
        "shipping_tax": Decimal("0"),
    }
    assert restatement_delta([old], [old]) == []
    rows = restatement_delta([old], [{**old, "variant_id": "v2", "qty": 1}])
    assert [(r["variant"], r["qty"], r["item_price"]) for r in rows] == [
        ("v1", -2, Decimal("-20")),
        ("v2", 1, Decimal("20")),
    ]
    assert restatement_delta([old], []) == [
        {
            "ext": "L1",
            "sku": "S",
            "variant": "v1",
            "currency": "GBP",
            "qty": -2,
            "item_price": Decimal("-20"),
            "item_tax": Decimal("0"),
            "promo_discount": Decimal("-1"),
            "shipping_price": Decimal("0"),
            "shipping_tax": Decimal("0"),
        }
    ]


@pytest.mark.req("REQ-174")
def test_cost_batches_are_guarded_per_store(env):
    uk, india_store = env["store"], env["india"]
    path = f"/variants/{env['variant']}/cost-batches"
    batch = {"receipt_date": "2026-07-10", "unit_cost": "1", "currency": "INR"}
    error = closed_error(call(env, "POST", path, json=batch), store=uk)  # all stores: UK is closed
    assert error["details"]["suggested_period"] == "2026-08"
    closed_error(call(env, "POST", path, json={**batch, "store_id": str(uk.id)}), store=uk)
    # earlier than the closed month: it would still reach July's orders
    closed_error(call(env, "POST", path, json={**batch, "receipt_date": "2026-06-25"}), store=uk)
    own = call(env, "POST", path, json={**batch, "store_id": str(india_store.id)})
    assert own.status_code == 201, own.text  # India July is open
    assert (
        call(
            env,
            "DELETE",
            f"/cost-batches/{own.json()['id']}",
            params={"revision": own.json()["revision"]},
        ).status_code
        == 204
    )
    sku = env["july_line"].channel_sku
    checked = call(
        env,
        "POST",
        "/cost-import",
        json={
            "mode": "validate_only",
            "file_name": "synth.csv",
            "content": f"sku,receipt_date,unit_cost,currency\n{sku},2026-07-02,10,INR\n",
        },
    )
    assert [e["code"] for e in checked.json()["errors"]] == ["PERIOD_CLOSED"]
    allowed = call(env, "POST", path, json={**batch, "receipt_date": "2026-08-03"})
    assert allowed.status_code == 201, allowed.text
    removed = call(
        env,
        "DELETE",
        f"/cost-batches/{allowed.json()['id']}",
        params={"revision": allowed.json()["revision"]},
    )
    assert removed.status_code == 204
    assert metrics(env, JULY) == env["state"]["july_before"]


@pytest.mark.req("REQ-174")
def test_expenses_are_guarded_per_store(env):
    uk, india_store = env["store"], env["india"]
    one_off = {
        "kind": "indirect",
        "name": "SYNTH late rent",
        "amount": "1500",
        "currency": "INR",
        "frequency": "one_time",
        "starts_on": "2026-07-10",
    }
    closed_error(call(env, "POST", "/expenses", json=one_off), store=uk)  # workspace-wide
    closed_error(call(env, "POST", "/expenses", json={**one_off, "store_id": str(uk.id)}), store=uk)
    own = call(env, "POST", "/expenses", json={**one_off, "store_id": str(india_store.id)})
    assert own.status_code == 201, own.text  # India July is open
    assert (
        call(
            env,
            "DELETE",
            f"/expenses/{own.json()['id']}",
            params={"revision": own.json()["revision"]},
        ).status_code
        == 204
    )
    monthly = {**one_off, "frequency": "monthly", "starts_on": "2026-06-01"}
    closed_error(call(env, "POST", "/expenses", json=monthly), store=uk)
    created = call(env, "POST", "/expenses", json={**monthly, "starts_on": "2026-08-01"})
    assert created.status_code == 201, created.text
    backdate = call(
        env,
        "PATCH",
        f"/expenses/{created.json()['id']}",
        json={"revision": created.json()["revision"], "starts_on": "2026-07-01"},
    )
    closed_error(backdate, store=uk)
    ended = call(
        env,
        "PATCH",
        f"/expenses/{created.json()['id']}",
        json={"revision": created.json()["revision"], "ends_on": "2026-09-30"},
    )
    assert ended.status_code == 200, ended.text
    assert (
        call(
            env,
            "DELETE",
            f"/expenses/{created.json()['id']}",
            params={"revision": ended.json()["revision"]},
        ).status_code
        == 204
    )
    assert metrics(env, JULY) == env["state"]["july_before"]


def _create_and_remove(env, path, body):
    created = call(env, "POST", path, json=body)
    assert created.status_code == 201, created.text
    row = created.json()
    removed = call(env, "DELETE", f"{path}/{row['id']}", params={"revision": row["revision"]})
    assert removed.status_code == 204, removed.text


@pytest.mark.req("REQ-174")
def test_profiles_that_would_alter_a_closed_month_are_blocked(env):
    uk, india_store = env["store"], env["india"]
    shipping = {
        "kind": "shipping",
        "name": "SYNTH courier",
        "currency": "GBP",
        "cost_per_unit": "2",
        "starts_on": "2026-07-01",
    }
    pick = {
        "kind": "pick_pack",
        "name": "SYNTH 3PL",
        "currency": "GBP",
        "per_order": "1",
        "per_item": "0.5",
        "starts_on": "2026-06-01",
    }
    returns = {
        "name": "SYNTH returns desk",
        "currency": "GBP",
        "return_ship_per_item": "3",
        "starts_on": "2026-07-01",
    }
    for path, body in (
        ("/fulfilment-profiles", shipping),
        ("/fulfilment-profiles", pick),
        ("/return-cost-profiles", returns),
    ):
        closed_error(call(env, "POST", path, json=body), store=uk)  # all stores
        closed_error(call(env, "POST", path, json={**body, "store_id": str(uk.id)}), store=uk)
        _create_and_remove(env, path, {**body, "store_id": str(india_store.id)})  # open
        _create_and_remove(env, path, {**body, "starts_on": "2026-08-01"})  # after the close
    # an open-ended profile may be ended after the closed month, not inside it
    profile = call(
        env, "POST", "/fulfilment-profiles", json={**shipping, "starts_on": "2026-08-01"}
    ).json()
    ends = call(
        env,
        "PATCH",
        f"/fulfilment-profiles/{profile['id']}",
        json={"revision": profile["revision"], "ends_on": "2026-09-30"},
    )
    assert ends.status_code == 200, ends.text
    call(
        env,
        "DELETE",
        f"/fulfilment-profiles/{profile['id']}",
        params={"revision": ends.json()["revision"]},
    )
    assert metrics(env, JULY) == env["state"]["july_before"]


@pytest.mark.req("REQ-174")
def test_payment_fee_rules_that_would_alter_a_closed_month_are_blocked(env):
    uk, india_store = env["store"], env["india"]
    rule = {
        "name": "SYNTH gateway",
        "currency": "GBP",
        "platform_pct": "0.02",
        "gateway_pct": "0.01",
        "fixed_fee": "0.2",
        "starts_on": "2026-01-01",
    }
    closed_error(call(env, "POST", "/payment-fee-rules", json=rule), store=uk)
    _create_and_remove(env, "/payment-fee-rules", {**rule, "store_id": str(india_store.id)})
    _create_and_remove(env, "/payment-fee-rules", {**rule, "starts_on": "2026-08-01"})


@pytest.mark.req("REQ-174")
def test_inclusion_rules_that_would_alter_a_closed_month_are_blocked(env):
    uk, india_store = env["store"], env["india"]
    fulfilled = {"rule_type": "status", "value": "fulfilled"}
    closed_error(call(env, "POST", "/order-inclusion-rules", json=fulfilled), store=uk)
    closed_error(
        call(env, "POST", "/order-inclusion-rules", json={**fulfilled, "store_id": str(uk.id)}),
        store=uk,
    )
    _create_and_remove(
        env, "/order-inclusion-rules", {**fulfilled, "store_id": str(india_store.id)}
    )
    unused = call(
        env, "POST", "/order-inclusion-rules", json={"rule_type": "tag", "value": "SYNTH-NONE"}
    )
    assert unused.status_code == 201, unused.text  # matches no order in a closed month
    retag = call(
        env,
        "PATCH",
        f"/order-inclusion-rules/{unused.json()['id']}",
        json={"revision": unused.json()["revision"], "retain_costs": False},
    )
    assert retag.status_code == 200, retag.text
    call(
        env,
        "DELETE",
        f"/order-inclusion-rules/{unused.json()['id']}",
        params={"revision": retag.json()["revision"]},
    )


@pytest.mark.req("REQ-174")
def test_fee_reclassification_fx_and_store_settings_are_blocked(env):
    uk = env["store"]
    rows = call(env, "GET", "/fee-taxonomy").json()["items"]
    fee = next(r for r in rows if r["fee_code"] == "ShopifyPaymentsFee")
    moved = call(
        env,
        "PATCH",
        f"/fee-taxonomy/{fee['id']}",
        json={"revision": fee["revision"], "pnl_line": "other"},
    )
    closed_error(moved, store=uk)
    with env["engine"].connect() as conn:
        for day, refused in ((date(2026, 7, 20), True), (date(2026, 11, 2), False)):
            tx = conn.begin()
            conn.execute(
                text("SELECT set_config('app.workspace_id', :ws, true)"),
                {"ws": str(env["workspace"])},
            )
            try:
                conn.execute(
                    text("""INSERT INTO ws.currency_rate(workspace_id,base,quote,rate_date,rate,source)
                            VALUES (:ws,'GBP','INR',:d,111,'manual')"""),
                    {"ws": env["workspace"], "d": day},
                )
                assert not refused
            except Exception as exc:  # noqa: BLE001 - the trigger's PERIOD_CLOSED
                assert refused and "PERIOD_CLOSED 2026-07" in str(exc)
            tx.rollback()
        revision = conn.execute(
            text("SELECT revision FROM ws.store WHERE id = :id"), {"id": uk.id}
        ).scalar_one()
    booking = call(
        env,
        "PUT",
        f"/stores/{uk.id}/refund-settings",
        json={
            "revision": revision,
            "refund_booking": "order_date",
            "refunded_cogs_policy": "zero_for_all",
        },
    )
    closed_error(booking, store=uk)
    assert metrics(env, JULY) == env["state"]["july_before"]


@pytest.mark.req("REQ-174")
def test_b2b_posting_checks_the_document_s_store(env):
    with env["engine"].begin() as conn:
        with pytest.raises(AppError) as refused:
            require_open_period(conn, env["workspace"], env["store"].id, date(2026, 7, 10))
        require_open_period(conn, env["workspace"], env["india"].id, date(2026, 7, 10))
        require_open_period(conn, env["workspace"], env["store"].id, date(2026, 8, 1))
    assert refused.value.code == "PERIOD_CLOSED" and refused.value.details["store_id"] == str(
        env["store"].id
    )


@pytest.mark.req("REQ-174")
def test_courier_actuals_matched_after_the_close_post_to_the_open_month(env):
    """CALC-105 x REQ-174 (issue hunt P3): a courier charge matched to an order after that
    order's month closed leaves the closed month as it was (its shipping estimate stays) and
    posts to the store's first open month, net of that estimate, so the actual counts once.
    The UK store has no shipping profile here: the closed month carried no estimate, so the
    open month takes the whole charge."""
    uk = env["store"]

    def shipping_line(window) -> Decimal:
        params = {**window, "currency": "GBP", "store": str(uk.id)}
        body = call(env, "GET", "/profit/pnl", params=params).json()
        row = next((r for r in body["rows"] if r["line"] == "shipping_costs"), None)
        return amount(row["total"]) if row else Decimal(0)  # no line until actuals exist

    july_before, august_before = metrics(env, JULY), metrics(env, AUGUST)
    shipping_before = shipping_line(AUGUST)
    with env["engine"].begin() as conn:
        conn.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])}
        )
        order = conn.execute(
            text("""SELECT h.id FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id
                    WHERE h.workspace_id = :ws AND h.store_id = :s AND h.tags = '{}'
                      AND (h.order_ts AT TIME ZONE s.timezone)::date BETWEEN '2026-07-01' AND '2026-07-31'
                      AND NOT EXISTS (SELECT 1 FROM ing.courier_charge c WHERE c.matched_order_id = h.id)
                    ORDER BY h.order_ts LIMIT 1"""),
            {"ws": env["workspace"], "s": uk.id},
        ).scalar_one()
        file_id, invoice_id = uuid4(), uuid4()
        conn.execute(
            text("""INSERT INTO ing.courier_file (id, workspace_id, store_id, provider_code, file_name,
                      file_sha256, rows) VALUES (:f, :ws, :s, 'courier_b', 'synth-late.csv', :sha, '[]')"""),
            {"f": file_id, "ws": env["workspace"], "s": uk.id, "sha": f"synth-late-{file_id}"},
        )
        conn.execute(
            text("""INSERT INTO ing.courier_invoice (id, workspace_id, store_id, provider_code, invoice_no,
                      invoice_date, currency, file_id)
                    VALUES (:i, :ws, :s, 'courier_b', 'SYNTH-LATE-1', '2026-08-20', 'GBP', :f)"""),
            {"i": invoice_id, "ws": env["workspace"], "s": uk.id, "f": file_id},
        )
        conn.execute(
            text("""INSERT INTO ing.courier_charge (workspace_id, store_id, courier_invoice_id, file_id,
                      provider_code, invoice_no, invoice_date, awb, forward_charge, currency, line_hash,
                      match_status, match_method, matched_order_id, matched_at)
                    VALUES (:ws, :s, :i, :f, 'courier_b', 'SYNTH-LATE-1', '2026-08-20', 'SYNTHAWBLATE1',
                      7, 'GBP', 'synth-late-1', 'matched', 'awb', :o, now())"""),
            {"ws": env["workspace"], "s": uk.id, "i": invoice_id, "f": file_id, "o": order},
        )
    july = period(env, "2026-07")
    try:
        assert metrics(env, JULY) == july_before  # closed: estimate and flags stay, no drift
        assert call(env, "GET", f"/periods/{july['id']}/drift").json()["drift"] is False
        august = metrics(env, AUGUST)
        assert shipping_line(AUGUST) - shipping_before == Decimal("-7.0000")  # signed cost line
        assert august["sales"] == august_before["sales"]
        assert "COURIER_PARTIAL" in august["flags"]  # open month: the store now has actuals
    finally:  # the later tests compare against their own baselines
        with env["engine"].begin() as conn:
            for table in ("ing.courier_charge", "ing.courier_invoice"):
                conn.execute(text(f"DELETE FROM {table} WHERE file_id = :f"), {"f": file_id})
            conn.execute(text("DELETE FROM ing.courier_file WHERE id = :f"), {"f": file_id})


@pytest.mark.req("REQ-174")
def test_drift_is_detected_when_closed_totals_change_underneath(env):
    july = period(env, "2026-07")
    line = env["july_line"]
    with env["engine"].begin() as conn:  # a change that bypasses every guard
        conn.execute(
            text("UPDATE ledger.order_line SET item_price = item_price + 7 WHERE id = :id"),
            {"id": line.id},
        )
    drift = call(env, "GET", f"/periods/{july['id']}/drift").json()
    assert drift["drift"] is True and drift["code"] == "CLOSED_PERIOD_DRIFT"
    run = call(env, "POST", "/alerts/run", params={"currency": "INR"})
    assert run.status_code == 200, run.text
    alerts = call(env, "GET", "/alerts").json()
    assert any(a["rule_type"] == "CLOSED_PERIOD_DRIFT" for a in alerts["items"])
    with env["engine"].begin() as conn:
        conn.execute(
            text("UPDATE ledger.order_line SET item_price = item_price - 7 WHERE id = :id"),
            {"id": line.id},
        )
    assert call(env, "GET", f"/periods/{july['id']}/drift").json()["drift"] is False


@pytest.mark.req("REQ-174")
def test_reopen_is_per_store_latest_month_and_audited(env):
    uk, india_store = env["store"], env["india"]
    july = period(env, "2026-07")
    denied = call(
        env,
        "POST",
        f"/periods/{july['id']}/reopen",
        who="closer",
        json={"revision": july["revision"]},
    )
    assert denied.status_code == 404  # no finance.period.reopen: out of scope (errors.md)
    august = call(
        env, "POST", "/periods", json={"period_key": "2026-08", "store_id": str(uk.id)}
    ).json()
    closed = call(env, "POST", f"/periods/{august['id']}/close", who="closer", json={"revision": 1})
    assert closed.status_code == 200, closed.text
    blocked = call(
        env, "POST", f"/periods/{july['id']}/reopen", json={"revision": july["revision"]}
    )
    assert blocked.status_code == 422 and blocked.json()["error"]["details"] == {
        "later_period": "2026-08"
    }
    # India's July is its own: closing and reopening it ignores the UK's later closed month
    in_july = period(env, "2026-07", india_store)
    in_closed = call(
        env, "POST", f"/periods/{in_july['id']}/close", who="closer", json={"revision": 1}
    )
    assert in_closed.status_code == 200, in_closed.text
    in_open = call(env, "POST", f"/periods/{in_july['id']}/reopen", json={"revision": 2})
    assert in_open.status_code == 200, in_open.text
    assert (
        call(env, "POST", f"/periods/{august['id']}/reopen", json={"revision": 2}).status_code
        == 200
    )
    reopened = call(
        env, "POST", f"/periods/{july['id']}/reopen", json={"revision": july["revision"]}
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["is_closed"] is False and reopened.json()["close_hash"] is None
    with env["engine"].begin() as conn:
        before = conn.execute(
            text("""SELECT before FROM platform.audit_log WHERE workspace_id = :ws
                    AND action = 'period.reopened' AND entity_id = :id"""),
            {"ws": env["workspace"], "id": july["id"]},
        ).scalar_one()
    assert before["close_hash"] == july["close_hash"] and before["period_key"] == "2026-07"
    assert before["store_id"] == str(uk.id)
    # open again: the late postings and the restatement difference return to their own month
    assert call(env, "GET", "/periods").json()["late_postings"] == []
    after = metrics(env, JULY)
    assert amount(after["sales"]) - amount(env["state"]["july_before"]["sales"]) == Decimal(
        "77.9000"
    )  # 118 - 50 + 9.90
    assert metrics(env, AUGUST) == env["state"]["august_before"]


# --- CALC-024 posting rule: Python domain and the SQL function agree -----------------------------
def _scenario(seed: int):
    rng = random.Random(seed)
    keys = [f"2026-{m:02d}" for m in range(1, 13)]
    base = datetime(2026, 2, 1, tzinfo=UTC)
    closed = {
        k: base + timedelta(days=rng.randint(0, 400)) for k in rng.sample(keys, rng.randint(0, 9))
    }
    original = rng.choice(keys)
    recorded = base + timedelta(days=rng.randint(0, 420), hours=rng.randint(0, 23))
    return closed, original, recorded


_KEYS = [f"2026-{m:02d}" for m in range(1, 13)]
_BASE = datetime(2026, 2, 1, tzinfo=UTC)


@st.composite
def _scenarios(draw):
    closed = draw(
        st.dictionaries(
            st.sampled_from(_KEYS),
            st.integers(0, 400).map(lambda d: _BASE + timedelta(days=d)),
            max_size=9,
        )
    )
    original = draw(st.sampled_from(_KEYS))
    recorded = _BASE + timedelta(days=draw(st.integers(0, 420)), hours=draw(st.integers(0, 23)))
    return closed, original, recorded


@pytest.mark.req("REQ-174")
@given(_scenarios())
def test_invariant_period_close_immutability(scenario):
    """A fact never posts into a month that was closed when it was recorded, so a closed month's
    totals cannot change; it posts to its own month or the earliest later open one (GV-025)."""
    closed, original, recorded = scenario
    posted, lineage = rules.posting(original, closed, recorded)
    assert not (posted in closed and closed[posted] < recorded)
    if lineage is None:
        assert posted == original
    else:
        assert lineage == f"ORIGINAL:{original}" and posted > original
        key = rules.next_key(original)
        while key != posted:  # every month skipped was closed at record time
            assert key in closed and closed[key] < recorded
            key = rules.next_key(key)


def _two_stores(conn, ws):
    entity = uuid4()
    demo.insert_legal_entity(conn, {"id": entity, "ws": ws, "name": "SYNTH", "country": "GB"})
    stores = (uuid4(), uuid4())
    for n, sid in enumerate(stores):
        demo.insert_store(
            conn,
            {
                "id": sid,
                "ws": ws,
                "name": f"SYNTH {n}",
                "market": "UK",
                "currency": "GBP",
                "tz": "UTC",
                "entity": entity,
                "basis": "inclusive",
            },
        )
    return stores


@pytest.mark.req("REQ-174")
def test_sql_posted_day_mirrors_the_domain_rule():
    """Per store (migration 0031): the store's own rows and workspace-level rows (store_id NULL,
    before 0031) count; another store's closed months never move this store's facts."""
    engine = create_engine(make_url(_url()), hide_parameters=True)
    try:
        with engine.begin() as conn:
            for seed in range(40):
                closed, original, recorded = _scenario(seed)
                ws = uuid4()
                conn.execute(
                    text("INSERT INTO ws.workspace(id,name) VALUES (:id,'SYNTH posting')"),
                    {"id": ws},
                )
                store, other = _two_stores(conn, ws)
                rng = random.Random(seed)
                rows = [(k, at, rng.choice((store, None))) for k, at in closed.items()]
                rows += [  # the other store closes every month early: must not matter
                    (f"2026-{m:02d}", datetime(2026, 1, 1, tzinfo=UTC), other) for m in range(1, 13)
                ]
                for key, at, sid in rows:
                    starts, ends = rules.bounds(key, "UTC")
                    conn.execute(
                        text("""INSERT INTO ws.period(workspace_id,store_id,grain,period_key,starts_at,
                                ends_at,is_closed,closed_at,close_hash)
                                VALUES (:ws,:st,'month',:k,:s,:e,true,:at,'x')"""),
                        {"ws": ws, "st": sid, "k": key, "s": starts, "e": ends, "at": at},
                    )
                day = rules.first_day(original) + timedelta(days=seed % 28)
                got = conn.execute(
                    text("SELECT ws.posted_day(:ws, :st, :d, :r)"),
                    {"ws": ws, "st": store, "d": day, "r": recorded},
                ).scalar_one()
                posted, lineage = rules.posting(original, closed, recorded)
                assert rules.month_key(got) == posted, (seed, closed, original, recorded)
                assert got == (day if lineage is None else rules.first_day(posted))
    finally:
        engine.dispose()


def test_month_helpers():
    assert rules.next_key("2026-12") == "2027-01" and rules.last_day("2026-02") == date(2026, 2, 28)
    assert rules.bounds("2026-07", "Asia/Kolkata")[1] == datetime(2026, 8, 1, tzinfo=IST)
    assert (
        rules.ended(
            "2026-07",
            ["Asia/Kolkata", "America/New_York"],
            datetime.combine(date(2026, 8, 1), time(2), UTC),
        )
        is False
    )  # NY still 31 Jul
    assert rules.ended(
        "2026-07", ["Asia/Kolkata"], datetime.combine(date(2026, 8, 1), time(2), UTC)
    )
