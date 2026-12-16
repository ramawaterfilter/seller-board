"""Purchase orders (SCR-061) and inbound shipments (SCR-063): draft -> ordered -> shipped ->
received -> closed (or cancelled). Revisioned and audited; nothing is sent to a supplier.
Closing turns received lines into landed-cost COGS batches (F-C11, CALC-086)."""

from datetime import date
from decimal import Decimal

from app.costing.service.batches import create_po_batch
from app.errors import AppError
from app.inventory.domain import planner as calc
from app.inventory.repo import purchase_orders as repo
from app.platform.audit import append_audit
from app.profit.service import report

TRANSITIONS = {"ordered": {"draft"}, "shipped": {"ordered"}, "cancelled": {"draft", "ordered"}}


async def _order(session, workspace, order_id) -> dict:
    row = await repo.header(session, workspace, order_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Purchase order was not found.")
    lines = await repo.lines(session, workspace, order_id)
    return {**dict(row), "lines": [dict(x) for x in lines]}


async def _orders(session, workspace, where: str, params: dict) -> list[dict]:
    ids = await repo.ids(session, workspace, where, params)
    return [await _order(session, workspace, i) for i in ids]


async def _today(session, workspace) -> date:
    """The workspace's local business day: purchase-order and receipt dates are local days."""
    return report.today_in(await repo.workspace_timezone(session, workspace))


async def _audit(session, trace_id, workspace, actor, action, order_id, **kw):
    await append_audit(
        session,
        workspace_id=workspace,
        actor_user_id=actor,
        action=action,
        trace_id=trace_id,
        entity_type="purchase_order",
        entity_id=str(order_id),
        **kw,
    )


async def _lock_order(session, workspace, order_id, revision):
    row = await repo.lock(session, workspace, order_id)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Purchase order was not found.")
    if row["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "Purchase order changed. Refresh first.")
    return row


async def list_orders(db, workspace, status: str) -> list[dict]:
    async with db.transaction(workspace) as session:
        return await _orders(
            session,
            workspace,
            "AND (:status = '' OR status = :status) ORDER BY created_at DESC LIMIT 200",
            {"status": status},
        )


async def inbound(db, workspace) -> list[dict]:
    async with db.transaction(workspace) as session:
        return await _orders(
            session,
            workspace,
            "AND status IN ('shipped', 'received') ORDER BY expected_on NULLS LAST",
            {},
        )


async def create(db, workspace, actor, trace_id, body: dict) -> dict:
    """body: number?, supplier_id, warehouse_id, currency, freight, expected_on, notes and
    lines [{variant_id, qty, unit_price}]; amounts are decimal strings."""
    variants = [x["variant_id"] for x in body["lines"]]
    if len(set(variants)) != len(variants):
        raise AppError(400, "VALIDATION_ERROR", "Each product may appear once per order.")
    async with db.transaction(workspace) as session:
        found = await repo.count_known(
            session, workspace, body["supplier_id"], body["warehouse_id"], variants
        )
        if found != 2 + len(variants):
            raise AppError(404, "NOT_FOUND", "Supplier, warehouse or product was not found.")
        number = body["number"]
        if not number:
            n = await repo.next_sequence(session, workspace)
            number = f"PO-{await _today(session, workspace):%Y%m%d}-{n:03d}"
        if await repo.number_taken(session, workspace, number):
            raise AppError(409, "PO_NUMBER_EXISTS", "A purchase order with this number exists.")
        po = await repo.insert(
            session,
            {
                "ws": workspace,
                "n": number,
                "s": body["supplier_id"],
                "w": body["warehouse_id"],
                "c": body["currency"],
                "f": Decimal(body["freight"]),
                "e": body["expected_on"],
                "notes": body["notes"],
                "user": actor,
            },
        )
        for x in body["lines"]:
            await repo.insert_line(
                session,
                {
                    "ws": workspace,
                    "po": po,
                    "v": x["variant_id"],
                    "q": x["qty"],
                    "p": Decimal(x["unit_price"]),
                },
            )
        await _audit(
            session,
            trace_id,
            workspace,
            actor,
            "inventory.purchase_order_created",
            po,
            after={"number": number, "lines": len(body["lines"])},
        )
        return await _order(session, workspace, po)


async def update(db, workspace, actor, trace_id, order_id, patch: dict) -> dict:
    """patch: the fields sent (exclude_unset) including the required revision."""
    changes = {k: v for k, v in patch.items() if k != "revision"}
    if not changes:
        raise AppError(400, "NO_CHANGES", "Supply at least one field to change.")
    async with db.transaction(workspace) as session:
        po = await _lock_order(session, workspace, order_id, patch["revision"])
        if po["status"] in ("closed", "cancelled"):
            raise AppError(422, "PO_LOCKED", "Closed or cancelled orders cannot change.")
        status = changes.get("status")
        if status and po["status"] not in TRANSITIONS[status]:
            raise AppError(
                422, "PO_TRANSITION", f"An order in {po['status']} cannot become {status}."
            )
        if "freight" in changes:
            changes["freight"] = Decimal(changes["freight"])
        today = await _today(session, workspace)
        await repo.update(session, workspace, order_id, changes, status, today)
        if status == "shipped":  # everything ordered is on the way unless receiving differs
            await repo.ship_all_lines(session, workspace, order_id)
        await _audit(
            session,
            trace_id,
            workspace,
            actor,
            "inventory.purchase_order_updated",
            order_id,
            before={"status": po["status"]},
            after={k: str(v) for k, v in changes.items()},
        )
        return await _order(session, workspace, order_id)


async def receive(db, workspace, actor, trace_id, order_id, revision: int, receipts) -> dict:
    """receipts: [{line_id, qty}]. Partial receipts are allowed; over-receipt shows as a
    discrepancy. Each receipt writes a 'received' stock movement (CALC-040)."""
    async with db.transaction(workspace) as session:
        po = await _lock_order(session, workspace, order_id, revision)
        if po["status"] not in ("shipped", "received"):
            raise AppError(422, "PO_TRANSITION", "Only shipped orders can be received.")
        lines = {x["id"]: x for x in (await _order(session, workspace, order_id))["lines"]}
        today = await _today(session, workspace)
        for r in receipts:
            line = lines.get(r["line_id"])
            if line is None:
                raise AppError(404, "NOT_FOUND", "Order line was not found.")
            await repo.add_received(session, workspace, r["line_id"], r["qty"])
            await repo.insert_received_movement(
                session,
                {
                    "ws": workspace,
                    "wh": po["warehouse_id"],
                    "today": today,
                    "v": line["variant_id"],
                    "q": r["qty"],
                    "ref": po["number"],
                    "line": r["line_id"],
                    "user": actor,
                },
            )
        done = await repo.fully_received(session, workspace, order_id)
        await repo.set_status(session, workspace, order_id, "received" if done else "shipped")
        await _audit(
            session,
            trace_id,
            workspace,
            actor,
            "inventory.purchase_order_received",
            order_id,
            after={str(r["line_id"]): r["qty"] for r in receipts},
        )
        return await _order(session, workspace, order_id)


async def close(db, workspace, actor, trace_id, order_id, revision: int) -> dict:
    """F-C11 / CALC-086: freight is allocated over received units into a landed unit cost and
    each received line becomes a period-method COGS batch dated today."""
    async with db.transaction(workspace) as session:
        po = await _lock_order(session, workspace, order_id, revision)
        if po["status"] not in ("shipped", "received"):
            raise AppError(422, "PO_TRANSITION", "Only shipped or received orders can be closed.")
        lines = [
            x
            for x in (await _order(session, workspace, order_id))["lines"]
            if x["received_qty"] > 0
        ]
        if not lines:
            raise AppError(422, "PO_NOTHING_RECEIVED", "Receive at least one unit before closing.")
        today = await _today(session, workspace)
        landed = calc.landed_costs(
            [x["received_qty"] for x in lines],
            [Decimal(x["unit_price"]) for x in lines],
            Decimal(po["freight"]),
        )
        for x, unit in zip(lines, landed, strict=True):
            batch = await create_po_batch(
                session,
                workspace,
                x["variant_id"],
                today,
                unit,
                po["currency"],
                x["received_qty"],
                order_id,
                f"{po['number']} landed cost",
            )
            await repo.set_line_batch(session, workspace, x["id"], batch)
        await repo.close(session, workspace, order_id, today)
        await _audit(
            session,
            trace_id,
            workspace,
            actor,
            "inventory.purchase_order_closed",
            order_id,
            after={"batches": len(lines)},
        )
        return await _order(session, workspace, order_id)
