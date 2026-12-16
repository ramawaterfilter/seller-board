"""Shopify webhook receiver (WP-12; CON-05 S23 / S24). No session: the HMAC is the credential;
verification, dedupe and topic handling live in `service/webhooks.py`."""

from uuid import UUID

from app.ingestion.service import webhooks as service
from app.platform.http.deps import database
from fastapi import APIRouter, Request

router = APIRouter(prefix="/webhooks/shopify", tags=["Shopify webhooks"])


@router.post("/{connector_id}")
async def receive(connector_id: UUID, request: Request):
    body = await request.body()
    topic = request.headers.get("x-shopify-topic", "")
    webhook_id = request.headers.get("x-shopify-webhook-id", "")
    signature = request.headers.get("x-shopify-hmac-sha256", "")
    service.check_delivery(body, topic, webhook_id, signature)
    return await service.receive(
        database(request),
        request.app.state.settings,
        request.state.trace_id,
        connector_id,
        body,
        topic,
        webhook_id,
        signature,
    )
