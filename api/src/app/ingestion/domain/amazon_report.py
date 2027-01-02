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


# English number format; thousands separators allowed ("1,199.00"), "1.234,56" or "N/A" are not
NUMBER = re.compile(r"^-?(\d{1,3}(,\d{3})+|\d+)(\.\d+)?$")


def _dec(value: str) -> Decimal:
    value = value.strip()
    return Decimal(value.replace(",", "")) if value and NUMBER.fullmatch(value) else ZERO


def check_numbers(n: int, value: str, column: str) -> None:
    """Refuse the file on a cell that is not a number (a DE / FR locale export or N/A would
    silently read as 0 otherwise)."""
    if value.strip() and not NUMBER.fullmatch(value.strip()):
        raise FileError(
            "IMPORT_FORMAT",
            f"Line {n}, {column}: '{value.strip()[:40]}' is not a number. Export the report in"
            " English number format (1,234.56).",
        )


NUMERIC = (
    "quantity", "item-price", "item-tax", "shipping-price", "shipping-tax", "gift-wrap-price",
    "gift-wrap-tax", "item-promotion-discount", "ship-promotion-discount",
)  # fmt: skip


def _amazon_day(value: str, tz: str) -> str:
    """purchase-date (ISO-8601 with offset) -> business day in the store timezone."""
    try:
        return datetime.fromisoformat(value).astimezone(ZoneInfo(tz)).date().isoformat()
    except ValueError:
        return value  # normalize() reports INVALID_DATE on the original text


def vat_notes(derived: int, untaxed: int) -> list[str]:
    out = []
    if derived:
        out.append(
            f"{derived} lines carried no tax in the report; VAT was derived from the legal"
            " entity's approved STD VAT rate (prices are VAT-inclusive)."
        )
    if untaxed:
        out.append(
            f"{untaxed} lines carried no tax in the report and no approved STD VAT rate applies"
            " on their day; their tax stays 0 and their sales include VAT."
        )
    return out


def to_orders_template(
    headers: list[str],
    rows: list[tuple[int, list[str]]],
    tz: str,
    account: str | None,
    rate_on=None,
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
    - A line whose tax columns are all 0 on a VAT entity (`rate_on` given: day -> approved STD
      rate or None) carries VAT inside its prices; the tax is derived from that rate (a UK
      seller's report shows no tax column values). No rate that day: tax stays 0, noted.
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
    derived = untaxed = 0
    for n, cells in rows:
        for column in NUMERIC:
            check_numbers(n, cell(cells, column), column)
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
        day = _amazon_day(cell(cells, "purchase-date"), tz)
        if rate_on is not None and tax == ZERO and gross != ZERO:
            rate = rate_on(day)
            if rate is None:
                untaxed += 1
            else:
                tax = gross - gross / (1 + rate)
                derived += 1
        gross_ex = gross - tax
        promo = sum(
            _dec(cell(cells, k)) for k in ("item-promotion-discount", "ship-promotion-discount")
        )
        discount_ex = promo * gross_ex / gross if gross > ZERO else promo
        sku = cell(cells, "sku")
        out.append((n, [
            cell(cells, "amazon-order-id"), sku, day,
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
    notes += vat_notes(derived, untaxed)
    if not out:
        raise FileError("IMPORT_FORMAT", "No shipped lines in this report for this store.")
    return list(ORDER_COLUMNS), out, notes
