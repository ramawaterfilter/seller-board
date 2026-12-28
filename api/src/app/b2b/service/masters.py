# ruff: noqa: E501
"""B2B masters (WP-31; F-M01, SCR-122): customers, territories, salespeople, price lists and
document series (DC-10 numbering). GSTIN / PAN are business identifiers, masked unless the caller holds
tax.identifier.read. Sync functions over a SQLAlchemy session (run_sync); SQL in repo/."""

from decimal import Decimal

from sqlalchemy.exc import IntegrityError

from app.b2b.repo import customers
from app.b2b.repo import masters as repo
from app.b2b.repo.invoices import known_variants_and_warehouses
from app.b2b.service.common import dec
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
    "vat_number",
    "currency",
    "state_code",
    "country",
    "place_of_supply_default",
    "credit_terms_days",
    "credit_limit",
    "salesperson_id",
    "territory_id",
    "msme_registered",
    "tds_194q_deductor",
    "price_list_id",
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


def _check_price_list(conn, workspace, entity_id, price_list_id) -> None:
    if price_list_id is None:
        return
    pl = repo.live_price_list(conn, workspace, price_list_id)
    if pl is None or pl["legal_entity_id"] != entity_id:
        raise AppError(
            422, "PRICE_LIST_INVALID", "Choose a live price list of the customer's selling entity."
        )


def create_customer(conn, workspace, user_id, entity_id, body: dict) -> dict:
    _check_customer(body)
    _check_price_list(conn, workspace, entity_id, body.get("price_list_id"))
    values = {k: body.get(k) for k in CUSTOMER_FIELDS}
    if values["credit_limit"] is not None:
        values["credit_limit"] = Decimal(values["credit_limit"])
    values["currency"] = values["currency"] or "INR"
    values["credit_limit_currency"] = (
        values["currency"] if values["credit_limit"] is not None else None
    )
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
    if merged["price_list_id"] != current["price_list_id"]:
        _check_price_list(conn, workspace, current["legal_entity_id"], merged["price_list_id"])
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


# ---- price lists (F-M01, REQ-106) -------------------------------------------------------------
def list_price_lists(conn, workspace) -> list[dict]:
    return repo.price_lists(conn, workspace)


EX_GST = "B2B list prices are ex-GST; a tax-inclusive price list is not accepted."


def _price_items(conn, workspace, body: dict) -> list[dict]:
    """Validated items with Decimal amounts; an item without dates takes the list's dates."""
    if body.get("tax_inclusive"):  # owner decision 2026-12-17: prices stay ex-GST
        raise AppError(400, "VALIDATION_ERROR", EX_GST, {"fields": {"tax_inclusive": EX_GST}})
    if body.get("valid_to") and body["valid_to"] < body["valid_from"]:
        raise AppError(400, "VALIDATION_ERROR", "The list ends before it starts.")
    variants = set(known_variants_and_warehouses(conn, workspace)[0] or [])
    out = []
    for it in body.get("items") or []:
        item = {
            "variant_id": it["variant_id"],
            "min_qty": dec(it.get("min_qty") or 1),
            "list_price": dec(it["list_price"]),
            "max_disc_pct": None if it.get("max_disc_pct") is None else dec(it["max_disc_pct"]),
            "valid_from": it.get("valid_from") or body["valid_from"],
            "valid_to": it.get("valid_to") or body.get("valid_to"),
        }
        if str(item["variant_id"]) not in variants:
            raise AppError(400, "VALIDATION_ERROR", "Unknown product on a price list item.")
        if item["min_qty"] <= 0:
            raise AppError(400, "VALIDATION_ERROR", "Minimum quantity must be above zero.")
        if item["valid_to"] and item["valid_to"] < item["valid_from"]:
            raise AppError(400, "VALIDATION_ERROR", "A price ends before it starts.")
        out.append(item)
    return out


def _write_items(conn, workspace, price_list_id, currency: str, items: list[dict]) -> None:
    try:
        with conn.begin_nested():
            repo.replace_items(conn, workspace, price_list_id, currency, items)
    except IntegrityError as exc:
        raise AppError(
            409,
            "PRICE_LIST_ITEM_DUPLICATE",
            "Two prices share a product, minimum quantity and start date.",
        ) from exc


def create_price_list(conn, workspace, user_id, body: dict) -> dict:
    items = _price_items(conn, workspace, body)
    price_list_id = _insert(
        conn, lambda: repo.insert_price_list(conn, workspace, user_id, body), "PRICE_LIST_EXISTS"
    )
    _write_items(conn, workspace, price_list_id, body["currency"], items)
    return {"id": price_list_id, "revision": 1}


def update_price_list(conn, workspace, price_list_id, body: dict) -> dict:
    current = repo.live_price_list(conn, workspace, price_list_id, lock=True)
    if current is None:
        raise AppError(404, "NOT_FOUND", "Price list was not found.")
    if current["revision"] != body["revision"]:
        raise AppError(409, "REVISION_CONFLICT", "The price list changed; reload and try again.")
    items = _price_items(conn, workspace, body)
    _insert(
        conn,
        lambda: repo.update_price_list(conn, workspace, price_list_id, body),
        "PRICE_LIST_EXISTS",
    )
    _write_items(conn, workspace, price_list_id, body["currency"], items)
    return {"id": price_list_id, "revision": current["revision"] + 1}


def delete_price_list(conn, workspace, price_list_id, revision: int) -> None:
    """Soft delete: invoices keep the prices they were drafted with; customers stop filling."""
    current = repo.live_price_list(conn, workspace, price_list_id, lock=True)
    if current is None:
        raise AppError(404, "NOT_FOUND", "Price list was not found.")
    if current["revision"] != revision:
        raise AppError(409, "REVISION_CONFLICT", "The price list changed; reload and try again.")
    repo.soft_delete_price_list(conn, workspace, price_list_id)


def quote(conn, workspace, customer: dict, variant_id, qty: Decimal, day, currency: str):
    """The customer's price-list price for a product and quantity on the document date."""
    if customer.get("price_list_id") is None:
        return None
    row = repo.quote(conn, workspace, customer["price_list_id"], variant_id, qty, day, currency)
    return None if row is None else dict(row)


def quote_for(conn, workspace, customer_id, variant_id, qty: Decimal, day, currency: str):
    customer = customers.get(conn, workspace, customer_id)
    if customer is None:
        raise AppError(404, "NOT_FOUND", "Customer was not found.")
    return {"price": quote(conn, workspace, dict(customer), variant_id, qty, day, currency)}
