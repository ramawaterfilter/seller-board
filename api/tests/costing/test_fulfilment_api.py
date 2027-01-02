"""Shipping, pick & pack and payment-fee profiles in the P&L (WP-13 / WP-35; F-D04, F-D05,
F-D06; CALC-020, CALC-021, CALC-022, CALC-105)."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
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
WINDOW = {"period": "custom", "from": "2026-10-01", "to": "2026-10-10", "currency": "INR"}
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
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH fulfilment',false)"
            ),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"ful-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
        )
        conn.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for function in ("costing.read", "costing.write", "profit.read"):
            conn.execute(
                text(
                    "INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,"
                    "product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"
                ),
                {"ws": workspace, "u": user, "r": role, "f": function},
            )
        seed_demo(conn, workspace, date(2026, 10, 20), days=120)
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
            json={"email": f"ful-{user}@example.test", "password": PASSWORD, "method": "totp"},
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
        yield {"client": client, "headers": headers, "workspace": workspace}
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


PROFILES, RULES = "/fulfilment-profiles", "/payment-fee-rules"


def test_unconfigured_profiles_add_no_rows(env):
    body = pnl_body(env)
    assert line(body, "shipping_costs") == "absent" and line(body, "pick_pack") == "absent"


@pytest.mark.req("REQ-033")
def test_shipping_and_pick_pack_profiles_reduce_net_profit(env):
    india = store(env, "IN")
    before = pnl_body(env, store=india["id"])
    ship = create(
        env,
        PROFILES,
        kind="shipping",
        name="SYNTH courier",
        currency="INR",
        cost_per_unit="10",
        starts_on="2026-01-01",
        store_id=india["id"],
    )
    pick = create(
        env,
        PROFILES,
        kind="pick_pack",
        name="SYNTH 3PL",
        currency="INR",
        per_order="5",
        per_item="1",
        starts_on="2026-01-01",
    )
    after = pnl_body(env, store=india["id"])
    shipping, picking = amount(line(after, "shipping_costs")), amount(line(after, "pick_pack"))
    assert shipping < 0 and picking < 0  # compat costs are negative
    net = lambda b: amount(line(b, "net_profit"))  # noqa: E731
    assert net(after) == net(before) + shipping + picking
    assert "FULFILMENT_ESTIMATE" in after["metrics"]["flags"]
    assert line(after, "net_profit") == line(
        pnl_body(env, store=india["id"], basis="cm"), "net_profit"
    )
    remove(env, PROFILES, ship)
    remove(env, PROFILES, pick)


def test_store_without_a_profile_is_unknown_not_zero(env):
    uk, india = store(env, "UK"), store(env, "IN")
    ship = create(
        env,
        PROFILES,
        kind="shipping",
        name="SYNTH UK courier",
        currency="GBP",
        cost_per_unit="1.5",
        starts_on="2026-01-01",
        store_id=uk["id"],
    )
    body = pnl_body(env, store=india["id"])
    assert line(body, "shipping_costs") is None
    assert "SHIPPING_COST_MISSING" in body["metrics"]["flags"]
    assert body["metrics"]["status"] == "incomplete"
    remove(env, PROFILES, ship)


@pytest.mark.req("REQ-033")
def test_product_profile_and_highest_policy(env):
    india = store(env, "IN")
    general = create(
        env,
        PROFILES,
        kind="shipping",
        name="SYNTH general",
        currency="INR",
        cost_per_unit="10",
        starts_on="2026-01-01",
    )
    variant = call(env, "GET", "/products").json()["items"][0]["variant_id"]
    special = create(
        env,
        PROFILES,
        kind="shipping",
        name="SYNTH bulky",
        currency="INR",
        cost_per_unit="40",
        starts_on="2026-01-01",
        variant_id=variant,
    )
    summed = amount(line(pnl_body(env, store=india["id"]), "shipping_costs"))
    current = next(s for s in call(env, "GET", PROFILES).json()["stores"] if s["id"] == india["id"])
    stale = call(
        env,
        "PATCH",
        f"/stores/{india['id']}/shipping-policy",
        json={"revision": current["revision"] + 5, "shipping_policy": "highest"},
    )
    assert stale.status_code == 409
    changed = call(
        env,
        "PATCH",
        f"/stores/{india['id']}/shipping-policy",
        json={"revision": current["revision"], "shipping_policy": "highest"},
    )
    assert changed.status_code == 200, changed.text
    highest = amount(line(pnl_body(env, store=india["id"]), "shipping_costs"))
    assert summed < highest < 0  # highest line only is a smaller cost than the sum
    restored = call(
        env,
        "PATCH",
        f"/stores/{india['id']}/shipping-policy",
        json={"revision": changed.json()["revision"], "shipping_policy": "sum"},
    )
    assert restored.status_code == 200
    remove(env, PROFILES, special)
    remove(env, PROFILES, general)


@pytest.mark.req("REQ-034")
def test_profile_validation_revision_and_audit(env):
    bad = call(
        env,
        "POST",
        PROFILES,
        json={
            "kind": "shipping",
            "name": "x",
            "currency": "INR",
            "cost_per_unit": "1",
            "per_order": "1",
            "starts_on": "2026-01-01",
        },
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "VALIDATION_ERROR"
    missing = call(
        env,
        "POST",
        PROFILES,
        json={
            "kind": "pick_pack",
            "name": "x",
            "currency": "INR",
            "per_order": "1",
            "per_item": "1",
            "starts_on": "2026-01-01",
            "store_id": str(uuid4()),
        },
    )
    assert missing.status_code == 404
    pick = create(
        env,
        PROFILES,
        kind="pick_pack",
        name="SYNTH 3PL",
        currency="INR",
        per_order="5",
        per_item="1",
        first_x=2,
        first_x_rate="0.5",
        starts_on="2026-01-01",
    )
    assert pick["per_order"] == {"amount": "5.0000", "currency": "INR"}
    patched = call(
        env,
        "PATCH",
        f"{PROFILES}/{pick['id']}",
        json={"revision": pick["revision"], "per_item": "2"},
    )
    assert patched.status_code == 200 and patched.json()["per_item"]["amount"] == "2.0000"
    stale = call(
        env,
        "PATCH",
        f"{PROFILES}/{pick['id']}",
        json={"revision": pick["revision"], "per_item": "3"},
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    remove(env, PROFILES, patched.json())
    assert all(p["id"] != pick["id"] for p in call(env, "GET", PROFILES).json()["items"])


@pytest.mark.req("REQ-035")
def test_actual_payment_fees_beat_rule_estimates(env):
    india = store(env, "IN")
    before = pnl_body(env, store=india["id"])
    rule = create(
        env,
        RULES,
        name="SYNTH gateway",
        currency="INR",
        platform_pct="0.02",
        gateway_pct="0.01",
        fixed_fee="3",
        starts_on="2026-01-01",
    )
    assert rule["platform_pct"] == "0.020000" and rule["fixed_fee"]["amount"] == "3.0000"
    assert rule["gateway"] is None  # any gateway
    bad_gateway = call(env, "POST", RULES, json={
        "name": "SYNTH PayPal", "currency": "INR", "gateway_pct": "0.034",
        "starts_on": "2026-01-01", "gateway": "PayPal"})  # fmt: skip
    assert bad_gateway.status_code == 400
    paypal = create(env, RULES, name="SYNTH PayPal", currency="INR", gateway_pct="0.034",
                    starts_on="2026-01-01", gateway="paypal")  # fmt: skip
    assert paypal["gateway"] == "paypal"
    assert {r["gateway"] for r in call(env, "GET", RULES).json()["items"]} == {None, "paypal"}
    remove(env, RULES, paypal)
    after = pnl_body(env, store=india["id"])
    assert line(after, "payment_fees") == line(before, "payment_fees")  # CALC-105
    assert "PAYMENT_FEE_ESTIMATE" not in after["metrics"]["flags"]
    bad = call(
        env,
        "PATCH",
        f"{RULES}/{rule['id']}",
        json={"revision": rule["revision"], "payment_method": "card"},
    )
    assert bad.status_code == 400
    patched = call(
        env, "PATCH", f"{RULES}/{rule['id']}", json={"revision": rule["revision"], "mode": "auto"}
    )
    assert patched.status_code == 200 and patched.json()["mode"] == "auto"
    remove(env, RULES, patched.json())
    assert call(env, "GET", RULES).json()["items"] == []
