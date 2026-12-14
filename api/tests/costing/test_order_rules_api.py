"""Order inclusion rules, RTO handling and return costs in the P&L (WP-35; F-D14, F-D15;
CALC-077, CALC-090, CALC-104; GV-101, GV-118, GV-130)."""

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
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH order rules',false)"
            ),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"rules-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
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
            json={"email": f"rules-{user}@example.test", "password": PASSWORD, "method": "totp"},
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


RULES, RETURNS = "/order-inclusion-rules", "/return-cost-profiles"


def count(env, sql):
    """Independent count straight from the ledger (owner role, India store, WINDOW days)."""
    with env["engine"].connect() as conn:
        return conn.execute(
            text(
                "SELECT "
                + sql
                + " FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id "
                "WHERE h.workspace_id = :ws AND s.market = 'IN' "
                "AND (h.order_ts AT TIME ZONE s.timezone)::date BETWEEN :start AND :end"
            ),
            {"ws": env["workspace"], "start": date(2026, 8, 1), "end": date(2026, 10, 15)},
        ).scalar_one()


def returns_count(env, sql):
    with env["engine"].connect() as conn:
        return conn.execute(
            text(
                "SELECT " + sql + " FROM ledger.refund_event r "
                "JOIN ledger.order_header h ON h.id = r.order_id "
                "JOIN ws.store s ON s.id = r.store_id "
                "WHERE r.workspace_id = :ws AND s.market = 'IN' AND r.qty > 0 "
                "AND r.return_condition IN ('SELLABLE','UNSELLABLE','PENDING') "
                "AND NOT ('RTO' = ANY(h.tags)) "
                "AND (r.posted_ts AT TIME ZONE s.timezone)::date BETWEEN :start AND :end"
            ),
            {"ws": env["workspace"], "start": date(2026, 8, 1), "end": date(2026, 10, 15)},
        ).scalar_one()


@pytest.mark.req("REQ-091")
def test_tag_rule_excludes_sales_but_retains_costs(env):
    india = store(env, "IN")
    tagged = count(env, "count(*) FILTER (WHERE 'COD_CANCELLED' = ANY(h.tags))")
    assert tagged > 0  # the synthetic seed tags some India COD orders
    before = pnl_body(env, store=india["id"])
    rule = create(env, RULES, rule_type="tag", value="COD_CANCELLED")
    assert rule["retain_costs"] is True and rule["treat_as_rto"] is False
    after = pnl_body(env, store=india["id"])
    assert after["metrics"]["orders"] == before["metrics"]["orders"] - tagged  # GV-130
    assert amount(line(after, "sales")) < amount(line(before, "sales"))
    assert line(after, "payment_fees") == line(before, "payment_fees")  # costs retained
    assert line(after, "net_profit") == line(
        pnl_body(env, store=india["id"], basis="cm"), "net_profit"
    )
    dropped = call(
        env,
        "PATCH",
        f"{RULES}/{rule['id']}",
        json={"revision": rule["revision"], "retain_costs": False},
    )
    assert dropped.status_code == 200, dropped.text
    without = pnl_body(env, store=india["id"])
    assert amount(line(without, "payment_fees")) > amount(line(after, "payment_fees"))
    remove(env, RULES, dropped.json())
    assert pnl_body(env, store=india["id"])["metrics"]["orders"] == before["metrics"]["orders"]


@pytest.mark.req("REQ-091")
def test_rto_rule_excludes_sale_and_costs_return_leg(env):
    india = store(env, "IN")
    with env["engine"].connect() as conn:
        rto_units = conn.execute(
            text(
                "SELECT coalesce(sum(l.qty_ordered), 0) FROM ledger.order_line l "
                "JOIN ledger.order_header h ON h.id = l.order_id "
                "JOIN ws.store s ON s.id = h.store_id "
                "WHERE h.workspace_id = :ws AND s.market = 'IN' AND 'RTO' = ANY(h.tags) "
                "AND (h.order_ts AT TIME ZONE s.timezone)::date BETWEEN :start AND :end"
            ),
            {"ws": env["workspace"], "start": date(2026, 8, 1), "end": date(2026, 10, 15)},
        ).scalar_one()
    rto_orders = count(env, "count(*) FILTER (WHERE 'RTO' = ANY(h.tags))")
    assert rto_orders > 0
    bad = call(
        env,
        "POST",
        RULES,
        json={"rule_type": "tag", "value": "RTO", "retain_costs": False, "treat_as_rto": True},
    )
    assert bad.status_code == 422
    before = pnl_body(env, store=india["id"])
    rule = create(env, RULES, rule_type="tag", value="RTO", treat_as_rto=True)
    profile = create(
        env,
        RETURNS,
        name="SYNTH return courier",
        currency="INR",
        return_ship_per_item="70",
        starts_on="2026-01-01",
        store_id=india["id"],
    )
    after = pnl_body(env, store=india["id"])
    assert after["metrics"]["orders"] == before["metrics"]["orders"] - rto_orders  # GV-118
    returns = amount(line(after, "return_costs"))
    physical = returns_count(env, "coalesce(sum(r.qty), 0)")
    assert returns == -Decimal(70) * (rto_units + physical)
    assert "FULFILMENT_ESTIMATE" in after["metrics"]["flags"]
    remove(env, RETURNS, profile)
    remove(env, RULES, rule)


@pytest.mark.req("REQ-090")
def test_return_processing_and_country_surcharge(env):
    india, uk = store(env, "IN"), store(env, "UK")
    profile = create(
        env,
        RETURNS,
        name="SYNTH returns desk",
        currency="INR",
        proc_per_package="20",
        proc_per_item="5",
        starts_on="2026-01-01",
        store_id=india["id"],
        surcharges=[{"country": "IN", "amount": "150"}, {"country": "DE", "amount": "90"}],
    )
    assert profile["surcharges"] == [
        {"country": "DE", "amount": {"amount": "90.0000", "currency": "INR"}},
        {"country": "IN", "amount": {"amount": "150.0000", "currency": "INR"}},
    ]
    items = returns_count(env, "coalesce(sum(r.qty), 0)")
    packages = returns_count(env, "count(DISTINCT r.external_refund_id)")
    orders = returns_count(
        env, "count(DISTINCT (r.order_id, (r.posted_ts AT TIME ZONE s.timezone)::date))"
    )
    assert items > 0
    body = pnl_body(env, store=india["id"])
    expected = Decimal(20) * packages + Decimal(5) * items + Decimal(150) * orders  # GV-101
    assert amount(line(body, "return_costs")) == -expected
    uk_body = pnl_body(env, store=uk["id"])
    assert line(uk_body, "return_costs") is None  # profiles exist, none for the UK store
    assert "RETURN_COST_MISSING" in uk_body["metrics"]["flags"]
    patched = call(
        env,
        "PATCH",
        f"{RETURNS}/{profile['id']}",
        json={"revision": profile["revision"], "proc_per_item": "6"},
    )
    assert patched.status_code == 200 and patched.json()["proc_per_item"]["amount"] == "6.0000"
    assert len(patched.json()["surcharges"]) == 2
    remove(env, RETURNS, patched.json())
    assert line(pnl_body(env, store=india["id"]), "return_costs") == "absent"


def test_rule_validation_duplicates_and_observed_values(env):
    listing = call(env, "GET", RULES).json()
    assert (
        "COD_CANCELLED" in listing["observed"]["tags"]
        and "fulfilled" in listing["observed"]["statuses"]
    )
    assert call(env, "POST", RULES, json={"rule_type": "sku", "value": "x"}).status_code == 422
    rule = create(env, RULES, rule_type="status", value="cancelled")
    again = call(env, "POST", RULES, json={"rule_type": "status", "value": "cancelled"})
    assert again.status_code == 409 and again.json()["error"]["code"] == "RULE_EXISTS"
    stale = call(
        env,
        "PATCH",
        f"{RULES}/{rule['id']}",
        json={"revision": rule["revision"] + 1, "retain_costs": False},
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    twice = call(
        env,
        "POST",
        RETURNS,
        json={
            "name": "x",
            "currency": "INR",
            "starts_on": "2026-01-01",
            "surcharges": [{"country": "DE", "amount": "1"}, {"country": "DE", "amount": "2"}],
        },
    )
    assert twice.status_code == 422
    remove(env, RULES, rule)
    assert call(env, "GET", RULES).json()["items"] == []
