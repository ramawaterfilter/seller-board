# ruff: noqa: E501
"""B2B masters (WP-31; F-M01, SCR-122): customers, territories, salespeople and document series
(DC-10 numbering). GSTIN / PAN are business identifiers, masked unless the caller holds
tax.identifier.read. Sync functions over a SQLAlchemy session (run_sync); SQL in repo/."""

from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from app.b2b.repo import customers
from app.b2b.repo import masters as repo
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
    return repo.lookups(conn, workspace)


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
    for r in customers.list_with_totals(conn, workspace):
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
    try:
        with conn.begin_nested():
            row = customers.insert(conn, workspace, entity_id, user_id, values)
    except IntegrityError as exc:
        raise AppError(
            409, "CUSTOMER_EXISTS", "A customer with this code or GSTIN exists."
        ) from exc
    return dict(row)


def update_customer(conn, workspace, customer_id, body: dict) -> dict:
    current = customers.lock(conn, workspace, customer_id)
    if current is None:
        raise AppError(404, "NOT_FOUND", "Customer was not found.")
    if current["revision"] != body["revision"]:
        raise AppError(409, "REVISION_CONFLICT", "The customer changed; reload and try again.")
    merged = {k: body.get(k, current[k]) for k in CUSTOMER_FIELDS}
    if merged["credit_limit"] is not None:
        merged["credit_limit"] = Decimal(str(merged["credit_limit"]))
    _check_customer(merged)
    try:
        with conn.begin_nested():
            customers.update(conn, workspace, customer_id, merged)
    except IntegrityError as exc:
        raise AppError(
            409, "CUSTOMER_EXISTS", "A customer with this code or GSTIN exists."
        ) from exc
    return {"id": customer_id, "revision": current["revision"] + 1}


def _insert(conn, insert, conflict: str):
    try:
        with conn.begin_nested():
            return insert()
    except IntegrityError as exc:
        raise AppError(409, conflict, "That code already exists for this entity.") from exc


def create_territory(conn, workspace, body: dict):
    return _insert(conn, lambda: repo.insert_territory(conn, workspace, body), "TERRITORY_EXISTS")


def create_salesperson(conn, workspace, body: dict):
    return _insert(
        conn, lambda: repo.insert_salesperson(conn, workspace, body), "SALESPERSON_EXISTS"
    )


def create_series(conn, workspace, user_id, body: dict):
    if len(body.get("prefix", "")) + body.get("pad_width", 5) > 16:
        raise AppError(422, "DOC_NO_INVALID", "Prefix plus digits must fit in 16 characters.")
    return _insert(
        conn, lambda: repo.insert_series(conn, workspace, user_id, body), "DOC_SERIES_EXISTS"
    )
