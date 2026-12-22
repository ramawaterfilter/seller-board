"""ing.upload_batch / ing.upload_record / ing.settlement / ing.fee_coverage and the upload
connector of a store (WP-23, REQ-186). Sync (run_sync); callers set
app.workspace_id and every query filters workspace_id explicitly."""

from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

ACTIVE = "b.workspace_id = :ws AND b.store_id = :store AND b.status = 'committed'"


def _rows(conn, sql: str, params: dict) -> list[dict]:
    return [dict(r) for r in conn.execute(text(sql), params).mappings()]


def lock_store(conn, store_id) -> None:
    """Serialises commits and undos of one store (duplicate keys are checked in the service)."""
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:s))"), {"s": str(store_id)})


def store(conn, workspace, store_id) -> dict | None:
    return (
        conn.execute(
            text("""SELECT id, name, channel, legal_entity_id, currency, timezone, tax_basis
                    FROM ws.store WHERE id = :id AND workspace_id = :ws AND active
                      AND channel IN ('amazon', 'walmart')"""),
            {"id": store_id, "ws": workspace},
        )
        .mappings()
        .one_or_none()
    )


def stores(conn, workspace) -> list[dict]:
    return _rows(
        conn,
        """SELECT id, name, channel, currency, timezone FROM ws.store
           WHERE workspace_id = :ws AND active AND channel IN ('amazon', 'walmart')
           ORDER BY lower(name)""",
        {"ws": workspace},
    )


def insert_connector(conn, params: dict) -> None:
    """The hidden manual source of one store (raw-first writes need an ing.connector). The 0003
    CHECKs allow only connector_code CON-05 / mode read, as the manual ad-spend connector."""
    conn.execute(
        text("""
            INSERT INTO ing.connector(id,workspace_id,store_id,connector_code,mode,status,
              api_version,config,credential_ref)
            VALUES (:id,:ws,:store,'CON-05','read','disconnected','manual',
              :config,:ref)
            ON CONFLICT DO NOTHING""").bindparams(bindparam("config", type_=JSONB)),
        params,
    )


# ---- batches and records ---------------------------------------------------------------------
def insert_batch(conn, params: dict) -> None:
    conn.execute(
        text("""
            INSERT INTO ing.upload_batch(id,workspace_id,store_id,connector_id,report_type,
              file_name,content_hash,row_count,fee_revision,created_by)
            VALUES (:id,:ws,:store,:connector,:type,:file,:hash,:rows,:fee_revision,:user)"""),
        params,
    )


def insert_records(conn, rows: list[dict]) -> None:
    if rows:
        conn.execute(
            text("""
                INSERT INTO ing.upload_record(workspace_id,batch_id,row_no,record_key,payload)
                VALUES (:ws,:batch,:row,:key,:payload)""").bindparams(
                bindparam("payload", type_=JSONB)
            ),
            rows,
        )


def batch(conn, workspace, batch_id, lock: bool = False) -> dict | None:
    rows = _rows(
        conn,
        """SELECT b.id, b.store_id, b.report_type, b.file_name, b.row_count, b.status,
             b.fee_revision, b.created_by, b.created_at, b.connector_id
           FROM ing.upload_batch b WHERE b.workspace_id = :ws AND b.id = :id"""
        + (" FOR UPDATE" if lock else ""),
        {"ws": workspace, "id": batch_id},
    )
    return rows[0] if rows else None


def batches(conn, workspace) -> list[dict]:
    """Batches newest first with the state of their latest fee-coverage attestation."""
    return _rows(
        conn,
        f"""SELECT b.id, b.store_id, s.name AS store_name, s.channel, b.report_type, b.file_name,
             b.row_count, b.status, b.created_at, u.display_name AS created_by,
             c.fee_revision AS coverage_revision,
             ({FEE_REVISION}) AS current_revision
           FROM ing.upload_batch b
           JOIN ws.store s ON s.id = b.store_id
           LEFT JOIN ws."user" u ON u.id = b.created_by
           LEFT JOIN LATERAL (SELECT fee_revision FROM ing.fee_coverage c
                              WHERE c.batch_id = b.id ORDER BY confirmed_at DESC LIMIT 1) c ON true
           WHERE b.workspace_id = :ws ORDER BY b.created_at DESC, b.id""",
        {"ws": workspace},
    )


# every fee commit and every fee undo of the store bumps its revision (mockup feeRevision)
FEE_REVISION = """SELECT count(*) + count(*) FILTER (WHERE f.status = 'undone')
                  FROM ing.upload_batch f
                  WHERE f.workspace_id = b.workspace_id AND f.store_id = b.store_id
                    AND f.report_type = 'fees'"""


def fee_revision(conn, workspace, store_id) -> int:
    return conn.execute(
        text("""SELECT count(*) + count(*) FILTER (WHERE status = 'undone')
                FROM ing.upload_batch
                WHERE workspace_id = :ws AND store_id = :store AND report_type = 'fees'"""),
        {"ws": workspace, "store": store_id},
    ).scalar_one()


def active_records(conn, workspace, store_id, report_type) -> dict[str, dict]:
    """{record key: payload} of the store's committed batches of one report type."""
    rows = conn.execute(
        text(f"""SELECT r.record_key, r.payload FROM ing.upload_record r
                 JOIN ing.upload_batch b ON b.id = r.batch_id
                 WHERE {ACTIVE} AND b.report_type = :type AND r.workspace_id = :ws"""),
        {"ws": workspace, "store": store_id, "type": report_type},
    )
    return {r.record_key: r.payload for r in rows}


def batch_records(conn, workspace, batch_id) -> list[dict]:
    return [
        r.payload
        for r in conn.execute(
            text("""SELECT payload FROM ing.upload_record
                    WHERE workspace_id = :ws AND batch_id = :b ORDER BY row_no"""),
            {"ws": workspace, "b": batch_id},
        )
    ]


def dependents(conn, workspace, store_id, batch_id) -> int:
    """Active refund / fee records referencing an order line of this orders batch."""
    return conn.execute(
        text(f"""SELECT count(*) FROM ing.upload_record r
                 JOIN ing.upload_batch b ON b.id = r.batch_id
                 WHERE {ACTIVE} AND r.workspace_id = :ws AND b.report_type IN ('refunds', 'fees')
                   AND EXISTS (SELECT 1 FROM ing.upload_record o
                               WHERE o.workspace_id = :ws AND o.batch_id = :batch
                                 AND o.payload->>'order_id' = r.payload->>'order_id'
                                 AND o.payload->>'line_id' = r.payload->>'line_id')"""),
        {"ws": workspace, "store": store_id, "batch": batch_id},
    ).scalar_one()


def ad_totals(conn, workspace, store_id, days: list) -> dict:
    """{day: net upload advertising} from active orders.ads and Advertising fee rows."""
    rows = conn.execute(
        text(f"""SELECT (r.payload->>'date')::date AS day,
                   sum(CASE WHEN b.report_type = 'orders'
                            THEN coalesce((r.payload->>'ads')::numeric, 0)
                            WHEN r.payload->>'category' = 'Advertising'
                            THEN (r.payload->>'fee_amount')::numeric ELSE 0 END) AS total
                 FROM ing.upload_record r JOIN ing.upload_batch b ON b.id = r.batch_id
                 WHERE {ACTIVE} AND r.workspace_id = :ws AND b.report_type IN ('orders', 'fees')
                   AND (r.payload->>'date')::date = ANY(CAST(:days AS date[]))
                 GROUP BY 1"""),
        {"ws": workspace, "store": store_id, "days": days},
    )
    return {r.day: r.total for r in rows}


def set_undone(conn, workspace, batch_id, user) -> None:
    conn.execute(
        text("""UPDATE ing.upload_batch SET status = 'undone', undone_by = :u, undone_at = now()
                WHERE workspace_id = :ws AND id = :id"""),
        {"ws": workspace, "id": batch_id, "u": user},
    )


# ---- settlements and fee coverage ------------------------------------------------------------
def insert_settlements(conn, rows: list[dict]) -> None:
    if rows:
        conn.execute(
            text("""
                INSERT INTO ing.settlement(workspace_id,store_id,batch_id,settlement_id,settled_on,
                  deposit,currency)
                VALUES (:ws,:store,:batch,:settlement_id,:settled_on,:deposit,:currency)"""),
            rows,
        )


def reconciliation(conn, workspace) -> list[dict]:
    """Active settlements with the sum of linked settlement_amount of active order / refund /
    fee records of the same store (mockup settlementReconciliation)."""
    return _rows(
        conn,
        """SELECT st.name AS store_name, st.channel, s.settlement_id, s.settled_on, s.deposit,
             s.currency, coalesce(m.linked, 0) AS linked, coalesce(m.n, 0) AS movement_count
           FROM ing.settlement s
           JOIN ing.upload_batch b ON b.id = s.batch_id
           JOIN ws.store st ON st.id = s.store_id
           LEFT JOIN LATERAL (
             SELECT sum((r.payload->>'settlement_amount')::numeric) AS linked, count(*) AS n
             FROM ing.upload_record r JOIN ing.upload_batch rb ON rb.id = r.batch_id
             WHERE rb.workspace_id = s.workspace_id AND rb.store_id = s.store_id
               AND rb.status = 'committed' AND rb.report_type <> 'settlements'
               AND r.payload->>'settlement_id' = s.settlement_id) m ON true
           WHERE s.workspace_id = :ws AND b.status = 'committed'
           ORDER BY s.settled_on DESC, st.name, s.settlement_id""",
        {"ws": workspace},
    )


def summary(conn, workspace) -> dict:
    return dict(
        conn.execute(
            text("""
            SELECT count(r.id) AS active_records,
              count(r.id) FILTER (WHERE b.report_type <> 'settlements'
                                    AND r.payload->>'settlement_id' IS NULL) AS unlinked_records,
              max(b.created_at) AS last_import
            FROM ing.upload_batch b LEFT JOIN ing.upload_record r ON r.batch_id = b.id
            WHERE b.workspace_id = :ws AND b.status = 'committed'"""),
            {"ws": workspace},
        )
        .mappings()
        .one()
    )


def insert_coverage(conn, params: dict) -> dict:
    return dict(
        conn.execute(
            text("""
            INSERT INTO ing.fee_coverage(batch_id,workspace_id,note,confirmed_by,fee_revision)
            VALUES (:batch,:ws,:note,:user,:fee_revision)
            RETURNING batch_id, confirmed_at, fee_revision"""),
            params,
        )
        .mappings()
        .one()
    )
