"""Warehouses, location mapping and scheduled stock feeds (WP-15; REQ-056, REQ-062, CALC-092).
Synthetic data only; the feed fetch is replaced (no network)."""

import asyncio
import os
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.errors import AppError
from app.inventory.domain.stock_feed import parse
from app.inventory.service import stock_feeds
from app.inventory.service.demo import seed_inventory
from app.ledger.service.demo_seed import seed_demo
from app.main import create_app
from app.platform import feed_fetch
from app.platform.database import Database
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


@pytest.mark.req("REQ-056")
def test_parse_headers_rows_and_problems():
    rows, problems = parse(
        "\ufeffSKU, Location ,On Hand,As Of\nA,UK,5,2026-12-01\nA,UK,5,2026-12-01\n"
        "B,UK,-1,\nC,,2,\nD,UK,3,12/01/2026\n\nE,UK,0,\n",
        date(2026, 12, 16),
    )
    assert [(r["row"], r["sku"], r["qty"], r["day"]) for r in rows] == [
        (2, "A", 5, date(2026, 12, 1)),
        (8, "E", 0, date(2026, 12, 16)),
    ]
    assert [(p["row"], p["field"]) for p in problems] == [
        (3, "sku"),
        (4, "on_hand"),
        (5, "location"),
        (6, "as_of"),
    ]
    assert parse("sku,qty\nA,1\n", date(2026, 1, 1))[1][0]["field"] == "location,on_hand"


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
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH stock feeds',false)"
            ),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"inv-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
        )
        conn.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for function in ("costing.read", "costing.write", "profit.read", "inventory.write"):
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
            json={"email": f"inv-{user}@example.test", "password": PASSWORD, "method": "totp"},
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
            "engine": engine,
            "user": user,
        }
    engine.dispose()


def call(env, method, path, **kwargs):
    return env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kwargs)


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def sql(env, query, **params):
    with env["engine"].begin() as conn:
        result = conn.execute(text(query), {"ws": env["workspace"], **params})
        return result.all() if result.returns_rows else []


def serve(monkeypatch, content):
    monkeypatch.setattr(feed_fetch, "fetch", lambda url: content)


def snapshot(env, code, sku, day):
    return sql(
        env,
        """SELECT x.available, x.source FROM inv.stock_snapshot x
           JOIN inv.warehouse w ON w.id = x.warehouse_id
           JOIN cost.product_variant v ON v.id = x.variant_id
           WHERE x.workspace_id = :ws AND w.code = :c AND v.variant_sku = :s AND x.day = :d""",
        c=code,
        s=sku,
        d=day,
    )


@pytest.mark.req("REQ-056")
def test_warehouses_mapping_revisions_permission_and_demo(env):
    wh = ok(
        call(
            env,
            "POST",
            "/inventory/warehouses",
            json={"code": "WH-SYNTH-3PL", "name": "SYNTH 3PL", "kind": "3pl"},
        ),
        201,
    )
    assert wh["stock_source"] is None and wh["revision"] == 1
    dup = call(
        env,
        "POST",
        "/inventory/warehouses",
        json={"code": "WH-SYNTH-3PL", "name": "x", "kind": "3pl"},
    )
    assert dup.status_code == 409 and dup.json()["error"]["code"] == "WAREHOUSE_CODE_TAKEN"
    bad = call(
        env, "POST", "/inventory/warehouses", json={"code": "bad code", "name": "x", "kind": "own"}
    )
    assert bad.status_code == 400 and set(bad.json()["error"]) == {
        "code",
        "message",
        "details",
        "trace_id",
    }
    renamed = ok(
        call(
            env,
            "PATCH",
            f"/inventory/warehouses/{wh['id']}",
            json={"revision": 1, "name": "SYNTH 3PL UK"},
        )
    )
    assert renamed["revision"] == 2
    stale = call(
        env, "PATCH", f"/inventory/warehouses/{wh['id']}", json={"revision": 1, "name": "y"}
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"

    mapped = ok(
        call(
            env,
            "PUT",
            "/inventory/locations",
            json={"source": "3pl_file", "location": "SYNTH Shelf", "warehouse_id": wh["id"]},
        )
    )
    assert mapped["revision"] == 1
    again = call(
        env,
        "PUT",
        "/inventory/locations",
        json={"source": "3pl_file", "location": "SYNTH Shelf", "warehouse_id": None},
    )
    assert again.status_code == 409  # existing mapping needs its revision
    not_stock = ok(
        call(
            env,
            "PUT",
            "/inventory/locations",
            json={
                "source": "3pl_file",
                "location": "SYNTH Shelf",
                "warehouse_id": None,
                "revision": 1,
            },
        )
    )
    assert not_stock["warehouse_id"] is None and not_stock["revision"] == 2
    foreign = call(
        env,
        "PUT",
        "/inventory/locations",
        json={"source": "3pl_file", "location": "SYNTH Other", "warehouse_id": str(uuid4())},
    )
    assert foreign.status_code == 422
    listed = ok(call(env, "GET", "/inventory/locations"))
    assert any(
        w["code"] == "WH-SYNTH-3PL" and w["counts_from"] == "shopify" for w in listed["warehouses"]
    )
    assert {
        "source": "3pl_file",
        "location": "SYNTH Shelf",
        "mapped": True,
        "warehouse_id": None,
        "revision": 2,
    } in listed["locations"]
    audit = sql(
        env,
        """SELECT count(*) FROM platform.audit_log WHERE workspace_id = :ws
             AND action IN ('inventory.warehouse_created','inventory.location_mapped')""",
    )
    assert audit[0][0] >= 3

    sql(env, "UPDATE ws.workspace SET demo_mode = true WHERE id = :ws")
    try:
        demo = call(
            env,
            "POST",
            "/inventory/warehouses",
            json={"code": "WH-DEMO", "name": "x", "kind": "other"},
        )
        assert demo.status_code == 403 and demo.json()["error"]["code"] == "DEMO_READ_ONLY"
    finally:
        sql(env, "UPDATE ws.workspace SET demo_mode = false WHERE id = :ws")
    sql(
        env,
        "UPDATE ws.permission_scope SET function_code = 'inventory.off' "
        "WHERE workspace_id = :ws AND function_code = 'inventory.write'",
    )
    try:
        assert (
            call(
                env,
                "POST",
                "/inventory/stock-feeds",
                json={"name": "x", "url": "https://feeds.example.test/a.csv"},
            ).status_code
            == 404
        )
    finally:
        sql(
            env,
            "UPDATE ws.permission_scope SET function_code = 'inventory.write' "
            "WHERE workspace_id = :ws AND function_code = 'inventory.off'",
        )
    headers = {k: v for k, v in env["headers"].items() if k != "X-CSRF-Token"}
    no_csrf = env["client"].post(
        "/api/v1/inventory/warehouses",
        headers=headers,
        json={"code": "WH-NOCSRF", "name": "x", "kind": "other"},
    )
    assert no_csrf.status_code == 403


@pytest.mark.req("REQ-056")
@pytest.mark.req("REQ-062")
def test_feed_validate_all_or_nothing_double_count_and_schedule(env, monkeypatch):
    monkeypatch.setattr(feed_fetch, "check_url", lambda url: url)
    wh = ok(
        call(
            env,
            "POST",
            "/inventory/warehouses",
            json={"code": "WH-SYNTH-SHEET", "name": "SYNTH sheet store", "kind": "3pl"},
        ),
        201,
    )
    feed = ok(
        call(
            env,
            "POST",
            "/inventory/stock-feeds",
            json={"name": "SYNTH sheet", "url": "https://feeds.example.test/stock.csv"},
        ),
        201,
    )
    assert feed["interval_minutes"] == 360 and feed["active"]

    serve(monkeypatch, "sku,location,on_hand,as_of\nSKU-GF-22L,SYNTH Bay,7,2026-12-01\n")
    dry = ok(call(env, "POST", f"/inventory/stock-feeds/{feed['id']}/validate"))
    assert dry["status"] == "INVALID_ROWS" and dry["problems"][0]["field"] == "location"
    names = {
        (x["source"], x["location"])
        for x in ok(call(env, "GET", "/inventory/locations"))["locations"]
    }
    assert ("3pl_file", "SYNTH Bay") in names  # seen feed locations show up for mapping
    ok(
        call(
            env,
            "PUT",
            "/inventory/locations",
            json={"source": "3pl_file", "location": "SYNTH Bay", "warehouse_id": wh["id"]},
        )
    )
    ok(
        call(
            env,
            "PUT",
            "/inventory/locations",
            json={"source": "3pl_file", "location": "SYNTH Bin", "warehouse_id": wh["id"]},
        )
    )

    serve(
        monkeypatch,
        "SKU,Location,On Hand,As Of\nSKU-GF-22L,SYNTH Bay,7,2026-12-01\n"
        "SKU-NOPE,SYNTH Bay,1,2026-12-01\nSKU-GF-17L,SYNTH Bay,2.5,2026-12-01\n",
    )
    bad = ok(call(env, "POST", f"/inventory/stock-feeds/{feed['id']}/run"))
    assert bad["status"] == "INVALID_ROWS" and bad["snapshots"] == 0
    assert [(p["row"], p["field"]) for p in bad["problems"]] == [(3, "sku"), (4, "on_hand")]
    assert snapshot(env, "WH-SYNTH-SHEET", "SKU-GF-22L", date(2026, 12, 1)) == []  # nothing written

    serve(
        monkeypatch,
        "sku,location,on_hand,as_of\nSKU-GF-22L,SYNTH Bay,7,2026-12-01\n"
        "SKU-GF-22L,SYNTH Bin,5,2026-12-01\nSKU-GF-17L,SYNTH Shelf,9,2026-12-01\n",
    )
    good = ok(call(env, "POST", f"/inventory/stock-feeds/{feed['id']}/run"))
    assert good["status"] == "ok" and good["snapshots"] == 1 and good["skipped"]["not_stock"] == 1
    assert snapshot(env, "WH-SYNTH-SHEET", "SKU-GF-22L", date(2026, 12, 1)) == [(12, "feed")]
    listed = ok(call(env, "GET", "/inventory/stock-feeds"))["items"][0]
    assert listed["last_status"] == "ok" and listed["last_run"]["snapshots"] == 1
    owner = next(
        w for w in ok(call(env, "GET", "/inventory/locations"))["warehouses"] if w["id"] == wh["id"]
    )
    assert owner["counts_from"] == "feed"  # automatic: a feed covers it, Shopify is skipped

    pinned = ok(
        call(
            env,
            "PATCH",
            f"/inventory/warehouses/{wh['id']}",
            json={"revision": owner["revision"], "stock_source": "shopify"},
        )
    )
    assert pinned["stock_source"] == "shopify"
    skipped = ok(call(env, "POST", f"/inventory/stock-feeds/{feed['id']}/run"))
    assert skipped["snapshots"] == 0 and skipped["skipped"]["shopify_counts"] == 2
    ok(
        call(
            env,
            "PATCH",
            f"/inventory/warehouses/{wh['id']}",
            json={"revision": pinned["revision"], "stock_source": None},
        )
    )

    def refuse(url):
        raise AppError(422, "FEED_URL_BLOCKED", "The feed must be on the public internet.")

    monkeypatch.setattr(feed_fetch, "fetch", refuse)
    blocked = ok(call(env, "POST", f"/inventory/stock-feeds/{feed['id']}/run"))
    assert blocked["status"] == "FEED_URL_BLOCKED" and blocked["rows"] is None

    paused = ok(
        call(
            env,
            "PATCH",
            f"/inventory/stock-feeds/{feed['id']}",
            json={"revision": feed["revision"], "active": False},
        )
    )
    assert call(env, "POST", f"/inventory/stock-feeds/{feed['id']}/run").status_code == 409
    ok(
        call(
            env,
            "PATCH",
            f"/inventory/stock-feeds/{feed['id']}",
            json={"revision": paused["revision"], "active": True, "interval_minutes": 15},
        )
    )

    # Scheduler: the feed is due once its interval passed; it runs as its creator.
    serve(monkeypatch, "sku,location,on_hand\nSKU-GF-22L,SYNTH Bay,4\n")
    sql(
        env,
        "UPDATE inv.stock_feed SET last_run_at = now() - interval '16 minutes' WHERE id = :f",
        f=feed["id"],
    )
    database = Database(os.environ["RCI_TEST_DATABASE_URL"])

    async def tick():
        try:
            return await stock_feeds.run_due(database)
        finally:
            await database.close()

    assert asyncio.run(tick()) >= 1
    runs = sql(
        env,
        "SELECT trigger, status FROM inv.stock_feed_run WHERE feed_id = :f "
        "ORDER BY created_at DESC",
        f=feed["id"],
    )
    assert runs[0] == ("schedule", "ok")
    assert (
        sql(env, "SELECT last_status FROM inv.stock_feed WHERE id = :f", f=feed["id"])[0][0] == "ok"
    )


@pytest.mark.req("REQ-056")
def test_feed_url_must_be_public_https(env, monkeypatch):
    for url in ("http://feeds.example.test/a.csv", "https://user:pw@feeds.example.test/a.csv"):
        r = call(env, "POST", "/inventory/stock-feeds", json={"name": "x", "url": url})
        assert r.status_code in (400, 422)
    monkeypatch.setattr(
        feed_fetch.socket, "getaddrinfo", lambda *a, **k: [(0, 0, 0, "", ("10.0.0.5", 443))]
    )
    r = call(
        env,
        "POST",
        "/inventory/stock-feeds",
        json={"name": "x", "url": "https://intranet.example.test/a.csv"},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "FEED_URL_BLOCKED"
    with pytest.raises(AppError) as hop:
        feed_fetch._CheckedRedirect().redirect_request(
            None, None, 307, "", {}, "https://intranet.example.test/b.csv"
        )
    assert hop.value.code == "FEED_URL_BLOCKED"  # a redirect hop is checked like the first URL
