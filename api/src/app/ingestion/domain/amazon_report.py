"""Amazon "All Orders" report -> marketplace-upload orders template (WP-23, REQ-186, SCR-138;
owner request 2026-12-24). Pure: no framework imports, Decimal only. `uploads.read_file` calls
`to_orders_template` when a file carries the Amazon flat-file header (`MARKERS`) and reports
the notes as warnings; the rows then pass through the ordinary template validation.
"""

import re
from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

ORDER_COLUMNS = (
    "order_id", "line_id", "date", "sku", "product", "quantity", "gross_ex_tax",
    "discount_ex_tax", "tax", "cogs", "shipping", "ads", "overhead", "fees_complete",
    "currency", "settlement_id", "settlement_amount",
)  # fmt: skip  # == uploads.COLUMNS["orders"]; asserted in tests
SIGNED = re.compile(r"^-?\d{1,14}(\.\d{1,4})?$")
Q4, ZERO = Decimal("0.0001"), Decimal("0")


class FileError(Exception):
    """Whole-file refusal; `uploads.read_file` re-raises it as UploadError."""

    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)


MARKERS = frozenset(
    {"amazon-order-id", "purchase-date", "sku", "quantity", "item-status", "currency",
     "item-price", "item-tax"}
)  # fmt: skip
SHIPPED = "shipped"


def _dec(value: str) -> Decimal:
    return Decimal(value) if SIGNED.fullmatch(value) else ZERO


def _amazon_day(value: str, tz: str) -> str:
    """purchase-date (ISO-8601 with offset) -> business day in the store timezone."""
    try:
        return datetime.fromisoformat(value).astimezone(ZoneInfo(tz)).date().isoformat()
    except ValueError:
        return value  # normalize() reports INVALID_DATE on the original text


def to_orders_template(
    headers: list[str], rows: list[tuple[int, list[str]]], tz: str, account: str | None
) -> tuple[list[str], list[tuple[int, list[str]]], list[str]]:
    """Map Amazon's native All Orders report onto the orders template, keeping file row numbers.
    Returns (template headers, [(file row, cells)], notes); raises FileError (code, message).

    - Only lines with item-status Shipped are imported; pending / unshipped and cancelled lines
      are skipped and counted (they arrive shipped in a later report).
    - gross_ex_tax = item + shipping + gift-wrap prices less their tax columns; tax = those tax
      columns; promotions (tax-inclusive in the report) are taken ex tax pro rata.
    - line_id = sku (one report line per order x SKU); fees_complete = no; costs blank.
    - An `Account` column (added by the owner's export; one seller account = one store) must be
      narrowed to this store's account when it holds more than one value.
    - Buyer / shipping columns are never read.
    """
    idx = {h.lower(): i for i, h in enumerate(headers)}

    def cell(cells: list[str], name: str) -> str:
        i = idx.get(name)
        return cells[i].strip() if i is not None and i < len(cells) else ""

    accounts = sorted({cell(c, "account") for _, c in rows if cell(c, "account")})
    if account and accounts and account not in accounts:
        raise FileError(
            "IMPORT_FORMAT",
            f"Account '{account}' is not in this file (found: {', '.join(accounts)}).",
        )
    if not account and len(accounts) > 1:
        raise FileError(
            "IMPORT_FORMAT",
            f"The file has {len(accounts)} Account values ({', '.join(accounts)}); enter the"
            " account that belongs to this store.",
        )
    out: list[tuple[int, list[str]]] = []
    skipped = {"pending": 0, "cancelled": 0, "other_account": 0}
    for n, cells in rows:
        if account and accounts and cell(cells, "account") != account:
            skipped["other_account"] += 1
            continue
        status = cell(cells, "item-status").lower() or cell(cells, "order-status").lower()
        if status != SHIPPED:
            skipped["cancelled" if status.startswith("cancel") else "pending"] += 1
            continue
        gross = sum(
            _dec(cell(cells, k)) for k in ("item-price", "shipping-price", "gift-wrap-price")
        )
        tax = sum(_dec(cell(cells, k)) for k in ("item-tax", "shipping-tax", "gift-wrap-tax"))
        gross_ex = gross - tax
        promo = sum(
            _dec(cell(cells, k)) for k in ("item-promotion-discount", "ship-promotion-discount")
        )
        discount_ex = promo * gross_ex / gross if gross > ZERO else promo
        sku = cell(cells, "sku")
        out.append((n, [
            cell(cells, "amazon-order-id"), sku, _amazon_day(cell(cells, "purchase-date"), tz),
            sku, cell(cells, "product-name")[:200], cell(cells, "quantity"),
            format(gross_ex.quantize(Q4), "f"), format(discount_ex.quantize(Q4), "f"),
            format(tax.quantize(Q4), "f"), "", "", "", "", "no", cell(cells, "currency"), "", "",
        ]))  # fmt: skip
    notes = [
        f"Amazon All Orders report detected: {len(out)} shipped lines imported; skipped"
        f" {skipped['pending']} pending or unshipped and {skipped['cancelled']} cancelled lines"
        " (they import once shipped). Shipping and gift-wrap charged to the buyer are counted"
        " in sales; promotions are taken ex tax pro rata; fees_complete = no."
    ]
    if account and accounts:
        notes.append(
            f"Account {account}: {skipped['other_account']} lines of other accounts left out."
        )
    if not out:
        raise FileError("IMPORT_FORMAT", "No shipped lines in this report for this store.")
    return list(ORDER_COLUMNS), out, notes
