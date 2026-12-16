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

from app.errors import AppError
from app.ingestion.repo import connectors, webhooks
from app.ingestion.service import credentials
from app.platform.audit import append_audit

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


def check_delivery(body: bytes, topic: str, webhook_id: str, signature: str) -> None:
    """Size and header checks; run before the database is touched."""
    if len(body) > MAX_BODY:
        raise AppError(413, "WEBHOOK_TOO_LARGE", "Webhook body is too large.")
    if not TOPIC.fullmatch(topic) or not 1 <= len(webhook_id) <= 100 or not signature:
        raise AppError(400, "WEBHOOK_INVALID", "Webhook headers are missing or invalid.")


async def receive(
    db, settings, trace_id, connector_id, body: bytes, topic: str, webhook_id: str, signature: str
) -> dict:
    """Verify the HMAC, dedupe the delivery, then act on the topic (after `check_delivery`)."""
    async with db.sessions.begin() as session:
        connector = await connectors.webhook_connector(session, connector_id)
    if connector is None:
        raise AppError(401, "WEBHOOK_UNVERIFIED", "Webhook could not be verified.")
    expected = base64.b64encode(
        hmac.new(_secret(settings, dict(connector)), body, hashlib.sha256).digest()
    ).decode()
    if not hmac.compare_digest(expected, signature):
        raise AppError(401, "WEBHOOK_UNVERIFIED", "Webhook could not be verified.")
    workspace = connector["workspace_id"]
    async with db.transaction(workspace) as session:
        fresh = await webhooks.insert_receipt(session, workspace, connector_id, webhook_id, topic)
        if fresh is None:
            return {"received": True, "duplicate": True}
        if topic in GDPR:
            await webhooks.insert_gdpr_request(
                session,
                workspace,
                connector_id,
                topic,
                webhook_id,
                datetime.now(UTC) + timedelta(days=30),
            )
        elif topic == "app/uninstalled":
            await connectors.revoke(session, workspace, connector_id)
        else:
            await connectors.mark_sync_due(session, workspace, connector_id)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=None,
            action="shopify.webhook_received",
            trace_id=trace_id,
            entity_type="connector",
            entity_id=str(connector_id),
            after={"topic": topic},
        )
    return {"received": True, "duplicate": False}
