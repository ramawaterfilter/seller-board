"""WP-12 Shopify sync runner (REQ-123): inline runs the job in-request; worker mode only queues it
for the separate sync worker. PostgreSQL 16, synthetic data only; the Shopify client is faked."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ingestion.service import shopify as svc
from app.main import create_app
from app.settings import Settings
from app.workspace.service.auth import PASSWORDS
from app.workspace.service.auth_secrets import AuthSecrets
from app.workspace.service.totp import totp_code
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

pytestmark = [pytest.mark.db, pytest.mark.req("REQ-123")]
ROOT = Path(__file__).resolve().parents[3]
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
PASSWORD = "synthetic-password-for-tests"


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
    ws, user, role = uuid4(), uuid4(), uuid4()
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH queue',false)"),
            {"id": ws},
        )
        c.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:e,'SYNTH',:h)"
            ),
            {"id": user, "e": f"queue-{user}@example.test", "h": PASSWORDS.hash(PASSWORD)},
        )
        c.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        c.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'ops')"),
            {"id": role, "ws": ws},
        )
        c.execute(
            text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,
                      function_code,product_scope,market_scope)
                    VALUES (:ws,:u,:r,'connectors.manage','*','*')"""),
            {"ws": ws, "u": user, "r": role},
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
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": f"queue-{user}@example.test", "password": PASSWORD, "method": "totp"},
        )
        verified = client.post(
            "/api/v1/auth/mfa/verify",
            json={
                "challenge_id": challenge.json()["challenge_id"],
                "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
            },
        )
        assert verified.status_code == 200, verified.text
        headers = {"X-Workspace-Id": str(ws), "X-CSRF-Token": verified.json()["csrf_token"]}
        yield {
            "client": client,
            "headers": headers,
            "engine": engine,
            "ws": ws,
            "user": user,
            "settings": settings,
        }
    engine.dispose()


def call(env, method, path, **kw):
    return env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kw)


def connector(env, last_success_at=None, sync_due=False):
    cid = uuid4()
    with env["engine"].begin() as c:
        c.execute(
            text("""INSERT INTO ing.connector(id,workspace_id,connector_code,status,api_version,
                      config,credential_ref,last_success_at,sync_due)
                    VALUES (:id,:ws,'CON-05','connected','2026-07',CAST(:cfg AS jsonb),:ref,
                      :last,:due)"""),
            {
                "id": cid,
                "ws": env["ws"],
                "ref": f"devfile:shopify/{cid}",
                "last": last_success_at,
                "due": sync_due,
                "cfg": json.dumps(
                    {
                        "shop_domain": f"synth-{cid.hex[:8]}.myshopify.com",
                        "country": "IN",
                        "auth_mode": "offline_token",
                    }
                ),
            },
        )
    return cid


class EmptyShop:
    """Every Shopify list query answers with one empty page."""

    async def query(self, operation, variables):
        page = {"nodes": [], "pageInfo": {"hasNextPage": False, "endCursor": None}}
        return {k: page for k in ("products", "productVariants", "inventoryItems", "orders")}


@pytest.fixture
def probes(monkeypatch):
    seen = []

    async def fake_probe(settings, row):
        seen.append(row["id"])
        return EmptyShop(), {"shop_name": "SYNTH", "currency": "INR", "scopes": ["read_orders"]}

    monkeypatch.setattr(svc, "probe", fake_probe)
    return seen


def job_params(env, job_id):
    with env["engine"].connect() as c:
        return c.execute(
            text("SELECT params FROM ing.sync_job WHERE id=:id"), {"id": job_id}
        ).scalar_one()


def test_inline_runs_the_sync_in_request(env, probes):
    cid = connector(env)
    r = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert r.status_code == 202 and r.json()["runner"] == "inline", r.text
    assert probes == [cid]
    jobs = call(env, "GET", f"/connectors/shopify/{cid}/jobs").json()["jobs"]
    assert jobs[0]["state"] == "succeeded"


def test_inline_sync_keeps_requester_and_trigger_after_the_run(env, probes):
    cid = connector(env)
    r = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    jobs = call(env, "GET", f"/connectors/shopify/{cid}/jobs").json()["jobs"]
    assert jobs[0]["trigger"] == "manual"
    params = job_params(env, r.json()["job_id"])  # pages add "stream"; the requester survives
    assert params["requested_by"] == str(env["user"]) and params["trigger"] == "manual"


def test_worker_mode_only_queues_and_blocks_a_second_request(env, probes, monkeypatch):
    monkeypatch.setattr(env["settings"], "sync_runner", "worker")
    cid = connector(env)
    r = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert r.status_code == 202, r.text
    assert r.json()["state"] == "queued" and r.json()["runner"] == "worker"
    assert probes == []  # no provider call: the sync worker claims the job
    jobs = call(env, "GET", f"/connectors/shopify/{cid}/jobs").json()["jobs"]
    assert [(j["state"], j["trigger"]) for j in jobs] == [("queued", "manual")]
    assert job_params(env, r.json()["job_id"])["requested_by"] == str(env["user"])
    again = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert again.status_code == 409 and again.json()["error"]["code"] == "SHOPIFY_SYNC_ACTIVE"
    assert probes == []


def test_scheduler_race_answers_409_not_500(env, probes, monkeypatch):
    from app.ingestion.repo import sync_jobs

    cid = connector(env)
    with env["engine"].begin() as c:  # the scheduler queued after the active-job check
        c.execute(
            text("""INSERT INTO ing.sync_job(workspace_id,connector_id,job_type,trace_id)
                    VALUES (:ws,:c,'shopify.scheduled','synthetic-trace')"""),
            {"ws": env["ws"], "c": cid},
        )

    async def not_yet(session, connector_id):
        return False

    monkeypatch.setattr(sync_jobs, "has_active", not_yet)
    r = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert r.status_code == 409 and r.json()["error"]["code"] == "SHOPIFY_SYNC_ACTIVE", r.text
    assert probes == []


def test_sync_now_supersedes_a_waiting_retry(env, probes, monkeypatch):
    """Spec §7.1: a retrying job is reported as such; Sync now cancels it and queues a fresh one."""
    monkeypatch.setattr(env["settings"], "sync_runner", "worker")
    cid = connector(env)
    with env["engine"].begin() as c:
        waiting = c.execute(
            text("""INSERT INTO ing.sync_job(workspace_id,connector_id,trace_id,attempt,error_code,
                      next_retry_at) VALUES (:ws,:c,'synthetic-trace',2,'SHOPIFY_UNAVAILABLE',
                      now() + interval '1 hour') RETURNING id"""),
            {"ws": env["ws"], "c": cid},
        ).scalar_one()
    jobs = call(env, "GET", f"/connectors/shopify/{cid}/jobs").json()["jobs"]
    assert (jobs[0]["state"], jobs[0]["attempt"]) == ("retrying", 2) and jobs[0]["next_retry_at"]
    r = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert r.status_code == 202, r.text
    states = {
        j["id"]: j["state"]
        for j in call(env, "GET", f"/connectors/shopify/{cid}/jobs").json()["jobs"]
    }
    assert states[str(waiting)] == "cancelled" and states[r.json()["job_id"]] == "queued"


def test_jobs_without_trigger_report_null(env):
    cid = connector(env)
    with env["engine"].begin() as c:
        c.execute(
            text("""INSERT INTO ing.sync_job(workspace_id,connector_id,trace_id,state)
                    VALUES (:ws,:c,'synthetic-trace','succeeded')"""),
            {"ws": env["ws"], "c": cid},
        )
    jobs = call(env, "GET", f"/connectors/shopify/{cid}/jobs").json()["jobs"]
    assert jobs[0]["trigger"] is None


def test_list_shows_runner_and_next_sync_at(env, monkeypatch):
    last = datetime(2026, 12, 1, 6, 0, tzinfo=UTC)
    synced, never, due = connector(env, last), connector(env), connector(env, last, sync_due=True)

    def listed():
        rows = call(env, "GET", "/connectors/shopify").json()["connections"]
        return {r["id"]: r for r in rows}

    inline = listed()
    assert inline[str(synced)]["sync_runner"] == "inline"
    assert inline[str(synced)]["next_sync_at"] is None
    assert inline[str(synced)]["sync_interval_hours"] is None

    monkeypatch.setattr(env["settings"], "sync_runner", "worker")
    monkeypatch.setattr(env["settings"], "sync_interval_minutes", 60)
    before = datetime.now(UTC)
    worker = listed()
    assert worker[str(synced)]["sync_runner"] == "worker"
    assert worker[str(synced)]["sync_interval_hours"] == 1
    assert datetime.fromisoformat(worker[str(synced)]["next_sync_at"]) == last + timedelta(hours=1)
    assert worker[str(never)]["next_sync_at"] is None  # UI: after the first manual sync
    due_at = datetime.fromisoformat(worker[str(due)]["next_sync_at"])
    assert due_at.utcoffset() is not None and due_at >= before - timedelta(seconds=5)
