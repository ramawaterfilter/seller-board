"""CON-32 courier / 3PL file import and matching (spec §3.8; CALC-105, CALC-104).

One upload is for one store: matching looks at that store's orders, and charges that stay
unmatched are booked on that store as unallocated logistics cost (never dropped). Matching
runs for the new rows and retries every unmatched row of the store on each import.
ponytail: the nightly `courier.match` retry and the 60-day window arrive with the worker
(M9); per-row lookups are fine for file sizes up to the 50k-row limit.
"""

import hashlib
import json
from collections import defaultdict
from decimal import Decimal

from app.errors import AppError
from app.ingestion.connectors.courier import parse as courier
from app.ingestion.repo import courier as repo
from app.ledger.service import records as ledger_records
from app.platform.audit import append_audit


class ImportRejected(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _json(row: dict) -> dict:
    return {k: (None if v is None else str(v)) for k, v in row.items()}


async def import_file(
    session, workspace, store: dict, provider: str, file_name: str, content: str, user_id
) -> dict:
    parsed = courier.parse(content, store["currency"])
    if parsed.errors:
        raise ImportRejected("VALIDATION_ERROR", "; ".join(parsed.errors[:5]))
    if not parsed.rows:
        raise ImportRejected("VALIDATION_ERROR", "The file has no charge lines.")
    digest = hashlib.sha256(content.encode()).hexdigest()
    file_id = await repo.insert_file(
        session,
        {
            "ws": workspace,
            "store": store["id"],
            "provider": provider,
            "name": file_name,
            "sha": digest,
            "rows": json.dumps([_json(r) for r in parsed.rows]),
            "dropped": parsed.dropped_columns,
            "user": user_id,
        },
    )
    if file_id is None:
        raise ImportRejected("FILE_ALREADY_IMPORTED", "This exact file was already imported.")
    by_invoice: dict[str, list[dict]] = defaultdict(list)
    for row in parsed.rows:
        by_invoice[row["invoice_no"]].append(row)
    new_ids, duplicates, invoices = [], 0, []
    for invoice_no, rows in by_invoice.items():
        invoice_id = await repo.upsert_invoice(
            session,
            {
                "ws": workspace,
                "store": store["id"],
                "provider": provider,
                "no": invoice_no,
                "day": rows[0]["invoice_date"],
                "total": parsed.invoice_totals.get(invoice_no),
                "currency": rows[0]["currency"],
                "file": file_id,
            },
        )
        for row in rows:
            charge = await repo.insert_charge(
                session,
                {
                    **row,
                    "ws": workspace,
                    "store": store["id"],
                    "invoice": invoice_id,
                    "file": file_id,
                    "provider": provider,
                    "hash": courier.line_hash(row),
                },
            )
            if charge is None:
                duplicates += 1
            else:
                new_ids.append(charge)
        invoices.append(await _foot(session, workspace, invoice_id))
    await match_store(session, workspace, store["id"])
    counts = await repo.status_counts(session, workspace, new_ids)
    return {
        "file_id": file_id,
        "rows": len(new_ids),
        "duplicates": duplicates,
        "by_status": {r["match_status"]: r["n"] for r in counts},
        "invoices": invoices,
        "dropped_columns": parsed.dropped_columns,
    }


async def _foot(session, workspace, invoice_id) -> dict:
    """Spec §3.8 invoice footing: Σ lines vs the header total (± 1.00); unbalanced invoices
    are held (their rows are not applied) and raise COURIER_INVOICE_UNBALANCED."""
    row = await repo.invoice_line_sum(session, workspace, invoice_id)
    status, variance = courier.footing(Decimal(row["line_sum"]), row["invoice_total"])
    await repo.set_footing(session, workspace, invoice_id, row["line_sum"], variance, status)
    return {
        "invoice_no": row["invoice_no"],
        "footing_status": status,
        "variance": None if variance is None else format(variance.quantize(Decimal("0.0001")), "f"),
        "currency": row["currency"],
    }


async def candidates(session, workspace, store_id, awb, ref) -> tuple[set, set]:
    awb_orders = set()
    if awb:
        awb_orders = await repo.orders_by_awb(session, workspace, store_id, awb)
    ref_orders = set()
    if ref:
        ref_orders = await repo.orders_by_ref(session, workspace, store_id, ref)
    return awb_orders, ref_orders


async def remember_awb(session, workspace, store_id, order_id, awb, provider) -> None:
    if awb:
        await ledger_records.remember_awb(session, workspace, store_id, order_id, awb, provider)


async def match_store(session, workspace, store_id) -> None:
    """Spec §3.8 steps 1-3 for every unmatched or ambiguous row of the store. Rows matched by
    reference teach their AWB to ledger.fulfilment_tracking, so later AWB-only re-bills
    (RTO, weight) find the order."""
    rows = await repo.open_charges(session, workspace, store_id)
    for row in rows:
        awb_orders, ref_orders = await candidates(
            session, workspace, store_id, row["awb"], row["order_ref"]
        )
        status, method, order_id = courier.match(awb_orders, ref_orders)
        await repo.set_match(session, workspace, row["id"], status, method, order_id)
        if order_id is not None:
            await remember_awb(
                session, workspace, store_id, order_id, row["awb"], row["provider_code"]
            )


# ---- use cases behind api/courier.py --------------------------------------------------------
async def upload(db, workspace, actor, trace_id, store_id, provider, file_name, content) -> dict:
    async with db.transaction(workspace) as session:
        store = await repo.store(session, workspace, store_id)
        if store is None:
            raise AppError(404, "NOT_FOUND", "Store was not found.")
        try:
            result = await import_file(
                session, workspace, dict(store), provider, file_name, content, actor
            )
        except ImportRejected as rejected:
            status = {"FILE_ALREADY_IMPORTED": 409, "VALIDATION_ERROR": 400}.get(rejected.code, 422)
            raise AppError(status, rejected.code, rejected.message) from None
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action="courier.file_imported",
            trace_id=trace_id,
            entity_type="courier_file",
            entity_id=str(result["file_id"]),
            after={
                "provider_code": provider,
                "file_name": file_name,
                "rows": result["rows"],
                "duplicates": result["duplicates"],
                "dropped_columns": result["dropped_columns"],
            },
        )
    return result


async def charges(db, workspace, match_status: str):
    """-> (latest 500 rows, counts by status, held invoices); `open` = unmatched + ambiguous."""
    statuses = (
        ["unmatched", "ambiguous"]
        if match_status == "open"
        else [match_status]
        if match_status
        else None
    )
    async with db.transaction(workspace) as session:
        rows = await repo.charges(session, workspace, statuses)
        summary = await repo.summary(session, workspace)
        held = await repo.held_invoices(session, workspace)
    return rows, summary, held


async def review(db, workspace, actor, trace_id, charge_id, revision, action, order_ref):
    """Manual match by order reference (spec §3.8 step 5), dispute, ignore or reopen."""
    async with db.transaction(workspace) as session:
        row = await repo.lock_charge(session, workspace, charge_id)
        if row is None:
            raise AppError(404, "NOT_FOUND", "Charge was not found.")
        if row["revision"] != revision:
            raise AppError(409, "REVISION_CONFLICT", "Charge changed. Refresh before trying again.")
        status, method, order = row["match_status"], None, row["matched_order_id"]
        if action == "match":
            ref = courier.normalise_ref(order_ref)
            if not ref:
                raise AppError(400, "VALIDATION_ERROR", "Give the order reference to match.")
            _, found = await candidates(session, workspace, row["store_id"], None, ref)
            if len(found) != 1:
                raise AppError(
                    400,
                    "VALIDATION_ERROR",
                    "That reference does not name exactly one order of this store.",
                )
            status, method, order = "manual", "manual", next(iter(found))
        elif action == "dispute":
            status = "disputed"
        elif action == "ignore":
            status, order = "ignored", None
        else:
            status, order = "unmatched", None
        updated = await repo.review(session, workspace, charge_id, status, method, order)
        if action == "match":
            await remember_awb(
                session, workspace, row["store_id"], order, row["awb"], row["provider_code"]
            )
        if action == "reopen":
            await match_store(session, workspace, row["store_id"])
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=actor,
            action=f"courier.charge_{action}",
            trace_id=trace_id,
            entity_type="courier_charge",
            entity_id=str(updated),
            before={"match_status": row["match_status"]},
            after={
                "match_status": status,
                "order_ref": order_ref if action == "match" else None,
            },
        )
        return await repo.charge(session, workspace, charge_id)
