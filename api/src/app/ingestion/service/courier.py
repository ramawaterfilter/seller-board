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

from app.ingestion.connectors.courier import parse as courier
from sqlalchemy import text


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
    file_id = (
        await session.execute(
            text("""
        INSERT INTO ing.courier_file (workspace_id, store_id, provider_code, file_name,
          file_sha256, rows, dropped_columns, uploaded_by)
        VALUES (:ws, :store, :provider, :name, :sha, CAST(:rows AS jsonb), :dropped, :user)
        ON CONFLICT (workspace_id, file_sha256) DO NOTHING RETURNING id"""),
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
    ).scalar_one_or_none()
    if file_id is None:
        raise ImportRejected("FILE_ALREADY_IMPORTED", "This exact file was already imported.")
    by_invoice: dict[str, list[dict]] = defaultdict(list)
    for row in parsed.rows:
        by_invoice[row["invoice_no"]].append(row)
    new_ids, duplicates, invoices = [], 0, []
    for invoice_no, rows in by_invoice.items():
        invoice_id = (
            await session.execute(
                text("""
            INSERT INTO ing.courier_invoice (workspace_id, store_id, provider_code, invoice_no,
              invoice_date, invoice_total, currency, file_id)
            VALUES (:ws, :store, :provider, :no, :day, :total, :currency, :file)
            ON CONFLICT (workspace_id, provider_code, invoice_no) DO UPDATE
              SET invoice_total = coalesce(EXCLUDED.invoice_total,
                                           ing.courier_invoice.invoice_total),
                  updated_at = now()
            RETURNING id"""),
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
        ).scalar_one()
        for row in rows:
            charge = (
                await session.execute(
                    text("""
                INSERT INTO ing.courier_charge (workspace_id, store_id, courier_invoice_id, file_id,
                  provider_code, invoice_no, invoice_date, awb, order_ref, forward_charge,
                  return_charge, cod_charge, rto_charge, other_charge, other_charge_label,
                  gst_on_charges, currency, charged_weight_g, declared_weight_g, zone,
                  payment_type, shipment_status, pickup_date, closed_date, line_hash)
                VALUES (:ws, :store, :invoice, :file, :provider, :invoice_no, :invoice_date, :awb,
                  :order_ref, :forward_charge, :return_charge, :cod_charge, :rto_charge,
                  :other_charge, :other_charge_label, :gst_on_charges, :currency,
                  :charged_weight_g, :declared_weight_g, :zone, :payment_type, :shipment_status,
                  :pickup_date, :closed_date, :hash)
                ON CONFLICT (workspace_id, provider_code, invoice_no, line_hash) DO NOTHING
                RETURNING id"""),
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
            ).scalar_one_or_none()
            if charge is None:
                duplicates += 1
            else:
                new_ids.append(charge)
        invoices.append(await _foot(session, workspace, invoice_id))
    await match_store(session, workspace, store["id"])
    counts = (
        (
            await session.execute(
                text("""
        SELECT match_status, count(*) AS n FROM ing.courier_charge
        WHERE workspace_id = :ws AND id = ANY(:ids) GROUP BY match_status"""),
                {"ws": workspace, "ids": new_ids},
            )
        )
        .mappings()
        .all()
    )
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
    row = (
        (
            await session.execute(
                text("""
        SELECT i.invoice_no, i.invoice_total, i.currency,
               coalesce(sum(c.forward_charge + c.return_charge + c.cod_charge + c.rto_charge
                            + c.other_charge + c.gst_on_charges), 0) AS line_sum
        FROM ing.courier_invoice i LEFT JOIN ing.courier_charge c ON c.courier_invoice_id = i.id
        WHERE i.id = :id AND i.workspace_id = :ws GROUP BY i.id"""),
                {"id": invoice_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )
    status, variance = courier.footing(Decimal(row["line_sum"]), row["invoice_total"])
    await session.execute(
        text("""
        UPDATE ing.courier_invoice SET line_sum = :sum, variance = :variance,
          footing_status = :status, updated_at = now()
        WHERE id = :id AND workspace_id = :ws"""),
        {
            "sum": row["line_sum"],
            "variance": variance,
            "status": status,
            "id": invoice_id,
            "ws": workspace,
        },
    )
    return {
        "invoice_no": row["invoice_no"],
        "footing_status": status,
        "variance": None if variance is None else format(variance.quantize(Decimal("0.0001")), "f"),
        "currency": row["currency"],
    }


async def candidates(session, workspace, store_id, awb, ref) -> tuple[set, set]:
    awb_orders = set()
    if awb:
        awb_orders = set(
            (
                await session.execute(
                    text("""
            SELECT DISTINCT order_id FROM ledger.fulfilment_tracking
            WHERE workspace_id = :ws AND store_id = :store AND awb = :awb"""),
                    {"ws": workspace, "store": store_id, "awb": awb},
                )
            ).scalars()
        )
    ref_orders = set()
    if ref:
        ref_orders = set(
            (
                await session.execute(
                    text("""
            SELECT id FROM ledger.order_header
            WHERE workspace_id = :ws AND store_id = :store
              AND upper(ltrim(external_order_id, '#')) = :ref"""),
                    {"ws": workspace, "store": store_id, "ref": ref},
                )
            ).scalars()
        )
    return awb_orders, ref_orders


async def remember_awb(session, workspace, store_id, order_id, awb, provider) -> None:
    if awb:
        await session.execute(
            text("""
            INSERT INTO ledger.fulfilment_tracking (workspace_id, store_id, order_id, awb,
              provider_code, source)
            VALUES (:ws, :store, :order, :awb, :provider, 'courier_file')
            ON CONFLICT (store_id, awb, order_id) DO NOTHING"""),
            {
                "ws": workspace,
                "store": store_id,
                "order": order_id,
                "awb": awb,
                "provider": provider,
            },
        )


async def match_store(session, workspace, store_id) -> None:
    """Spec §3.8 steps 1-3 for every unmatched or ambiguous row of the store. Rows matched by
    reference teach their AWB to ledger.fulfilment_tracking, so later AWB-only re-bills
    (RTO, weight) find the order."""
    rows = (
        (
            await session.execute(
                text("""
        SELECT id, awb, order_ref, provider_code FROM ing.courier_charge
        WHERE workspace_id = :ws AND store_id = :store
          AND match_status IN ('unmatched', 'ambiguous')
        ORDER BY (order_ref IS NULL), first_seen_at"""),
                {"ws": workspace, "store": store_id},
            )
        )
        .mappings()
        .all()
    )
    for row in rows:
        awb_orders, ref_orders = await candidates(
            session, workspace, store_id, row["awb"], row["order_ref"]
        )
        status, method, order_id = courier.match(awb_orders, ref_orders)
        await session.execute(
            text("""
            UPDATE ing.courier_charge SET match_status = :status, match_method = :method,
              matched_order_id = CAST(:order AS uuid),
              matched_at = CASE WHEN CAST(:order AS uuid) IS NULL THEN NULL ELSE now() END,
              updated_at = now()
            WHERE id = :id AND workspace_id = :ws"""),
            {
                "status": status,
                "method": method,
                "order": order_id,
                "id": row["id"],
                "ws": workspace,
            },
        )
        if order_id is not None:
            await remember_awb(
                session, workspace, store_id, order_id, row["awb"], row["provider_code"]
            )
