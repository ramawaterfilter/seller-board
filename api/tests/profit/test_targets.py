# ruff: noqa: E501
"""Targets & budget vs actual (WP-36, F-B15, REQ-082, SCR-131; CALC-107 / GV-120, CALC-045)
against PostgreSQL 16 with the synthetic demo seed (fiscal year starting in April)."""

import calendar
import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ledger.service.demo_seed import seed_demo
from app.main import create_app
from app.profit.api.targets import router as targets_router
from app.profit.service import targets as svc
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


def _user(c, secrets, email, ws, fns, role):
    uid = uuid4()
    c.execute(
        text(
            "INSERT INTO ws.\"user\"(id,email,display_name,password_hash) VALUES (:id,:e,'SYNTH',:h)"
        ),
        {"id": uid, "e": email, "h": PASSWORDS.hash(PASSWORD)},
    )
    c.execute(
        text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
        {"u": uid, "s": secrets.encrypt(SECRET)},
    )
    for w, fn in fns:
        c.execute(
            text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,product_scope,market_scope)
                    VALUES (:ws,:u,:r,:f,'*','*')"""),
            {"ws": w, "u": uid, "r": role[w], "f": fn},
        )


def _login(client, email):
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
    return verified.json()["csrf_token"], client.cookies.get("rci_session")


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
    ws, demo = uuid4(), uuid4()
    role = {ws: uuid4(), demo: uuid4()}
    secrets = AuthSecrets(Fernet.generate_key())
    finance_email, viewer_email = (f"{n}-{ws}@example.test" for n in ("tg-finance", "tg-viewer"))
    with engine.begin() as c:
        for w, is_demo in ((ws, False), (demo, True)):
            c.execute(
                text(
                    "INSERT INTO ws.workspace(id,name,demo_mode,fiscal_year_start_month) VALUES (:id,'SYNTH targets',:d,4)"
                ),
                {"id": w, "d": is_demo},
            )
            c.execute(
                text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
                {"id": role[w], "ws": w},
            )
        finance = [(w, fn) for w in (ws, demo) for fn in ("profit.read", "costing.write")]
        _user(c, secrets, finance_email, ws, finance, role)
        _user(c, secrets, viewer_email, ws, [(ws, "profit.read")], role)
        seed_demo(c, ws, datetime.now(UTC).date(), days=100)
        entity = c.execute(
            text(
                "SELECT legal_entity_id FROM ws.store WHERE workspace_id=:ws AND market='IN' LIMIT 1"
            ),
            {"ws": ws},
        ).scalar_one()
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    if not any(getattr(r, "path", "") == "/api/v1/targets" for r in app.routes):
        app.include_router(targets_router, prefix="/api/v1")
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{ws}", 50000)) as client:
        sessions = {}
        for name, email in (("viewer", viewer_email), ("finance", finance_email)):
            client.cookies.clear()
            csrf, cookie = _login(client, email)
            sessions[name] = {
                "X-Workspace-Id": str(ws),
                "X-CSRF-Token": csrf,
                "Cookie": f"rci_session={cookie}",
            }
        sessions["demo"] = sessions["finance"] | {"X-Workspace-Id": str(demo)}
        client.cookies.clear()
        yield {"client": client, "s": sessions, "ws": ws, "entity": str(entity)}
    engine.dispose()


def call(env, method, path, who="finance", **kw):
    return env["client"].request(method, f"/api/v1{path}", headers=env["s"][who], **kw)


def code(r):
    return r.json()["error"]["code"]


def _months():
    """The previous (complete) month and the current month, and their fiscal years (April start)."""
    today = datetime.now(UTC).date()
    prev = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    cur = today.strftime("%Y-%m")
    return prev, svc.fiscal_year(prev, 4), cur, svc.fiscal_year(cur, 4)


def _cell(grid, metric, pk):
    row = next(r for r in grid["rows"] if r["metric"] == metric)
    return next(m for m in row["months"] if m["period_key"] == pk)


def _put(env, metric, pk, value, revision=None, who="finance", **scope):
    body = {
        "scope_type": "consolidated",
        "legal_entity_id": None,
        "channel_code": None,
        "metric_code": metric,
        "period_key": pk,
        "version": "budget",
        "target_value": value,
        "revision": revision,
    } | scope
    return call(env, "PUT", "/targets", who=who, json=body)


def test_fiscal_helpers():
    assert (
        svc.fiscal_months(2026, 4)[0] == "2026-04" and svc.fiscal_months(2026, 4)[-1] == "2027-03"
    )
    assert svc.fiscal_label(2026, 4) == "FY 2026-27" and svc.fiscal_label(2026, 1) == "FY 2026"
    assert svc.fiscal_year("2027-03", 4) == 2026 and svc.fiscal_year("2026-04", 4) == 2026
    assert svc.parse_value("1.5", "orders") is None and svc.parse_value("1e20", "sales") is None
    assert svc.parse_value("abc", "sales") is None and svc.parse_value("10.00001", "sales") is None
    today = date(2026, 10, 15)
    assert svc.status("sales", "2026-10", Decimal(400), Decimal(1000), today) == "at_risk"
    assert svc.status("sales", "2026-10", Decimal(500), Decimal(1000), today) == "on_track"
    assert svc.status("ad_spend", "2026-10", Decimal(600), Decimal(1000), today) == "at_risk"
    assert svc.status("sales", "2026-11", None, Decimal(1000), today) is None
    with pytest.raises(Exception):
        svc.scope_of("not-a-uuid", "")
    with pytest.raises(Exception):
        svc.scope_of("", "Bad Channel")


@pytest.mark.req("REQ-082")
def test_grid_actuals_match_pnl_and_variance(env):
    prev, prev_fy, _, _ = _months()
    grid = call(env, "GET", f"/targets?year={prev_fy}&version=budget", who="viewer").json()
    assert grid["label"] == f"FY {prev_fy}-{(prev_fy + 1) % 100:02d}" and grid["currency"] == "INR"
    assert len(grid["months"]) == 12 and grid["months"][0] == f"{prev_fy}-04"
    assert [r["metric"] for r in grid["rows"]] == [
        "sales",
        "net_profit",
        "ad_spend",
        "net_sales",
        "orders",
        "units",
    ]
    assert grid["rows"][0]["scope"] == {
        "type": "consolidated",
        "legal_entity_id": None,
        "channel_code": None,
    }
    y, m = map(int, prev.split("-"))
    last = calendar.monthrange(y, m)[1]
    pnl = call(
        env,
        "GET",
        f"/profit/pnl?entity=consolidated&period=custom&from={prev}-01&to={prev}-{last}&grain=month",
    ).json()
    sales = next(r for r in pnl["rows"] if r["line"] == "sales")["total"]
    cell = _cell(grid, "sales", prev)
    assert cell["actual"] == sales and cell["target"] is None and cell["variance"] is None
    assert (
        cell["status"] is None and _cell(grid, "orders", prev)["actual"] == {"count": pnl["metrics"]["orders"]}
    )
    assert _cell(grid, "ad_spend", prev)["actual"] == pnl["metrics"]["ad_cost"]
    future = grid["months"][-1]
    if future > datetime.now(UTC).date().strftime("%Y-%m"):
        assert _cell(grid, "sales", future)["actual"] is None

    # PUT a target: variance = actual - target, pct = variance / target (GV-120 shape).
    actual = Decimal(sales["amount"])
    target = actual + Decimal("1000")
    assert _put(env, "sales", prev, "-1").status_code == 400
    assert code(_put(env, "orders", prev, "2.5")) == "VALIDATION_ERROR"
    assert _put(env, "sales", prev, "1", who="viewer").status_code in (403, 404)
    assert code(_put(env, "sales", prev, "1", who="demo")) == "DEMO_READ_ONLY"
    r = _put(env, "sales", prev, str(target))
    assert r.status_code == 200, r.text
    put = r.json()
    assert put["target"] == {"amount": f"{target:.4f}", "currency": "INR"} and put["revision"] == 1
    assert put["variance"] == {"amount": "-1000.0000", "currency": "INR"}
    assert (
        put["variance_pct"] == f"{(Decimal(-1000) / target):.4f}" and put["status"] == "off_track"
    )
    assert code(_put(env, "sales", prev, "5")) == "REVISION_CONFLICT"  # row exists, no revision
    assert code(_put(env, "sales", prev, "5", revision=7)) == "REVISION_CONFLICT"
    zero = _put(env, "sales", prev, "0", revision=1).json()
    assert zero["revision"] == 2 and zero["variance_pct"] is None and zero["status"] == "on_track"
    grid = call(env, "GET", f"/targets?year={prev_fy}").json()
    assert _cell(grid, "sales", prev)["target"]["amount"] == "0.0000"

    # Ad spend is a budget cap: spending over the target is off track.
    spent = Decimal(_cell(grid, "ad_spend", prev)["actual"]["amount"])
    assert spent > 0
    assert (
        _put(env, "ad_spend", prev, str(spent - Decimal("0.0001"))).json()["status"] == "off_track"
    )
    assert _put(env, "ad_spend", prev, str(spent + 1), revision=1).json()["status"] == "on_track"
    orders = _put(env, "orders", prev, "1").json()
    assert orders["target"] == {"count": 1} and isinstance(orders["actual"]["count"], int)

    # Entity scope: its own row key; unknown entities are 404.
    ent = _put(env, "sales", prev, "100", scope_type="entity", legal_entity_id=env["entity"])
    assert ent.status_code == 200 and ent.json()["revision"] == 1
    assert (
        _put(env, "sales", prev, "1", scope_type="entity", legal_entity_id=str(uuid4())).status_code
        == 404
    )
    assert code(_put(env, "sales", prev, "1", scope_type="channel")) == "VALIDATION_ERROR"
    by_entity = call(env, "GET", f"/targets?year={prev_fy}&entity={env['entity']}").json()
    assert by_entity["rows"][0]["scope"]["type"] == "entity"
    assert _cell(by_entity, "sales", prev)["target"]["amount"] == "100.0000"


@pytest.mark.req("REQ-082")
def test_current_month_run_rate_and_progress(env):
    _, _, cur, cur_fy = _months()
    grid = call(env, "GET", f"/targets?year={cur_fy}").json()
    actual = Decimal(_cell(grid, "sales", cur)["actual"]["amount"])
    r = _put(env, "sales", cur, str(actual * 40 + 1000000))  # run-rate far below 90 %
    assert r.json()["status"] == "at_risk"
    progress = call(env, "GET", "/targets/progress?period=mtd", who="viewer").json()
    item = next(i for i in progress["items"] if i["metric"] == "sales")
    assert item["status"] == "at_risk" and item["target"]["currency"] == "INR"
    assert Decimal(item["progress"]) < Decimal("0.9")
    assert next(i for i in progress["items"] if i["metric"] == "units")["progress"] is None


@pytest.mark.req("REQ-082")
def test_import_copy_last_year_and_lock(env):
    prev, prev_fy, _, _ = _months()
    nxt = prev_fy + 1
    pk = f"{int(prev[:4]) + 1}{prev[4:]}"  # the same month next fiscal year
    bad = f"metric,period_key,target,entity_id,channel\nsales,{nxt}-04,=1+1,,\nmer,{nxt}-04,5,,\nunits,{nxt}-13,5,,\nunits,{nxt}-05,-5,,\nunits,{nxt}-05,5,{uuid4()},\n"
    checked = call(
        env,
        "POST",
        "/targets/import",
        json={"content": bad, "version": "budget", "validate_only": False},
    ).json()
    codes = {p["code"] for p in checked["problems"]}
    assert codes == {
        "FORMULA_REJECTED",
        "INVALID_METRIC",
        "INVALID_PERIOD",
        "INVALID_TARGET",
        "UNKNOWN_SCOPE",
    }
    assert checked["rows"] == 5 and checked["applied"] == 0  # all or nothing
    assert (
        code(call(env, "POST", "/targets/import", json={"content": "a,b\n1,2\n"}))
        == "IMPORT_COLUMNS"
    )
    good = f"metric,period_key,target,entity_id,channel\norders,{pk},12,,\nsales,{nxt}-05,500.5,{env['entity']},\n"
    dry = call(env, "POST", "/targets/import", json={"content": good, "validate_only": True}).json()
    assert dry == {"rows": 2, "problems": [], "applied": 0}
    assert _cell(call(env, "GET", f"/targets?year={nxt}").json(), "orders", pk)["target"] is None
    applied = call(
        env, "POST", "/targets/import", json={"content": good, "validate_only": False}
    ).json()
    assert applied["applied"] == 2

    # Copy last year's actuals + 10 % into months without a target; never overwrite.
    assert _put(env, "sales", pk, "123").status_code == 200
    last = call(env, "GET", f"/targets?year={prev_fy}").json()
    r = call(
        env,
        "POST",
        "/targets/copy-last-year",
        json={"year": nxt, "version": "budget", "uplift_pct": "0.10"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] > 0
    again = call(
        env, "POST", "/targets/copy-last-year", json={"year": nxt, "uplift_pct": "0.10"}
    ).json()
    assert again == {"created": 0}
    grid = call(env, "GET", f"/targets?year={nxt}").json()
    assert _cell(grid, "sales", pk)["target"]["amount"] == "123.0000"
    assert _cell(grid, "orders", pk)["target"] == {"count": 12}
    units = Decimal(_cell(last, "units", prev)["actual"]["count"]) * Decimal("1.1")
    assert _cell(grid, "units", pk)["target"] == {"count": int(units.quantize(Decimal(1)))}
    assert (
        code(call(env, "POST", "/targets/copy-last-year", json={"year": nxt, "uplift_pct": "-1"}))
        == "VALIDATION_ERROR"
    )

    # Lock the approved version: idempotent, audited, then read only.
    assert call(env, "POST", "/targets/lock", json={"year": nxt, "version": "budget"}).json() == {
        "locked": True
    }
    assert call(env, "POST", "/targets/lock", json={"year": nxt}).json() == {"locked": True}
    assert call(env, "GET", f"/targets?year={nxt}").json()["locked"] is True
    assert code(_put(env, "sales", pk, "1", revision=1)) == "TARGET_VERSION_LOCKED"
    assert (
        code(call(env, "POST", "/targets/copy-last-year", json={"year": nxt}))
        == "TARGET_VERSION_LOCKED"
    )
    locked = call(
        env, "POST", "/targets/import", json={"content": good, "validate_only": True}
    ).json()
    assert {p["code"] for p in locked["problems"]} == {"TARGET_VERSION_LOCKED"}
    assert call(env, "GET", f"/targets?year={nxt}&version=forecast").json()["locked"] is False
