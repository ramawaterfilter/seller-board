"""Calculation lineage drawer API (SCR-129, F-B14, REQ-081; GV-074 identity REQ-178) against
PostgreSQL 16 with the synthetic demo seed."""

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
from app.profit.api.explain import router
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
# Candle COGS starts 90 days into the seed (2026-11-11): this window has COGS for every sale.
WINDOW = "period=custom&from=2026-11-12&to=2026-11-20&currency=INR"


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
    ws, role, uid = uuid4(), uuid4(), uuid4()
    secrets = AuthSecrets(Fernet.generate_key())
    email = f"explain-{ws}@example.test"
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name) VALUES (:id,'SYNTH lineage')"), {"id": ws}
        )
        c.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": ws},
        )
        c.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:e,'SYNTH',:h)"
            ),
            {"id": uid, "e": email, "h": PASSWORDS.hash(PASSWORD)},
        )
        c.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": uid, "s": secrets.encrypt(SECRET)},
        )
        c.execute(
            text(
                "INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,"
                "product_scope,market_scope) VALUES (:ws,:u,:r,'profit.read','*','*')"
            ),
            {"ws": ws, "u": uid, "r": role},
        )
        seed_demo(c, ws, date(2026, 11, 20), days=100)
        store = c.execute(
            text("SELECT id FROM ws.store WHERE workspace_id=:ws AND market='IN'"), {"ws": ws}
        ).scalar_one()
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    if not any(getattr(r, "path", "") == "/api/v1/explain/{metric}" for r in app.routes):
        app.include_router(router, prefix="/api/v1")
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{ws}", 50000)) as client:
        challenge = client.post(
            "/api/v1/auth/login", json={"email": email, "password": PASSWORD, "method": "totp"}
        )
        assert challenge.status_code == 200, challenge.text
        verified = client.post(
            "/api/v1/auth/mfa/verify",
            json={
                "challenge_id": challenge.json()["challenge_id"],
                "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
            },
        )
        assert verified.status_code == 200, verified.text
        headers = {
            "X-Workspace-Id": str(ws),
            "Cookie": f"rci_session={client.cookies.get('rci_session')}",
        }
        client.cookies.clear()
        yield {"client": client, "h": headers, "store": str(store)}
    engine.dispose()


def get(env, path):
    r = env["client"].get(f"/api/v1{path}", headers=env["h"])
    return r


def ok(env, path):
    r = get(env, path)
    assert r.status_code == 200, r.text
    return r.json()


def amount(v):
    return None if v is None else Decimal(v["amount"])


@pytest.mark.req("REQ-081")
@pytest.mark.req("REQ-178")
def test_net_profit_compat_lineage_matches_pnl_and_reconciles(env):
    q = f"store={env['store']}&{WINDOW}"
    body = ok(env, f"/explain/net_profit?{q}")
    pnl = ok(env, f"/profit/pnl?{q}")
    totals = {row["line"]: row["total"] for row in pnl["rows"]}
    assert body["kind"] == "money" and body["basis"] == "compat"
    assert body["calc"]["id"] == "CALC-051" and "GV-074" in body["calc"]["golden_vectors"]
    assert body["value"] == totals["net_profit"] is not None
    assert [i["metric"] for i in body["inputs"]] == ["gross_profit", "expenses"]
    assert body["inputs"][0]["calc_id"] == "CALC-050"
    assert sum(amount(i["value"]) for i in body["inputs"]) == amount(body["value"])
    rec = body["reconciliation"]
    assert rec["equal"] is True and rec["np_compat"] == rec["np_cm"] == body["value"]
    assert body["note"].startswith("Compat mode")
    assert body["sources"]["orders"] == pnl["metrics"]["orders"]
    assert body["fx_rate_ids"] == pnl["fx_rate_ids"]


@pytest.mark.req("REQ-081")
@pytest.mark.req("REQ-178")
def test_missing_cogs_nulls_net_profit_and_reconciliation(env):
    # Before 2026-11-11 candle sales have no cost batch: COGS unknown, never zero (GV-018).
    q = f"store={env['store']}&period=custom&from=2026-09-01&to=2026-09-30&currency=INR"
    body = ok(env, f"/explain/net_profit?{q}")
    assert body["value"] is None and body["status"] == "incomplete"
    assert "COGS_MISSING" in body["flags"]
    assert body["reconciliation"] == {"np_compat": None, "np_cm": None, "equal": None}
    gp = body["inputs"][0]
    assert gp["value"] is None and "COGS_MISSING" in gp["flags"]


@pytest.mark.req("REQ-081")
def test_gross_profit_inputs_are_the_compat_stack_in_order(env):
    q = f"store={env['store']}&{WINDOW}"
    body = ok(env, f"/explain/gross_profit?{q}")
    lines = [row["line"] for row in ok(env, f"/profit/pnl?{q}")["rows"]]
    assert [i["metric"] for i in body["inputs"]] == lines[: lines.index("gross_profit")]
    assert body["calc"]["id"] == "CALC-050"
    assert sum(amount(i["value"]) for i in body["inputs"]) == amount(body["value"])
    by = {i["metric"]: i for i in body["inputs"]}
    assert amount(by["cogs"]["value"]) < 0 and by["cogs"]["calc_id"] == "CALC-005"
    assert by["unclassified_fees"]["calc_id"] == "CALC-003"


@pytest.mark.req("REQ-081")
@pytest.mark.req("REQ-178")
def test_cm_net_profit_chain_equals_compat(env):
    q = f"store={env['store']}&{WINDOW}"
    cm = ok(env, f"/explain/net_profit?{q}&basis=cm")
    compat = ok(env, f"/explain/net_profit?{q}")
    assert cm["calc"]["id"] == "CALC-013" and cm["value"] == compat["value"]
    assert [i["metric"] for i in cm["inputs"]] == [
        "gross_profit",
        "variable_expenses",
        "advertising",
        "indirect_expenses",
    ]
    assert sum(amount(i["value"]) for i in cm["inputs"]) == amount(cm["value"])
    assert cm["inputs"][0]["calc_id"] == "CALC-010"
    assert cm["note"].startswith("Contribution view")
    gp = ok(env, f"/explain/gross_profit?{q}&basis=cm")
    assert gp["inputs"][0]["metric"] == "net_sales"
    assert sum(amount(i["value"]) for i in gp["inputs"]) == amount(gp["value"])


@pytest.mark.req("REQ-081")
def test_leaf_ratio_and_count_metrics(env):
    q = f"store={env['store']}&{WINDOW}"
    pnl = ok(env, f"/profit/pnl?{q}")
    sales = ok(env, f"/explain/sales?{q}")
    assert sales["inputs"] == [] and sales["calc"]["id"] == "CALC-076"
    assert sales["value"] == next(r["total"] for r in pnl["rows"] if r["line"] == "sales")
    margin = ok(env, f"/explain/np_margin?{q}")
    assert margin["kind"] == "ratio" and margin["value"] is None
    assert margin["ratio"] == pnl["metrics"]["np_margin"] is not None
    assert [i["metric"] for i in margin["inputs"]] == ["net_profit", "net_sales"]
    assert margin["calc"]["id"] == "CALC-014"
    roi = ok(env, f"/explain/roi?{q}")
    assert [i["metric"] for i in roi["inputs"]] == ["net_profit", "cogs"]
    assert amount(roi["inputs"][1]["value"]) > 0  # CALC-015 divides by COGS as a cost
    orders = ok(env, f"/explain/orders?{q}")
    assert orders["kind"] == "count" and orders["count"] == pnl["metrics"]["orders"]
    assert orders["calc"] is None and orders["flags"] == []
    roas = ok(env, f"/explain/roas?{q}")  # the KPI cards ask for these too (CALC-059)
    assert roas["kind"] == "ratio" and roas["ratio"] == pnl["metrics"]["roas"]
    assert [i["metric"] for i in roas["inputs"]] == ["sales", "ad_cost"]
    assert roas["calc"]["id"] == "CALC-059"
    asp = ok(env, f"/explain/asp?{q}")  # CALC-016 in the lineage drawer
    assert asp["kind"] == "ratio" and asp["ratio"] == pnl["metrics"]["asp"] is not None
    assert [i["metric"] for i in asp["inputs"]] == ["net_sales", "units"]
    assert asp["calc"]["id"] == "CALC-016"
    for metric in ("poas", "mer", "ad_cost", "aov"):
        assert (
            env["client"].get(f"/api/v1/explain/{metric}?{q}", headers=env["h"]).status_code == 200
        )


def test_missing_fx_rate_nulls_money_ratios_in_the_drawer(env):
    q = f"store={env['store']}&{WINDOW}&currency=JPY"
    for metric in ("np_margin", "roas"):
        body = ok(env, f"/explain/{metric}?{q}")
        assert body["kind"] == "ratio" and body["ratio"] is None, metric


@pytest.mark.req("REQ-081")
def test_unknown_metric_is_404_envelope(env):
    r = get(env, f"/explain/ppc_acos?{WINDOW}")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.req("REQ-081")
def test_store_filter_changes_source_counts(env):
    one = ok(env, f"/explain/sales?store={env['store']}&{WINDOW}")["sources"]
    every = ok(env, f"/explain/sales?{WINDOW}")["sources"]
    assert 0 < one["orders"] < every["orders"]
    assert one["order_lines"] >= one["orders"] and one["fee_events"] > 0
    assert one["ad_spend_days"] > 0 and one["b2b_lines"] == 0
    assert 0 < len(one["sample"]) <= 20
    sample = one["sample"]
    assert all(s["kind"] == "order" and s["ref"] for s in sample)
    assert [s["day"] for s in sample] == sorted(s["day"] for s in sample)
    assert "2026-11-12" <= sample[0]["day"] <= "2026-11-20"
