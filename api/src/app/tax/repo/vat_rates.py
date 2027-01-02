# ruff: noqa: E501
"""tax.vat_rate (CC-002): effective-dated VAT rates per legal entity and tax code (STD, RED,
ZERO, ...), usable only once a checker approved them (no overlapping ranges per entity x code:
DB exclusion constraint -> 409 VAT_RATE_OVERLAP in the service)."""

from sqlalchemy import text


def all_rates(conn, workspace, entity_id):
    return conn.execute(
        text("""SELECT id, code, rate, effective_from, effective_to, checker_id
                FROM tax.vat_rate WHERE workspace_id = :ws AND legal_entity_id = :e"""),
        {"ws": workspace, "e": entity_id},
    ).all()


def list_rates(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
            SELECT r.id, r.legal_entity_id, e.name AS entity, r.code, r.description, r.rate,
                   r.effective_from, r.effective_to, r.source_note, r.maker_id, r.checker_id,
                   r.approved_at, r.revision, m.display_name AS maker, c.display_name AS checker
            FROM tax.vat_rate r JOIN ws.legal_entity e ON e.id = r.legal_entity_id
            LEFT JOIN ws."user" m ON m.id = r.maker_id LEFT JOIN ws."user" c ON c.id = r.checker_id
            WHERE r.workspace_id = :ws ORDER BY e.name, r.code, r.effective_from"""),
            {"ws": workspace},
        ).mappings()
    ]


def insert(conn, workspace, user_id, body: dict, rate):
    return conn.execute(
        text("""
        INSERT INTO tax.vat_rate (workspace_id, legal_entity_id, code, description, rate,
          effective_from, effective_to, source_note, maker_id)
        VALUES (:ws, :e, :code, :d, :rate, :f, :t, :note, :u) RETURNING id"""),
        {
            "ws": workspace,
            "e": body["legal_entity_id"],
            "code": body["code"],
            "d": body.get("description"),
            "rate": rate,
            "f": body["effective_from"],
            "t": body.get("effective_to"),
            "note": body["source_note"],
            "u": user_id,
        },
    ).scalar_one()


def close_open(conn, workspace, entity_id, code, before):
    """End the open-ended rate of this entity x code the day before `before` (the exclusion
    constraint leaves no other way to propose a later rate). Returns the closed row's id."""
    return conn.execute(
        text("""UPDATE tax.vat_rate SET effective_to = CAST(:f AS date) - 1, revision = revision + 1
                WHERE workspace_id = :ws AND legal_entity_id = :e AND code = :code
                AND effective_to IS NULL AND effective_from < :f RETURNING id"""),
        {"ws": workspace, "e": entity_id, "code": code, "f": before},
    ).scalar_one_or_none()


def lock(conn, workspace, rate_id):
    return conn.execute(
        text("""SELECT maker_id, checker_id, revision FROM tax.vat_rate
                WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
        {"id": rate_id, "ws": workspace},
    ).first()


def approve(conn, workspace, rate_id, user_id) -> None:
    conn.execute(
        text("""UPDATE tax.vat_rate SET checker_id = :u, approved_at = now(),
                revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
        {"u": user_id, "id": rate_id, "ws": workspace},
    )


def entity_regime(conn, entity_id) -> str | None:
    """The entity's tax regime; None when the entity has no settings row yet (= GST_SELLER)."""
    return conn.execute(
        text("SELECT tax_regime FROM tax.entity_setting WHERE legal_entity_id = :e"),
        {"e": entity_id},
    ).scalar_one_or_none()
