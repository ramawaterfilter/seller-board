"""Merge a duplicate product into the real product (WP-09; owner request 2026-12-17; REQ-024,
REQ-085 / CALC-087 one COGS master shared across identifiers; REQ-174 closed months frozen).

A SKU-less Shopify subscription variant (keyed by its synthetic gid) sells at 0 inside UK orders
in July and October and has no cost batch. UK July is closed first; the merge into SKU-CARBON-4
then starts on 2026-08-01, so October counts under the target with its COGS while closed July
keeps the duplicate (summary and close hash unchanged). Tests run in file order and share one
workspace."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from app.ledger.domain.facts import Order, OrderLine
from app.ledger.repo import demo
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
LONDON = ZoneInfo("Europe/London")
DUP = "gid://shopify/ProductVariant/SYNTH0001"
FUNCTIONS = {
    "writer": ("costing.read", "costing.write", "profit.read", "finance.period.close"),
    "reader": ("costing.read", "profit.read"),
}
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
    workspace, other = uuid4(), uuid4()
    users = {name: uuid4() for name in FUNCTIONS}
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:a,'SYNTH merge',false),"
                "(:b,'SYNTH merge demo',true)"
            ),
            {"a": workspace, "b": other},
        )
        for name, uid in users.items():
            conn.execute(
                text(
                    'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                    "VALUES (:id,:e,'SYNTH',:h)"
                ),
                {"id": uid, "e": f"{name}-{uid}@example.test", "h": PASSWORDS.hash(PASSWORD)},
            )
            conn.execute(
                text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
                {"u": uid, "s": secrets.encrypt(SECRET)},
            )
            grants = [(workspace, f) for f in FUNCTIONS[name]]
            grants += [(other, "costing.write")] if name == "writer" else []
            for ws, function in grants:
                role = uuid4()
                conn.execute(
                    text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,:n)"),
                    {"id": role, "ws": ws, "n": f"r-{role}"},
                )
                conn.execute(
                    text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,
                    function_code,product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"""),
                    {"ws": ws, "u": uid, "r": role, "f": function},
                )
        seed_demo(conn, workspace, date(2026, 10, 20), days=120)
        row = conn.execute(
            text("""SELECT s.id, s.channel, s.legal_entity_id, c.id AS connector FROM ws.store s
                    JOIN ing.connector c ON c.store_id = s.id
                    WHERE s.workspace_id = :ws AND s.market = 'UK' AND s.channel = 'shopify'"""),
            {"ws": workspace},
        ).one()
        uk = StoreRef(row.id, workspace, row.channel, row.legal_entity_id, row.connector)
        dup_product, dup, foreign_product, foreign = uuid4(), uuid4(), uuid4(), uuid4()
        demo.insert_product(
            conn,
            {
                "id": dup_product,
                "ws": workspace,
                "sku": DUP,
                "title": "SYNTH Cartridges-Subscription plan",
                "tags": [],
            },
        )
        demo.insert_variant(conn, {"id": dup, "ws": workspace, "product": dup_product, "sku": DUP})
        demo.insert_sku_map(conn, {"ws": workspace, "store": uk.id, "variant": dup, "sku": DUP})
        demo.insert_product(
            conn,
            {
                "id": foreign_product,
                "ws": other,
                "sku": "SKU-X",
                "title": "SYNTH other",
                "tags": [],
            },
        )
        demo.insert_variant(
            conn, {"id": foreign, "ws": other, "product": foreign_product, "sku": "SKU-X"}
        )
        orders = [
            Order(
                f"SYNTH-SUB-{month}",
                "fulfilled",
                datetime(2026, month, 15 if month == 7 else 10, 11, tzinfo=LONDON),
                "GBP",
                (OrderLine("L1", DUP, 2, Decimal("0.00")),),
                Decimal("0.00"),
            )
            for month in (7, 10)
        ]
        assert ingest(conn, uk, orders).raw_written == 2
        variants = dict(
            conn.execute(
                text("SELECT variant_sku, id FROM cost.product_variant WHERE workspace_id = :ws"),
                {"ws": workspace},
            ).all()
        )
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{workspace}", 50002)) as client:
        yield {
            "client": client,
            "engine": engine,
            "workspace": workspace,
            "other": other,
            "users": users,
            "uk": str(uk.id),
            "dup": str(dup),
            "carbon": str(variants["SKU-CARBON-4"]),
            "gf": str(variants["SKU-GF-17L"]),
            "foreign": str(foreign),
            "sessions": {},
            "state": {},
        }
    engine.dispose()


def call(env, name, method, path, workspace=None, **kwargs):
    client = env["client"]
    client.cookies.clear()
    if name not in env["sessions"]:  # sign in once per user (TOTP is single-use)
        user = env["users"][name]
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": f"{name}-{user}@example.test", "password": PASSWORD, "method": "totp"},
        )
        verified = client.post(
            "/api/v1/auth/mfa/verify",
            json={
                "challenge_id": challenge.json()["challenge_id"],
                "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
            },
        )
        assert verified.status_code == 200, verified.text
        env["sessions"][name] = (dict(client.cookies), verified.json()["csrf_token"])
    cookies, csrf = env["sessions"][name]
    client.cookies.update(cookies)
    headers = {"X-Workspace-Id": str(workspace or env["workspace"]), "X-CSRF-Token": csrf}
    return client.request(method, f"/api/v1{path}", headers=headers, **kwargs)


def window(env, start, end):
    return {"period": "custom", "from": start, "to": end, "currency": "GBP", "store": env["uk"]}


OCTOBER = ("2026-10-01", "2026-10-20")
JULY = ("2026-07-01", "2026-07-31")


def summary(env, span):
    body = call(env, "writer", "GET", "/profit/summary", params=window(env, *span))
    assert body.status_code == 200, body.text
    return body.json()["metrics"]


def product_rows(env, span) -> dict:
    body = call(env, "writer", "GET", "/profit/products", params=window(env, *span))
    assert body.status_code == 200, body.text
    return {r["sku"]: r for r in body.json()["items"]}


def missing_cogs(env, span) -> int:
    body = call(env, "writer", "GET", "/data-quality", params=window(env, *span))
    assert body.status_code == 200, body.text
    return next((c["count"] for c in body.json()["checks"] if c["code"] == "COGS_MISSING"), 0)


def catalogue(env) -> dict:
    return {i["variant_id"]: i for i in call(env, "writer", "GET", "/products").json()["items"]}


def merge(env, source, target, who="writer", workspace=None):
    path = f"/products/variants/{source}/merge"
    return call(env, who, "POST", path, workspace, json={"to_variant_id": target})


def unmerge(env, source, revision):
    path = f"/products/variants/{source}/merge"
    return call(env, "writer", "DELETE", path, params={"revision": revision})


def close(env, key) -> dict:
    made = call(env, "writer", "POST", "/periods", json={"period_key": key, "store_id": env["uk"]})
    assert made.status_code in (200, 201), made.text
    closed = call(
        env, "writer", "POST", f"/periods/{made.json()['id']}/close", json={"revision": 1}
    )
    assert closed.status_code == 200, closed.text
    return closed.json()


def units(row) -> Decimal:
    return Decimal(row["metrics"]["units"])


@pytest.mark.req("REQ-085")
def test_merge_counts_the_duplicate_under_the_target_with_its_cogs(env):
    before = summary(env, OCTOBER)
    rows = product_rows(env, OCTOBER)
    assert "COGS_MISSING" in before["flags"] and before["net_profit"] is None
    assert rows[DUP]["metrics"]["cogs"] is None and missing_cogs(env, OCTOBER) == 1
    july_quality = missing_cogs(env, JULY)  # the duplicate and the late-costed candle
    july = close(env, "2026-07")  # UK July closed before the merge
    env["state"].update(july=july, july_totals=summary(env, JULY))

    merged = merge(env, env["dup"], env["carbon"])
    assert merged.status_code == 201, merged.text
    body = merged.json()
    assert body["effective_from"] == "2026-08-01" and body["revision"] == 1
    env["state"]["merge"] = body

    after = summary(env, OCTOBER)
    rows_after = product_rows(env, OCTOBER)
    assert DUP not in rows_after  # one row: the target, with the duplicate's units added
    assert units(rows_after["SKU-CARBON-4"]) == units(rows["SKU-CARBON-4"]) + 2
    carbon_cogs = Decimal(rows["SKU-CARBON-4"]["metrics"]["cogs"]["amount"])
    assert abs(Decimal(rows_after["SKU-CARBON-4"]["metrics"]["cogs"]["amount"])) > abs(carbon_cogs)
    assert "COGS_MISSING" not in after["flags"] and after["net_profit"] is not None
    assert after["sales"] == before["sales"]
    assert missing_cogs(env, OCTOBER) == 0
    assert missing_cogs(env, JULY) == july_quality - 1  # merged duplicate is not reported

    items = catalogue(env)
    dup, carbon = items[env["dup"]], items[env["carbon"]]
    assert dup["merged_into"]["sku"] == "SKU-CARBON-4" and dup["merged_into"]["revision"] == 1
    assert dup["units_sold"] == 2  # closed July keeps its own variant
    assert carbon["merged_from"] == 1 and carbon["merged_into"] is None


@pytest.mark.req("REQ-174")
def test_closed_month_keeps_the_duplicate_and_its_close_hash(env):
    state = env["state"]
    assert summary(env, JULY) == state["july_totals"]
    assert DUP in product_rows(env, JULY)
    drift = call(env, "writer", "GET", f"/periods/{state['july']['id']}/drift").json()
    assert drift["drift"] is False


@pytest.mark.req("REQ-024")
def test_merge_validation_and_permissions(env):
    def invalid(response):
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "MERGE_INVALID"

    invalid(merge(env, env["gf"], env["gf"]))  # into itself
    invalid(merge(env, env["dup"], env["gf"]))  # already merged
    invalid(merge(env, env["gf"], env["dup"]))  # target is itself merged (chain)
    invalid(merge(env, env["carbon"], env["gf"]))  # a target cannot be merged (chain)
    assert merge(env, env["gf"], env["foreign"]).status_code == 404  # other workspace
    assert merge(env, env["gf"], str(uuid4())).status_code == 404
    assert merge(env, env["gf"], env["carbon"], who="reader").status_code == 404
    demo = merge(env, env["gf"], env["carbon"], workspace=env["other"])
    assert demo.status_code == 403 and demo.json()["error"]["code"] == "DEMO_READ_ONLY"
    assert unmerge(env, env["gf"], 1).status_code == 404  # not merged


@pytest.mark.req("REQ-085")
def test_unmerge_restores_and_is_refused_after_a_later_close(env):
    first = env["state"]["merge"]
    stale = unmerge(env, env["dup"], 7)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    assert unmerge(env, env["dup"], 1).status_code == 204
    assert DUP in product_rows(env, OCTOBER)
    assert "COGS_MISSING" in summary(env, OCTOBER)["flags"]
    assert catalogue(env)[env["dup"]]["merged_into"] is None

    again = merge(env, env["dup"], env["carbon"])  # re-merge: a new row
    assert again.status_code == 201 and again.json()["id"] != first["id"]
    close(env, "2026-08")  # a month on or after effective_from closes for the store
    refused = unmerge(env, env["dup"], again.json()["revision"])
    assert refused.status_code == 422, refused.text
    error = refused.json()["error"]
    assert error["code"] == "PERIOD_CLOSED" and error["details"]["closed_period"] == "2026-08"
    with env["engine"].connect() as conn:
        actions = conn.execute(
            text("SELECT action FROM platform.audit_log WHERE workspace_id = :ws"),
            {"ws": env["workspace"]},
        ).scalars()
        actions = list(actions)
    assert actions.count("product.merged") == 2 and actions.count("product.unmerged") == 1
