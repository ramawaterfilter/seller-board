# ruff: noqa: E501
"""Synthetic demo / test B2B rows (FIX-B2B-001): idempotent inserts (ON CONFLICT DO NOTHING) of
the India entity's B2B store, tax settings, one approved HSN rate, number series, a territory,
a salesperson and customers, plus the lookups the synthetic documents need."""

from sqlalchemy import text


def india_entity(conn, workspace):
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace)})
    return conn.execute(
        text("""SELECT id FROM ws.legal_entity WHERE workspace_id = :ws AND country IN ('IN', 'India')
                ORDER BY name LIMIT 1"""),
        {"ws": workspace},
    ).scalar_one()


def seed_store_and_tax(conn, params: dict, rate_id) -> None:
    """params: ws, e, store, mk (maker), ck (checker)."""
    conn.execute(
        text("""INSERT INTO ws.store (id, workspace_id, name, channel, market, currency, timezone,
                legal_entity_id, tax_basis) VALUES (:store, :ws, 'B2B India (SYNTH)', 'b2b', 'IN', 'INR',
                'Asia/Kolkata', :e, 'exclusive') ON CONFLICT DO NOTHING"""),
        params,
    )
    conn.execute(
        text("""INSERT INTO tax.entity_setting (legal_entity_id, workspace_id, state_code, gstin)
                VALUES (:e, :ws, '33', '33SYNTH0009Z1Z3') ON CONFLICT DO NOTHING"""),
        params,
    )
    conn.execute(
        text("""INSERT INTO tax.hsn_rate (id, workspace_id, hsn_code, description, gst_rate,
                effective_from, source_note, maker_id, checker_id, approved_at)
                VALUES (:id, :ws, '8421', 'Filters (illustrative demo rate)', 0.18, '2026-01-01',
                'Synthetic demo rate - not CA-confirmed', :mk, :ck, now()) ON CONFLICT DO NOTHING"""),
        params | {"id": rate_id},
    )


def seed_series(conn, params: dict, doc_type: str, prefix: str, mode: str) -> None:
    conn.execute(
        text("""INSERT INTO b2b.doc_series (workspace_id, legal_entity_id, fy, doc_type, prefix,
                pad_width, numbering_mode) VALUES (:ws, :e, '2026-27', :t, :p, 4, :m)
                ON CONFLICT DO NOTHING"""),
        params | {"t": doc_type, "p": prefix, "m": mode},
    )


def seed_territory(conn, params: dict, territory) -> None:
    conn.execute(
        text("""INSERT INTO b2b.territory (id, workspace_id, legal_entity_id, code, name)
                VALUES (:id, :ws, :e, 'SOUTH', 'South') ON CONFLICT DO NOTHING"""),
        params | {"id": territory},
    )


def seed_salesperson(conn, params: dict, salesperson, territory) -> None:
    conn.execute(
        text("""INSERT INTO b2b.salesperson (id, workspace_id, legal_entity_id, code, display_name,
                territory_id) VALUES (:id, :ws, :e, 'SP-01', 'Salesperson 01', :t) ON CONFLICT DO NOTHING"""),
        params | {"id": salesperson, "t": territory},
    )


def seed_customer(conn, params: dict) -> None:
    """params: ws, e, id, code, name, kind, gstin, st, terms, lim, has_lim, sp, t, tds."""
    conn.execute(
        text("""INSERT INTO b2b.customer (id, workspace_id, legal_entity_id, customer_code, legal_name,
                customer_type, gstin, state_code, place_of_supply_default, credit_terms_days,
                credit_limit, credit_limit_currency, salesperson_id, territory_id, tds_194q_deductor)
                VALUES (:id, :ws, :e, :code, :name, :kind, :gstin, :st, :st, :terms, :lim,
                CASE WHEN :has_lim THEN 'INR' END, :sp, :t, :tds) ON CONFLICT DO NOTHING"""),
        params,
    )


def manual_invoice_count(conn, workspace) -> int:
    return conn.execute(
        text("SELECT count(*) FROM b2b.invoice WHERE workspace_id = :ws AND source = 'manual'"),
        {"ws": workspace},
    ).scalar_one()


def variant_ids(conn, workspace) -> dict:
    return {
        r[0]: r[1]
        for r in conn.execute(
            text("SELECT variant_sku, id FROM cost.product_variant WHERE workspace_id = :ws"),
            {"ws": workspace},
        ).all()
    }


def factory_warehouse(conn, workspace):
    return conn.execute(
        text("SELECT id FROM inv.warehouse WHERE workspace_id = :ws AND code = 'WH-IN-FACTORY'"),
        {"ws": workspace},
    ).scalar_one_or_none()
