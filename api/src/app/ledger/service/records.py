"""Ledger rows other contexts set inside their own transaction: fee-code classification
(costing, SCR-032) and courier AWB links (ingestion courier files). The caller passes its
session; audit rows stay with the caller."""

from app.ledger.repo import events, orders


async def classify_fee(session, workspace, taxonomy_id, pnl_line: str, actor):
    return await events.classify_fee(session, workspace, taxonomy_id, pnl_line, actor)


async def remember_awb(session, workspace, store_id, order_id, awb, provider) -> None:
    await orders.remember_awb(session, workspace, store_id, order_id, awb, provider)
