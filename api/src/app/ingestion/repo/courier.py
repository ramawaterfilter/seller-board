"""CON-32 courier / 3PL actuals: ing.courier_file, ing.courier_invoice, ing.courier_charge, and
the order lookups used for matching (ledger.order_header, ledger.fulfilment_tracking)."""

from sqlalchemy import text

CHARGE_COLUMNS = (
    "c.id, c.store_id, c.provider_code, c.invoice_no, c.invoice_date, c.awb, c.order_ref, "
    "c.forward_charge, c.return_charge, c.cod_charge, c.rto_charge, c.other_charge, "
    "c.gst_on_charges, c.currency, c.shipment_status, c.match_status, c.match_method, "
    "c.matched_order_id, h.external_order_id AS matched_order, i.footing_status, c.revision"
)


async def store(session, workspace, store_id):
    return (
        (
            await session.execute(
                text("""
            SELECT id, currency FROM ws.store WHERE id = :id AND workspace_id = :ws"""),
                {"id": store_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


# ---- import ---------------------------------------------------------------------------------
async def insert_file(session, params: dict):
    """-> file id, or None when this exact file (sha256) was already imported."""
    return (
        await session.execute(
            text("""
        INSERT INTO ing.courier_file (workspace_id, store_id, provider_code, file_name,
          file_sha256, rows, dropped_columns, uploaded_by)
        VALUES (:ws, :store, :provider, :name, :sha, CAST(:rows AS jsonb), :dropped, :user)
        ON CONFLICT (workspace_id, file_sha256) DO NOTHING RETURNING id"""),
            params,
        )
    ).scalar_one_or_none()


async def upsert_invoice(session, params: dict):
    return (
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
            params,
        )
    ).scalar_one()


async def insert_charge(session, params: dict):
    """-> charge id, or None for a line already imported (same invoice and line hash)."""
    return (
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
            params,
        )
    ).scalar_one_or_none()


async def status_counts(session, workspace, ids: list):
    return (
        (
            await session.execute(
                text("""
        SELECT match_status, count(*) AS n FROM ing.courier_charge
        WHERE workspace_id = :ws AND id = ANY(:ids) GROUP BY match_status"""),
                {"ws": workspace, "ids": ids},
            )
        )
        .mappings()
        .all()
    )


async def invoice_line_sum(session, workspace, invoice_id):
    return (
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


async def set_footing(session, workspace, invoice_id, line_sum, variance, status: str) -> None:
    await session.execute(
        text("""
        UPDATE ing.courier_invoice SET line_sum = :sum, variance = :variance,
          footing_status = :status, updated_at = now()
        WHERE id = :id AND workspace_id = :ws"""),
        {
            "sum": line_sum,
            "variance": variance,
            "status": status,
            "id": invoice_id,
            "ws": workspace,
        },
    )


# ---- matching -------------------------------------------------------------------------------
async def orders_by_awb(session, workspace, store_id, awb) -> set:
    return set(
        (
            await session.execute(
                text("""
            SELECT DISTINCT order_id FROM ledger.fulfilment_tracking
            WHERE workspace_id = :ws AND store_id = :store AND awb = :awb"""),
                {"ws": workspace, "store": store_id, "awb": awb},
            )
        ).scalars()
    )


async def orders_by_ref(session, workspace, store_id, ref) -> set:
    return set(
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


async def remember_awb(session, workspace, store_id, order_id, awb, provider) -> None:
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


async def open_charges(session, workspace, store_id):
    return (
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


async def set_match(session, workspace, charge_id, status, method, order_id) -> None:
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
            "id": charge_id,
            "ws": workspace,
        },
    )


# ---- review queue ---------------------------------------------------------------------------
async def charges(session, workspace, statuses: list | None):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {CHARGE_COLUMNS} FROM ing.courier_charge c
            JOIN ing.courier_invoice i ON i.id = c.courier_invoice_id
            LEFT JOIN ledger.order_header h ON h.id = c.matched_order_id
            WHERE c.workspace_id = :ws AND (CAST(:statuses AS text[]) IS NULL
                                            OR c.match_status = ANY(CAST(:statuses AS text[])))
            ORDER BY c.invoice_date DESC, c.invoice_no, c.id LIMIT 500"""),
                {"ws": workspace, "statuses": statuses},
            )
        )
        .mappings()
        .all()
    )


async def summary(session, workspace):
    return (
        (
            await session.execute(
                text("""
            SELECT match_status, count(*) AS n FROM ing.courier_charge
            WHERE workspace_id = :ws GROUP BY match_status"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def held_invoices(session, workspace):
    return (
        (
            await session.execute(
                text("""
            SELECT invoice_no, provider_code, invoice_date, variance, currency
            FROM ing.courier_invoice WHERE workspace_id = :ws AND footing_status = 'unbalanced'
            ORDER BY invoice_date DESC"""),
                {"ws": workspace},
            )
        )
        .mappings()
        .all()
    )


async def lock_charge(session, workspace, charge_id):
    return (
        (
            await session.execute(
                text("""
            SELECT id, store_id, awb, provider_code, match_status, matched_order_id, revision
            FROM ing.courier_charge WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
                {"id": charge_id, "ws": workspace},
            )
        )
        .mappings()
        .one_or_none()
    )


async def review(session, workspace, charge_id, status, method, order_id):
    """A person's decision; bumps the revision. -> charge id."""
    return (
        await session.execute(
            text("""
            UPDATE ing.courier_charge SET match_status = :status,
              match_method = CASE WHEN :status = 'disputed' THEN match_method ELSE :method END,
              matched_order_id = CAST(:order AS uuid),
              matched_at = CASE WHEN CAST(:order AS uuid) IS NULL THEN NULL ELSE now() END,
              revision = revision + 1, updated_at = now()
            WHERE id = :id AND workspace_id = :ws RETURNING id"""),
            {
                "status": status,
                "method": method,
                "order": order_id,
                "id": charge_id,
                "ws": workspace,
            },
        )
    ).scalar_one()


async def charge(session, workspace, charge_id):
    return (
        (
            await session.execute(
                text(f"""
            SELECT {CHARGE_COLUMNS} FROM ing.courier_charge c
            JOIN ing.courier_invoice i ON i.id = c.courier_invoice_id
            LEFT JOIN ledger.order_header h ON h.id = c.matched_order_id
            WHERE c.id = :id AND c.workspace_id = :ws"""),
                {"id": charge_id, "ws": workspace},
            )
        )
        .mappings()
        .one()
    )
