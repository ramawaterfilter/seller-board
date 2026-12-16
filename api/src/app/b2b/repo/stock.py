# ruff: noqa: E501
"""Stock-deduction policy flag (b2b.policy) and the units a posted document moves (CALC-096)."""

from sqlalchemy import text


def deduction_enabled(conn, entity) -> bool:
    return bool(
        conn.execute(
            text("SELECT stock_deduction FROM b2b.policy WHERE legal_entity_id = :e"), {"e": entity}
        ).scalar_one_or_none()
    )


def invoice_lines(conn, invoice_id):
    return (
        conn.execute(
            text(
                "SELECT variant_id, warehouse_id, qty FROM b2b.invoice_line WHERE invoice_id = :id"
            ),
            {"id": invoice_id},
        )
        .mappings()
        .all()
    )


def sellable_return_lines(conn, note_id):
    return (
        conn.execute(
            text("""SELECT variant_id, warehouse_id, qty FROM b2b.credit_note_line
                WHERE credit_note_id = :id AND return_condition = 'SELLABLE' AND qty > 0 AND warehouse_id IS NOT NULL"""),
            {"id": note_id},
        )
        .mappings()
        .all()
    )
