# ruff: noqa: E501
"""Diagnostics (SCR-114, REQ-156 / REQ-175) and privacy & history (SCR-101, REQ-160) against
PostgreSQL 16: sync jobs expose only error codes, CALC-013 freshness per source (MISSING never
0), the audit log with actor e-mail, and privacy requests kept as audit rows. Synthetic data."""

import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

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
PROVIDER_TEXT = "SYNTH provider body: upstream said something private"


def _user(c, secrets, email, ws, grants, role):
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
    for w, fn in grants:
        c.execute(
            text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,product_scope,market_scope)
                    VALUES (:ws,:u,:r,:f,'*','*')"""),
            {"ws": w, "u": uid, "r": role[w], "f": fn},
        )
    return uid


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
    ws, demo, fresh_store = uuid4(), uuid4(), uuid4()
    role = {ws: uuid4(), demo: uuid4()}
    secrets = AuthSecrets(Fernet.generate_key())
    admin_email, viewer_email = f"diag-{ws}@example.test", f"diag-viewer-{ws}@example.test"
    with engine.begin() as c:
        for w, is_demo in ((ws, False), (demo, True)):
            c.execute(
                text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH diag',:d)"),
                {"id": w, "d": is_demo},
            )
            c.execute(
                text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'admin')"),
                {"id": role[w], "ws": w},
            )
        _user(c, secrets, admin_email, ws, [(ws, "users.manage"), (demo, "users.manage")], role)
        _user(c, secrets, viewer_email, ws, [(ws, "profit.read")], role)
        seed_demo(c, ws, date(2026, 10, 20), days=30)
        connector = c.execute(
            text("SELECT id FROM ing.connector WHERE workspace_id=:ws ORDER BY id LIMIT 1"),
            {"ws": ws},
        ).scalar_one()
        c.execute(
            text("UPDATE ing.connector SET last_error=:e WHERE id=:id"),
            {"e": PROVIDER_TEXT, "id": connector},
        )
        c.execute(
            text("""INSERT INTO ing.sync_job(workspace_id,connector_id,job_type,state,queued_at,started_at,finished_at,error_code,trace_id,produced_raw_count)
                    VALUES (:ws,:c,'shopify.manual','failed',now()-interval '2 hours',now()-interval '2 hours',
                            now()-interval '2 hours'+interval '90 seconds','SHOPIFY_UNAUTHORIZED','synth-trace',7),
                           (:ws,:c,'shopify.manual','succeeded',now()-interval '1 hour',now()-interval '1 hour',
                            now()-interval '1 hour'+interval '5 seconds',NULL,'synth-trace',3),
                           (:ws,:c,'shopify.manual','succeeded',now()-interval '30 days',NULL,NULL,NULL,'synth-trace',0)"""),
            {"ws": ws, "c": connector},
        )
        # A new store: no ledger rows (MISSING) but a connector that succeeded just now (FRESH).
        c.execute(
            text("""INSERT INTO ws.store(id,workspace_id,name,channel,market,currency,timezone)
                    VALUES (:id,:ws,'SYNTH Fresh','shopify','IN','INR','Asia/Kolkata')"""),
            {"id": fresh_store, "ws": ws},
        )
        c.execute(
            text("""INSERT INTO ing.connector(workspace_id,store_id,connector_code,api_version,config,credential_ref,status,last_success_at)
                    VALUES (:ws,:s,'CON-05','2026-07',CAST(:cfg AS jsonb),:ref,'connected',now()-interval '1 hour')"""),
            {
                "ws": ws,
                "s": fresh_store,
                "cfg": '{"shop_domain": "synth-fresh.myshopify.com"}',
                "ref": f"synthetic:diag/{fresh_store}",
            },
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
        viewer_csrf, viewer_cookie = _login(client, viewer_email)
        client.cookies.clear()
        csrf, _ = _login(client, admin_email)
        yield {
            "client": client,
            "headers": {"X-Workspace-Id": str(ws), "X-CSRF-Token": csrf},
            "viewer": {
                "X-Workspace-Id": str(ws),
                "X-CSRF-Token": viewer_csrf,
                "Cookie": f"rci_session={viewer_cookie}",
            },
            "engine": engine,
            "ws": ws,
            "demo": demo,
            "connector": connector,
            "fresh_store": str(fresh_store),
        }
    engine.dispose()


def call(env, method, path, headers=None, **kw):
    return env["client"].request(method, f"/api/v1{path}", headers=headers or env["headers"], **kw)


def code(r):
    return r.json()["error"]["code"]


@pytest.mark.req("REQ-156")
@pytest.mark.req("REQ-175")
def test_jobs_list_redacts_provider_errors(env):
    r = call(env, "GET", "/diagnostics/jobs")
    assert r.status_code == 200, r.text
    body = r.json()
    assert datetime.fromisoformat(body["as_of"]).tzinfo is not None
    items = body["items"]
    assert [i["state"] for i in items] == ["succeeded", "failed"]  # 30-day-old job outside 7 days
    failed = items[1]
    assert failed["error_code"] == "SHOPIFY_UNAUTHORIZED"
    assert failed["duration_seconds"] == 90 and failed["records"] == 7
    assert failed["connector_name"].endswith(".myshopify.com") and failed["store_name"]
    assert datetime.fromisoformat(failed["queued_at"]).tzinfo is not None
    assert PROVIDER_TEXT not in r.text and "last_error" not in r.text

    assert len(call(env, "GET", "/diagnostics/jobs?days=60").json()["items"]) == 3
    only = call(env, "GET", "/diagnostics/jobs?state=failed").json()["items"]
    assert [i["state"] for i in only] == ["failed"]
    other = call(env, "GET", f"/diagnostics/jobs?connector_id={uuid4()}").json()["items"]
    assert other == []
    mine = call(env, "GET", f"/diagnostics/jobs?connector_id={env['connector']}").json()["items"]
    assert len(mine) == 2
    assert call(env, "GET", "/diagnostics/jobs?days=181").status_code == 422
    assert code(call(env, "GET", "/diagnostics/jobs?state=bogus")) == "VALIDATION_ERROR"


@pytest.mark.req("REQ-156")
@pytest.mark.req("REQ-175")
def test_freshness_stale_missing_fresh(env):
    r = call(env, "GET", "/diagnostics/freshness?max_age_hours=24")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["max_age_hours"] == 24
    stores = {s["store_id"]: s for s in body["stores"]}
    fresh = {x["source"]: x for x in stores.pop(env["fresh_store"])["sources"]}
    assert list(fresh) == ["orders", "fees", "ad_spend", "connector"]
    assert fresh["orders"] == {
        "source": "orders",
        "last": None,
        "age_hours": None,
        "status": "MISSING",
    }
    assert fresh["connector"]["status"] == "FRESH"
    assert Decimal("0.9") < Decimal(fresh["connector"]["age_hours"]) < Decimal("1.1")
    assert len(fresh["connector"]["age_hours"].split(".")[1]) == 4
    # Seeded stores last sold on 2026-10-20: far older than 24 h.
    seeded = next(s for s in stores.values() if s["channel"] == "shopify")
    orders = next(x for x in seeded["sources"] if x["source"] == "orders")
    assert orders["status"] == "STALE" and datetime.fromisoformat(orders["last"]).tzinfo
    fx = body["workspace"][0]
    assert fx["source"] == "fx_rates" and fx["status"] in {"STALE", "FRESH", "MISSING"}
    if fx["last"] is not None:
        assert datetime.fromisoformat(fx["last"]).utcoffset() == timedelta(0)
    assert call(env, "GET", "/diagnostics/freshness?max_age_hours=0").status_code == 422


@pytest.mark.req("REQ-156")
def test_freshness_date_source_is_end_of_local_day(env):
    with env["engine"].begin() as c:
        row = c.execute(
            text("""SELECT a.store_id, max(a.day) AS day, s.timezone FROM ads.ad_spend_day a
                    JOIN ws.store s ON s.id=a.store_id WHERE a.workspace_id=:ws
                    GROUP BY a.store_id, s.timezone LIMIT 1"""),
            {"ws": env["ws"]},
        ).one_or_none()
    if row is None:
        pytest.skip("demo seed produced no ad spend")
    body = call(env, "GET", "/diagnostics/freshness?max_age_hours=720").json()
    store = next(s for s in body["stores"] if s["store_id"] == str(row.store_id))
    ad = next(x for x in store["sources"] if x["source"] == "ad_spend")
    expected = datetime.combine(
        row.day + timedelta(days=1), datetime.min.time(), ZoneInfo(row.timezone)
    )
    assert datetime.fromisoformat(ad["last"]) == expected


@pytest.mark.req("REQ-160")
def test_audit_log_lists_settings_change(env):
    current = call(env, "GET", "/workspace/settings").json()
    r = call(
        env,
        "PATCH",
        "/workspace/settings",
        json={"revision": current["revision"], "name": "SYNTH diag 2"},
    )
    assert r.status_code == 200, r.text
    log = call(env, "GET", "/audit-log?entity_type=workspace").json()
    top = log["items"][0]
    assert top["action"] == "workspace.settings_updated"
    assert top["actor_email"].endswith("@example.test") and top["actor_kind"] == "user"
    assert top["before"] == {"name": "SYNTH diag"} and top["after"] == {"name": "SYNTH diag 2"}
    assert top["trace_id"] and datetime.fromisoformat(top["occurred_at"]).tzinfo

    call(env, "POST", "/privacy-requests", json={"kind": "export", "note": "paging"})
    page = call(env, "GET", "/audit-log?limit=1").json()
    assert len(page["items"]) == 1 and page["next_before_id"] == page["items"][0]["id"]
    older = call(env, "GET", f"/audit-log?limit=200&before_id={page['next_before_id']}").json()
    assert older["next_before_id"] is None
    assert all(i["id"] < page["next_before_id"] for i in older["items"])
    assert call(env, "GET", "/audit-log?limit=201").status_code == 422


@pytest.mark.req("REQ-160")
def test_privacy_requests_create_and_list(env):
    a = call(env, "POST", "/privacy-requests", json={"kind": "export", "note": "SYNTH export"})
    assert a.status_code == 201, a.text
    b = call(env, "POST", "/privacy-requests", json={"kind": "deletion"})
    assert b.status_code == 201, b.text
    created = b.json()
    assert created["kind"] == "deletion" and created["note"] == ""
    requested = datetime.fromisoformat(created["requested_at"])
    assert datetime.fromisoformat(created["due_by"]) - requested == timedelta(days=30)

    items = call(env, "GET", "/privacy-requests").json()["items"]
    assert items[0] == created
    assert items[1]["id"] == a.json()["id"] and items[1]["note"] == "SYNTH export"
    actions = call(env, "GET", "/audit-log?entity_type=privacy_request").json()["items"]
    assert actions[0]["action"] == "privacy.deletion_requested"
    assert actions[1]["action"] == "privacy.export_requested"

    bad = call(env, "POST", "/privacy-requests", json={"kind": "export", "note": "line\nbreak"})
    assert code(bad) == "VALIDATION_ERROR"
    assert call(env, "POST", "/privacy-requests", json={"kind": "erase"}).status_code == 422
    long = call(env, "POST", "/privacy-requests", json={"kind": "export", "note": "x" * 501})
    assert long.status_code == 422


@pytest.mark.req("REQ-156")
@pytest.mark.req("REQ-160")
def test_non_admin_gets_404(env):
    for path in ("/diagnostics/jobs", "/diagnostics/freshness", "/audit-log", "/privacy-requests"):
        r = call(env, "GET", path, headers=env["viewer"])
        assert r.status_code == 404 and code(r) == "NOT_FOUND", (path, r.text)
    r = call(env, "POST", "/privacy-requests", headers=env["viewer"], json={"kind": "export"})
    assert r.status_code == 404


@pytest.mark.req("REQ-160")
def test_demo_workspace_refuses_privacy_request(env):
    headers = env["headers"] | {"X-Workspace-Id": str(env["demo"])}
    r = call(env, "POST", "/privacy-requests", headers=headers, json={"kind": "export"})
    assert r.status_code == 403 and code(r) == "DEMO_READ_ONLY"
    assert call(env, "GET", "/privacy-requests", headers=headers).json() == {"items": []}
    no_csrf = {"X-Workspace-Id": str(env["ws"])}
    assert (
        code(call(env, "POST", "/privacy-requests", headers=no_csrf, json={"kind": "export"}))
        == "CSRF_REJECTED"
    )
