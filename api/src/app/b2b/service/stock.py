# ruff: noqa: E501
"""F-M09 / CALC-096: when the entity's policy turns on stock deduction, posting an invoice
removes billed + free units from the dispatch warehouse and posting a sellable sales-return
credit note puts them back. Only whole units move; a fractional quantity is reported back."""

from sqlalchemy import text

from app.inventory.service import movements


def _enabled(conn, entity) -> bool:
    return bool(
        conn.execute(
            text("SELECT stock_deduction FROM b2b.policy WHERE legal_entity_id = :e"), {"e": entity}
        ).scalar_one_or_none()
    )


def dispatch(conn, workspace, user_id, inv: dict, doc_no: str) -> dict:
    if not _enabled(conn, inv["legal_entity_id"]):
        return {"moved": 0, "skipped": 0}
    lines = (
        conn.execute(
            text(
                "SELECT variant_id, warehouse_id, qty FROM b2b.invoice_line WHERE invoice_id = :id"
            ),
            {"id": inv["id"]},
        )
        .mappings()
        .all()
    )
    whole = [ln for ln in lines if ln["qty"] == ln["qty"].to_integral_value()]
    moved = movements.record(
        conn,
        workspace,
        [
            {
                "warehouse_id": ln["warehouse_id"],
                "variant_id": ln["variant_id"],
                "day": inv["doc_date"],
                "kind": "removed",
                "qty": int(ln["qty"]),
                "reference": f"B2B {doc_no}",
                "user_id": user_id,
            }
            for ln in whole
        ],
    )
    return {"moved": moved, "skipped": len(lines) - len(whole)}


def restock(conn, workspace, user_id, note: dict, doc_no: str) -> dict:
    if not _enabled(conn, note["legal_entity_id"]):
        return {"moved": 0, "skipped": 0}
    lines = (
        conn.execute(
            text("""SELECT variant_id, warehouse_id, qty FROM b2b.credit_note_line
                WHERE credit_note_id = :id AND return_condition = 'SELLABLE' AND qty > 0 AND warehouse_id IS NOT NULL"""),
            {"id": note["id"]},
        )
        .mappings()
        .all()
    )
    whole = [ln for ln in lines if ln["qty"] == ln["qty"].to_integral_value()]
    moved = movements.record(
        conn,
        workspace,
        [
            {
                "warehouse_id": ln["warehouse_id"],
                "variant_id": ln["variant_id"],
                "day": note["doc_date"],
                "kind": "adjust",
                "qty": int(ln["qty"]),
                "reference": f"B2B return {doc_no}",
                "user_id": user_id,
            }
            for ln in whole
        ],
    )
    return {"moved": moved, "skipped": len(lines) - len(whole)}
