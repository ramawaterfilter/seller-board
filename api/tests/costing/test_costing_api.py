"""Products & COGS batches and fee-code classification (WP-09 / WP-07; REQ-021, REQ-030)."""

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
    workspace, demo = uuid4(), uuid4()
    users = {"writer": uuid4(), "reader": uuid4()}
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:a,'SYNTH costing',false),"
                "(:b,'SYNTH costing demo',true)"
            ),
            {"a": workspace, "b": demo},
        )
        for name, user in users.items():
            conn.execute(
                text(
                    'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                    "VALUES (:id,:email,'SYNTH',:hash)"
                ),
                {
                    "id": user,
                    "email": f"{name}-{user}@example.test",
                    "hash": PASSWORDS.hash(PASSWORD),
                },
            )
            conn.execute(
                text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
                {"u": user, "s": secrets.encrypt(SECRET)},
            )
        grants = [
            (workspace, "writer", f) for f in ("costing.read", "costing.write", "profit.read")
        ]
        grants += [(workspace, "reader", "costing.read"), (demo, "writer", "costing.write")]
        for ws, name, function in grants:
            role = uuid4()
            conn.execute(
                text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,:n)"),
                {"id": role, "ws": ws, "n": f"r-{role}"},
            )
            conn.execute(
                text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"""),
                {"ws": ws, "u": users[name], "r": role, "f": function},
            )
        seed_demo(conn, workspace, date(2026, 10, 20), days=120)
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{workspace}", 50000)) as client:
        yield {
            "client": client,
            "workspace": workspace,
            "demo": demo,
            "users": users,
            "engine": engine,
            "sessions": {},
        }
    engine.dispose()


def session(env, name):
    """Sign in once per user (TOTP is single-use); returns the CSRF token."""
    client = env["client"]
    client.cookies.clear()
    if name in env["sessions"]:
        cookies, csrf = env["sessions"][name]
        client.cookies.update(cookies)
        return csrf
    user = env["users"][name]
    challenge = client.post(
        "/api/v1/auth/login",
        json={"email": f"{name}-{user}@example.test", "password": PASSWORD, "method": "totp"},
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
    env["sessions"][name] = (dict(client.cookies), verified.json()["csrf_token"])
    return verified.json()["csrf_token"]


def call(env, name, method, path, workspace=None, **kwargs):
    csrf = session(env, name)
    headers = {"X-Workspace-Id": str(workspace or env["workspace"]), "X-CSRF-Token": csrf}
    return env["client"].request(method, f"/api/v1{path}", headers=headers, **kwargs)


def candle(env):
    items = call(env, "writer", "GET", "/products").json()["items"]
    return next(i for i in items if i["sku"] == "SKU-CANDLE-2"), items


def july(env):
    return call(
        env,
        "writer",
        "GET",
        "/profit/summary",
        params={"period": "custom", "from": "2026-07-01", "to": "2026-07-10", "currency": "INR"},
    ).json()["metrics"]


@pytest.mark.req("REQ-021")
def test_products_show_cogs_coverage(env):
    item, items = candle(env)
    assert len(items) == 4
    assert item["cogs_status"] == "partial" and item["units_without_cogs"] > 0
    assert item["current_unit_cost"]["currency"] == "INR"
    assert {i["cogs_status"] for i in items if i["sku"] != "SKU-CANDLE-2"} == {"present"}


@pytest.mark.req("REQ-021")
def test_adding_an_earlier_batch_completes_cogs_and_profit(env):
    before = july(env)
    assert before["cogs"] is None and "COGS_MISSING" in before["flags"]
    item, _ = candle(env)
    created = call(
        env,
        "writer",
        "POST",
        f"/variants/{item['variant_id']}/cost-batches",
        json={
            "receipt_date": "2026-06-01",
            "unit_cost": "540.5",
            "currency": "INR",
            "comment": "SYNTH backfilled cost",
        },
    )
    assert created.status_code == 201, created.text
    assert created.json()["unit_cost"] == {"amount": "540.5000", "currency": "INR"}
    after_item, _ = candle(env)
    assert after_item["cogs_status"] == "present" and after_item["units_without_cogs"] == 0
    after = july(env)
    assert after["cogs"] is not None and after["status"] == "fresh"
    assert after["sales"] == before["sales"]  # sales unchanged; only costs filled in


def test_batch_edit_uses_revisions_and_unique_dates(env):
    item, _ = candle(env)
    batches = call(env, "writer", "GET", f"/variants/{item['variant_id']}/cost-batches").json()[
        "items"
    ]
    batch = batches[0]
    stale = call(
        env,
        "writer",
        "PATCH",
        f"/cost-batches/{batch['id']}",
        json={"revision": batch["revision"] + 5, "unit_cost": "1"},
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    ok = call(
        env,
        "writer",
        "PATCH",
        f"/cost-batches/{batch['id']}",
        json={"revision": batch["revision"], "unit_cost": "561.25", "comment": "SYNTH revised"},
    )
    assert ok.status_code == 200 and ok.json()["revision"] == batch["revision"] + 1
    clash = call(
        env,
        "writer",
        "POST",
        f"/variants/{item['variant_id']}/cost-batches",
        json={"receipt_date": str(batch["receipt_date"]), "unit_cost": "1", "currency": "INR"},
    )
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "BATCH_EXISTS"


def test_delete_is_soft_and_everything_is_audited(env):
    item, _ = candle(env)
    created = call(
        env,
        "writer",
        "POST",
        f"/variants/{item['variant_id']}/cost-batches",
        json={"receipt_date": "2025-01-01", "unit_cost": "1.0000", "currency": "INR"},
    ).json()
    gone = call(
        env,
        "writer",
        "DELETE",
        f"/cost-batches/{created['id']}",
        params={"revision": created["revision"]},
    )
    assert gone.status_code == 204
    listed = call(env, "writer", "GET", f"/variants/{item['variant_id']}/cost-batches").json()[
        "items"
    ]
    assert created["id"] not in {b["id"] for b in listed}
    with env["engine"].connect() as conn:
        assert conn.execute(
            text("SELECT deleted_at IS NOT NULL FROM cost.cost_batch WHERE id=:id"),
            {"id": created["id"]},
        ).scalar_one()
        actions = set(
            conn.execute(
                text("SELECT DISTINCT action FROM platform.audit_log WHERE workspace_id=:ws"),
                {"ws": env["workspace"]},
            ).scalars()
        )
    assert {"cost_batch.created", "cost_batch.updated", "cost_batch.deleted"} <= actions


@pytest.mark.parametrize("cost", ["12.34567", "-1", "abc", 12.5])
def test_invalid_amounts_are_rejected(env, cost):
    item, _ = candle(env)
    bad = call(
        env,
        "writer",
        "POST",
        f"/variants/{item['variant_id']}/cost-batches",
        json={"receipt_date": "2026-01-01", "unit_cost": cost, "currency": "INR"},
    )
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "VALIDATION_ERROR"


def test_reader_demo_and_missing_csrf_cannot_write(env):
    item, _ = candle(env)
    body = {"receipt_date": "2026-02-01", "unit_cost": "1", "currency": "INR"}
    path = f"/variants/{item['variant_id']}/cost-batches"
    assert call(env, "reader", "POST", path, json=body).status_code == 404
    demo = call(env, "writer", "POST", path, workspace=env["demo"], json=body)
    assert demo.status_code == 403 and demo.json()["error"]["code"] == "DEMO_READ_ONLY"
    session(env, "writer")
    no_csrf = env["client"].post(
        f"/api/v1{path}", json=body, headers={"X-Workspace-Id": str(env["workspace"])}
    )
    assert no_csrf.status_code == 403 and no_csrf.json()["error"]["code"] == "CSRF_REJECTED"


@pytest.mark.req("REQ-030")
def test_reclassifying_a_fee_moves_the_line_but_never_the_total(env):
    window = {"period": "custom", "from": "2026-10-01", "to": "2026-10-20", "currency": "INR"}
    before = call(env, "writer", "GET", "/profit/summary", params=window).json()["metrics"]
    rows = call(env, "writer", "GET", "/fee-taxonomy").json()["items"]
    unknown = next(r for r in rows if r["fee_code"] == "PlatformAdjustmentFee")
    assert unknown["pnl_line"] == "unclassified" and unknown["events"] > 0 and unknown["totals"]
    invalid = call(
        env,
        "writer",
        "PATCH",
        f"/fee-taxonomy/{unknown['id']}",
        json={"revision": unknown["revision"], "pnl_line": "magic"},
    )
    assert invalid.status_code == 422
    stale = call(
        env,
        "writer",
        "PATCH",
        f"/fee-taxonomy/{unknown['id']}",
        json={"revision": unknown["revision"] + 1, "pnl_line": "other"},
    )
    assert stale.status_code == 409
    ok = call(
        env,
        "writer",
        "PATCH",
        f"/fee-taxonomy/{unknown['id']}",
        json={"revision": unknown["revision"], "pnl_line": "other"},
    )
    assert ok.status_code == 200 and ok.json()["pnl_line"] == "other"
    after = call(env, "writer", "GET", "/profit/summary", params=window).json()["metrics"]
    assert "UNCLASSIFIED_FEE" in before["flags"] and "UNCLASSIFIED_FEE" not in after["flags"]
    assert Decimal(after["net_profit"]["amount"]) == Decimal(before["net_profit"]["amount"])


@pytest.mark.req("REQ-021")
def test_hiding_a_product_is_audited_revisioned_and_leaves_totals_alone(env):
    """SCR-020 Hide / Show hidden: a display filter with revision and audit; profit unchanged."""
    item, _ = candle(env)
    path, totals = f"/products/{item['product_id']}", july(env)
    stale = call(
        env,
        "writer",
        "PATCH",
        path,
        json={"revision": item["product_revision"] + 5, "hidden": True},
    )
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    hidden = call(
        env, "writer", "PATCH", path, json={"revision": item["product_revision"], "hidden": True}
    )
    assert hidden.status_code == 200, hidden.text
    assert (
        hidden.json()["hidden"] is True
        and hidden.json()["revision"] == item["product_revision"] + 1
    )
    again, _ = candle(env)
    assert again["hidden"] is True and again["product_revision"] == item["product_revision"] + 1
    assert july(env) == totals  # display filter only: every total is unchanged
    with env["engine"].connect() as conn:
        actions = (
            conn.execute(
                text(
                    "SELECT action FROM platform.audit_log"
                    " WHERE workspace_id = :ws AND entity_id = :id"
                ),
                {"ws": env["workspace"], "id": str(item["product_id"])},
            )
            .scalars()
            .all()
        )
    assert "product.hidden" in actions
    shown = call(
        env, "writer", "PATCH", path, json={"revision": again["product_revision"], "hidden": False}
    )
    assert shown.status_code == 200 and shown.json()["hidden"] is False


def test_reader_and_demo_cannot_hide_products(env):
    item, _ = candle(env)
    body = {"revision": item["product_revision"], "hidden": True}
    path = f"/products/{item['product_id']}"
    assert call(env, "reader", "PATCH", path, json=body).status_code == 404
    demo = call(env, "writer", "PATCH", path, workspace=env["demo"], json=body)
    assert demo.status_code == 403 and demo.json()["error"]["code"] == "DEMO_READ_ONLY"
    extra = call(env, "writer", "PATCH", path, json={**body, "title": "renamed"})
    assert extra.status_code in (400, 422)
