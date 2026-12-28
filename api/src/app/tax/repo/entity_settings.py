# ruff: noqa: E501
"""tax.entity_setting: one revisioned row of GST / IRN / TDS / MSME settings per legal entity."""

from sqlalchemy import text


def list_with_defaults(conn, workspace) -> list[dict]:
    """Every active legal entity with its settings (defaults when none are saved yet)."""
    return [
        dict(r)
        for r in conn.execute(
            text("""
            SELECT e.id AS legal_entity_id, e.name, e.country, s.state_code, s.gstin, s.aato_cr,
                   s.udyam_registered, COALESCE(s.irn_required_aato_cr, 5) AS irn_required_aato_cr,
                   COALESCE(s.irn_late_aato_cr, 10) AS irn_late_aato_cr,
                   COALESCE(s.irn_report_days, 30) AS irn_report_days,
                   COALESCE(s.ewb_threshold, 50000) AS ewb_threshold,
                   COALESCE(s.tds_194q_rate, 0.001) AS tds_194q_rate, COALESCE(s.tds_threshold, 5000000) AS tds_threshold,
                   COALESCE(s.msme_payment_days, 45) AS msme_payment_days,
                   COALESCE(s.export_realisation_months, 9) AS export_realisation_months,
                   COALESCE(s.tax_regime, 'GST_SELLER') AS tax_regime, s.vat_number, s.revision
            FROM ws.legal_entity e
            LEFT JOIN tax.entity_setting s ON s.legal_entity_id = e.id
            WHERE e.workspace_id = :ws AND e.active ORDER BY e.name"""),
            {"ws": workspace},
        ).mappings()
    ]


def entity_exists(conn, workspace, entity_id) -> bool:
    return (
        conn.execute(
            text("SELECT 1 FROM ws.legal_entity WHERE id = :e AND workspace_id = :ws"),
            {"e": entity_id, "ws": workspace},
        ).first()
        is not None
    )


def lock_revision(conn, entity_id):
    return conn.execute(
        text("SELECT revision FROM tax.entity_setting WHERE legal_entity_id = :e FOR UPDATE"),
        {"e": entity_id},
    ).scalar_one_or_none()


def upsert(conn, workspace, entity_id, user_id, values: dict) -> None:
    """values: one entry per settings column (insert or update; revision + 1 on update)."""
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    updates = ", ".join(f"{k} = EXCLUDED.{k}" for k in values)
    conn.execute(
        text(f"""
        INSERT INTO tax.entity_setting (legal_entity_id, workspace_id, updated_by, {cols})
        VALUES (:e, :ws, :u, {params})
        ON CONFLICT (legal_entity_id) DO UPDATE SET {updates}, updated_by = EXCLUDED.updated_by,
          updated_at = now(), revision = tax.entity_setting.revision + 1"""),
        {"e": entity_id, "ws": workspace, "u": user_id, **values},
    )


def get(conn, workspace, entity_id):
    return (
        conn.execute(
            text(
                "SELECT * FROM tax.entity_setting WHERE legal_entity_id = :e AND workspace_id = :ws"
            ),
            {"e": entity_id, "ws": workspace},
        )
        .mappings()
        .first()
    )
