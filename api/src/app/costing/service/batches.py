"""Costing service used by other contexts: a closed purchase order becomes a period-method
COGS batch at landed unit cost (F-C11, CALC-086), with purchase-order lineage."""

from datetime import date
from decimal import Decimal

from sqlalchemy import text


async def create_po_batch(
    session,
    workspace,
    variant_id,
    receipt_date: date,
    unit_cost: Decimal,
    currency: str,
    units: int,
    purchase_order_id,
    comment: str,
):
    return (
        await session.execute(
            text("""
        INSERT INTO cost.cost_batch (workspace_id, variant_id, method, receipt_date,
          units_received, unit_cost, currency, source, purchase_order_id, comment)
        VALUES (:ws, :v, 'period', :day, :units, :cost, :currency, 'purchase_order', :po, :comment)
        RETURNING id"""),
            {
                "ws": workspace,
                "v": variant_id,
                "day": receipt_date,
                "units": units,
                "cost": unit_cost,
                "currency": currency,
                "po": purchase_order_id,
                "comment": comment,
            },
        )
    ).scalar_one()
