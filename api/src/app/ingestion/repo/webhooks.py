# ruff: noqa: E501
"""ing.webhook_receipt (delivery dedupe by X-Shopify-Webhook-Id) and ing.gdpr_request (GDPR
topics to answer within 30 days). Only topic and ids are stored, never a webhook body."""

from sqlalchemy import text


async def insert_receipt(session, workspace, connector_id, webhook_id: str, topic: str):
    """-> webhook id when new, None for a duplicate delivery."""
    return (
        await session.execute(
            text("""INSERT INTO ing.webhook_receipt (workspace_id, connector_id, webhook_id, topic)
                        VALUES (:ws, :c, :w, :t) ON CONFLICT DO NOTHING RETURNING webhook_id"""),
            {"ws": workspace, "c": connector_id, "w": webhook_id, "t": topic},
        )
    ).scalar_one_or_none()


async def insert_gdpr_request(session, workspace, connector_id, topic, webhook_id, due) -> None:
    await session.execute(
        text("""INSERT INTO ing.gdpr_request (workspace_id, connector_id, topic, webhook_id, due_by)
                        VALUES (:ws, :c, :t, :w, :due) ON CONFLICT DO NOTHING"""),
        {"ws": workspace, "c": connector_id, "t": topic, "w": webhook_id, "due": due},
    )


async def gdpr_requests(session, workspace, connector_id):
    return (
        (
            await session.execute(
                text("""SELECT id, topic, received_at, due_by, handled_at, notes
                        FROM ing.gdpr_request WHERE connector_id = :c AND workspace_id = :ws
                        ORDER BY received_at DESC"""),
                {"c": connector_id, "ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def mark_gdpr_handled(session, workspace, connector_id, request_id, user_id, notes: str):
    """-> request id, or None when no open request matches."""
    return (
        await session.execute(
            text("""UPDATE ing.gdpr_request SET handled_at = now(), handled_by = :u, notes = :n
                        WHERE id = :id AND connector_id = :c AND workspace_id = :ws
                          AND handled_at IS NULL
                        RETURNING id"""),
            {"u": user_id, "n": notes, "id": request_id, "c": connector_id, "ws": workspace},
        )
    ).scalar_one_or_none()
