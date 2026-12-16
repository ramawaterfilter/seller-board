# ruff: noqa: E501
"""tax.hsn_rate: effective-dated GST rates per HSN code; usable only once a checker approved them
(no overlapping ranges: DB exclusion constraint -> 409 HSN_RATE_OVERLAP in the service)."""

from sqlalchemy import text


def all_rates(conn, workspace):
    return conn.execute(
        text("""SELECT id, hsn_code, gst_rate, effective_from, effective_to, checker_id
                FROM tax.hsn_rate WHERE workspace_id = :ws"""),
        {"ws": workspace},
    ).all()


def list_rates(conn, workspace) -> list[dict]:
    return [
        dict(r)
        for r in conn.execute(
            text("""
            SELECT r.id, r.hsn_code, r.description, r.gst_rate, r.effective_from, r.effective_to,
                   r.source_note, r.maker_id, r.checker_id, r.approved_at, r.revision,
                   m.display_name AS maker, c.display_name AS checker
            FROM tax.hsn_rate r
            LEFT JOIN ws."user" m ON m.id = r.maker_id LEFT JOIN ws."user" c ON c.id = r.checker_id
            WHERE r.workspace_id = :ws ORDER BY r.hsn_code, r.effective_from"""),
            {"ws": workspace},
        ).mappings()
    ]


def insert(conn, workspace, user_id, body: dict, gst_rate):
    return conn.execute(
        text("""
        INSERT INTO tax.hsn_rate (workspace_id, hsn_code, description, gst_rate,
          effective_from, effective_to, source_note, maker_id)
        VALUES (:ws, :hsn, :d, :rate, :f, :t, :note, :u) RETURNING id"""),
        {
            "ws": workspace,
            "hsn": body["hsn_code"],
            "d": body.get("description"),
            "rate": gst_rate,
            "f": body["effective_from"],
            "t": body.get("effective_to"),
            "note": body["source_note"],
            "u": user_id,
        },
    ).scalar_one()


def lock(conn, workspace, rate_id):
    return conn.execute(
        text("""SELECT maker_id, checker_id, revision FROM tax.hsn_rate
                WHERE id = :id AND workspace_id = :ws FOR UPDATE"""),
        {"id": rate_id, "ws": workspace},
    ).first()


def approve(conn, workspace, rate_id, user_id) -> None:
    conn.execute(
        text("""UPDATE tax.hsn_rate SET checker_id = :u, approved_at = now(),
                revision = revision + 1 WHERE id = :id AND workspace_id = :ws"""),
        {"u": user_id, "id": rate_id, "ws": workspace},
    )
