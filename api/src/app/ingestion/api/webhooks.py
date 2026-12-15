# ruff: noqa: E501
"""Shopify webhook receiver (WP-12; CON-05 S23 / S24). No session: the HMAC is the credential.
`X-Shopify-Hmac-SHA256` must equal base64(HMAC-SHA256(app client secret, raw body)); deliveries
are deduplicated by `X-Shopify-Webhook-Id`. Only the topic and id are kept, never the body (it
may carry customer data). Topics: GDPR requests are recorded for handling within 30 days;
app/uninstalled revokes the connection (RB-01); anything else marks the store's sync as due
(ordering is not guaranteed, so the next sync re-reads by updated_at)."""

import base64
import hashlib
import hmac
import re
from datetime import UTC, datetime, timedelta
from uuid import UUID

from app.errors import AppError
from app.ingestion.service import credentials
from app.platform.audit import append_audit
from app.workspace.api.deps import database
from fastapi import APIRouter, Request
from sqlalchemy import text

router = APIRouter(prefix="/webhooks/shopify", tags=["Shopify webhooks"])
TOPIC = re.compile(r"^[a-z_]+/[a-z_]+$")
GDPR = {"customers/data_request", "customers/redact", "shop/redact"}
MAX_BODY = 1_000_000


def _secret(settings, connector) -> bytes:
    try:
        data = credentials.load_credentials(settings, connector)
    except AppError:
        data = {}
    secret = data.get("client_secret") or data.get("webhook_secret")
    if not secret:
        raise AppError(401, "WEBHOOK_UNVERIFIED", "Webhook could not be verified.")
    return secret.encode()


@router.post("/{connector_id}")
async def receive(connector_id: UUID, request: Request):
    body = await request.body()
    if len(body) > MAX_BODY:
        raise AppError(413, "WEBHOOK_TOO_LARGE", "Webhook body is too large.")
    topic = request.headers.get("x-shopify-topic", "")
    webhook_id = request.headers.get("x-shopify-webhook-id", "")
    signature = request.headers.get("x-shopify-hmac-sha256", "")
    if not TOPIC.fullmatch(topic) or not 1 <= len(webhook_id) <= 100 or not signature:
        raise AppError(400, "WEBHOOK_INVALID", "Webhook headers are missing or invalid.")
    db = database(request)
    async with db.sessions.begin() as session:
        await session.execute(
            text("SELECT set_config('app.webhook_connector', :c, true)"), {"c": str(connector_id)}
        )
        connector = (
            (
                await session.execute(
                    text("SELECT * FROM ing.connector WHERE id = :c"), {"c": connector_id}
                )
            )
            .mappings()
            .one_or_none()
        )
    if connector is None:
        raise AppError(401, "WEBHOOK_UNVERIFIED", "Webhook could not be verified.")
    expected = base64.b64encode(
        hmac.new(
            _secret(request.app.state.settings, dict(connector)), body, hashlib.sha256
        ).digest()
    ).decode()
    if not hmac.compare_digest(expected, signature):
        raise AppError(401, "WEBHOOK_UNVERIFIED", "Webhook could not be verified.")
    workspace = connector["workspace_id"]
    async with db.transaction(workspace) as session:
        fresh = (
            await session.execute(
                text("""INSERT INTO ing.webhook_receipt (workspace_id, connector_id, webhook_id, topic)
                        VALUES (:ws, :c, :w, :t) ON CONFLICT DO NOTHING RETURNING webhook_id"""),
                {"ws": workspace, "c": connector_id, "w": webhook_id, "t": topic},
            )
        ).scalar_one_or_none()
        if fresh is None:
            return {"received": True, "duplicate": True}
        if topic in GDPR:
            await session.execute(
                text("""INSERT INTO ing.gdpr_request (workspace_id, connector_id, topic, webhook_id, due_by)
                        VALUES (:ws, :c, :t, :w, :due) ON CONFLICT DO NOTHING"""),
                {
                    "ws": workspace,
                    "c": connector_id,
                    "t": topic,
                    "w": webhook_id,
                    "due": datetime.now(UTC) + timedelta(days=30),
                },
            )
        elif topic == "app/uninstalled":
            await session.execute(
                text("""UPDATE ing.connector SET status = 'revoked', revoked_at = now(), last_error = 'CONNECTOR_REVOKED',
                        last_error_at = now(), updated_at = now() WHERE id = :c AND workspace_id = :ws"""),
                {"c": connector_id, "ws": workspace},
            )
        else:
            await session.execute(
                text(
                    "UPDATE ing.connector SET sync_due = true WHERE id = :c AND workspace_id = :ws"
                ),
                {"c": connector_id, "ws": workspace},
            )
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=None,
            action="shopify.webhook_received",
            trace_id=request.state.trace_id,
            entity_type="connector",
            entity_id=str(connector_id),
            after={"topic": topic},
        )
    return {"received": True, "duplicate": False}
