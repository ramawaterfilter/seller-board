"""Expenses feeding the P&L (WP-10; F-D07/F-D08, REQ-036, REQ-037; GV-026, GV-066, GV-131)."""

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
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH expenses',false)"),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"exp-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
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
            json={"email": f"exp-{user}@example.test", "password": PASSWORD, "method": "totp"},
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


def create(env, **body):
    response = call(env, "POST", "/expenses", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def remove(env, expense):
    assert (
        call(
            env, "DELETE", f"/expenses/{expense['id']}", params={"revision": expense["revision"]}
        ).status_code
        == 204
    )


@pytest.mark.req("REQ-036")
def test_amortized_workspace_expense_is_exact_and_allocated_to_stores(env):
    before, stores = summary(env)
    expense = create(
        env,
        kind="indirect",
        name="SYNTH warehouse rent",
        amount="3100",
        currency="INR",
        frequency="monthly_amortized",
        starts_on="2026-10-01",
    )
    after, _ = summary(env)
    assert amount(after["expenses"]) == Decimal("1000.0000")  # 3100 / 31 x 10 (GV-026)
    assert amount(after["net_profit"]) == amount(before["net_profit"]) - Decimal("1000")
    parts = [amount(summary(env, store=str(s["id"]))[0]["expenses"]) for s in stores]
    assert sum(parts) == Decimal("1000.0000") and all(p > 0 for p in parts)  # CALC-023
    remove(env, expense)
    assert summary(env)[0]["expenses"]["amount"] == "0.0000"


def test_store_expense_stays_in_its_store_and_net_profits_reconcile(env):
    _, stores = summary(env)
    uk = next(s for s in stores if s["market"] == "UK")
    expense = create(
        env,
        kind="indirect",
        name="SYNTH UK fulfilment retainer",
        amount="50",
        currency="GBP",
        frequency="one_time",
        starts_on="2026-10-05",
        store_id=uk["id"],
    )
    uk_metrics, _ = summary(env, store=uk["id"], currency="GBP")
    assert uk_metrics["expenses"] == {"amount": "50.0000", "currency": "GBP"}
    india = next(s for s in stores if s["market"] == "IN")
    assert summary(env, store=india["id"])[0]["expenses"]["amount"] == "0.0000"
    compat = call(env, "GET", "/profit/pnl", params={**WINDOW, "basis": "compat"}).json()
    cm = call(env, "GET", "/profit/pnl", params={**WINDOW, "basis": "cm"}).json()
    net = lambda body: next(r for r in body["rows"] if r["line"] == "net_profit")["total"]  # noqa: E731
    assert net(compat) == net(cm)
    assert "expenses" in [r["line"] for r in compat["rows"]]
    assert {"variable_expenses", "indirect_expenses"} <= {r["line"] for r in cm["rows"]}
    remove(env, expense)


@pytest.mark.req("REQ-037")
def test_variable_rules_pct_of_sales_and_ad_flag(env):
    before, _ = summary(env)
    pct = create(
        env,
        kind="variable",
        name="SYNTH marketplace commission",
        calc_basis="pct_of_sales",
        rate="0.02",
        starts_on="2026-01-01",
    )
    agency = create(
        env,
        kind="variable",
        name="SYNTH agency fee",
        calc_basis="pct_ad_spend",
        rate="0.1",
        show_under_advertising=True,
        starts_on="2026-01-01",
    )
    after, _ = summary(env)
    sales, spend = amount(before["sales"]), amount(before["ad_cost"])
    assert abs(amount(after["expenses"]) - sales * Decimal("0.02")) <= Decimal("0.0005")
    assert abs(amount(after["ad_cost"]) - spend * Decimal("1.1")) <= Decimal("0.0005")  # CALC-079
    assert "PL_MODE_MISMATCH" not in after["flags"]
    remove(env, pct)
    remove(env, agency)


@pytest.mark.parametrize(
    "body",
    [
        {
            "kind": "indirect",
            "name": "x",
            "amount": "10",
            "currency": "INR",
            "starts_on": "2026-01-01",
        },
        {
            "kind": "variable",
            "name": "x",
            "calc_basis": "pct_of_sales",
            "rate": "0.1",
            "amount": "1",
            "currency": "INR",
            "starts_on": "2026-01-01",
        },
        {
            "kind": "variable",
            "name": "x",
            "calc_basis": "pct_of_sales",
            "rate": "1.5",
            "starts_on": "2026-01-01",
        },
        {"kind": "variable", "name": "x", "calc_basis": "per_order", "starts_on": "2026-01-01"},
        {
            "kind": "indirect",
            "name": "x",
            "amount": "10",
            "currency": "INR",
            "frequency": "daily",
            "starts_on": "2026-02-01",
            "ends_on": "2026-01-01",
        },
        {
            "kind": "indirect",
            "name": "x",
            "amount": 10,
            "currency": "INR",
            "frequency": "daily",
            "starts_on": "2026-01-01",
        },
    ],
)
def test_invalid_expenses_are_rejected(env, body):
    response = call(env, "POST", "/expenses", json=body)
    assert response.status_code == 422 and response.json()["error"]["code"] == "VALIDATION_ERROR"


def test_updates_need_the_current_revision(env):
    expense = create(
        env,
        kind="indirect",
        name="SYNTH software",
        amount="20",
        currency="USD",
        frequency="monthly",
        starts_on="2026-10-03",
    )
    stale = call(env, "PATCH", f"/expenses/{expense['id']}", json={"revision": 99, "amount": "25"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    ok = call(
        env,
        "PATCH",
        f"/expenses/{expense['id']}",
        json={"revision": expense["revision"], "amount": "25", "ends_on": "2026-12-31"},
    )
    assert ok.status_code == 200 and ok.json()["amount"] == {"amount": "25.0000", "currency": "USD"}
    bad = call(
        env,
        "PATCH",
        f"/expenses/{expense['id']}",
        json={"revision": ok.json()["revision"], "rate": "0.1"},
    )
    assert bad.status_code == 422  # indirect expenses never take a rate
    listed = call(env, "GET", "/expenses", params={"kind": "indirect"}).json()["items"]
    assert any(e["id"] == expense["id"] and e["revision"] == 2 for e in listed)
    remove(env, ok.json())
