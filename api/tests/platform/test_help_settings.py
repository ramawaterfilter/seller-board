"""M11b: help catalogue (SCR-116, F-L06, REQ-155) and settings additions (SCR-101; F-A08
REQ-008 retention, F-D11 REQ-040 store tax basis) against PostgreSQL 16. Synthetic data only."""

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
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
    ws, user, role, store = (uuid4() for _ in range(4))
    email = f"help-{user}@example.test"
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH help',false)"),
            {"id": ws},
        )
        c.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:e,'SYNTH',:h)"
            ),
            {"id": user, "e": email, "h": PASSWORDS.hash(PASSWORD)},
        )
        c.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        c.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'admin')"),
            {"id": role, "ws": ws},
        )
        c.execute(
            text(
                "INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,"
                "product_scope,market_scope) VALUES (:ws,:u,:r,'users.manage','*','*')"
            ),
            {"ws": ws, "u": user, "r": role},
        )
        c.execute(
            text(
                "INSERT INTO ws.store(id,workspace_id,name,channel,market,currency,timezone) "
                "VALUES (:id,:ws,'SYNTH Store','amazon','IN','INR','Asia/Kolkata')"
            ),
            {"id": store, "ws": ws},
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
        anonymous = TestClient(app)  # shares the started app state, holds no session cookie
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": PASSWORD, "method": "totp"},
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
            "anonymous": anonymous,
            "headers": headers,
            "engine": engine,
            "ws": ws,
            "store": store,
        }
    engine.dispose()


def call(env, method, path, **kw):
    return env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kw)


def code(r):
    return r.json()["error"]["code"]


def audit_after(env, action, entity_id):
    with env["engine"].connect() as c:
        return (
            c.execute(
                text(
                    "SELECT after FROM platform.audit_log WHERE workspace_id=:ws AND action=:a "
                    "AND entity_id=:e ORDER BY id"
                ),
                {"ws": env["ws"], "a": action, "e": str(entity_id)},
            )
            .scalars()
            .all()
        )


@pytest.mark.req("REQ-155")
def test_help_catalogue_lists_in_scope_calcs_only(env):
    # No workspace header needed: help is user-level, not workspace data.
    r = env["client"].get("/api/v1/help/calculations")
    assert r.status_code == 200, r.text
    body = r.json()
    register = json.loads((ROOT / "engineering/scope_register.json").read_text(encoding="utf-8"))
    assert body["register_version"] == str(register["version"])
    ids = [i["id"] for i in body["items"]]
    assert ids == sorted(ids, key=lambda i: int(i.split("-")[1]))
    calc = next(i for i in body["items"] if i["id"] == "CALC-014")
    assert calc["formula"] and calc["name"]
    assert calc["golden_vectors"] and all(g.startswith("GV-") for g in calc["golden_vectors"])
    omitted = {c["id"] for c in register["calculations"] if c["scope"] != "IN"}
    in_scope = {c["id"] for c in register["calculations"] if c["scope"] == "IN"}
    assert omitted and not omitted & set(ids)
    assert set(ids) == in_scope
    assert (
        "sellerboard" not in r.text.lower()
    )  # no vendor name in the UI (CALC-051 is "Compat-mode …")


@pytest.mark.req("REQ-155")
def test_help_catalogue_requires_sign_in(env):
    r = env["anonymous"].get("/api/v1/help/calculations")
    assert r.status_code == 401
    assert set(r.json()["error"]) == {"code", "message", "details", "trace_id"}
    assert code(r) == "AUTH_REQUIRED"


@pytest.mark.req("REQ-008")
def test_retention_months_bounds_and_audit(env):
    revision = call(env, "GET", "/workspace/settings").json()["revision"]
    # Validation errors use the app-wide 422 VALIDATION_ERROR envelope.
    for bad in (17, 121):
        r = call(
            env,
            "PATCH",
            "/workspace/settings",
            json={"revision": revision, "retention_months": bad},
        )
        assert r.status_code == 400, r.text
        assert code(r) == "VALIDATION_ERROR"
    r = call(
        env, "PATCH", "/workspace/settings", json={"revision": revision, "retention_months": 24}
    )
    assert r.status_code == 200, r.text
    assert r.json()["retention_months"] == 24
    assert call(env, "GET", "/workspace/settings").json()["retention_months"] == 24
    assert {"retention_months": 24} in audit_after(env, "workspace.settings_updated", env["ws"])


@pytest.mark.req("REQ-040")
def test_store_tax_basis_patch(env):
    store = next(
        s for s in call(env, "GET", "/stores").json()["stores"] if s["name"] == "SYNTH Store"
    )
    assert store["tax_basis"] == "inclusive" and store["shipping_policy"] == "sum"
    path = f"/stores/{env['store']}"
    r = call(env, "PATCH", path, json={"revision": store["revision"], "tax_basis": "exclusive"})
    assert r.status_code == 200, r.text
    assert r.json()["tax_basis"] == "exclusive"
    assert {"tax_basis": "exclusive"} in audit_after(env, "store.updated", env["store"])
    stale = call(env, "PATCH", path, json={"revision": store["revision"], "tax_basis": "inclusive"})
    assert stale.status_code == 409 and code(stale) == "REVISION_CONFLICT"
    bad = call(env, "PATCH", path, json={"revision": r.json()["revision"], "tax_basis": "gross"})
    assert bad.status_code == 400 and code(bad) == "VALIDATION_ERROR"
    # shipping_policy stays editable only through its costing endpoint.
    extra = call(
        env, "PATCH", path, json={"revision": r.json()["revision"], "shipping_policy": "highest"}
    )
    assert extra.status_code == 400


@pytest.mark.req("REQ-155")
def test_help_catalogue_missing_register(env, monkeypatch, tmp_path):
    from app.platform import help as help_module

    monkeypatch.setattr(help_module, "REGISTER", tmp_path / "absent.json")
    help_module._catalogue.cache_clear()
    try:
        r = env["client"].get("/api/v1/help/calculations")
    finally:
        help_module._catalogue.cache_clear()
    assert r.status_code == 503 and code(r) == "HELP_CATALOGUE_UNAVAILABLE"
