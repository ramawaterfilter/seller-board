"""Purchase orders (SCR-061) and inbound shipments (SCR-063)."""

from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.inventory.api.common import READ, WRITE, money, num
from app.inventory.api.schemas import CloseBody, OrderBody, OrderPatch, ReceiveBody
from app.inventory.service import purchase_orders as service
from app.platform.http.deps import database, selected_workspace

router = APIRouter(prefix="/inventory", tags=["inventory"])


def order_out(o: dict) -> dict:
    cur, done = o["currency"], o["status"] in ("received", "closed")
    shipped = sum(x["shipped_qty"] for x in o["lines"])
    received = sum(x["received_qty"] for x in o["lines"])
    out = {k: v for k, v in o.items() if k not in ("freight", "lines")}
    out["freight"] = money(o["freight"], cur)
    out["lines"] = [
        {
            **{k: v for k, v in x.items() if k != "unit_price"},
            "unit_price": money(x["unit_price"], cur),
            "discrepancy": x["received_qty"] - x["shipped_qty"] if done else None,
        }
        for x in o["lines"]
    ]
    value = sum((Decimal(x["unit_price"]) * x["qty"] for x in o["lines"]), Decimal(0))
    out["value"] = money(value, cur)
    out["units"] = sum(x["qty"] for x in o["lines"])
    out["shipped_units"], out["received_units"] = shipped, received
    out["pct_received"] = num(Decimal(received) / shipped) if shipped else None
    return out


@router.get("/purchase-orders")
async def list_orders(
    request: Request, status: str = "", workspace=Depends(selected_workspace), user=Depends(READ)
):
    orders = await service.list_orders(database(request), workspace, status)
    return {"items": [order_out(o) for o in orders]}


@router.get("/shipments")
async def inbound(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    """SCR-063: purchase orders on the way or being received, with % received and line
    discrepancies once receiving is complete."""
    orders = await service.inbound(database(request), workspace)
    return {"items": [order_out(o) for o in orders]}


@router.post("/purchase-orders", status_code=201)
async def create_order(
    body: OrderBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    order = await service.create(
        database(request), workspace, user["id"], request.state.trace_id, body.model_dump()
    )
    return order_out(order)


@router.patch("/purchase-orders/{order_id}")
async def update_order(
    order_id: UUID,
    body: OrderPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    order = await service.update(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        order_id,
        body.model_dump(exclude_unset=True),
    )
    return order_out(order)


@router.post("/purchase-orders/{order_id}/receive")
async def receive(
    order_id: UUID,
    body: ReceiveBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Record received units per line (partial receipts allowed; over-receipt shows as a
    discrepancy) and a 'received' stock movement for reconciliation (CALC-040)."""
    order = await service.receive(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        order_id,
        body.revision,
        [r.model_dump() for r in body.lines],
    )
    return order_out(order)


@router.post("/purchase-orders/{order_id}/close")
async def close(
    order_id: UUID,
    body: CloseBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """F-C11 / CALC-086: freight is allocated over received units into a landed unit cost and
    each received line becomes a period-method COGS batch dated today."""
    order = await service.close(
        database(request), workspace, user["id"], request.state.trace_id, order_id, body.revision
    )
    return order_out(order)
