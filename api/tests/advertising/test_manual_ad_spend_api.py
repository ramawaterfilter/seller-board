"""Manual ad spend (WP-37; REQ-117 F-D19, REQ-188 spend only; CALC-079 / CALC-030 / CALC-059).
Owner request 2026-12-17: monthly totals and daily CSV spend feed the Advertising line as
ESTIMATE; API spend of the same account x day is never overwritten (rule 15)."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.advertising.domain.spend import plan, spread_month
from app.ledger.domain.facts import SpendDay
from app.ledger.service.demo_seed import seed_demo
from app.ledger.service.writer import StoreRef, ingest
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
OCT = {"period": "custom", "from": "2026-10-01", "to": "2026-10-31", "currency": "INR"}


@pytest.mark.req("REQ-117")
def test_spread_month_sums_exactly():
    parts = spread_month("2026-09", Decimal("18231.93"))
    assert len(parts) == 30 and sum(parts.values()) == Decimal("18231.93")
    assert all(p.as_tuple().exponent >= -4 and p >= 0 for p in parts.values())
    odd = spread_month("2026-02", Decimal("100"))  # 28 days: 3.5714 x 28 + remainder
    assert len(odd) == 28 and sum(odd.values()) == Decimal("100")


@pytest.mark.req("REQ-117")
def test_plan_keeps_api_days_and_skips_unchanged():
    d1, d2, d3 = date(2026, 9, 1), date(2026, 9, 2), date(2026, 9, 3)
    current = {d1: ("api", Decimal("5")), d2: ("csv_upload", Decimal("7"))}
    wanted = {d1: Decimal("1"), d2: Decimal("7"), d3: Decimal("0")}
    assert plan(current, wanted) == ({}, 2, 1)
    assert plan(current, {d2: Decimal("8")}) == ({d2: Decimal("8")}, 0, 0)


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
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH ads',false)"),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"ads-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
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
        india = conn.execute(
            text("SELECT id FROM ws.store WHERE workspace_id=:ws AND market='IN'"),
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
    with TestClient(app, client=(f"SYNTH-{workspace}", 50000)) as client:
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": f"ads-{user}@example.test", "password": PASSWORD, "method": "totp"},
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
        yield {
            "client": client,
            "headers": headers,
            "workspace": workspace,
            "user": user,
            "engine": engine,
            "india": str(india),
        }
    engine.dispose()


def call(env, method, path, **kwargs):
    return env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kwargs)


def metrics(env, **params):
    body = call(env, "GET", "/profit/summary", params={**OCT, "store": env["india"], **params})
    assert body.status_code == 200, body.text
    return body.json()["metrics"]


def amount(money) -> Decimal:
    return Decimal(money["amount"]) if money else Decimal(0)


def account(env, name, platform="meta_ads"):
    r = call(
        env,
        "POST",
        "/ad-spend/accounts",
        json={"name": name, "platform": platform, "store_id": env["india"]},
    )
    assert r.status_code == 201, r.text
    return r.json()


def days(env, account_id):
    with env["engine"].begin() as conn:
        conn.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])}
        )
        rows = conn.execute(
            text("""SELECT day, spend, source FROM ads.ad_spend_day
                    WHERE ad_account_id = :a ORDER BY day"""),
            {"a": account_id},
        ).all()
    return {r.day: (r.source, r.spend) for r in rows}


def put_month(env, acc, month, amount_text):
    return call(
        env, "PUT", f"/ad-spend/accounts/{acc['id']}/months/{month}", json={"amount": amount_text}
    )


@pytest.mark.db
@pytest.mark.req("REQ-117")
def test_account_create_defaults_store_currency_and_rejects_duplicates(env):
    acc = account(env, "SYNTH Meta India")
    assert (
        acc["currency"] == "INR" and acc["status"] == "active" and acc["store_id"] == env["india"]
    )
    again = call(
        env,
        "POST",
        "/ad-spend/accounts",
        json={"name": "synth meta india", "platform": "google_ads", "store_id": env["india"]},
    )
    assert again.status_code == 409 and again.json()["error"]["code"] == "AD_ACCOUNT_EXISTS"
    listed = call(env, "GET", "/ad-spend/accounts").json()
    assert [a["name"] for a in listed["items"]] == ["SYNTH Meta India"]
    assert "csv_other" in listed["platforms"]
    # the manual connector stays out of the connections list
    with env["engine"].begin() as conn:
        conn.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])}
        )
        cfg = conn.execute(
            text("""SELECT c.config, c.store_id FROM ads.ad_account a
                    JOIN ing.connector c ON c.id = a.connector_id WHERE a.id = :a"""),
            {"a": acc["id"]},
        ).one()
    assert cfg.config == {"manual_ad_spend": True} and cfg.store_id is None


@pytest.mark.db
@pytest.mark.req("REQ-117")
def test_monthly_total_feeds_advertising_as_estimate_and_reduces_net_profit(env):
    before = metrics(env)
    acc = account(env, "SYNTH Google India", "google_ads")
    r = put_month(env, acc, "2026-10", "18231.93")
    assert r.status_code == 200, r.text
    assert r.json() == {
        "account_id": acc["id"],
        "month": "2026-10",
        "total": {"amount": "18231.9300", "currency": "INR"},
        "written_days": 31,
        "unchanged_days": 0,
        "superseded_days": 0,
    }
    rows = days(env, acc["id"])
    assert len(rows) == 31 and {s for s, _ in rows.values()} == {"csv_upload"}
    assert sum(v for _, v in rows.values()) == Decimal("18231.9300")
    after = metrics(env)
    assert amount(after["ad_cost"]) == amount(before["ad_cost"]) + Decimal("18231.93")
    assert amount(after["net_profit"]) == amount(before["net_profit"]) - Decimal("18231.93")
    assert "AD_SPEND_ESTIMATE" in after["flags"]
    assert all(
        after[k] is not None for k in ("roas", "poas", "mer", "tacos")
    )  # CALC-059 / 030 / 031
    months = call(env, "GET", "/ad-spend/months").json()["items"]
    entry = next(m for m in months if m["account_id"] == acc["id"])
    assert entry["total"] == {"amount": "18231.9300", "currency": "INR"}
    assert entry["days"] == 31 and entry["source"] == "estimate"

    # re-entering the same figure writes nothing; a new figure replaces the month
    same = put_month(env, acc, "2026-10", "18231.93").json()
    assert same["written_days"] == 0 and same["unchanged_days"] == 31
    assert put_month(env, acc, "2026-10", "3000").json()["written_days"] == 31
    assert sum(v for _, v in days(env, acc["id"]).values()) == Decimal("3000")
    # A -> B -> A: the earlier figure comes back (raw receipts carry a nonce)
    assert put_month(env, acc, "2026-10", "18231.93").json()["written_days"] == 31
    assert sum(v for _, v in days(env, acc["id"]).values()) == Decimal("18231.93")

    # delete clears the month (zero restatement through the ledger) and the estimate flag
    gone = call(env, "DELETE", f"/ad-spend/accounts/{acc['id']}/months/2026-10")
    assert gone.status_code == 200 and gone.json()["cleared_days"] == 31
    assert amount(metrics(env)["ad_cost"]) == amount(before["ad_cost"])
    assert all(
        m["account_id"] != acc["id"] for m in call(env, "GET", "/ad-spend/months").json()["items"]
    )


@pytest.mark.db
@pytest.mark.req("REQ-117")
def test_api_spend_is_never_overwritten(env):
    acc = account(env, "SYNTH TikTok India", "tiktok_ads")
    with env["engine"].begin() as conn:
        conn.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])}
        )
        a = conn.execute(
            text("""SELECT a.external_account_id, a.connector_id, a.legal_entity_id, s.channel
                    FROM ads.ad_account a JOIN ws.store s ON s.id = a.store_id WHERE a.id = :a"""),
            {"a": acc["id"]},
        ).one()
        ref = StoreRef(env["india"], env["workspace"], a.channel, a.legal_entity_id, a.connector_id)
        spend = SpendDay(
            "tiktok_ads", a.external_account_id, date(2026, 9, 10), Decimal("77"), "INR", "api"
        )
        ingest(conn, ref, [spend])
    r = put_month(env, acc, "2026-09", "300").json()
    assert r["written_days"] == 29 and r["superseded_days"] == 1
    rows = days(env, acc["id"])
    assert rows[date(2026, 9, 10)] == ("api", Decimal("77.0000"))
    gone = call(env, "DELETE", f"/ad-spend/accounts/{acc['id']}/months/2026-09").json()
    assert gone["cleared_days"] == 29
    assert days(env, acc["id"])[date(2026, 9, 10)] == ("api", Decimal("77.0000"))
    entry = next(
        m
        for m in call(env, "GET", "/ad-spend/months").json()["items"]
        if m["account_id"] == acc["id"]
    )
    assert entry["source"] == "api" and entry["total"]["amount"] == "77.0000"


@pytest.mark.db
@pytest.mark.req("REQ-117")
def test_csv_validate_commit_idempotent(env):
    acc = account(env, "SYNTH CSV other", "csv_other")
    good = "date,account,amount,currency\n2026-08-01,SYNTH CSV other,10.5,INR\n" + (
        f"2026-08-02,{acc['id']},20,INR\n"
    )
    bad = (
        "date,account,amount,currency\n"
        "2026-08-01,SYNTH nobody,1,INR\n"
        "2026-08-01,SYNTH CSV other,1,GBP\n"
        "2026-08-01,SYNTH CSV other,-1,INR\n"
        "2026-08-xx,SYNTH CSV other,1,INR\n"
        "2026-08-03,SYNTH CSV other,=1+1,INR\n"
        "2026-08-04,SYNTH CSV other,1,INR\n"
        "2026-08-04,SYNTH CSV other,2,INR\n"
    )
    body = {"mode": "validate_only", "file_name": "spend.csv", "content": bad}
    checked = call(env, "POST", "/ad-spend/import", json=body).json()
    codes = [(e["row"], e["code"]) for e in checked["errors"]]
    assert codes == [
        (2, "UNKNOWN_ACCOUNT"),
        (3, "CURRENCY_MISMATCH"),
        (4, "INVALID_AMOUNT"),
        (5, "INVALID_DATE"),
        (6, "FORMULA_REJECTED"),
        (8, "DUPLICATE_ROW"),
    ]
    assert days(env, acc["id"]) == {}  # validate writes nothing
    refused = call(env, "POST", "/ad-spend/import", json={**body, "mode": "commit"})
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "IMPORT_HAS_ERRORS"
    assert days(env, acc["id"]) == {}

    ok = {"mode": "validate_only", "file_name": "spend.csv", "content": good}
    assert call(env, "POST", "/ad-spend/import", json=ok).json()["valid_rows"] == 2
    done = call(env, "POST", "/ad-spend/import", json={**ok, "mode": "commit"}).json()
    assert done["written_days"] == 2
    again = call(env, "POST", "/ad-spend/import", json={**ok, "mode": "commit"}).json()
    assert again["written_days"] == 0 and again["unchanged_days"] == 2
    assert days(env, acc["id"]) == {
        date(2026, 8, 1): ("csv_upload", Decimal("10.5000")),
        date(2026, 8, 2): ("csv_upload", Decimal("20.0000")),
    }
    columns = call(env, "POST", "/ad-spend/import", json={**ok, "content": "day,amount\n1,2\n"})
    assert columns.status_code == 422 and columns.json()["error"]["code"] == "IMPORT_COLUMNS"


@pytest.mark.db
@pytest.mark.req("REQ-117")
def test_closed_month_and_paused_account_are_refused(env):
    acc = account(env, "SYNTH Amazon Ads India", "amazon_ads")
    with env["engine"].begin() as conn:
        conn.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])}
        )
        conn.execute(
            text("""INSERT INTO ws.period(workspace_id,store_id,grain,period_key,starts_at,ends_at,
                      is_closed,closed_at,close_hash)
                    VALUES (:ws,:s,'month','2026-07','2026-06-30T18:30:00+00:00',
                      '2026-07-31T18:30:00+00:00',true,now(),'synthetic')"""),
            {"ws": env["workspace"], "s": env["india"]},
        )
    closed = put_month(env, acc, "2026-07", "100")
    assert closed.status_code == 422 and closed.json()["error"]["code"] == "PERIOD_CLOSED"
    assert closed.json()["error"]["details"]["suggested_period"] == "2026-08"
    deleted = call(env, "DELETE", f"/ad-spend/accounts/{acc['id']}/months/2026-07")
    assert deleted.status_code == 422
    csv_text = "date,account,amount,currency\n2026-07-05,SYNTH Amazon Ads India,1,INR\n"
    checked = call(
        env,
        "POST",
        "/ad-spend/import",
        json={"mode": "validate_only", "file_name": "x.csv", "content": csv_text},
    ).json()
    assert [e["code"] for e in checked["errors"]] == ["PERIOD_CLOSED"]

    paused = call(
        env,
        "PATCH",
        f"/ad-spend/accounts/{acc['id']}",
        json={"status": "paused", "revision": acc["revision"]},
    )
    assert paused.status_code == 200 and paused.json()["status"] == "paused"
    stale = call(
        env,
        "PATCH",
        f"/ad-spend/accounts/{acc['id']}",
        json={"status": "active", "revision": acc["revision"]},
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    refused = put_month(env, acc, "2026-08", "100")
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "AD_ACCOUNT_PAUSED"
    assert put_month(env, acc, "2026-8", "1").status_code == 400
