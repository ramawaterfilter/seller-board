"""Money Back candidates and claims (WP-16; REQ-064..067, REQ-104; CALC-044, CALC-068..071) and
the alerts engine (WP-17; REQ-069, REQ-070; CALC-043) on the seeded ledger and inventory."""

import os
from datetime import UTC, date, datetime, timedelta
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
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH exceptions',false)"
            ),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"exc-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
        )
        conn.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for function in (
            "costing.read",
            "costing.write",
            "profit.read",
            "inventory.write",
            "moneyback.write",
            "alerts.manage",
        ):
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
            json={"email": f"exc-{user}@example.test", "password": PASSWORD, "method": "totp"},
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


TODAY = date(2026, 10, 21)  # the day after the seeded data ends


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    """Windows (45..105 days, 60-day L&D) are relative to today: pin it to the seed."""
    from app.profit.service import report

    monkeypatch.setattr(report, "today_in", lambda tz: TODAY)


def today():
    return TODAY


def candidates(env, group="all", status="open"):
    return call(
        env, "GET", "/moneyback/candidates", params={"group": group, "status": status}
    ).json()


@pytest.mark.req("REQ-065")
@pytest.mark.req("REQ-104")
def test_scan_finds_refunds_without_return_and_damaged_stock(env):
    first = call(env, "POST", "/moneyback/scan", params={"currency": "INR"})
    assert first.status_code == 200, first.text
    again = call(env, "POST", "/moneyback/scan", params={"currency": "INR"}).json()
    assert again["found"] == first.json()["found"]  # idempotent: same findings, no duplicates
    d = today()
    expected = sql(
        env,
        """SELECT r.id, r.refunded_amount + r.refunded_tax FROM ledger.refund_event r
                           JOIN ws.store s ON s.id = r.store_id
                           WHERE r.workspace_id = :ws AND r.qty > 0
                             AND r.return_condition = 'PENDING'
                             AND (r.posted_ts AT TIME ZONE s.timezone)::date
                                 BETWEEN :a AND :b""",
        a=d - timedelta(days=105),
        b=d - timedelta(days=45),
    )
    assert expected  # the seed leaves some returns pending
    returns = candidates(env, "returns")["items"]
    assert len(returns) == len(expected)  # CALC-070 window 45..105 days
    amounts = sorted(Decimal(a) for _, a in expected)
    assert sorted(amount(c["estimated_amount"]) for c in returns) == amounts
    assert all(
        c["days_left"] >= 0 and c["candidate_type"] == "refund_without_return" for c in returns
    )
    damaged = [
        c for c in candidates(env, "lost-damaged")["items"] if c["candidate_type"] == "damaged"
    ]
    [candle] = damaged  # 2 damaged candles in the own factory
    assert candle["qty"] == 2 and candle["claimable"] is False  # internal write-off
    assert amount(candle["estimated_amount"]) == amount(candle["unit_cost"]) * 2  # CALC-071 at COGS
    assert candidates(env, "fee-changes")["items"] == []  # courier data (CON-32) is off


@pytest.mark.req("REQ-067")
def test_claim_lifecycle_realization_and_appeal(env):
    returns = candidates(env, "returns")["items"]
    c = returns[0]
    est = c["estimated_amount"]["amount"]
    filed = call(
        env,
        "POST",
        f"/moneyback/candidates/{c['id']}/claims",
        json={
            "revision": c["revision"],
            "claimed_amount": est,
            "case_reference": "SYNTH-CASE-1",
            "policy_version": "SYNTH returns policy v1",
            "evidence_note": "Tracking shows no return scan",
        },
    )
    assert filed.status_code == 201, filed.text
    claim = filed.json()
    assert claim["status"] == "filed" and claim["deadline"] == c["eligibility_deadline"]
    damaged = next(
        x for x in candidates(env, "lost-damaged")["items"] if x["candidate_type"] == "damaged"
    )
    refused = call(
        env,
        "POST",
        f"/moneyback/candidates/{damaged['id']}/claims",
        json={"revision": damaged["revision"], "claimed_amount": "1"},
    )
    assert refused.status_code == 422 and refused.json()["error"]["code"] == "NOT_CLAIMABLE"
    part = (Decimal(est) * Decimal("0.4")).quantize(Decimal("0.0001"))
    claim = call(
        env,
        "POST",
        f"/moneyback/claims/{claim['id']}/credits",
        json={"revision": claim["revision"], "amount": str(part), "received_on": str(today())},
    ).json()
    assert claim["status"] == "partial" and claim["realization_rate"] == "0.4000"  # CALC-044
    assert amount(claim["open"]) == Decimal(est) - part
    early = call(
        env,
        "PATCH",
        f"/moneyback/claims/{claim['id']}",
        json={"revision": claim["revision"], "status": "appealed"},
    )
    assert early.status_code == 422
    rejected = call(
        env,
        "PATCH",
        f"/moneyback/claims/{claim['id']}",
        json={"revision": claim["revision"], "status": "rejected"},
    ).json()
    appealed = call(
        env,
        "PATCH",
        f"/moneyback/claims/{claim['id']}",
        json={"revision": rejected["revision"], "status": "appealed", "appeal_note": "SYNTH proof"},
    ).json()
    assert appealed["status"] == "appealed"
    done = call(
        env,
        "POST",
        f"/moneyback/claims/{claim['id']}/credits",
        json={
            "revision": appealed["revision"],
            "amount": str(Decimal(est) - part),
            "received_on": str(today()),
        },
    ).json()
    assert (
        done["status"] == "realized"
        and done["realization_rate"] == "1.0000"
        and len(done["credits"]) == 2
    )
    call(env, "POST", "/moneyback/scan", params={"currency": "INR"})
    assert all(x["id"] != c["id"] for x in candidates(env, "returns")["items"])  # stays claimed
    totals = call(env, "GET", "/moneyback/claims").json()["totals"]
    assert totals[0]["rate"] == "1.0000"
    other = candidates(env, "returns")["items"][0]
    ignored = call(
        env,
        "PATCH",
        f"/moneyback/candidates/{other['id']}",
        json={"revision": other["revision"], "status": "ignored"},
    )
    assert ignored.status_code == 200
    call(env, "POST", "/moneyback/scan", params={"currency": "INR"})
    assert all(x["id"] != other["id"] for x in candidates(env, "returns")["items"])  # not reopened


@pytest.mark.req("REQ-069")
def test_alert_checks_dedup_resolve_and_auto_clear(env):
    first = call(env, "POST", "/alerts/run", params={"currency": "INR"})
    assert first.status_code == 200, first.text
    assert first.json()["raised"] > 0
    body = call(env, "GET", "/alerts").json()
    stale = [a for a in body["items"] if a["rule_type"] == "SOURCE_STALE"]
    assert len(stale) == 4 and all(a["priority"] == "major" for a in stale)  # seed ends 2026-10-20
    assert body["open_by_category"]["system"]["major"] == 4
    assert any(a["rule_type"] == "OOS_SOON" for a in body["items"])
    assert all(a["escalated"] for a in stale) is False  # just raised
    again = call(env, "POST", "/alerts/run", params={"currency": "INR"}).json()
    assert again["raised"] == 0 and again["cleared"] == 0  # CALC-043 dedup
    one = stale[0]
    ok = call(
        env,
        "POST",
        f"/alerts/{one['id']}/resolve",
        json={"revision": one["revision"], "comment": "SYNTH ok"},
    )
    assert ok.status_code == 200
    after = call(env, "POST", "/alerts/run", params={"currency": "INR"}).json()
    assert after["raised"] == 0  # resolved within the 24 h TTL: not raised again
    rules = call(env, "GET", "/alert-rules").json()
    rule = next(r for r in rules["items"] if r["rule_type"] == "SOURCE_STALE")
    still_open = stale[1]["store"]  # stale[0] was resolved by hand above
    [(store_id,)] = sql(
        env, "SELECT id FROM ws.store WHERE workspace_id = :ws AND name = :n", n=still_open
    )
    patched = call(
        env,
        "PATCH",
        "/alert-rules/SOURCE_STALE",
        json={
            "revision": rule["revision"],
            "excluded_stores": [str(store_id)],
            "channels": ["in_app", "email"],
        },
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["revision"] == 1 and patched.json()["channels"] == ["email", "in_app"]
    cleared = call(env, "POST", "/alerts/run", params={"currency": "INR"}).json()
    assert cleared["cleared"] >= 1  # the excluded store's alert is no longer a finding
    # a run filtered to one store checks that store only: the other stores' open alerts (and
    # alerts without a store) are not "Condition cleared" by it
    def open_alerts() -> list[dict]:
        return [a for a in call(env, "GET", "/alerts").json()["items"] if a["resolved_at"] is None]

    open_before = open_alerts()
    assert len({a["store"] for a in open_before if a["rule_type"] == "SOURCE_STALE"}) >= 2
    [(one_store,)] = sql(
        env, "SELECT id FROM ws.store WHERE workspace_id = :ws AND name = :n", n=stale[2]["store"]
    )
    scoped = call(
        env, "POST", "/alerts/run", params={"currency": "INR", "store": str(one_store)}
    ).json()
    assert scoped["cleared"] == 0
    open_after = open_alerts()
    assert {a["id"] for a in open_after} >= {a["id"] for a in open_before}


def test_alert_rule_validation(env):
    bad = call(
        env, "PATCH", "/alert-rules/SOURCE_STALE", json={"revision": None, "params": {"nope": 1}}
    )
    assert bad.status_code in (409, 400)
    unknown = call(env, "PATCH", "/alert-rules/PPC_BID", json={"enabled": False})
    assert unknown.status_code == 404  # no advertising-recommendation rule exists (v0.3)
    rules = call(env, "GET", "/alert-rules").json()
    assert {r["category"] for r in rules["items"] if r["rule_type"].startswith("AD_")} == {
        "advertising"
    }
    assert rules["email_configured"] is False
