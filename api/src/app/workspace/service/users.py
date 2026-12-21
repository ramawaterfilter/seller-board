"""User directory, invitation and grant management (F-A06 / REQ-006 / SCR-115)."""

import asyncio
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from app.errors import AppError
from app.platform.audit import append_audit
from app.workspace.repo import grants as grant_rows
from app.workspace.repo import invitations, sessions
from app.workspace.repo import users as user_rows
from app.workspace.service.auth import PASSWORDS
from app.workspace.service.session import token_hash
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
    return await grant_rows.admin_count(session, workspace, exclude)


def _assert_admin_remains(count: int) -> None:
    if count < 1:
        raise AppError(409, "LAST_ADMIN_REQUIRED", "At least one active administrator must remain.")


async def _role_id(session: AsyncSession, workspace: UUID, name: str) -> UUID:
    found = await grant_rows.role_id(session, workspace, name)
    if found:
        return found
    created = uuid4()
    await grant_rows.insert_role(session, created, workspace, name)
    return await grant_rows.existing_role_id(session, workspace, name)


async def list_users(session: AsyncSession, workspace: UUID) -> list[dict]:
    users = await user_rows.directory(session, workspace)
    grants = await grant_rows.workspace_grants(session, workspace)
    last_login = await sessions.last_logins(session, workspace)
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
    rows = await invitations.list_for(session, workspace)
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
    existing = await user_rows.member_by_email(session, email, workspace)
    if existing:
        raise AppError(409, "ALREADY_A_MEMBER", "That person already has access to this workspace.")
    invitation_id, token = uuid4(), secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    try:
        await invitations.insert(
            session,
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
    changed = await invitations.revoke(session, invitation_id, workspace)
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
        await invitations.unlock_by_token(session, token_hash(token))
        invitation = await invitations.by_token_for_update(session, token_hash(token))
        if invitation is None:
            raise AppError(404, "NOT_FOUND", "Invitation was not found.")
        if invitation["status"] != "pending" or invitation["expires_at"] <= now:
            raise AppError(409, "INVITATION_UNAVAILABLE", "This invitation is no longer valid.")
        await invitations.scope_to_workspace(session, invitation["workspace_id"])
        workspace = invitation["workspace_id"]
        user = await user_rows.credential_by_email(session, invitation["email"])
        hashed = await asyncio.to_thread(PASSWORDS.hash, password)
        if user is None:
            user_id = uuid4()
            await user_rows.insert_active(
                session,
                user_id=user_id,
                email=invitation["email"],
                name=display_name.strip(),
                hashed=hashed,
            )
        else:
            user_id = user["id"]
            # Never overwrite an existing credential; only activate and fill a blank password.
            await user_rows.activate(
                session, user_id=user_id, name=display_name.strip(), hashed=hashed
            )
        role_id = await _role_id(session, workspace, invitation["role_name"])
        for grant in invitation["grants"]:
            await grant_rows.insert_grant_if_absent(
                session,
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
        await invitations.mark_accepted(session, invitation["id"], now, user_id)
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
    target = await user_rows.status(session, user_id)
    if target is None:
        raise AppError(404, "NOT_FOUND", "User was not found.")
    before = await grant_rows.user_grants(session, workspace, user_id)
    if target == "active":
        others = await _admin_count(session, workspace, exclude=user_id)
        _assert_admin_remains(
            others + (1 if any(g["function_code"] in ADMIN_FUNCTIONS for g in normalized) else 0)
        )
    role_id = await _role_id(session, workspace, role_name)
    await grant_rows.delete_user_grants(session, workspace, user_id)
    for grant in normalized:
        await grant_rows.insert_grant(
            session,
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


async def remove_membership(
    session: AsyncSession,
    *,
    workspace: UUID,
    actor_id: UUID,
    user_id: UUID,
    trace_id: str,
) -> None:
    """End a person's access to this workspace only (REQ-006).

    Membership is the set of grant rows in ws.permission_scope, so removing them is the
    whole operation: the account, its password and its other workspaces stay as they are.
    Re-inviting the same e-mail restores access (accept_invitation keeps the credential).
    """
    if user_id == actor_id:
        raise AppError(
            403, "SELF_REMOVAL_FORBIDDEN", "You cannot remove yourself from a workspace."
        )
    before = await grant_rows.user_grants(session, workspace, user_id)
    if not before:
        raise AppError(404, "NOT_FOUND", "User was not found.")
    _assert_admin_remains(await _admin_count(session, workspace, exclude=user_id))
    await grant_rows.delete_user_grants(session, workspace, user_id)
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=actor_id,
        action="user.membership_removed",
        trace_id=trace_id,
        entity_type="user",
        entity_id=str(user_id),
        before={"grants": [dict(row) for row in before]},
        after={"grants": []},
    )


async def set_user_status(
    session: AsyncSession,
    *,
    workspace: UUID,
    actor_id: UUID,
    user_id: UUID,
    status: str,
    trace_id: str,
) -> dict:
    # ws."user".status is the account-wide sign-in state: deactivating blocks every workspace.
    # Ending access to this workspace alone is remove_membership().
    if status not in {"active", "disabled"}:
        raise AppError(422, "INVALID_STATUS", "Status must be active or disabled.")
    if status == "disabled":
        if user_id == actor_id:
            raise AppError(403, "SELF_DEACTIVATION_FORBIDDEN", "You cannot deactivate yourself.")
        # Every caller of this route already holds users.manage, so they are themselves an
        # active administrator and the "at least one admin remains" rule cannot be broken here.
    before = await user_rows.status(session, user_id)
    if before is None:
        raise AppError(404, "NOT_FOUND", "User was not found.")
    # Membership of this workspace is what the actor may change; other workspaces are untouched.
    member = await grant_rows.is_member(session, workspace, user_id)
    if not member:
        raise AppError(404, "NOT_FOUND", "User was not found.")
    changed = await user_rows.set_status(session, user_id, status)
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
