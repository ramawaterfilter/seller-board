"""WP-12 Shopify sync runner (REQ-123): inline runs the job in-request; worker mode only queues it
for the separate sync worker. PostgreSQL 16, synthetic data only; the Shopify client is faked."""

import asyncio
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


# ---- LLD gaps (docs/lld/shopify-sync-job.md §7): failure paths of run_sync and the route -----
def shop_is(monkeypatch, client, on_probe=None):
    """The (faked) probe succeeds and hands `client` to run_sync; `on_probe` runs inside it."""

    async def fake_probe(settings, row):
        if on_probe:
            on_probe()
        return client, {"shop_name": "SYNTH", "currency": "INR", "scopes": ["read_orders"]}

    monkeypatch.setattr(svc, "probe", fake_probe)


def sql(env, statement, **params):
    with env["engine"].begin() as c:
        return c.execute(text(statement), params)


def job_row(env, job_id):
    return sql(env, "SELECT * FROM ing.sync_job WHERE id=:id", id=job_id).mappings().one()


def connector_row(env, cid):
    return sql(env, "SELECT * FROM ing.connector WHERE id=:id", id=cid).mappings().one()


def run_directly(env, cid, runner="inline", drive=None, **overrides):
    """Queue a job and run `run_sync` the way the inline runner or the sync worker does."""
    from app.platform.database import Database

    settings = env["settings"].model_copy(update={"sync_runner": runner, **overrides})
    job_id = sql(
        env,
        """INSERT INTO ing.sync_job(workspace_id,connector_id,trace_id,state,started_at)
           VALUES (:ws,:c,'synthetic-trace','running',now()) RETURNING id""",
        ws=env["ws"],
        c=cid,
    ).scalar_one()

    async def go():
        database = Database(settings.database_url.get_secret_value())
        try:
            work = svc.run_sync(
                database, settings, env["ws"], env["user"], cid, job_id, "synthetic-trace"
            )
            await (drive(work) if drive else work)
        finally:
            await database.close()

    asyncio.run(go())
    return job_row(env, job_id)


class HangingShop:
    """The first provider read never answers."""

    def __init__(self):
        self.started = asyncio.Event()

    async def query(self, operation, variables):
        self.started.set()
        await asyncio.sleep(3600)


@pytest.mark.parametrize("how", ["timeout", "cancel"])
@pytest.mark.parametrize(("runner", "state"), [("inline", "failed"), ("worker", "retrying")])
def test_interrupted_sync_records_sync_interrupted(env, monkeypatch, how, runner, state):
    """Gap 1: a sync that times out or is cancelled ends SYNC_INTERRUPTED: failed inline (no
    worker to retry it), retrying (attempt 1) under the worker."""
    cid, shop = connector(env), HangingShop()
    shop_is(monkeypatch, shop)

    async def cancel_mid_read(work):
        task = asyncio.create_task(work)
        await shop.started.wait()
        task.cancel()
        await task  # run_sync records the interruption and returns

    if how == "timeout":
        row = run_directly(env, cid, runner, sync_timeout_seconds=0.2)
    else:
        row = run_directly(env, cid, runner, drive=cancel_mid_read)
    assert row["error_code"] == "SYNC_INTERRUPTED"
    if state == "failed":
        assert (row["state"], row["attempt"], row["next_retry_at"]) == ("failed", 0, None)
    else:
        assert (row["state"], row["attempt"]) == ("queued", 1) and row["next_retry_at"]
        listed = call(env, "GET", f"/connectors/shopify/{cid}/jobs").json()["jobs"]
        assert listed[0]["state"] == "retrying"
    assert connector_row(env, cid)["last_error"] == "SYNC_INTERRUPTED"


class PausingShop(EmptyShop):
    def __init__(self, pause):
        self.pause = pause

    async def query(self, operation, variables):
        self.pause()
        return await super().query(operation, variables)


@pytest.mark.parametrize(
    ("when", "change"),
    [
        ("probe", "status='paused'"),
        ("probe", "status='killed'"),
        ("probe", "status='disconnected'"),
        ("probe", "kill_switch=true"),
        ("query", "status='paused'"),
        pytest.param(
            "probe",
            "status='revoked'",
            marks=pytest.mark.xfail(
                strict=True,
                reason="BUG: run_sync's mid-sync guard omits 'revoked'/'pending_auth' and "
                "update_config then rewrites status='connected'",
            ),
        ),
    ],
)
def test_connection_paused_mid_sync_stops_it(env, monkeypatch, when, change):
    """Gap 2: the connection changes after the probe (before the config write) or between pages
    (before a raw write): CONNECTOR_PAUSED, nothing recorded, the change kept."""
    cid = connector(env)

    def pause():
        sql(env, f"UPDATE ing.connector SET {change} WHERE id=:id", id=cid)

    if when == "probe":
        shop_is(monkeypatch, EmptyShop(), on_probe=pause)
    else:
        shop_is(monkeypatch, PausingShop(pause))
    row = run_directly(env, cid)
    assert (row["state"], row["error_code"], row["produced_raw_count"]) == (
        "failed",
        "CONNECTOR_PAUSED",
        0,
    )
    after = connector_row(env, cid)
    column, value = change.split("=")
    assert str(after[column]).lower() == value.strip("'")  # not resurrected to 'connected'
    assert after["sync_cursor"] is None and after["last_error"] == "CONNECTOR_PAUSED"
    count = sql(env, "SELECT count(*) FROM ing.raw_payload WHERE connector_id=:c", c=cid)
    assert count.scalar_one() == 0


class StuckOrders(EmptyShop):
    """One page of orders (newer than the cursor), then pagination that does not advance."""

    async def query(self, operation, variables):
        from app.ingestion.connectors.shopify import queries

        stuck = {"hasNextPage": True, "endCursor": "synth-c1"}
        if operation == queries.ORDERS:
            order = {
                "id": "gid://shopify/Order/9301",
                "createdAt": "2026-12-12T09:00:00Z",
                "updatedAt": "2026-12-12T09:00:00Z",
            }
            nodes = [order] if variables["after"] is None else []
            return {"orders": {"nodes": nodes, "pageInfo": stuck}}
        if operation == queries.LINES:
            done = {"hasNextPage": False, "endCursor": None}
            return {"order": {"lineItems": {"nodes": [], "pageInfo": done}}}
        return await super().query(operation, variables)


@pytest.mark.parametrize("runner", ["inline", "worker"])
def test_failed_sync_keeps_the_cursor(env, monkeypatch, runner):
    """Gaps 4 and 5: SHOPIFY_CURSOR_INVALID mid-orders fails the job; the newer order already
    seen is in raw, but the cursor and sync_due stay put so the next run reads it again."""
    cid = connector(env, sync_due=True)
    cursor = datetime(2026, 12, 1, tzinfo=UTC)
    sql(env, "UPDATE ing.connector SET sync_cursor=:c WHERE id=:id", c=cursor, id=cid)
    shop_is(monkeypatch, StuckOrders())
    row = run_directly(env, cid, runner)
    assert (row["state"], row["error_code"]) == ("failed", "SHOPIFY_CURSOR_INVALID")
    assert row["produced_raw_count"] == 1  # the order on the first page
    after = connector_row(env, cid)
    assert (after["sync_cursor"], after["sync_due"]) == (cursor, True)
    assert after["last_error"] == "SHOPIFY_CURSOR_INVALID" and after["normalized_at"] is None


def test_revoked_access_mid_sync_revokes_the_connection(env, monkeypatch):
    """Gap 6: Shopify answers 401 to a read after the probe; the real client maps it to
    CONNECTOR_REVOKED, record_sync_error marks the connection revoked, the worker does not retry
    and Sync now is refused until it is reconnected."""
    from email.message import Message
    from urllib.error import HTTPError

    from app.ingestion.connectors.shopify import client as client_mod
    from app.ingestion.connectors.shopify.client import ShopifyClient

    class Refused:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 401, "synthetic", Message(), None)

    monkeypatch.setattr(client_mod, "build_opener", lambda *handlers: Refused())
    cid = connector(env)
    domain = connector_row(env, cid)["config"]["shop_domain"]
    creds = {"auth_mode": "offline_token", "access_token": "synthetic-not-a-token"}
    shop_is(monkeypatch, ShopifyClient(domain, creds))
    row = run_directly(env, cid, "worker")
    assert (row["state"], row["error_code"], row["attempt"]) == ("failed", "CONNECTOR_REVOKED", 0)
    assert row["next_retry_at"] is None
    after = connector_row(env, cid)
    assert (after["status"], after["last_error"]) == ("revoked", "CONNECTOR_REVOKED")
    assert after["revoked_at"] is not None and after["sync_cursor"] is None
    again = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert again.status_code == 409 and again.json()["error"]["code"] == "SHOPIFY_NOT_CONNECTED"


@pytest.mark.parametrize("state", ["queued", "running"])
def test_sync_now_fails_a_stale_job_and_queues_a_new_one(env, probes, state):
    """Gap 7: start_sync -> fail_interrupted: a job older than the deadline (15 min with the
    default 600 s timeout) is failed SYNC_INTERRUPTED and no longer blocks Sync now."""
    cid = connector(env)
    stale = sql(
        env,
        """INSERT INTO ing.sync_job(workspace_id,connector_id,trace_id,state,queued_at)
           VALUES (:ws,:c,'synthetic-trace',:st,now() - interval '16 minutes') RETURNING id""",
        ws=env["ws"],
        c=cid,
        st=state,
    ).scalar_one()
    r = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert r.status_code == 202, r.text
    old = job_row(env, stale)
    assert (old["state"], old["error_code"]) == ("failed", "SYNC_INTERRUPTED")
    assert old["finished_at"] is not None
    assert job_row(env, r.json()["job_id"])["state"] == "succeeded"


def test_sync_now_keeps_a_job_inside_its_deadline(env, probes):
    cid = connector(env)
    live = sql(
        env,
        """INSERT INTO ing.sync_job(workspace_id,connector_id,trace_id,queued_at)
           VALUES (:ws,:c,'synthetic-trace',now() - interval '14 minutes') RETURNING id""",
        ws=env["ws"],
        c=cid,
    ).scalar_one()
    r = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    assert r.status_code == 409 and r.json()["error"]["code"] == "SHOPIFY_SYNC_ACTIVE"
    assert job_row(env, live)["state"] == "queued" and probes == []


def assert_envelope(response, status, code):
    assert response.status_code == status, response.text
    error = response.json()["error"]
    assert error["code"] == code and set(error) == {"code", "message", "details", "trace_id"}


def test_sync_route_hides_unknown_and_other_workspace_connections(env, probes):
    """Gap 8: an unknown connector and another workspace's connector are both 404 NOT_FOUND."""
    other_ws, other = uuid4(), uuid4()
    sql(
        env,
        "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH other',false)",
        id=other_ws,
    )
    sql(
        env,
        """INSERT INTO ing.connector(id,workspace_id,connector_code,status,api_version,config,
             credential_ref) VALUES (:id,:ws,'CON-05','connected','2026-07',CAST(:cfg AS jsonb),
             :ref)""",
        id=other,
        ws=other_ws,
        ref=f"devfile:shopify/{other}",
        cfg=json.dumps(
            {
                "shop_domain": "synth-other.myshopify.com",
                "country": "IN",
                "auth_mode": "offline_token",
            }
        ),
    )
    for cid in (uuid4(), other):
        assert_envelope(call(env, "POST", f"/connectors/shopify/{cid}/sync"), 404, "NOT_FOUND")
    jobs = sql(env, "SELECT count(*) FROM ing.sync_job WHERE connector_id=:c", c=other)
    assert jobs.scalar_one() == 0 and probes == []


def test_sync_route_is_read_only_in_a_demo_workspace(env, probes):
    """Gap 8: a demo workspace answers 403 DEMO_READ_ONLY and queues nothing."""
    cid = connector(env)
    sql(env, "UPDATE ws.workspace SET demo_mode=true WHERE id=:id", id=env["ws"])
    try:
        r = call(env, "POST", f"/connectors/shopify/{cid}/sync")
    finally:
        sql(env, "UPDATE ws.workspace SET demo_mode=false WHERE id=:id", id=env["ws"])
    assert_envelope(r, 403, "DEMO_READ_ONLY")
    jobs = sql(env, "SELECT count(*) FROM ing.sync_job WHERE connector_id=:c", c=cid)
    assert jobs.scalar_one() == 0 and probes == []
