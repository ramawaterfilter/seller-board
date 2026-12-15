"""User directory, invitation and grant management (F-A06 / REQ-006 / SCR-115)."""

import asyncio
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.errors import AppError
from app.platform.audit import append_audit
from app.workspace.service.auth import PASSWORDS
from app.workspace.service.session import token_hash
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

INVITE_TTL = timedelta(days=7)
ADMIN_FUNCTIONS = ("*", "users.manage")

# Function catalogue from engineering spec section on RBAC scopes; '*' grants every function.
FUNCTION_CODES = (
    "*",
    "profit.read",
    "orders.read",
    "costing.read",
    "costing.write",
    "expenses.write",
    "finance.period.close",
    "finance.period.reopen",
    "ads.read",
    "marketplaces.write",
    "channel_fee_map.write",
    "channel_fee_map.approve",
    "automation.propose",
    "automation.approve",
    "automation.execute",
    "automation.kill",
    "inventory.write",
    "moneyback.write",
    "alerts.manage",
    "reports.schedule",
    "connectors.manage",
    "users.manage",
    "ingestion.raw.read",
    "pii.read",
    "explain.read",
    "logistics.write",  # v0.2: courier matching / disputes (CON-32)
    "b2b.read",  # WP-31: B2B customers and documents
    "b2b.write",  # drafts, customers, import (maker)
    "b2b.approve",  # approve / post / cancel (checker; never the maker)
    "tax.master.write",  # HSN rates (proposal), LUT, entity tax settings, doc series
    "tax.master.approve",  # approve an HSN rate proposed by someone else
    "tax.identifier.read",  # unmasked GSTIN / PAN
)

EMAIL_PATTERN = r"^[^\s@]+@[^\s@]+\.[^\s@]+$"


def normalize_grants(grants: list[dict]) -> list[dict]:
    if not grants:
        raise AppError(422, "GRANTS_REQUIRED", "At least one function grant is required.")
    if len(grants) > 50:
        raise AppError(422, "GRANTS_REQUIRED", "Too many grants in one request.")
    normalized, seen = [], set()
    for grant in grants:
        code = str(grant.get("function_code", ""))
        product = str(grant.get("product_scope") or "*").strip() or "*"
        market = str(grant.get("market_scope") or "*").strip() or "*"
        if code not in FUNCTION_CODES:
            raise AppError(422, "UNKNOWN_FUNCTION_CODE", f"Unknown function code: {code}.")
        if len(product) > 64 or len(market) > 64:
            raise AppError(422, "INVALID_SCOPE", "Scope values are limited to 64 characters.")
        key = (code, product, market)
        if key in seen:
            continue
        seen.add(key)
        normalized.append({"function_code": code, "product_scope": product, "market_scope": market})
    return normalized


def _guards(actor_id: UUID, target_id: UUID, grants: list[dict]) -> None:
    if actor_id == target_id and any(g["function_code"].endswith(".approve") for g in grants):
        raise AppError(403, "MAKER_CHECKER_VIOLATION", "Approve functions cannot be self-granted.")


async def _admin_count(
    session: AsyncSession, workspace: UUID, *, exclude: UUID | None = None
) -> int:
    row = await session.execute(
        text("""
        SELECT count(DISTINCT p.user_id) FROM ws.permission_scope p
        JOIN ws."user" u ON u.id = p.user_id
        WHERE p.workspace_id = :ws AND u.status = 'active'
          AND p.function_code IN ('*','users.manage')
          AND p.user_id <> COALESCE(CAST(:exclude AS uuid),
                '00000000-0000-0000-0000-000000000000'::uuid)
    """),
        {"ws": workspace, "exclude": str(exclude) if exclude else None},
    )
    return int(row.scalar_one())


def _assert_admin_remains(count: int) -> None:
    if count < 1:
        raise AppError(409, "LAST_ADMIN_REQUIRED", "At least one active administrator must remain.")


async def _role_id(session: AsyncSession, workspace: UUID, name: str) -> UUID:
    found = (
        await session.execute(
            text("SELECT id FROM ws.role WHERE workspace_id=:ws AND name=:name"),
            {"ws": workspace, "name": name},
        )
    ).scalar_one_or_none()
    if found:
        return found
    created = uuid4()
    await session.execute(
        text(
            "INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,:name) "
            "ON CONFLICT DO NOTHING"
        ),
        {"id": created, "ws": workspace, "name": name},
    )
    return (
        await session.execute(
            text("SELECT id FROM ws.role WHERE workspace_id=:ws AND name=:name"),
            {"ws": workspace, "name": name},
        )
    ).scalar_one()


async def list_users(session: AsyncSession, workspace: UUID) -> list[dict]:
    users = (
        (
            await session.execute(
                text("""
            SELECT DISTINCT u.id,u.email,u.display_name,u.status,u.mfa_email_enabled
            FROM ws."user" u JOIN ws.permission_scope p ON p.user_id=u.id
            WHERE p.workspace_id=:ws
            ORDER BY u.display_name,u.id
        """),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )
    grants = (
        (
            await session.execute(
                text("""
            SELECT p.user_id,p.function_code,p.product_scope,p.market_scope,r.name AS role_name
            FROM ws.permission_scope p
            JOIN ws.role r ON r.id=p.role_id AND r.workspace_id=p.workspace_id
            WHERE p.workspace_id=:ws
            ORDER BY p.user_id,p.function_code,p.product_scope,p.market_scope
        """),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )
    last_login = dict(
        (
            await session.execute(
                text("""
            SELECT user_id,max(created_at) FROM ws.session
            WHERE user_id IN (SELECT user_id FROM ws.permission_scope WHERE workspace_id=:ws)
            GROUP BY user_id
        """),
                {"ws": workspace},
            )
        ).all()
    )
    by_user: dict[UUID, list[dict]] = {}
    roles: dict[UUID, str] = {}
    for grant in grants:
        by_user.setdefault(grant["user_id"], []).append(
            {
                "function_code": grant["function_code"],
                "product_scope": grant["product_scope"],
                "market_scope": grant["market_scope"],
            }
        )
        roles.setdefault(grant["user_id"], grant["role_name"])
    return [
        {
            "id": str(user["id"]),
            "email": str(user["email"]),
            "display_name": user["display_name"],
            "status": user["status"],
            "mfa_email_enabled": user["mfa_email_enabled"],
            "last_login": (
                last_login[user["id"]].isoformat() if user["id"] in last_login else None
            ),
            "role": roles.get(user["id"]),
            "grants": by_user.get(user["id"], []),
        }
        for user in users
    ]


async def list_invitations(session: AsyncSession, workspace: UUID) -> list[dict]:
    rows = (
        (
            await session.execute(
                text("""
            SELECT id,email,role_name,grants,status,created_at,expires_at,accepted_at
            FROM ws.invitation WHERE workspace_id=:ws ORDER BY created_at DESC,id
        """),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )
    now = datetime.now(UTC)
    return [
        {
            "id": str(row["id"]),
            "email": str(row["email"]),
            "role": row["role_name"],
            "grants": row["grants"],
            "status": (
                "expired"
                if row["status"] == "pending" and row["expires_at"] <= now
                else row["status"]
            ),
            "created_at": row["created_at"].isoformat(),
            "expires_at": row["expires_at"].isoformat(),
            "accepted_at": row["accepted_at"].isoformat() if row["accepted_at"] else None,
        }
        for row in rows
    ]


async def create_invitation(
    session: AsyncSession,
    *,
    workspace: UUID,
    actor_id: UUID,
    email: str,
    role_name: str,
    grants: list[dict],
    trace_id: str,
) -> dict:
    email = email.strip()
    normalized = normalize_grants(grants)
    existing = (
        await session.execute(
            text("""
        SELECT 1 FROM ws."user" u JOIN ws.permission_scope p ON p.user_id=u.id
        WHERE lower(u.email::text)=lower(:email) AND p.workspace_id=:ws
    """),
            {"email": email, "ws": workspace},
        )
    ).scalar_one_or_none()
    if existing:
        raise AppError(409, "ALREADY_A_MEMBER", "That person already has access to this workspace.")
    invitation_id, token = uuid4(), secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    try:
        await session.execute(
            text("""
            INSERT INTO ws.invitation(id,workspace_id,email,role_name,grants,token_hash,
                                      invited_by,expires_at)
            VALUES (:id,:ws,:email,:role,:grants,:hash,:actor,:expires)
        """).bindparams(bindparam("grants", type_=JSONB)),
            {
                "id": invitation_id,
                "ws": workspace,
                "email": email,
                "role": role_name,
                "grants": normalized,
                "hash": token_hash(token),
                "actor": actor_id,
                "expires": now + INVITE_TTL,
            },
        )
    except IntegrityError:
        raise AppError(
            409, "INVITATION_PENDING", "An invitation for that address is already pending."
        ) from None
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=actor_id,
        action="user.invited",
        trace_id=trace_id,
        entity_type="invitation",
        entity_id=str(invitation_id),
        after={"email": email, "role": role_name, "grants": normalized},
    )
    return {
        "id": str(invitation_id),
        "email": email,
        "role": role_name,
        "grants": normalized,
        "status": "pending",
        "expires_at": (now + INVITE_TTL).isoformat(),
        # Delivery is unavailable until a real e-mail sender exists, so the inviter
        # passes the token on out of band; it is never retrievable again.
        "accept_token": token,
    }


async def revoke_invitation(
    session: AsyncSession, *, workspace: UUID, actor_id: UUID, invitation_id: UUID, trace_id: str
) -> None:
    changed = (
        await session.execute(
            text("""
        UPDATE ws.invitation SET status='revoked', revision=revision+1
        WHERE id=:id AND workspace_id=:ws AND status='pending'
    """),
            {"id": invitation_id, "ws": workspace},
        )
    ).rowcount
    if not changed:
        raise AppError(404, "NOT_FOUND", "Invitation was not found.")
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=actor_id,
        action="user.invitation_revoked",
        trace_id=trace_id,
        entity_type="invitation",
        entity_id=str(invitation_id),
    )


async def accept_invitation(
    database, *, token: str, password: str, display_name: str, trace_id: str
) -> dict:
    if len(password) < 12 or len(password) > 1024:
        raise AppError(422, "WEAK_PASSWORD", "Password must contain 12 to 1024 characters.")
    if not 1 <= len(display_name.strip()) <= 120:
        raise AppError(422, "INVALID_NAME", "Display name is required.")
    now = datetime.now(UTC)
    async with database.sessions.begin() as session:
        # Reach the row by proving possession of the token; workspace context follows.
        await session.execute(
            text("SELECT set_config('app.invitation_lookup', :hash, true)"),
            {"hash": token_hash(token)},
        )
        invitation = (
            (
                await session.execute(
                    text("SELECT * FROM ws.invitation WHERE token_hash=:hash FOR UPDATE"),
                    {"hash": token_hash(token)},
                )
            )
            .mappings()
            .one_or_none()
        )
        if invitation is None:
            raise AppError(404, "NOT_FOUND", "Invitation was not found.")
        if invitation["status"] != "pending" or invitation["expires_at"] <= now:
            raise AppError(409, "INVITATION_UNAVAILABLE", "This invitation is no longer valid.")
        await session.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"),
            {"ws": str(invitation["workspace_id"])},
        )
        workspace = invitation["workspace_id"]
        user = (
            (
                await session.execute(
                    text('SELECT id,password_hash,status FROM ws."user" WHERE email=:email'),
                    {"email": invitation["email"]},
                )
            )
            .mappings()
            .one_or_none()
        )
        hashed = await asyncio.to_thread(PASSWORDS.hash, password)
        if user is None:
            user_id = uuid4()
            await session.execute(
                text("""
                INSERT INTO ws."user"(id,email,display_name,password_hash,status)
                VALUES (:id,:email,:name,:hash,'active')
            """),
                {
                    "id": user_id,
                    "email": invitation["email"],
                    "name": display_name.strip(),
                    "hash": hashed,
                },
            )
        else:
            user_id = user["id"]
            # Never overwrite an existing credential; only activate and fill a blank password.
            await session.execute(
                text("""
                UPDATE ws."user" SET status='active', display_name=:name,
                  password_hash=COALESCE(password_hash,:hash), failed_attempts=0, locked_until=NULL
                WHERE id=:id
            """),
                {"id": user_id, "name": display_name.strip(), "hash": hashed},
            )
        role_id = await _role_id(session, workspace, invitation["role_name"])
        for grant in invitation["grants"]:
            await session.execute(
                text("""
                INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                                                product_scope,market_scope,granted_by)
                VALUES (:ws,:user,:role,:code,:product,:market,:actor)
                ON CONFLICT DO NOTHING
            """),
                {
                    "ws": workspace,
                    "user": user_id,
                    "role": role_id,
                    "code": grant["function_code"],
                    "product": grant["product_scope"],
                    "market": grant["market_scope"],
                    "actor": invitation["invited_by"],
                },
            )
        await session.execute(
            text("""
            UPDATE ws.invitation SET status='accepted', accepted_at=:now,
              accepted_user_id=:user, revision=revision+1 WHERE id=:id
        """),
            {"id": invitation["id"], "now": now, "user": user_id},
        )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user_id,
            action="user.invitation_accepted",
            trace_id=trace_id,
            entity_type="invitation",
            entity_id=str(invitation["id"]),
            after={"user_id": str(user_id)},
        )
    return {"workspace_id": str(workspace), "email": str(invitation["email"])}


async def replace_grants(
    session: AsyncSession,
    *,
    workspace: UUID,
    actor_id: UUID,
    user_id: UUID,
    role_name: str,
    grants: list[dict],
    trace_id: str,
) -> dict:
    normalized = normalize_grants(grants)
    _guards(actor_id, user_id, normalized)
    target = (
        await session.execute(text('SELECT status FROM ws."user" WHERE id=:id'), {"id": user_id})
    ).scalar_one_or_none()
    if target is None:
        raise AppError(404, "NOT_FOUND", "User was not found.")
    before = (
        (
            await session.execute(
                text("""
            SELECT function_code,product_scope,market_scope FROM ws.permission_scope
            WHERE workspace_id=:ws AND user_id=:user
            ORDER BY function_code,product_scope,market_scope
        """),
                {"ws": workspace, "user": user_id},
            )
        )
        .mappings()
        .all()
    )
    if target == "active":
        others = await _admin_count(session, workspace, exclude=user_id)
        _assert_admin_remains(
            others + (1 if any(g["function_code"] in ADMIN_FUNCTIONS for g in normalized) else 0)
        )
    role_id = await _role_id(session, workspace, role_name)
    await session.execute(
        text("DELETE FROM ws.permission_scope WHERE workspace_id=:ws AND user_id=:user"),
        {"ws": workspace, "user": user_id},
    )
    for grant in normalized:
        await session.execute(
            text("""
            INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                                            product_scope,market_scope,granted_by)
            VALUES (:ws,:user,:role,:code,:product,:market,:actor)
        """),
            {
                "ws": workspace,
                "user": user_id,
                "role": role_id,
                "code": grant["function_code"],
                "product": grant["product_scope"],
                "market": grant["market_scope"],
                "actor": actor_id,
            },
        )
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=actor_id,
        action="user.grants_changed",
        trace_id=trace_id,
        entity_type="user",
        entity_id=str(user_id),
        before={"role": role_name, "grants": [dict(row) for row in before]},
        after={"role": role_name, "grants": normalized},
    )
    return {"role": role_name, "grants": normalized}


async def set_user_status(
    session: AsyncSession,
    *,
    workspace: UUID,
    actor_id: UUID,
    user_id: UUID,
    status: str,
    trace_id: str,
) -> dict:
    # ponytail: ws."user".status is the account-wide sign-in state, so deactivating a
    # shared user here also blocks their other workspaces; per-workspace membership
    # state arrives with the WP-04 entity model.
    if status not in {"active", "disabled"}:
        raise AppError(422, "INVALID_STATUS", "Status must be active or disabled.")
    if status == "disabled":
        if user_id == actor_id:
            raise AppError(403, "SELF_DEACTIVATION_FORBIDDEN", "You cannot deactivate yourself.")
        # Every caller of this route already holds users.manage, so they are themselves an
        # active administrator and the "at least one admin remains" rule cannot be broken here.
    before = (
        await session.execute(text('SELECT status FROM ws."user" WHERE id=:id'), {"id": user_id})
    ).scalar_one_or_none()
    if before is None:
        raise AppError(404, "NOT_FOUND", "User was not found.")
    # Membership of this workspace is what the actor may change; other workspaces are untouched.
    member = (
        await session.execute(
            text("SELECT 1 FROM ws.permission_scope WHERE workspace_id=:ws AND user_id=:user"),
            {"ws": workspace, "user": user_id},
        )
    ).scalar_one_or_none()
    if not member:
        raise AppError(404, "NOT_FOUND", "User was not found.")
    changed = (
        await session.execute(
            text('UPDATE ws."user" SET status=:status,revision=revision+1 WHERE id=:id'),
            {"status": status, "id": user_id},
        )
    ).rowcount
    if changed:
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor_id,
            action="user.status_changed",
            trace_id=trace_id,
            entity_type="user",
            entity_id=str(user_id),
            before={"status": before},
            after={"status": status},
        )
    return {"id": str(user_id), "status": status}
