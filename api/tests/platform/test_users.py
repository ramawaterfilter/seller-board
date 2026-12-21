"""WP-03 invitations, roles and access by function/product/market (F-A06 / REQ-006)."""

import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.errors import AppError
from app.main import create_app
from app.settings import Settings
from app.workspace.service.auth import PASSWORDS, password_matches
from app.workspace.service.auth_secrets import AuthSecrets
from app.workspace.service.totp import totp_code
from app.workspace.service.users import normalize_grants
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
PASSWORD = "synthetic-password-for-tests"
pytestmark = [pytest.mark.db, pytest.mark.req("REQ-006")]


class Mailbox:
    def __init__(self):
        self.messages = []

    async def send(self, recipient, code):
        self.messages.append((recipient, code))


def test_normalize_grants_validates_and_deduplicates():
    with pytest.raises(AppError) as empty:
        normalize_grants([])
    assert empty.value.code == "GRANTS_REQUIRED"
    with pytest.raises(AppError) as unknown:
        normalize_grants([{"function_code": "profit.everything"}])
    assert unknown.value.code == "UNKNOWN_FUNCTION_CODE"
    grants = normalize_grants(
        [
            {"function_code": "profit.read"},
            {"function_code": "profit.read", "product_scope": "*", "market_scope": "*"},
            {"function_code": "users.manage", "product_scope": "product:GRAVITY"},
        ]
    )
    assert grants == [
        {"function_code": "profit.read", "product_scope": "*", "market_scope": "*"},
        {"function_code": "users.manage", "product_scope": "product:GRAVITY", "market_scope": "*"},
    ]


@pytest.fixture(scope="module")
def users_engine():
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
def users_client(users_engine):
    engine, url = users_engine
    admin, peer, outsider, workspace, other = (uuid4() for _ in range(5))
    store = AuthSecrets(Fernet.generate_key())
    mailbox = Mailbox()
    emails = {
        "admin": f"admin-{admin}@example.test",
        "peer": f"peer-{peer}@example.test",
        "outsider": f"outsider-{outsider}@example.test",
    }
    with engine.begin() as connection:
        connection.execute(
            text("INSERT INTO ws.workspace(id,name) VALUES (:id,'SYNTH-WS-A')"),
            [{"id": workspace}, {"id": other}],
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
        connection.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'admin')"),
            [{"id": uuid4(), "ws": workspace}, {"id": uuid4(), "ws": other}],
        )
        roles = {
            (row["workspace_id"], row["name"]): row["id"]
            for row in connection.execute(
                text("SELECT id,name,workspace_id FROM ws.role"), {}
            ).mappings()
        }
        grants = [
            (workspace, admin, roles[(workspace, "admin")], "users.manage"),
            (other, outsider, roles[(other, "admin")], "users.manage"),
        ]
        for scope_ws, user, role, code in grants:
            connection.execute(
                text("""
                INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                                                product_scope,market_scope)
                VALUES (:ws,:user,:role,:code,'*','*')
            """),
                {"ws": scope_ws, "user": user, "role": role, "code": code},
            )
        finance = uuid4()
        connection.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": finance, "ws": workspace},
        )
        connection.execute(
            text("""
            INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                                            product_scope,market_scope)
            VALUES (:ws,:user,:role,'profit.read','product:GRAVITY','country:IN')
        """),
            {"ws": workspace, "user": peer, "role": finance},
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
            "other": other,
            "admin": admin,
            "peer": peer,
            "outsider": outsider,
            "emails": emails,
            "mailbox": mailbox,
        }


def _login(client, email, mailbox=None, method="totp"):
    challenge = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD, "method": method}
    )
    assert challenge.status_code == 200, challenge.text
    code = (
        mailbox.messages[-1][1]
        if method == "email"
        else totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30)
    )
    verified = client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_id": challenge.json()["challenge_id"], "code": code},
    )
    assert verified.status_code == 200, verified.text
    return verified.json()


def _headers(session: dict, workspace: UUID) -> dict:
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


def test_invite_accept_activate_and_grant(users_client):
    client = users_client["client"]
    workspace = users_client["workspace"]
    headers = _headers(_login(client, users_client["emails"]["admin"]), workspace)
    invited_email = f"invitee-{uuid4()}@example.test"
    created = client.post(
        "/api/v1/invitations",
        headers=headers,
        json={
            "email": invited_email,
            "role_name": "ops",
            "grants": [
                {"function_code": "profit.read"},
                {"function_code": "inventory.write", "market_scope": "country:IN"},
            ],
        },
    )
    assert created.status_code == 201, created.text
    token = created.json()["accept_token"]
    assert token and created.json()["status"] == "pending"

    pending = [
        row
        for row in client.get("/api/v1/invitations", headers=headers).json()["invitations"]
        if row["status"] == "pending"
    ]
    assert [row["email"] for row in pending] == [invited_email]

    accepted = client.post(
        "/api/v1/invitations/accept",
        json={"token": token, "password": PASSWORD, "display_name": "SYNTH OPS"},
    )
    assert accepted.status_code == 200, accepted.text

    users = client.get("/api/v1/users", headers=headers).json()["users"]
    invitee = next(row for row in users if row["email"] == invited_email)
    assert invitee["status"] == "active" and invitee["role"] == "ops"
    assert {grant["function_code"] for grant in invitee["grants"]} == {
        "profit.read",
        "inventory.write",
    }

    after = client.get("/api/v1/invitations", headers=headers).json()["invitations"]
    assert next(row for row in after if row["email"] == invited_email)["status"] == "accepted"
    actions = _actions(users_client["engine"], workspace)
    assert "user.invited" in actions and "user.invitation_accepted" in actions

    # Sign-in works with e-mail OTP until self-service authenticator enrolment exists.
    # This runs last: verifying a new sign-in revokes the admin session on this client.
    invited_session = _login(
        client, invited_email, users_client["mailbox"], method="email"
    )
    assert (
        client.get("/api/v1/users", headers=_headers(invited_session, workspace)).status_code
        == 404
    )


def test_invitation_lifecycle_guards(users_client):
    client = users_client["client"]
    workspace = users_client["workspace"]
    headers = _headers(_login(client, users_client["emails"]["admin"]), workspace)
    payload = {"email": f"dup-{uuid4()}@example.test", "grants": [{"function_code": "orders.read"}]}

    created = client.post("/api/v1/invitations", headers=headers, json=payload)
    assert created.status_code == 201, created.text
    created = created.json()
    duplicate = client.post("/api/v1/invitations", headers=headers, json=payload)
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "INVITATION_PENDING"

    member = client.post(
        "/api/v1/invitations",
        headers=headers,
        json={"email": users_client["emails"]["admin"],
              "grants": [{"function_code": "orders.read"}]},
    )
    assert member.status_code == 409 and member.json()["error"]["code"] == "ALREADY_A_MEMBER"

    missing = client.post(
        "/api/v1/invitations/accept",
        json={"token": "t" * 43, "password": PASSWORD, "display_name": "SYNTH"},
    )
    assert missing.status_code == 404

    weak = client.post(
        "/api/v1/invitations/accept",
        json={"token": created["accept_token"], "password": "too-short",
              "display_name": "SYNTH"},
    )
    assert weak.status_code == 422 and weak.json()["error"]["code"] == "WEAK_PASSWORD"

    assert (
        client.post(f"/api/v1/invitations/{created['id']}/revoke", headers=headers).status_code
        == 204
    )
    revoked = client.post(
        "/api/v1/invitations/accept",
        json={"token": created["accept_token"], "password": PASSWORD, "display_name": "SYNTH"},
    )
    assert revoked.status_code == 409
    assert revoked.json()["error"]["code"] == "INVITATION_UNAVAILABLE"
    assert (
        client.post(f"/api/v1/invitations/{uuid4()}/revoke", headers=headers).status_code == 404
    )
    assert "user.invitation_revoked" in _actions(users_client["engine"], workspace)


def test_manage_scope_csrf_and_origin(users_client):
    client = users_client["client"]
    workspace = users_client["workspace"]
    # Fresh client, no cookies: identity is required before anything else.
    anonymous = client.get("/api/v1/users", headers={"X-Workspace-Id": str(workspace)})
    assert anonymous.status_code == 401

    peer_session = _login(client, users_client["emails"]["peer"])
    peer_headers = _headers(peer_session, workspace)
    assert client.get("/api/v1/users", headers=peer_headers).status_code == 404
    unknown_workspace = {**peer_headers, "X-Workspace-Id": str(uuid4())}
    assert client.get("/api/v1/users", headers=unknown_workspace).status_code == 404

    admin_session = _login(client, users_client["emails"]["admin"])
    body = {"email": f"x-{uuid4()}@example.test", "grants": [{"function_code": "orders.read"}]}
    no_csrf = client.post(
        "/api/v1/invitations",
        headers={"X-Workspace-Id": str(workspace)},
        json=body,
    )
    assert no_csrf.status_code == 403 and no_csrf.json()["error"]["code"] == "CSRF_REJECTED"
    bad_origin = client.post(
        "/api/v1/invitations",
        headers={**_headers(admin_session, workspace),
                 "Origin": "https://untrusted.example.test"},
        json=body,
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["error"]["code"] == "ORIGIN_REJECTED"


def test_maker_checker_and_admin_remains(users_client):
    client = users_client["client"]
    workspace = users_client["workspace"]
    admin = users_client["admin"]
    peer = users_client["peer"]
    headers = _headers(_login(client, users_client["emails"]["admin"]), workspace)
    own = f"/api/v1/users/{admin}/grants"

    self_approve = client.put(
        own,
        headers=headers,
        json={
            "role_name": "admin",
            "grants": [{"function_code": "users.manage"},
                       {"function_code": "automation.approve"}],
        },
    )
    assert self_approve.status_code == 403
    assert self_approve.json()["error"]["code"] == "MAKER_CHECKER_VIOLATION"

    last_admin = client.put(
        own,
        headers=headers,
        json={"role_name": "viewer", "grants": [{"function_code": "orders.read"}]},
    )
    assert last_admin.status_code == 409
    assert last_admin.json()["error"]["code"] == "LAST_ADMIN_REQUIRED"

    unknown = client.put(
        own,
        headers=headers,
        json={"role_name": "admin", "grants": [{"function_code": "profit.everything"}]},
    )
    assert unknown.status_code == 422
    assert unknown.json()["error"]["code"] == "UNKNOWN_FUNCTION_CODE"

    peer_grants = client.put(
        f"/api/v1/users/{peer}/grants",
        headers=headers,
        json={
            "role_name": "finance",
            "grants": [
                {"function_code": "profit.read", "product_scope": "product:GRAVITY"},
                {"function_code": "channel_fee_map.approve"},
            ],
        },
    )
    assert peer_grants.status_code == 200, peer_grants.text
    users = client.get("/api/v1/users", headers=headers).json()["users"]
    updated = next(row for row in users if row["id"] == str(peer))
    assert updated["role"] == "finance"
    assert {grant["function_code"] for grant in updated["grants"]} == {
        "profit.read",
        "channel_fee_map.approve",
    }
    assert "user.grants_changed" in _actions(users_client["engine"], workspace)


def test_status_change_blocks_sign_in(users_client):
    client = users_client["client"]
    engine = users_client["engine"]
    workspace = users_client["workspace"]
    admin = users_client["admin"]
    peer = users_client["peer"]
    peer_email = users_client["emails"]["peer"]
    headers = _headers(_login(client, users_client["emails"]["admin"]), workspace)

    disabled = client.patch(f"/api/v1/users/{peer}", headers=headers, json={"status": "disabled"})
    assert disabled.status_code == 200
    blocked = client.post(
        "/api/v1/auth/login", json={"email": peer_email, "password": PASSWORD, "method": "totp"}
    )
    assert blocked.status_code == 401

    enabled = client.patch(
        f"/api/v1/users/{peer}", headers=headers, json={"status": "active"}
    )
    assert enabled.status_code == 200
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"email": peer_email, "password": PASSWORD, "method": "totp"},
        ).status_code
        == 200
    )
    actor = client.patch(f"/api/v1/users/{admin}", headers=headers, json={"status": "disabled"})
    assert actor.status_code == 403
    assert actor.json()["error"]["code"] == "SELF_DEACTIVATION_FORBIDDEN"
    assert "user.status_changed" in _actions(engine, workspace)


def test_workspace_isolation_of_directory(users_client):
    # One client, one live session at a time: each sign-in revokes the previous session.
    client = users_client["client"]
    workspace = users_client["workspace"]
    other = users_client["other"]

    outsider_session = _login(client, users_client["emails"]["outsider"])
    foreign_invite = client.post(
        "/api/v1/invitations",
        headers=_headers(outsider_session, other),
        json={"email": f"rls-{uuid4()}@example.test",
              "grants": [{"function_code": "orders.read"}]},
    )
    assert foreign_invite.status_code == 201, foreign_invite.text
    invitation_id = foreign_invite.json()["id"]
    theirs = client.get("/api/v1/users", headers=_headers(outsider_session, other))
    assert [row["email"] for row in theirs.json()["users"]] == [
        users_client["emails"]["outsider"]
    ]

    admin_session = _login(client, users_client["emails"]["admin"])
    mine = client.get("/api/v1/users", headers=_headers(admin_session, workspace))
    assert mine.status_code == 200
    assert client.get("/api/v1/users", headers=_headers(admin_session, other)).status_code == 404
    visible = client.get("/api/v1/invitations", headers=_headers(admin_session, workspace))
    assert invitation_id not in [row["id"] for row in visible.json()["invitations"]]
    assert (
        client.post(
            f"/api/v1/invitations/{invitation_id}/revoke",
            headers=_headers(admin_session, workspace),
        ).status_code
        == 404
    )


def test_accept_existing_person_keeps_password(users_client):
    client = users_client["client"]
    workspace = users_client["workspace"]
    outsider = users_client["outsider"]
    outsider_email = users_client["emails"]["outsider"]
    headers = _headers(_login(client, users_client["emails"]["admin"]), workspace)

    invited = client.post(
        "/api/v1/invitations",
        headers=headers,
        json={"email": outsider_email,
              "role_name": "viewer",
              "grants": [{"function_code": "profit.read"}]},
    )
    assert invited.status_code == 201, invited.text
    accepted = client.post(
        "/api/v1/invitations/accept",
        json={"token": invited.json()["accept_token"],
              "password": "a-different-synthetic-password",
              "display_name": "SYNTH VIEWER"},
    )
    assert accepted.status_code == 200, accepted.text

    # Grants join the existing identity; the credential the person already uses is untouched.
    with users_client["engine"].connect() as connection:
        row = connection.execute(
            text('SELECT id,password_hash FROM ws."user" WHERE id=:id'), {"id": outsider}
        ).one()
    assert row.id == outsider
    assert password_matches(row.password_hash, PASSWORD)
    users = client.get("/api/v1/users", headers=headers).json()["users"]
    joined = next(user for user in users if user["email"] == outsider_email)
    assert joined["status"] == "active"
    assert {grant["function_code"] for grant in joined["grants"]} == {"profit.read"}
    assert client.get("/api/v1/functions", headers=headers).json()["functions"][0] == "*"


def test_remove_membership_ends_access_here_only(users_client):
    client = users_client["client"]
    engine = users_client["engine"]
    workspace = users_client["workspace"]
    admin = users_client["admin"]
    peer = users_client["peer"]
    peer_email = users_client["emails"]["peer"]
    admin_headers = _headers(_login(client, users_client["emails"]["admin"]), workspace)

    # Guards: nobody removes themselves; the last administrator cannot be removed.
    me = client.delete(f"/api/v1/users/{admin}/membership", headers=admin_headers)
    assert me.status_code == 403
    assert me.json()["error"]["code"] == "SELF_REMOVAL_FORBIDDEN"
    unknown = client.delete(f"/api/v1/users/{uuid4()}/membership", headers=admin_headers)
    assert unknown.status_code == 404

    removed = client.delete(f"/api/v1/users/{peer}/membership", headers=admin_headers)
    assert removed.status_code == 204, removed.text
    directory = client.get("/api/v1/users", headers=admin_headers)
    assert peer_email not in [row["email"] for row in directory.json()["users"]]
    assert "user.membership_removed" in _actions(engine, workspace)

    # The account itself still signs in; only this workspace is gone from /me.
    peer_session = _login(client, peer_email)
    me = client.get("/api/v1/me")
    assert me.status_code == 200
    assert str(workspace) not in me.json()["workspace_ids"]
    scoped = client.get("/api/v1/users", headers=_headers(peer_session, workspace))
    assert scoped.status_code == 404

    # Re-inviting restores access and keeps the credential (accept_invitation).
    # E-mail code here: the admin's TOTP step from the first login cannot be replayed.
    admin_session = _login(
        client, users_client["emails"]["admin"], users_client["mailbox"], method="email"
    )
    admin_headers = _headers(admin_session, workspace)
    invite = client.post(
        "/api/v1/invitations",
        headers=admin_headers,
        json={"email": peer_email, "grants": [{"function_code": "profit.read"}]},
    )
    assert invite.status_code == 201, invite.text
    accepted = client.post(
        "/api/v1/invitations/accept",
        json={
            "token": invite.json()["accept_token"],
            "password": PASSWORD,
            "display_name": "SYNTH",
        },
    )
    assert accepted.status_code == 200, accepted.text
    assert peer_email in [
        row["email"]
        for row in client.get("/api/v1/users", headers=admin_headers).json()["users"]
    ]
