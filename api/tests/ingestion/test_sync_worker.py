# ruff: noqa: E501
"""WP-12 Shopify sync worker (REQ-123, CON-05) against PostgreSQL 16: the 0024 queue functions,
the scheduler and the worker loop. Synthetic only (SYNTH shops, @example.test users); no network:
run_sync is replaced by a fake that records its call and marks the job succeeded."""

import asyncio
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ingestion import worker
from app.ingestion.service import shopify as svc
from app.platform.database import Database
from app.settings import Settings
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
pytestmark = [pytest.mark.db, pytest.mark.req("REQ-123")]


@pytest.fixture(scope="module")
def env():
    url = os.environ.get("RCI_TEST_DATABASE_URL")
    if not url:
        pytest.skip("RCI_TEST_DATABASE_URL not configured; needs real PostgreSQL")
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
    ws, user = uuid4(), uuid4()
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH worker',false)"),
            {"id": ws},
        )
        c.execute(
            text("""INSERT INTO ws."user"(id,email,display_name,password_hash)
                    VALUES (:id,:e,'SYNTH','not-a-login')"""),
            {"id": user, "e": f"worker-{user}@example.test"},
        )
    settings = Settings(_env_file=None, env="test", database_url=url, sync_interval_minutes=360)
    yield {"engine": engine, "ws": ws, "user": user, "settings": settings}
    engine.dispose()


def q(env, sql, **params):
    with env["engine"].begin() as c:
        return c.execute(text(sql), params)


def connector(
    env, *, status="connected", kill=False, last_success=None, last_error=None, due=False
):
    cid = uuid4()
    q(
        env,
        """INSERT INTO ing.connector(id,workspace_id,connector_code,status,kill_switch,api_version,config,
             credential_ref,last_success_at,last_error_at,sync_due)
           VALUES (:id,:ws,'CON-05',:st,:k,'2026-07',CAST(:cfg AS jsonb),:ref,:ls,:le,:due)""",
        id=cid,
        ws=env["ws"],
        st=status,
        k=kill,
        ls=last_success,
        le=last_error,
        due=due,
        ref=f"devfile:shopify/{cid}",
        cfg=json.dumps(
            {
                "shop_domain": f"synth-{cid.hex[:8]}.myshopify.com",
                "country": "IN",
                "auth_mode": "offline_token",
            }
        ),
    )
    return cid


def job(env, cid, *, state="queued", requested_by="user", queued_at=None, started_at=None):
    jid = uuid4()
    params = {} if requested_by is None else {"requested_by": str(env["user"]), "trigger": "manual"}
    q(
        env,
        """INSERT INTO ing.sync_job(id,workspace_id,connector_id,state,params,trace_id,queued_at,started_at,finished_at)
           VALUES (:id,:ws,:c,:st,CAST(:p AS jsonb),'synth-trace',COALESCE(:qa, now()),:sa,
                   CASE WHEN :st IN ('succeeded','failed') THEN now() END)""",
        id=jid,
        ws=env["ws"],
        c=cid,
        st=state,
        p=json.dumps(params),
        qa=queued_at,
        sa=started_at,
    )
    return jid


def job_row(env, jid):
    return q(env, "SELECT * FROM ing.sync_job WHERE id=:id", id=jid).mappings().one()


@pytest.fixture
def db(env):
    # The queue is global; cancel leftovers from other modules so claims are deterministic.
    q(
        env,
        "UPDATE ing.sync_job SET state='cancelled',finished_at=now() WHERE state IN ('queued','running')",
    )
    database = Database(env["settings"].database_url.get_secret_value())
    yield database
    asyncio.run(database.close())


def call(database, sql, **params):
    async def go():
        try:
            return await worker._call(database, sql, params)
        finally:
            await database.engine.dispose()

    return asyncio.run(go())


@pytest.fixture
def fake_sync(env, monkeypatch):
    calls = []

    async def fake(database, settings, workspace, user, connector_id, job_id, trace):
        calls.append((workspace, user, connector_id, job_id, trace))
        async with database.transaction(workspace) as session:
            await session.execute(
                text("UPDATE ing.sync_job SET state='succeeded',finished_at=now() WHERE id=:id"),
                {"id": job_id},
            )

    monkeypatch.setattr(svc, "run_sync", fake)
    return calls


def test_claim_takes_oldest_queued_job_once(env, db):
    older = job(env, connector(env), queued_at=datetime.now(UTC) - timedelta(minutes=5))
    newer = job(env, connector(env))

    async def two_claims():
        try:
            return await asyncio.gather(
                worker._call(db, "SELECT * FROM ing.claim_sync_job()"),
                worker._call(db, "SELECT * FROM ing.claim_sync_job()"),
            )
        finally:
            await db.engine.dispose()

    first, second = asyncio.run(two_claims())
    claimed = sorted(r["id"] for r in first + second)
    assert claimed == sorted([older, newer])  # concurrent claims never take the same job
    assert job_row(env, older)["state"] == "running" and job_row(env, older)["started_at"]
    assert call(db, "SELECT * FROM ing.claim_sync_job()") == []
    row = (first + second)[0]
    assert set(row) == {"id", "workspace_id", "connector_id", "params", "trace_id"}


def test_claim_order_is_oldest_first(env, db):
    newer = job(env, connector(env))
    older = job(env, connector(env), queued_at=datetime.now(UTC) - timedelta(hours=1))
    assert call(db, "SELECT * FROM ing.claim_sync_job()")[0]["id"] == older
    assert call(db, "SELECT * FROM ing.claim_sync_job()")[0]["id"] == newer


def test_stale_running_job_swept_to_interrupted(env, db):
    stale = job(
        env, connector(env), state="running", started_at=datetime.now(UTC) - timedelta(minutes=30)
    )
    live = job(
        env, connector(env), state="running", started_at=datetime.now(UTC) - timedelta(minutes=5)
    )
    assert call(db, "SELECT ing.fail_stale_sync_jobs(make_interval(secs => 900)) AS n")[0]["n"] == 1
    assert (job_row(env, stale)["state"], job_row(env, stale)["error_code"]) == (
        "failed",
        "SYNC_INTERRUPTED",
    )
    assert job_row(env, live)["state"] == "running"
    # Floored at 15 minutes: a zero age cannot fail live jobs.
    assert call(db, "SELECT ing.fail_stale_sync_jobs(interval '0') AS n")[0]["n"] == 0


def test_finish_keeps_a_job_already_swept_as_interrupted(env, db):
    from app.ingestion.repo import sync_jobs

    swept = job(
        env, connector(env), state="running", started_at=datetime.now(UTC) - timedelta(minutes=30)
    )
    call(db, "SELECT ing.fail_stale_sync_jobs(make_interval(secs => 900)) AS n")

    async def late_finish():
        try:
            async with db.transaction(env["ws"]) as session:
                await sync_jobs.finish(session, env["ws"], swept, "succeeded", None)
        finally:
            await db.engine.dispose()

    asyncio.run(late_finish())  # the run that outlived its deadline reports in late
    row = job_row(env, swept)
    assert (row["state"], row["error_code"]) == ("failed", "SYNC_INTERRUPTED")


def test_scheduler_picks_only_due_connectors(env, db):
    now = datetime.now(UTC)
    old = now - timedelta(hours=7)
    stale = connector(env, last_success=old)
    fresh = connector(env, last_success=now - timedelta(hours=1))
    paused = connector(env, status="paused", last_success=old)
    killed = connector(env, kill=True, last_success=old)
    active = connector(env, last_success=old)
    nobody = connector(env, last_success=old)
    forced = connector(env, last_success=now - timedelta(minutes=1), due=True)
    backoff = connector(env, last_success=old, last_error=now - timedelta(minutes=10))
    for cid in (stale, fresh, paused, killed, active, forced, backoff):
        job(env, cid, state="succeeded")
    job(env, nobody, state="succeeded", requested_by=None)
    job(env, active)  # queued
    mine = {stale, fresh, paused, killed, active, nobody, forced, backoff}
    due = call(db, "SELECT * FROM ing.due_sync_connectors(make_interval(mins => 360))")
    due = {r["connector_id"]: r["requested_by"] for r in due if r["connector_id"] in mine}
    assert due == {stale: env["user"], forced: env["user"]}

    async def tick():
        try:
            return await worker.schedule(db, env["settings"])
        finally:
            await db.engine.dispose()

    assert asyncio.run(tick()) >= 2
    queued = q(
        env,
        "SELECT connector_id, job_type, params FROM ing.sync_job WHERE state='queued' AND connector_id = ANY(:ids)",
        ids=list(mine - {active}),
    ).all()
    assert {r.connector_id for r in queued} == {stale, forced}
    assert all(
        r.job_type == "shopify.scheduled"
        and r.params == {"requested_by": str(env["user"]), "trigger": "schedule"}
        for r in queued
    )
    audits = q(
        env,
        "SELECT actor_user_id, actor_kind FROM platform.audit_log WHERE action='shopify.sync_scheduled' AND entity_id = ANY(:ids)",
        ids=[str(stale), str(forced)],
    ).all()
    assert len(audits) == 2 and all(
        a.actor_user_id is None and a.actor_kind == "system" for a in audits
    )
    # An active job now exists, so a second tick does not double-queue.
    assert not {
        r["connector_id"]
        for r in call(db, "SELECT * FROM ing.due_sync_connectors(make_interval(mins => 360))")
    } & {stale, forced}


def test_once_runs_queued_job_with_requesting_user(env, db, fake_sync):
    cid = connector(env, last_success=datetime.now(UTC))
    jid = job(env, cid, queued_at=datetime.now(UTC) - timedelta(days=1))
    asyncio.run(worker.run(env["settings"], once=True))
    assert fake_sync[0] == (env["ws"], env["user"], cid, jid, "synth-trace")
    assert job_row(env, jid)["state"] == "succeeded"


def test_job_without_requester_fails(env, db, fake_sync):
    jid = job(
        env,
        connector(env, last_success=datetime.now(UTC)),
        requested_by=None,
        queued_at=datetime.now(UTC) - timedelta(days=1),
    )
    asyncio.run(worker.run(env["settings"], once=True))
    row = job_row(env, jid)
    assert (row["state"], row["error_code"]) == ("failed", "SYNC_NO_REQUESTER") and row[
        "finished_at"
    ]
    assert not [c for c in fake_sync if c[3] == jid]


def test_main_once_and_loop_stops_on_cancel(env, db, fake_sync, monkeypatch):
    monkeypatch.setattr(worker, "get_settings", lambda: env["settings"])
    jid = job(
        env,
        connector(env, last_success=datetime.now(UTC)),
        queued_at=datetime.now(UTC) - timedelta(days=1),
    )
    worker.main(["--once"])
    assert job_row(env, jid)["state"] == "succeeded"

    async def loop_then_cancel():
        task = asyncio.create_task(worker.run(env["settings"], poll_seconds=0.01))
        await asyncio.sleep(0.5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(loop_then_cancel())


def test_functions_are_app_rw_only_and_rls_untouched(env, db):
    job(env, connector(env))
    for fn in (
        "ing.claim_sync_job()",
        "ing.fail_stale_sync_jobs(interval)",
        "ing.due_sync_connectors(interval)",
    ):
        assert q(env, "SELECT has_function_privilege('app_rw', :f, 'EXECUTE')", f=fn).scalar_one()
        acl = q(
            env, "SELECT proacl::text FROM pg_proc WHERE oid = CAST(:f AS regprocedure)", f=fn
        ).scalar_one()
        assert "{=X" not in acl and ",=X" not in acl  # no PUBLIC execute
    # app_rw without a workspace still sees no rows directly; only the definer functions span them.
    assert call(db, "SELECT count(*) AS n FROM ing.sync_job")[0]["n"] == 0
    assert call(db, "SELECT count(*) AS n FROM ing.connector")[0]["n"] == 0
    assert len(call(db, "SELECT * FROM ing.claim_sync_job()")) == 1


def test_failed_sync_retries_with_backoff_then_goes_dead(env, db, monkeypatch):
    """Spec §5.3 / §7.1 (RB-02): a provider outage requeues the job with a backoff the claim
    respects; after the last attempt the job is dead (failed + SYNC_DEAD) and alerts."""
    from app.alerts.repo import signals
    from app.errors import AppError

    settings = env["settings"].model_copy(update={"sync_runner": "worker"})
    cid = connector(env)
    jid = job(env, cid, state="running", started_at=datetime.now(UTC))

    async def known(session, workspace, user, connector_id, **kw):
        return {"id": connector_id}

    async def outage(settings, row):
        raise AppError(503, "SHOPIFY_UNAVAILABLE", "Shopify is unavailable.")

    monkeypatch.setattr(svc, "connection", known)
    monkeypatch.setattr(svc, "probe", outage)

    def run_once():
        async def go():
            try:
                await svc.run_sync(db, settings, env["ws"], env["user"], cid, jid, "synth-trace")
            finally:
                await db.engine.dispose()

        asyncio.run(go())

    run_once()
    row = job_row(env, jid)
    assert (row["state"], row["attempt"], row["error_code"]) == ("queued", 1, "SHOPIFY_UNAVAILABLE")
    wait = row["next_retry_at"] - datetime.now(UTC)
    assert timedelta(seconds=20) <= wait <= timedelta(seconds=40)  # 30 s +- 20 %
    assert call(db, "SELECT * FROM ing.claim_sync_job()") == []  # not before its retry time
    q(
        env,
        "UPDATE ing.sync_job SET next_retry_at = now() - interval '1 second' WHERE id=:id",
        id=jid,
    )
    assert [r["id"] for r in call(db, "SELECT * FROM ing.claim_sync_job()")] == [jid]

    q(env, "UPDATE ing.sync_job SET attempt = 7 WHERE id=:id", id=jid)
    run_once()
    row = job_row(env, jid)
    assert (row["state"], row["attempt"], row["error_code"]) == ("failed", 8, "SYNC_DEAD")
    assert row["params"]["last_error"] == "SHOPIFY_UNAVAILABLE" and row["next_retry_at"] is None
    with env["engine"].connect() as c:
        dead = {r[0]: r[2] for r in signals.dead_syncs(c, env["ws"])}
    assert dead[cid] == "SHOPIFY_UNAVAILABLE"


def test_errors_a_person_must_fix_fail_without_retry(env, db, monkeypatch):
    from app.errors import AppError

    settings = env["settings"].model_copy(update={"sync_runner": "worker"})
    cid = connector(env)
    jid = job(env, cid, state="running", started_at=datetime.now(UTC))

    async def known(session, workspace, user, connector_id, **kw):
        return {"id": connector_id}

    async def revoked(settings, row):
        raise AppError(401, "CONNECTOR_REVOKED", "Access was revoked.")

    monkeypatch.setattr(svc, "connection", known)
    monkeypatch.setattr(svc, "probe", revoked)

    async def go():
        try:
            await svc.run_sync(db, settings, env["ws"], env["user"], cid, jid, "synth-trace")
        finally:
            await db.engine.dispose()

    asyncio.run(go())
    row = job_row(env, jid)
    assert (row["state"], row["attempt"], row["error_code"]) == ("failed", 0, "CONNECTOR_REVOKED")
