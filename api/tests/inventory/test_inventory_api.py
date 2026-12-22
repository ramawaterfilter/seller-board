"""Inventory planner, purchase orders and stock reconciliation (WP-15; REQ-056..062, REQ-086,
REQ-102, REQ-103; CALC-037..040, CALC-062..065, CALC-086, CALC-089, CALC-092)."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.inventory.service.demo import seed_inventory
from app.ledger.service.demo_seed import seed_demo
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
WINDOW = {"period": "custom", "from": "2026-08-01", "to": "2026-10-15", "currency": "INR"}
pytestmark = pytest.mark.db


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
    workspace, user, role = uuid4(), uuid4(), uuid4()
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH inventory',false)"
            ),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"inv-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
        )
        conn.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for function in ("costing.read", "costing.write", "profit.read", "inventory.write"):
            conn.execute(
                text(
                    "INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,"
                    "product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"
                ),
                {"ws": workspace, "u": user, "r": role, "f": function},
            )
        seed_demo(conn, workspace, date(2026, 10, 20), days=120)
        seed_inventory(conn, workspace, date(2026, 10, 20), days=365)
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{workspace}", 50000)) as client:
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": f"inv-{user}@example.test", "password": PASSWORD, "method": "totp"},
        )
        verified = client.post(
            "/api/v1/auth/mfa/verify",
            json={
                "challenge_id": challenge.json()["challenge_id"],
                "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
            },
        )
        assert verified.status_code == 200, verified.text
        headers = {"X-Workspace-Id": str(workspace), "X-CSRF-Token": verified.json()["csrf_token"]}
        yield {"client": client, "headers": headers, "workspace": workspace, "engine": engine}
    engine.dispose()


def call(env, method, path, **kwargs):
    return env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kwargs)


def summary(env, **params):
    body = call(env, "GET", "/profit/summary", params={**WINDOW, **params}).json()
    return body["metrics"], body["stores"]


def amount(money) -> Decimal:
    return Decimal(money["amount"]) if money else Decimal(0)


def create(env, path, **body):
    response = call(env, "POST", path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def remove(env, path, row):
    response = call(env, "DELETE", f"{path}/{row['id']}", params={"revision": row["revision"]})
    assert response.status_code == 204, response.text


def pnl_body(env, **params):
    return call(env, "GET", "/profit/pnl", params={**WINDOW, **params}).json()


def line(body, name):
    return next((r["total"] for r in body["rows"] if r["line"] == name), "absent")


def store(env, market):
    return next(s for s in summary(env)[1] if s["market"] == market)


def sql(env, query, **params):
    with env["engine"].connect() as conn:
        return conn.execute(text(query), {"ws": env["workspace"], **params}).all()


PERIOD = {"period": "custom", "from": "2026-01-01", "to": "2026-10-20", "currency": "INR"}


def planner(env):
    return call(env, "GET", "/inventory/planner", params={"currency": "INR"}).json()


@pytest.mark.req("REQ-056")
@pytest.mark.req("REQ-102")
def test_planner_rows_follow_snapshots_pipeline_and_settings(env):
    body = planner(env)
    rows = {(r["warehouse"], r["sku"]): r for r in body["items"]}
    assert len(rows) == 16  # 4 warehouses x 4 products
    latest = sql(
        env,
        """SELECT DISTINCT ON (w.code, v.variant_sku) w.code, v.variant_sku,
                             x.available, x.reserved FROM inv.stock_snapshot x
                         JOIN inv.warehouse w ON w.id = x.warehouse_id
                         JOIN cost.product_variant v ON v.id = x.variant_id
                         WHERE x.workspace_id = :ws ORDER BY w.code, v.variant_sku, x.day DESC""",
    )
    for code, sku, available, reserved in latest:
        r = rows[(code, sku)]
        assert (r["available"], r["reserved"]) == (available, reserved)
    assert rows[("WH-IN-FACTORY", "SKU-GF-22L")]["ordered"] == 200  # PO-SYNTH-001
    assert rows[("WH-UK-3PL", "SKU-CANDLE-2")]["incoming"] == 40  # 120 shipped, 80 received
    for r in body["items"]:
        assert r["as_of"] == "2026-10-20" and "STALE" in r["flags"]  # the seed ends in October
        if r["velocity"] and r["days_of_cover"]:
            cover = Decimal(r["available"] + r["reserved"]) / Decimal(r["velocity"])
            # velocity travels rounded to 4 dp: compare relatively
            assert abs(cover - Decimal(r["days_of_cover"])) <= cover * Decimal("0.002")
        if r["unit_cost"] and r["stock_value"]:
            value = amount(r["unit_cost"]) * (r["available"] + r["reserved"])
            assert abs(value - amount(r["stock_value"])) <= Decimal("0.01")
        if r["sku"] == "SKU-CANDLE-2" and r["reorder_qty"]:
            assert r["reorder_qty"] % 24 == 0 and r["reorder_qty"] >= 48  # carton / MOQ
    order = ["REORDER_NOW", "REORDER_SOON", "OK", "NO_SALES"]
    seen = [order.index(r["status"]) for r in body["items"]]
    assert seen == sorted(seen)
    assert {w["code"] for w in body["warehouses"]} >= {"WH-IN-FACTORY", "WH-UK-3PL"}
    factory = next(w for w in body["warehouses"] if w["code"] == "WH-IN-FACTORY")
    assert set(factory["locations"]) == {"shopify_location: Rama Factory", "b2b_warehouse: Factory"}


HIDE_BATCH = "UPDATE cost.cost_batch SET deleted_at ="


@pytest.mark.req("REQ-102")
def test_inventory_planner_economics(env, monkeypatch):
    """CALC-063 / CALC-064 / CALC-065 (audit 2026-12-22): the planner money columns follow the
    unit cost and the 30-day unit economics; without a cost batch they are null (never 0) and
    the row counts as an unknown value, while price-based columns stay populated."""
    from app.profit.service import report

    monkeypatch.setattr(report, "today_in", lambda tz: date(2026, 10, 20))  # the seed's last day
    q = Decimal("0.0001")
    body = planner(env)
    priced = [r for r in body["items"] if r["unit_cost"] and r["price"] and r["profit_per_unit"]]
    assert priced
    for r in priced:
        on_hand = r["available"] + r["reserved"]

        def near(total, unit, n=on_hand):  # unit values travel rounded to 4 dp
            return abs(amount(total) - amount(unit) * n) <= q * n

        assert near(r["stock_value"], r["unit_cost"])
        assert near(r["potential_sales"], r["price"])
        assert near(r["potential_profit"], r["profit_per_unit"])
        if r["reorder_qty"]:
            assert near(r["funds_needed"], r["unit_cost"], r["reorder_qty"])
        if r["velocity"] and r["days_of_cover"] is not None:
            assert r["sales_at_risk"] is not None and r["profit_at_risk"] is not None
        if r["velocity"]:
            assert r["missed_profit"] is not None and r["profit_forecast_30"] is not None
    assert amount(body["totals"]["stock_value"]) == sum(
        (amount(r["stock_value"]) for r in body["items"]), Decimal(0)
    )
    victim = priced[0]
    unknown_before = body["totals"]["unknown_value"]
    with env["engine"].begin() as c:
        c.execute(
            text(f"{HIDE_BATCH} now() WHERE workspace_id = :ws AND variant_id = :v"),
            {"ws": env["workspace"], "v": victim["variant_id"]},
        )
    try:
        again = planner(env)
        rows = [r for r in again["items"] if r["variant_id"] == victim["variant_id"]]
        assert rows
        for r in rows:
            assert r["unit_cost"] is None and r["stock_value"] is None
            assert r["funds_needed"] is None and r["profit_per_unit"] is None
            assert r["potential_profit"] is None and r["profit_at_risk"] is None
            assert r["missed_profit"] is None and r["profit_forecast_30"] is None
            assert r["price"] is not None and r["potential_sales"] is not None  # price-based
        assert again["totals"]["unknown_value"] == unknown_before + len(rows)
    finally:
        with env["engine"].begin() as c:
            c.execute(
                text(f"{HIDE_BATCH} NULL WHERE workspace_id = :ws AND variant_id = :v"),
                {"ws": env["workspace"], "v": victim["variant_id"]},
            )


@pytest.mark.req("REQ-062")
def test_reconciliation_balances_except_the_seeded_shrinkage(env):
    body = call(env, "GET", "/inventory/history", params=PERIOD).json()
    statuses = {(r["warehouse"], r["sku"]): (r["status"], r["variance"]) for r in body["items"]}
    assert statuses.pop(("WH-IN-FACTORY", "SKU-GF-17L")) == ("SHRINKAGE_OR_ERROR", -3)
    assert set(statuses.values()) == {("BALANCED", 0)}
    one = body["items"][0]
    assert (
        one["close_calc"]
        == one["open"] + one["received"] - one["shipped"] - one["removed"] + one["adjust"]
    )
    wh = next(w for w in body["warehouses"] if w["code"] == "WH-UK-3PL")
    candle = next(
        r for r in body["items"] if r["warehouse"] == "WH-UK-3PL" and r["sku"] == "SKU-CANDLE-2"
    )
    series = call(
        env,
        "GET",
        "/inventory/history",
        params={**PERIOD, "warehouse": wh["id"], "variant": str(candle["variant_id"])},
    ).json()
    assert series["series"] and series["series"][-1]["day"] == "2026-10-20"


@pytest.mark.req("REQ-059")
@pytest.mark.req("REQ-086")
def test_purchase_order_lifecycle_creates_landed_cost_batches(env):
    supplier = call(
        env,
        "POST",
        "/inventory/suppliers",
        json={"name": "SYNTH Test Supplier", "currency": "INR", "mfg_days": 20},
    )
    assert supplier.status_code == 201, supplier.text
    whs = {w["code"]: w["id"] for w in call(env, "GET", "/inventory/warehouses").json()["items"]}
    products = {p["sku"]: p["variant_id"] for p in call(env, "GET", "/products").json()["items"]}
    po = call(
        env,
        "POST",
        "/inventory/purchase-orders",
        json={
            "supplier_id": supplier.json()["id"],
            "warehouse_id": whs["WH-IN-FACTORY"],
            "currency": "INR",
            "freight": "6000",
            "lines": [
                {"variant_id": products["SKU-GF-17L"], "qty": 100, "unit_price": "400"},
                {"variant_id": products["SKU-CARBON-4"], "qty": 50, "unit_price": "800"},
            ],
        },
    )
    assert po.status_code == 201, po.text
    p = po.json()
    assert p["status"] == "draft" and p["number"].startswith("PO-") and p["units"] == 150
    early = call(
        env, "POST", f"/inventory/purchase-orders/{p['id']}/close", json={"revision": p["revision"]}
    )
    assert early.status_code == 422
    jump = call(
        env,
        "PATCH",
        f"/inventory/purchase-orders/{p['id']}",
        json={"revision": p["revision"], "status": "shipped"},
    )
    assert jump.status_code == 422 and jump.json()["error"]["code"] == "PO_TRANSITION"
    p = call(
        env,
        "PATCH",
        f"/inventory/purchase-orders/{p['id']}",
        json={"revision": p["revision"], "status": "ordered"},
    ).json()
    rows = {(r["warehouse"], r["sku"]): r for r in planner(env)["items"]}
    assert rows[("WH-IN-FACTORY", "SKU-GF-17L")]["ordered"] == 100
    p = call(
        env,
        "PATCH",
        f"/inventory/purchase-orders/{p['id']}",
        json={"revision": p["revision"], "status": "shipped"},
    ).json()
    lines = {x["sku"]: x["id"] for x in p["lines"]}
    stale = call(
        env,
        "POST",
        f"/inventory/purchase-orders/{p['id']}/receive",
        json={"revision": p["revision"] - 1, "lines": [{"line_id": lines["SKU-GF-17L"], "qty": 1}]},
    )
    assert stale.status_code == 409
    p = call(
        env,
        "POST",
        f"/inventory/purchase-orders/{p['id']}/receive",
        json={
            "revision": p["revision"],
            "lines": [
                {"line_id": lines["SKU-GF-17L"], "qty": 100},
                {"line_id": lines["SKU-CARBON-4"], "qty": 50},
            ],
        },
    ).json()
    assert p["status"] == "received" and p["pct_received"] == "1.0000"
    closed = call(
        env, "POST", f"/inventory/purchase-orders/{p['id']}/close", json={"revision": p["revision"]}
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["status"] == "closed"
    batches = sql(
        env,
        """SELECT v.variant_sku, b.unit_cost, b.units_received, b.source
                          FROM cost.cost_batch b JOIN cost.product_variant v ON v.id = b.variant_id
                          WHERE b.workspace_id = :ws AND b.purchase_order_id = :po
                          ORDER BY v.variant_sku""",
        po=p["id"],
    )
    assert [(s, c, u, src) for s, c, u, src in batches] == [  # GV-126: freight 40 per unit
        ("SKU-CARBON-4", Decimal("840.0000"), Decimal("50.0000"), "purchase_order"),
        ("SKU-GF-17L", Decimal("440.0000"), Decimal("100.0000"), "purchase_order"),
    ]
    moved = sql(
        env,
        """SELECT sum(qty) FROM inv.stock_movement WHERE workspace_id = :ws
                        AND kind = 'received' AND reference = :n""",
        n=p["number"],
    )
    assert moved[0][0] == 150


@pytest.mark.req("REQ-060")
def test_inbound_shipments_show_received_share(env):
    items = call(env, "GET", "/inventory/shipments").json()["items"]
    synth = next(o for o in items if o["number"] == "PO-SYNTH-002")
    assert synth["pct_received"] == "0.6667" and synth["warehouse"] == "WH-UK-3PL"
    assert synth["lines"][0]["discrepancy"] is None  # still receiving


def test_product_settings_validation_and_revision(env):
    products = {p["sku"]: p["variant_id"] for p in call(env, "GET", "/products").json()["items"]}
    v = products["SKU-GF-22L"]
    current = call(env, "GET", f"/inventory/products/{v}/settings").json()
    assert current["revision"] is None and current["weights"] == [
        "0.15",
        "0.15",
        "0.30",
        "0.25",
        "0.15",
    ]
    bad = call(
        env,
        "PUT",
        f"/inventory/products/{v}/settings",
        json={"weights": ["0.5", "0.5", "0.5", "0", "0"]},
    )
    assert bad.status_code == 400
    saved = call(
        env,
        "PUT",
        f"/inventory/products/{v}/settings",
        json={"carton": 10, "moq": 30, "target_days": 90, "season": "1.2"},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["revision"] == 1 and saved.json()["season"] == "1.2000"
    stale = call(env, "PUT", f"/inventory/products/{v}/settings", json={"carton": 12})
    assert stale.status_code == 409
    row = next(
        r
        for r in planner(env)["items"]
        if r["warehouse"] == "WH-IN-FACTORY" and r["sku"] == "SKU-GF-22L"
    )
    assert row["target_days"] == 90 and (row["reorder_qty"] == 0 or row["reorder_qty"] % 10 == 0)


def test_reconciliation_starts_at_the_first_count_when_none_precedes_the_period(env):
    """Regression (browser check): a period starting before any stock count used an opening
    of 0 and reported the initial stock as shrinkage."""
    early = {**PERIOD, "from": "2025-09-01"}  # inventory counts start 2025-10-21
    body = call(env, "GET", "/inventory/history", params=early).json()
    statuses = {(r["warehouse"], r["sku"]): (r["status"], r["variance"]) for r in body["items"]}
    assert statuses.pop(("WH-IN-FACTORY", "SKU-GF-17L")) == ("SHRINKAGE_OR_ERROR", -3)
    assert set(statuses.values()) == {("BALANCED", 0)}
    assert {r["opened_on"] for r in body["items"]} == {"2025-10-21"}
