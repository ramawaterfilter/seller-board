# ruff: noqa: E501
"""B2B masters (WP-31; F-M01, SCR-122): customers, territories, salespeople and document series
(DC-10 numbering). GSTIN / PAN are business identifiers, masked unless the caller holds
tax.identifier.read. Sync functions over a SQLAlchemy session (run_sync)."""

from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.errors import AppError
from app.tax.domain.gst import gstin_valid

CUSTOMER_FIELDS = (
    "customer_code",
    "legal_name",
    "trade_name",
    "customer_type",
    "counterparty_legal_entity_id",
    "gst_registration_type",
    "gstin",
    "pan",
    "state_code",
    "country",
    "place_of_supply_default",
    "credit_terms_days",
    "credit_limit",
    "salesperson_id",
    "territory_id",
    "msme_registered",
    "tds_194q_deductor",
    "status",
)


def mask(value: str | None) -> str | None:
    if not value:
        return value
    return value[:2] + "•" * (len(value) - 4) + value[-2:]


def lookups(conn, workspace) -> dict:
    """Everything the B2B forms need in one read."""

    def rows(sql):
        return [dict(r) for r in conn.execute(text(sql), {"ws": workspace}).mappings()]

    return {
        "entities": rows("""SELECT e.id, e.name, e.country, s.state_code,
                 (SELECT st.id FROM ws.store st WHERE st.legal_entity_id = e.id AND st.channel = 'b2b'
                    AND st.active ORDER BY st.created_at LIMIT 1) AS b2b_store_id
               FROM ws.legal_entity e LEFT JOIN tax.entity_setting s ON s.legal_entity_id = e.id
               WHERE e.workspace_id = :ws AND e.active ORDER BY e.name"""),
        "states": rows("SELECT code, name FROM tax.gst_state ORDER BY name"),
        "territories": rows("""SELECT id, legal_entity_id, code, name FROM b2b.territory
                               WHERE workspace_id = :ws ORDER BY code"""),
        "salespeople": rows("""SELECT id, legal_entity_id, code, display_name, territory_id
                               FROM b2b.salesperson WHERE workspace_id = :ws AND active ORDER BY code"""),
        "warehouses": rows(
            "SELECT id, code, name FROM inv.warehouse WHERE workspace_id = :ws ORDER BY code"
        ),
        "variants": rows("""SELECT v.id, v.variant_sku AS sku, p.title FROM cost.product_variant v
                            JOIN cost.product p ON p.id = v.product_id
                            WHERE v.workspace_id = :ws AND v.deleted_at IS NULL ORDER BY v.variant_sku"""),
        "series": rows("""SELECT s.id, s.legal_entity_id, e.name AS entity, s.fy, s.doc_type, s.prefix,
                            s.pad_width, s.next_no, s.numbering_mode, s.revision
                          FROM b2b.doc_series s JOIN ws.legal_entity e ON e.id = s.legal_entity_id
                          WHERE s.workspace_id = :ws ORDER BY s.fy DESC, s.doc_type"""),
    }


def _check_customer(body: dict) -> None:
    gstin = body.get("gstin")
    if gstin and not gstin_valid(gstin, body.get("state_code")):
        raise AppError(422, "GSTIN_INVALID", "GSTIN format, checksum or state code is not valid.")
    if (
        body.get("gst_registration_type", "regular") in ("regular", "composition", "sez")
        and not gstin
    ):
        raise AppError(422, "GSTIN_REQUIRED", "Registered customers need a GSTIN.")
    if (body.get("customer_type") == "intercompany") != bool(
        body.get("counterparty_legal_entity_id")
    ):
        raise AppError(
            422,
            "COUNTERPARTY_REQUIRED",
            "Intercompany customers need the group entity they belong to (and only they do).",
        )


def list_customers(conn, workspace, unmasked: bool) -> list[dict]:
    out = []
    for r in conn.execute(
        text("""
        SELECT c.*, e.name AS entity, t.name AS territory, sp.display_name AS salesperson,
          (SELECT count(*) FROM b2b.invoice i WHERE i.customer_id = c.id AND i.status = 'posted') AS posted_invoices,
          (SELECT COALESCE(sum(i.grand_total), 0) FROM b2b.invoice i
             WHERE i.customer_id = c.id AND i.status = 'posted')
          - (SELECT COALESCE(sum(n.grand_total), 0) FROM b2b.credit_note n
             WHERE n.customer_id = c.id AND n.status = 'posted') AS billed_net,
          (SELECT max(i.doc_date) FROM b2b.invoice i WHERE i.customer_id = c.id AND i.status = 'posted') AS last_invoice
        FROM b2b.customer c JOIN ws.legal_entity e ON e.id = c.legal_entity_id
        LEFT JOIN b2b.territory t ON t.id = c.territory_id
        LEFT JOIN b2b.salesperson sp ON sp.id = c.salesperson_id
        WHERE c.workspace_id = :ws ORDER BY c.customer_code"""),
        {"ws": workspace},
    ).mappings():
        row = dict(r)
        if not unmasked:
            row["gstin"], row["pan"] = mask(row["gstin"]), mask(row["pan"])
        out.append(row)
    return out


def create_customer(conn, workspace, user_id, entity_id, body: dict) -> dict:
    _check_customer(body)
    values = {k: body.get(k) for k in CUSTOMER_FIELDS}
    if values["credit_limit"] is not None:
        values["credit_limit"] = Decimal(values["credit_limit"])
    values["credit_limit_currency"] = "INR" if values["credit_limit"] is not None else None
    values["status"] = values["status"] or "active"
    cols = ", ".join(values)
    params = ", ".join(f":{k}" for k in values)
    try:
        with conn.begin_nested():
            row = (
                conn.execute(
                    text(f"""INSERT INTO b2b.customer (workspace_id, legal_entity_id, created_by, {cols})
                         VALUES (:ws, :e, :u, {params}) RETURNING id, revision"""),
                    {"ws": workspace, "e": entity_id, "u": user_id, **values},
                )
                .mappings()
                .one()
            )
    except IntegrityError as exc:
        raise AppError(
            409, "CUSTOMER_EXISTS", "A customer with this code or GSTIN exists."
        ) from exc
    return dict(row)


def update_customer(conn, workspace, customer_id, body: dict) -> dict:
    current = (
        conn.execute(
            text("SELECT * FROM b2b.customer WHERE id = :id AND workspace_id = :ws FOR UPDATE"),
            {"id": customer_id, "ws": workspace},
        )
        .mappings()
        .first()
    )
    if current is None:
        raise AppError(404, "NOT_FOUND", "Customer was not found.")
    if current["revision"] != body["revision"]:
        raise AppError(409, "REVISION_CONFLICT", "The customer changed; reload and try again.")
    merged = {k: body.get(k, current[k]) for k in CUSTOMER_FIELDS}
    if merged["credit_limit"] is not None:
        merged["credit_limit"] = Decimal(str(merged["credit_limit"]))
    _check_customer(merged)
    sets = ", ".join(f"{k} = :{k}" for k in CUSTOMER_FIELDS)
    try:
        with conn.begin_nested():
            conn.execute(
                text(f"""UPDATE b2b.customer SET {sets},
                         credit_limit_currency = :limit_ccy,
                         updated_at = now(), revision = revision + 1
                         WHERE id = :id AND workspace_id = :ws"""),
                {
                    "id": customer_id,
                    "ws": workspace,
                    **merged,
                    "limit_ccy": None if merged["credit_limit"] is None else "INR",
                },
            )
    except IntegrityError as exc:
        raise AppError(
            409, "CUSTOMER_EXISTS", "A customer with this code or GSTIN exists."
        ) from exc
    return {"id": customer_id, "revision": current["revision"] + 1}


def _insert(conn, sql: str, params: dict, conflict: str):
    try:
        with conn.begin_nested():
            return conn.execute(text(sql), params).scalar_one()
    except IntegrityError as exc:
        raise AppError(409, conflict, "That code already exists for this entity.") from exc


def create_territory(conn, workspace, body: dict):
    return _insert(
        conn,
        """INSERT INTO b2b.territory (workspace_id, legal_entity_id, code, name)
           VALUES (:ws, :e, :code, :name) RETURNING id""",
        {"ws": workspace, "e": body["legal_entity_id"], "code": body["code"], "name": body["name"]},
        "TERRITORY_EXISTS",
    )


def create_salesperson(conn, workspace, body: dict):
    return _insert(
        conn,
        """INSERT INTO b2b.salesperson (workspace_id, legal_entity_id, code, display_name, territory_id)
           VALUES (:ws, :e, :code, :name, :t) RETURNING id""",
        {
            "ws": workspace,
            "e": body["legal_entity_id"],
            "code": body["code"],
            "name": body["display_name"],
            "t": body.get("territory_id"),
        },
        "SALESPERSON_EXISTS",
    )


def create_series(conn, workspace, user_id, body: dict):
    if len(body.get("prefix", "")) + body.get("pad_width", 5) > 16:
        raise AppError(422, "DOC_NO_INVALID", "Prefix plus digits must fit in 16 characters.")
    return _insert(
        conn,
        """INSERT INTO b2b.doc_series (workspace_id, legal_entity_id, fy, doc_type, prefix, pad_width,
             numbering_mode, created_by)
           VALUES (:ws, :e, :fy, :t, :p, :w, :m, :u) RETURNING id""",
        {
            "ws": workspace,
            "e": body["legal_entity_id"],
            "fy": body["fy"],
            "t": body["doc_type"],
            "p": body.get("prefix", ""),
            "w": body.get("pad_width", 5),
            "m": body.get("numbering_mode", "external"),
            "u": user_id,
        },
        "DOC_SERIES_EXISTS",
    )
