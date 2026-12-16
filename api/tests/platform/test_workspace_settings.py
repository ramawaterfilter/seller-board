"""WP-04 workspace settings and store directory (F-A03 / F-A04 / REQ-003 / REQ-004)."""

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


class Mailbox:
    def __init__(self):
        self.messages = []

    async def send(self, recipient, code):
        self.messages.append((recipient, code))


@pytest.fixture(scope="module")
def settings_engine():
    url = os.environ.get("RCI_TEST_DATABASE_URL")
    if not url:
        pytest.skip("RCI_TEST_DATABASE_URL not configured; needs real PostgreSQL and Redis")
    parsed = make_url(url)
    assert parsed.host in {"localhost", "127.0.0.1"} and parsed.database.startswith("rci_test")
    engine = create_engine(url, hide_parameters=True)
    old = os.environ.get("RCI_DATABASE_URL")
    os.environ["RCI_DATABASE_URL"] = url
    try:
        command.upgrade(Config(str(ROOT / "api/alembic.ini")), "head")
        yield engine, url
    finally:
        if old is None:
            os.environ.pop("RCI_DATABASE_URL", None)
        else:
            os.environ["RCI_DATABASE_URL"] = old
        engine.dispose()


@pytest.fixture
def settings_client(settings_engine):
    engine, url = settings_engine
    admin, peer, outsider = (uuid4() for _ in range(3))
    workspace, demo, other = (uuid4() for _ in range(3))
    store = AuthSecrets(Fernet.generate_key())
    mailbox = Mailbox()
    emails = {
        "admin": f"admin-{admin}@example.test",
        "peer": f"peer-{peer}@example.test",
        "outsider": f"outsider-{outsider}@example.test",
    }
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,:name,:demo)"
            ),
            [
                {"id": workspace, "name": "SYNTH-WS-SETTINGS", "demo": False},
                {"id": demo, "name": "SYNTH-WS-DEMO", "demo": True},
                {"id": other, "name": "SYNTH-WS-OTHER", "demo": False},
            ],
        )
        connection.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            [
                {"id": admin, "email": emails["admin"], "hash": PASSWORDS.hash(PASSWORD)},
                {"id": peer, "email": emails["peer"], "hash": PASSWORDS.hash(PASSWORD)},
                {"id": outsider, "email": emails["outsider"], "hash": PASSWORDS.hash(PASSWORD)},
            ],
        )
        for user in (admin, peer, outsider):
            connection.execute(
                text(
                    "INSERT INTO ws.mfa_secret(user_id,method,secret_enc) "
                    "VALUES (:user,'totp',:secret)"
                ),
                {"user": user, "secret": store.encrypt(SECRET)},
            )
        role_ids = {}
        for ws, name in [
            (workspace, "admin"),
            (workspace, "finance"),
            (demo, "admin"),
            (other, "admin"),
        ]:
            role = uuid4()
            role_ids[(ws, name)] = role
            connection.execute(
                text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,:name)"),
                {"id": role, "ws": ws, "name": name},
            )
        grants = [
            (workspace, admin, role_ids[(workspace, "admin")], "users.manage", "*", "*"),
            (demo, admin, role_ids[(demo, "admin")], "users.manage", "*", "*"),
            (other, outsider, role_ids[(other, "admin")], "users.manage", "*", "*"),
            (
                workspace,
                peer,
                role_ids[(workspace, "finance")],
                "profit.read",
                "product:GRAVITY",
                "country:IN",
            ),
        ]
        for ws, user, role, code, product, market in grants:
            connection.execute(
                text("""
                INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                                                product_scope,market_scope)
                VALUES (:ws,:user,:role,:code,:product,:market)
            """),
                {
                    "ws": ws,
                    "user": user,
                    "role": role,
                    "code": code,
                    "product": product,
                    "market": market,
                },
            )
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = store
    app.state.email_sender = mailbox
    with TestClient(app, client=(f"SYNTH-{admin}", 50000)) as client:
        yield {
            "client": client,
            "engine": engine,
            "workspace": workspace,
            "demo": demo,
            "other": other,
            "admin": admin,
            "peer": peer,
            "outsider": outsider,
            "emails": emails,
        }


def _login(client, email):
    challenge = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD, "method": "totp"}
    )
    assert challenge.status_code == 200, challenge.text
    code = totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30)
    verified = client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_id": challenge.json()["challenge_id"], "code": code},
    )
    assert verified.status_code == 200, verified.text
    return verified.json()


def _headers(session: dict, workspace) -> dict:
    return {"X-Workspace-Id": str(workspace), "X-CSRF-Token": session["csrf_token"]}


def _actions(engine, workspace) -> list[str]:
    with engine.begin() as connection:
        connection.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace)}
        )
        return list(
            connection.execute(
                text("SELECT action FROM platform.audit_log WHERE workspace_id=:ws"),
                {"ws": workspace},
            ).scalars()
        )


@pytest.mark.req("REQ-004")
def test_workspace_settings_read_update_and_conflict(settings_client):
    client, workspace = settings_client["client"], settings_client["workspace"]
    headers = _headers(_login(client, settings_client["emails"]["admin"]), workspace)

    current = client.get("/api/v1/workspace/settings", headers=headers)
    assert current.status_code == 200, current.text
    body = current.json()
    assert body["name"] == "SYNTH-WS-SETTINGS"
    assert body["timezone"] == "Asia/Kolkata"
    assert body["period_start_day"] == 1
    assert body["reporting_currency"] == "INR"
    assert body["fx_policy"] == "order"
    assert body["fiscal_year_start_month"] == 1
    assert body["demo_mode"] is False and body["revision"] == 1

    updated = client.patch(
        "/api/v1/workspace/settings",
        headers=headers,
        json={
            "revision": 1,
            "name": "  SYNTH Renamed Workspace  ",
            "timezone": "Europe/London",
            "period_start_day": 25,
            "reporting_currency": "GBP",
            "fx_policy": "posted",
            "fiscal_year_start_month": 4,
        },
    )
    assert updated.status_code == 200, updated.text
    changed = updated.json()
    assert changed["name"] == "SYNTH Renamed Workspace"
    assert changed["timezone"] == "Europe/London"
    assert changed["period_start_day"] == 25
    assert changed["reporting_currency"] == "GBP"
    assert changed["fx_policy"] == "posted"
    assert changed["fiscal_year_start_month"] == 4
    assert changed["revision"] == 2

    reread = client.get("/api/v1/workspace/settings", headers=headers).json()
    assert reread["revision"] == 2 and reread["name"] == "SYNTH Renamed Workspace"

    stale = client.patch(
        "/api/v1/workspace/settings",
        headers=headers,
        json={"revision": 1, "name": "SYNTH Stale Write"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "REVISION_CONFLICT"

    empty = client.patch("/api/v1/workspace/settings", headers=headers, json={"revision": 2})
    assert empty.status_code == 400
    assert empty.json()["error"]["code"] == "NO_CHANGES"

    assert "workspace.settings_updated" in _actions(
        settings_client["engine"], workspace
    )


@pytest.mark.req("REQ-004")
def test_workspace_settings_validation(settings_client):
    client, workspace = settings_client["client"], settings_client["workspace"]
    headers = _headers(_login(client, settings_client["emails"]["admin"]), workspace)
    invalid = [
        {"timezone": "Mars/Olympus"},
        {"period_start_day": 0},
        {"fiscal_year_start_month": 13},
        {"reporting_currency": "inr"},
        {"fx_policy": "guess"},
        {"name": "   "},
    ]
    for change in invalid:
        response = client.patch(
            "/api/v1/workspace/settings",
            headers=headers,
            json={"revision": 1, **change},
        )
        assert response.status_code == 400, (change, response.text)
        assert response.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.req("REQ-004")
def test_workspace_settings_guards(settings_client):
    client = settings_client["client"]
    workspace, demo = (
        settings_client["workspace"],
        settings_client["demo"],
    )
    peer_headers = _headers(_login(client, settings_client["emails"]["peer"]), workspace)

    read = client.get("/api/v1/workspace/settings", headers=peer_headers)
    assert read.status_code == 200

    denied = client.patch(
        "/api/v1/workspace/settings",
        headers=peer_headers,
        json={"revision": 1, "name": "SYNTH Peer Rename"},
    )
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "NOT_FOUND"

    admin_session = _login(client, settings_client["emails"]["admin"])
    demo_write = client.patch(
        "/api/v1/workspace/settings",
        headers=_headers(admin_session, demo),
        json={"revision": 1, "name": "SYNTH Demo Rename"},
    )
    assert demo_write.status_code == 403
    assert demo_write.json()["error"]["code"] == "DEMO_READ_ONLY"

    outsider_session = _login(client, settings_client["emails"]["outsider"])
    cross = client.patch(
        "/api/v1/workspace/settings",
        headers=_headers(outsider_session, workspace),
        json={"revision": 1, "name": "SYNTH Outsider Rename"},
    )
    assert cross.status_code == 404


@pytest.mark.req("REQ-003")
def test_store_directory_lifecycle(settings_client):
    client, workspace = settings_client["client"], settings_client["workspace"]
    engine = settings_client["engine"]
    headers = _headers(_login(client, settings_client["emails"]["admin"]), workspace)

    assert client.get("/api/v1/stores", headers=headers).json() == {"stores": []}

    created = client.post(
        "/api/v1/stores",
        headers=headers,
        json={
            "name": "SYNTH Amazon IN",
            "channel": "amazon",
            "market": "in",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
            "period_start_day": 25,
        },
    )
    assert created.status_code == 201, created.text
    store = created.json()
    assert store["market"] == "IN"
    assert store["channel"] == "amazon" and store["currency"] == "INR"
    assert store["period_start_day"] == 25 and store["active"] is True
    assert store["revision"] == 1

    second = client.post(
        "/api/v1/stores",
        headers=headers,
        json={
            "name": "SYNTH Shopify UK",
            "channel": "shopify",
            "market": "gb",
            "currency": "GBP",
            "timezone": "Europe/London",
        },
    )
    assert second.status_code == 201, second.text
    assert second.json()["period_start_day"] == 1

    duplicate = client.post(
        "/api/v1/stores",
        headers=headers,
        json={
            "name": "SYNTH Amazon IN",
            "channel": "amazon",
            "market": "IN",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
        },
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "STORE_EXISTS"

    bad_channel = client.post(
        "/api/v1/stores",
        headers=headers,
        json={
            "name": "SYNTH Etsy",
            "channel": "etsy",
            "market": "US",
            "currency": "USD",
            "timezone": "America/New_York",
        },
    )
    assert bad_channel.status_code == 400

    listed = client.get("/api/v1/stores", headers=headers).json()["stores"]
    assert [row["name"] for row in listed] == ["SYNTH Amazon IN", "SYNTH Shopify UK"]

    renamed = client.patch(
        f"/api/v1/stores/{store['id']}",
        headers=headers,
        json={"revision": 1, "name": "SYNTH Amazon IN Renamed", "active": False},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["revision"] == 2
    assert renamed.json()["active"] is False and renamed.json()["name"] == "SYNTH Amazon IN Renamed"

    stale = client.patch(
        f"/api/v1/stores/{store['id']}",
        headers=headers,
        json={"revision": 1, "name": "SYNTH Stale Store"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "REVISION_CONFLICT"

    missing = client.patch(
        f"/api/v1/stores/{uuid4()}",
        headers=headers,
        json={"revision": 1, "name": "SYNTH Missing"},
    )
    assert missing.status_code == 404

    actions = _actions(engine, workspace)
    assert actions.count("store.created") == 2
    assert "store.updated" in actions


@pytest.mark.req("REQ-003")
def test_store_directory_isolation_and_demo_read(settings_client):
    client = settings_client["client"]
    workspace, demo, other = (
        settings_client["workspace"],
        settings_client["demo"],
        settings_client["other"],
    )
    admin_session = _login(client, settings_client["emails"]["admin"])
    created = client.post(
        "/api/v1/stores",
        headers=_headers(admin_session, workspace),
        json={
            "name": "SYNTH Walmart US",
            "channel": "walmart",
            "market": "US",
            "currency": "USD",
            "timezone": "America/New_York",
        },
    )
    assert created.status_code == 201, created.text

    demo_headers = _headers(admin_session, demo)
    demo_read = client.get("/api/v1/stores", headers=demo_headers)
    assert demo_read.status_code == 200 and demo_read.json() == {"stores": []}

    peer_headers = _headers(
        _login(client, settings_client["emails"]["peer"]), workspace
    )
    peer_write = client.post(
        "/api/v1/stores",
        headers=peer_headers,
        json={
            "name": "SYNTH Peer Store",
            "channel": "ebay",
            "market": "IN",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
        },
    )
    assert peer_write.status_code == 404

    outsider_session = _login(client, settings_client["emails"]["outsider"])
    other_headers = _headers(outsider_session, other)
    assert client.get("/api/v1/stores", headers=other_headers).json() == {"stores": []}
    cross = client.patch(
        f"/api/v1/stores/{created.json()['id']}",
        headers=other_headers,
        json={"revision": 1, "name": "SYNTH Cross Workspace"},
    )
    assert cross.status_code == 404


@pytest.mark.req("REQ-003")
def test_legal_entity_and_brand_directory(settings_client):
    client, workspace = settings_client["client"], settings_client["workspace"]
    engine = settings_client["engine"]
    headers = _headers(_login(client, settings_client["emails"]["admin"]), workspace)

    entity = client.post(
        "/api/v1/legal-entities",
        headers=headers,
        json={"name": "SYNTH Rama Retail Pvt Ltd", "country": "in"},
    )
    assert entity.status_code == 201, entity.text
    assert entity.json()["country"] == "IN" and entity.json()["active"] is True
    assert entity.json()["revision"] == 1

    brand = client.post(
        "/api/v1/brands", headers=headers, json={"name": "SYNTH Gravity"}
    )
    assert brand.status_code == 201, brand.text
    assert brand.json()["name"] == "SYNTH Gravity"

    dup_entity = client.post(
        "/api/v1/legal-entities",
        headers=headers,
        json={"name": "SYNTH Rama Retail Pvt Ltd", "country": "IN"},
    )
    assert dup_entity.status_code == 409
    assert dup_entity.json()["error"]["code"] == "ENTITY_EXISTS"

    dup_brand = client.post(
        "/api/v1/brands", headers=headers, json={"name": "SYNTH Gravity"}
    )
    assert dup_brand.status_code == 409
    assert dup_brand.json()["error"]["code"] == "BRAND_EXISTS"

    listed_entities = client.get("/api/v1/legal-entities", headers=headers).json()
    assert [row["name"] for row in listed_entities["legal_entities"]] == [
        "SYNTH Rama Retail Pvt Ltd"
    ]
    assert client.get("/api/v1/brands", headers=headers).json()["brands"][0]["name"] == (
        "SYNTH Gravity"
    )

    renamed = client.patch(
        f"/api/v1/legal-entities/{entity.json()['id']}",
        headers=headers,
        json={"revision": 1, "name": "SYNTH Rama Retail LLP", "active": False},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "SYNTH Rama Retail LLP"
    assert renamed.json()["active"] is False and renamed.json()["revision"] == 2

    linked = client.post(
        "/api/v1/stores",
        headers=headers,
        json={
            "name": "SYNTH Linked Store",
            "channel": "b2b",
            "market": "IN",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
            "legal_entity_id": entity.json()["id"],
            "brand_id": brand.json()["id"],
        },
    )
    assert linked.status_code == 201, linked.text
    assert linked.json()["legal_entity_id"] == entity.json()["id"]
    assert linked.json()["brand_id"] == brand.json()["id"]

    orphan = client.post(
        "/api/v1/stores",
        headers=headers,
        json={
            "name": "SYNTH Orphan Store",
            "channel": "b2b",
            "market": "IN",
            "currency": "INR",
            "timezone": "Asia/Kolkata",
            "legal_entity_id": str(uuid4()),
        },
    )
    assert orphan.status_code == 404
    assert orphan.json()["error"]["code"] == "NOT_FOUND"

    peer_headers = _headers(
        _login(client, settings_client["emails"]["peer"]), workspace
    )
    peer_write = client.post(
        "/api/v1/brands", headers=peer_headers, json={"name": "SYNTH Peer Brand"}
    )
    assert peer_write.status_code == 404

    actions = _actions(engine, workspace)
    assert actions.count("legal_entity.created") == 1
    assert actions.count("brand.created") == 1
    assert "legal_entity.updated" in actions
