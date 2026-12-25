"""Marketplace upload files (WP-23, F-J06, REQ-186, SCR-138): pure parsing, validation and the
ledger facts a committed file produces. No framework imports, Decimal only.

Templates follow the normalised columns of the mockup (orders, refunds, fees, settlements); a
native Amazon / Walmart download is mapped into them by the person first. Uploads are untrusted
data: size and row limits, no formula cells, duplicate / missing / unknown headers refused, every
value parsed against a whitelist.

Mapping of an orders row to the ledger (one Order per order_id, one OrderLine per row):
- the file gives gross_ex_tax, discount_ex_tax and tax separately. `OrderLine.item_price` is
  "the line amount as charged" on the store's tax basis, so an *exclusive* store gets
  item_price = gross_ex_tax and an *inclusive* store gets item_price = gross_ex_tax + tax;
  item_tax = tax and promo_discount = discount_ex_tax in both cases. Either way compat Sales
  (gross - discounts + tax charged on top) equals gross_ex_tax - discount_ex_tax + tax.
- a refund row follows the same basis: refunded_amount = refund_ex_tax (+ tax_reversal when
  inclusive), refunded_tax = tax_reversal; returned_quantity > 0 means resalable units came back
  (SELLABLE), otherwise no return (UNKNOWN).
- shipping and overhead columns become Fee events on the order (codes shipping_charge and
  overhead; cost negative); ads and Advertising-category fees are ad spend of the store's upload
  ad account (CALC-079, one spend_source); cogs / cogs_reversal are kept in the record only
  (COGS lives in Products & COGS batches, GV-018).
- a Marketplace fee's code is the slug of its description; unknown codes stay Unclassified and in
  totals (GV-011, CALC-114).
"""

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.ledger.domain.facts import Fee, Order, OrderLine, Refund

MAX_BYTES, MAX_ROWS, PREVIEW_ROWS = 3_000_000, 5_000, 100
REPORT_TYPES = ("orders", "refunds", "fees", "settlements")
COLUMNS: dict[str, tuple[str, ...]] = {
    "orders": (
        "order_id", "line_id", "date", "sku", "product", "quantity", "gross_ex_tax",
        "discount_ex_tax", "tax", "cogs", "shipping", "ads", "overhead", "fees_complete",
        "currency", "settlement_id", "settlement_amount",
    ),
    "refunds": (
        "refund_id", "order_id", "line_id", "date", "refund_ex_tax", "tax_reversal",
        "returned_quantity", "cogs_reversal", "currency", "settlement_id", "settlement_amount",
    ),
    "fees": (
        "fee_id", "order_id", "line_id", "date", "fee_amount", "description", "currency",
        "settlement_id", "settlement_amount",
    ),
    "settlements": ("settlement_id", "date", "deposit", "currency"),
}  # fmt: skip
OPTIONAL: dict[str, tuple[str, ...]] = {"fees": ("category",)}
EXAMPLES: dict[str, list[str]] = {
    "orders": [
        "SYNTH-ORDER-001", "LINE-1", "2026-12-01", "SKU-GF-17L", "Gravity Filter 17 L", "2",
        "10000.00", "500.00", "1710.00", "4000.00", "150.00", "0.00", "50.00", "no", "INR",
        "SYNTH-SETTLEMENT-001", "11210.00",
    ],
    "refunds": [
        "SYNTH-REFUND-001", "SYNTH-ORDER-001", "LINE-1", "2026-12-03", "4750.00", "855.00", "1",
        "2000.00", "INR", "SYNTH-SETTLEMENT-001", "-5605.00",
    ],
    "fees": [
        "SYNTH-FEE-001", "SYNTH-ORDER-001", "LINE-1", "2026-12-02", "450.00",
        "Marketplace fee, ex recoverable tax", "INR", "SYNTH-SETTLEMENT-001", "-450.00",
        "Marketplace",
    ],
    "settlements": ["SYNTH-SETTLEMENT-001", "2026-12-05", "5155.00", "INR"],
}  # fmt: skip
MONEY = re.compile(r"^\d{1,14}(\.\d{1,4})?$")
SIGNED = re.compile(r"^-?\d{1,14}(\.\d{1,4})?$")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
SLUG = re.compile(r"[^a-z0-9]+")
Q4 = Decimal("0.0001")
ZERO = Decimal("0")
AD_WORDS = re.compile(r"advertis|sponsored|\bads\b|walmart connect", re.IGNORECASE)
MONEY_FIELDS = {
    "orders": ("gross_ex_tax", "discount_ex_tax", "tax", "cogs", "shipping", "ads", "overhead",
               "settlement_amount"),
    "refunds": ("refund_ex_tax", "tax_reversal", "cogs_reversal", "settlement_amount"),
    "fees": ("fee_amount", "settlement_amount"),
    "settlements": ("deposit",),
}  # fmt: skip


class UploadError(Exception):
    """Whole-file refusal (size, headers, malformed CSV); the service maps it to 422."""

    def __init__(self, code: str, message: str):
        self.code, self.message = code, message
        super().__init__(message)


class RowError(Exception):
    def __init__(self, field: str, code: str, message: str):
        self.field, self.code, self.message = field, code, message
        super().__init__(message)


# ---- templates ------------------------------------------------------------------------------
def columns(report_type: str) -> tuple[str, ...]:
    return COLUMNS[report_type] + OPTIONAL.get(report_type, ())


def template(report_type: str, example: bool) -> tuple[str, str]:
    """(file name, CSV text) of the blank or example template."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(columns(report_type))
    if example:
        writer.writerow(EXAMPLES[report_type])
    suffix = "EXAMPLE" if example else "template"
    return f"marketplace-{report_type}-{suffix}.csv", out.getvalue()


# ---- parsing --------------------------------------------------------------------------------
def read_file(
    content: str, report_type: str, tz: str = "UTC", account: str | None = None
) -> tuple[list[str], list[tuple[int, list[str]]], list[str]]:
    """(headers, [(file row number, cells)], notes) of a CSV / TSV text; blank rows are skipped.
    An Amazon "All Orders" report is mapped onto the orders template first (`amazon_all_orders`)."""
    if len(content.encode()) > MAX_BYTES:
        raise UploadError("IMPORT_TOO_LARGE", "Files up to 3 MB are accepted.")
    text = content.lstrip("\ufeff")
    if "\x00" in text:
        raise UploadError("IMPORT_FORMAT", "Binary or UTF-16 data; save the file as UTF-8 CSV.")
    first = text.split("\n", 1)[0]
    delimiter = "\t" if "\t" in first else ","
    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter, strict=True))
    except csv.Error:
        raise UploadError("IMPORT_FORMAT", "Malformed CSV: check quotes and delimiters.") from None
    rows = [(n, r) for n, r in enumerate(rows, start=1) if any(c.strip() for c in r)]
    if len(rows) < 2:
        raise UploadError("IMPORT_FORMAT", "The file needs a header and at least one data row.")
    if len(rows) - 1 > MAX_ROWS:
        raise UploadError("IMPORT_TOO_LARGE", "At most 5,000 data rows per file.")
    headers = [h.strip() for h in rows[0][1]]
    if len(headers) != len(set(headers)):
        raise UploadError("IMPORT_COLUMNS", "Duplicate column headers are not supported.")
    notes: list[str] = []
    if report_type == "orders" and AMAZON_ORDERS_MARKERS <= set(headers):
        headers, data, notes = amazon_all_orders(headers, rows[1:], tz, account)
        return headers, data, notes
    expected, optional = COLUMNS[report_type], OPTIONAL.get(report_type, ())
    missing = [h for h in expected if h not in headers]
    unknown = [h for h in headers if h not in expected and h not in optional]
    if missing or unknown:
        parts = [f"Use the {report_type} template."]
        if missing:
            parts.append("Missing columns: " + ", ".join(missing) + ".")
        if unknown:
            parts.append("Unsupported columns: " + ", ".join(unknown) + ".")
        raise UploadError("IMPORT_COLUMNS", " ".join(parts))
    return headers, rows[1:], notes


# ---- Amazon "All Orders" report (owner request 2026-12-24) ----------------------------------
AMAZON_ORDERS_MARKERS = frozenset(
    {"amazon-order-id", "purchase-date", "sku", "quantity", "item-status", "currency",
     "item-price", "item-tax"}
)  # fmt: skip
AMAZON_SHIPPED = "shipped"


def _dec(value: str) -> Decimal:
    return Decimal(value) if SIGNED.fullmatch(value) else ZERO


def _amazon_day(value: str, tz: str) -> str:
    """purchase-date (ISO-8601 with offset) -> business day in the store timezone."""
    try:
        return datetime.fromisoformat(value).astimezone(ZoneInfo(tz)).date().isoformat()
    except ValueError:
        return value  # normalize() reports INVALID_DATE on the original text


def amazon_all_orders(
    headers: list[str], rows: list[tuple[int, list[str]]], tz: str, account: str | None
) -> tuple[list[str], list[tuple[int, list[str]]], list[str]]:
    """Map Amazon's native All Orders report onto the orders template, keeping file row numbers.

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
        raise UploadError(
            "IMPORT_FORMAT",
            f"Account '{account}' is not in this file (found: {', '.join(accounts)}).",
        )
    if not account and len(accounts) > 1:
        raise UploadError(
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
        if status != AMAZON_SHIPPED:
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
        raise UploadError("IMPORT_FORMAT", "No shipped lines in this report for this store.")
    return list(COLUMNS["orders"]), out, notes


# ---- field parsers (mockup field definitions; 4 dp allowed for NUMERIC(18,4)) ---------------
def _identifier(value: str, name: str, optional: bool = False) -> str | None:
    if optional and value == "":
        return None
    if not value or len(value) > 100 or CONTROL.search(value):
        raise RowError(
            name, "INVALID_IDENTIFIER", f"{name}: 1-100 characters, no control characters."
        )
    return value


def _money(value: str, name: str, optional: bool = False, signed: bool = False) -> str | None:
    if optional and value == "":
        return None
    if not (SIGNED if signed else MONEY).fullmatch(value):
        kind = "a signed" if signed else "a non-negative"
        raise RowError(name, "INVALID_AMOUNT", f"{name}: enter {kind} amount, 4 decimals max.")
    return format(Decimal(value).quantize(Q4), "f")


def _integer(value: str, name: str, zero: bool = False) -> str:
    low = 0 if zero else 1
    if not value.isdigit() or not low <= int(value) <= 1_000_000:
        raise RowError(name, "INVALID_QUANTITY", f"{name}: a whole number from {low} to 1000000.")
    return str(int(value))


def _date(value: str) -> str:
    try:
        day = date.fromisoformat(value)
    except ValueError:
        day = None
    if day is None or len(value) != 10 or not 2000 <= day.year <= 2100:
        raise RowError("date", "INVALID_DATE", "date: use YYYY-MM-DD between 2000 and 2100.")
    return value


def normalize(cells: list[str], headers: list[str], report_type: str, currency: str) -> dict:
    """Canonical record of one data row (strings; money as 4-dp strings; blanks -> None)."""
    if len(cells) != len(headers):
        raise RowError(
            "*", "IMPORT_FORMAT", f"Expected {len(headers)} columns; found {len(cells)}."
        )
    r = {h: c.strip() for h, c in zip(headers, cells, strict=True)}
    if any(v[:1] in ("=", "+", "@") for v in r.values()):
        raise RowError("*", "FORMULA_REJECTED", "Cells may not start with = + or @.")
    r["date"] = _date(r["date"])
    if r["currency"] != currency:
        raise RowError("currency", "IMPORT_CURRENCY", f"currency: this store trades in {currency}.")
    if report_type != "settlements":
        r["order_id"] = _identifier(r["order_id"], "order_id")
        r["line_id"] = _identifier(r["line_id"], "line_id")
        r["settlement_id"] = _identifier(r["settlement_id"], "settlement_id", optional=True)
        r["settlement_amount"] = _money(
            r["settlement_amount"], "settlement_amount", optional=True, signed=True
        )
        if (r["settlement_id"] is None) != (r["settlement_amount"] is None):
            raise RowError(
                "settlement_id", "SETTLEMENT_LINK",
                "Provide both settlement_id and settlement_amount, or leave both blank.",
            )  # fmt: skip
    if report_type == "orders":
        r["sku"] = _identifier(r["sku"], "sku")
        if len(r["product"]) > 200:
            raise RowError("product", "INVALID_TEXT", "product: maximum length is 200 characters.")
        r["product"] = r["product"] or r["sku"]
        r["quantity"] = _integer(r["quantity"], "quantity")
        for k in ("gross_ex_tax", "discount_ex_tax", "tax"):
            r[k] = _money(r[k], k)
        for k in ("cogs", "shipping", "ads", "overhead"):
            r[k] = _money(r[k], k, optional=True)
        if Decimal(r["discount_ex_tax"]) > Decimal(r["gross_ex_tax"]):
            raise RowError(
                "discount_ex_tax", "INVALID_AMOUNT", "discount_ex_tax cannot exceed gross_ex_tax."
            )
        r["fees_complete"] = r["fees_complete"].lower()
        if r["fees_complete"] not in ("yes", "no"):
            raise RowError("fees_complete", "INVALID_FLAG", "fees_complete: yes or no.")
        if r["settlement_amount"] is not None and Decimal(r["settlement_amount"]) < 0:
            raise RowError(
                "settlement_amount",
                "INVALID_AMOUNT",
                "An order settlement_amount must be non-negative.",
            )
    elif report_type == "refunds":
        r["refund_id"] = _identifier(r["refund_id"], "refund_id")
        for k in ("refund_ex_tax", "tax_reversal"):
            r[k] = _money(r[k], k)
        r["cogs_reversal"] = _money(r["cogs_reversal"], "cogs_reversal", optional=True)
        r["returned_quantity"] = _integer(r["returned_quantity"], "returned_quantity", zero=True)
        if Decimal(r["refund_ex_tax"]) == 0 and Decimal(r["tax_reversal"]) == 0:
            raise RowError(
                "refund_ex_tax", "INVALID_AMOUNT", "A refund must reverse revenue or tax."
            )
        if r["returned_quantity"] == "0" and r["cogs_reversal"] not in (None, "0.0000"):
            raise RowError(
                "cogs_reversal",
                "INVALID_AMOUNT",
                "A refund without a resalable return requires cogs_reversal=0.",
            )
        if r["settlement_amount"] is not None and Decimal(r["settlement_amount"]) > 0:
            raise RowError(
                "settlement_amount",
                "INVALID_AMOUNT",
                "A refund settlement_amount must be non-positive.",
            )
    elif report_type == "fees":
        category = (r.get("category") or "Marketplace").strip().lower()
        if category not in ("marketplace", "advertising"):
            raise RowError(
                "category", "INVALID_CATEGORY", "category: choose Marketplace or Advertising."
            )
        r["category"] = category.capitalize()
        r["fee_id"] = _identifier(r["fee_id"], "fee_id")
        r["fee_amount"] = _money(r["fee_amount"], "fee_amount", signed=True)
        if Decimal(r["fee_amount"]) == 0:
            raise RowError(
                "fee_amount",
                "INVALID_AMOUNT",
                "fee_amount must be non-zero; negative reverses a fee.",
            )
        if len(r["description"]) > 300:
            raise RowError(
                "description", "INVALID_TEXT", "description: maximum length is 300 characters."
            )
    else:
        r["settlement_id"] = _identifier(r["settlement_id"], "settlement_id")
        r["deposit"] = _money(r["deposit"], "deposit", signed=True)
    return r


def record_key(report_type: str, r: dict) -> str:
    """Natural key of a record within store + report type (the mockup's keyFor)."""
    source = {"orders": "order_id", "refunds": "refund_id", "fees": "fee_id"}.get(
        report_type, "settlement_id"
    )
    return f"{r[source]}|{r['line_id']}" if report_type == "orders" else r[source]


def line_key(r: dict) -> tuple[str, str]:
    return (r["order_id"], r["line_id"])


def reference(report_type: str, r: dict) -> str:
    return r["settlement_id"] if report_type == "settlements" else r["order_id"]


# ---- cross-record checks (the mockup's validateLinks) --------------------------------------
@dataclass
class Links:
    """What accepted rows are checked against: active order lines of the store
    {(order_id, line_id): payload}, cumulative refunds per line {(order, line): (revenue, qty)},
    net advertising per day {date: amount} and order dates {order_id: date}."""

    orders: dict[tuple[str, str], dict]
    refunds: dict[tuple[str, str], tuple[Decimal, int]]
    ad_days: dict[str, Decimal]
    order_dates: dict[str, str]


def check_links(report_type: str, accepted: list[tuple[int, dict]], links: Links) -> dict[int, str]:
    """{file row: reason} for rows that contradict the active records (cumulative, in file
    order so a file that over-refunds names the row that crossed the line)."""
    errors: dict[int, str] = {}
    refunds = dict(links.refunds)
    ad_days = dict(links.ad_days)
    dates = dict(links.order_dates)
    for n, r in accepted:
        if report_type == "settlements":
            continue
        if report_type == "orders":
            if dates.setdefault(r["order_id"], r["date"]) != r["date"]:
                errors[n] = "Every line of the same order must have the same order date."
            if r["ads"] is not None:
                ad_days[r["date"]] = ad_days.get(r["date"], ZERO) + Decimal(r["ads"])
            continue
        order = links.orders.get(line_key(r))
        if order is None:
            errors[n] = "Referenced order/line is not imported for this store. Import orders first."
            continue
        reasons = []
        if r["date"] < order["date"]:
            reasons.append("Adjustment date precedes its order date.")
        if report_type == "refunds":
            revenue, qty = refunds.get(line_key(r), (ZERO, 0))
            revenue += Decimal(r["refund_ex_tax"])
            qty += int(r["returned_quantity"])
            refunds[line_key(r)] = (revenue, qty)
            if revenue > Decimal(order["gross_ex_tax"]) - Decimal(order["discount_ex_tax"]):
                reasons.append("Cumulative refunds exceed the original net sale.")
            if qty > int(order["quantity"]):
                reasons.append("Cumulative returned quantity exceeds sold quantity.")
        elif r["category"] == "Advertising":
            total = ad_days.get(r["date"], ZERO) + Decimal(r["fee_amount"])
            ad_days[r["date"]] = total
            if total < 0:
                reasons.append(
                    "Net advertising reversals exceed recorded advertising for this day."
                )
        if reasons:
            errors[n] = " ".join(reasons)
    return errors


def warnings(report_type: str, accepted: list[dict]) -> list[str]:
    out = []
    if report_type == "orders":
        incomplete = sum(
            1
            for r in accepted
            if any(r[k] is None for k in ("cogs", "shipping", "ads", "overhead"))
            or r["fees_complete"] == "no"
        )
        if incomplete:
            out.append(
                f"{incomplete} order lines have missing or unconfirmed costs; profit for them"
                " stays incomplete until corrected."
            )
        if any(r["cogs"] is not None for r in accepted):
            out.append(
                "cogs is kept with the record for review but not booked: COGS comes from"
                " Products & COGS batches."
            )
    if report_type == "refunds":
        if any(r["cogs_reversal"] is None for r in accepted):
            out.append("Some return COGS reversals are unknown; affected profit stays incomplete.")
        if any(r["cogs_reversal"] not in (None, "0.0000") for r in accepted):
            out.append(
                "cogs_reversal is kept with the record but not booked: COGS restoration follows"
                " the store's refund settings."
            )
    if report_type == "fees" and any(
        r["category"] != "Advertising" and AD_WORDS.search(r["description"]) for r in accepted
    ):
        out.append(
            "An advertising-like description has no Advertising category; it stays a Marketplace"
            " fee. Set category=Advertising to count it as ad spend; never repeat an orders ads"
            " amount."
        )
    if report_type != "settlements" and any(r["settlement_id"] is None for r in accepted):
        out.append(
            "Some rows have no settlement link; they count in profit but not in deposit"
            " reconciliation."
        )
    return out


# ---- facts ----------------------------------------------------------------------------------
def _ts(day: str, tz: str) -> datetime:
    return datetime.combine(date.fromisoformat(day), datetime.min.time(), tzinfo=ZoneInfo(tz))


def fee_code(description: str) -> str:
    return SLUG.sub("_", description.lower()).strip("_")[:60] or "unclassified"


def order_facts(
    rows_by_order: dict[str, list[dict]], tz: str, tax_basis: str, currency: str, status: str
) -> list[Order]:
    """One Order per order_id from its active rows (module docstring). `status` 'undone' with
    zero rows: the caller passes the undone rows and every line is zeroed so the restatement
    takes the order out of sales."""
    zero = status == "undone"
    orders = []
    for order_id, rows in sorted(rows_by_order.items()):
        lines, total = [], ZERO
        for r in sorted(rows, key=lambda x: x["line_id"]):
            gross, disc, tax = (
                Decimal(r["gross_ex_tax"]), Decimal(r["discount_ex_tax"]), Decimal(r["tax"])
            )  # fmt: skip
            if zero:
                gross = disc = tax = ZERO
            price = gross + tax if tax_basis == "inclusive" else gross
            lines.append(
                OrderLine(
                    r["line_id"], r["sku"], 0 if zero else int(r["quantity"]), price, tax, disc
                )
            )
            total += gross - disc + tax
        orders.append(
            Order(
                order_id,
                status,
                _ts(rows[0]["date"], tz),
                currency,
                tuple(lines),
                total,
                "unknown",
                order_name=order_id,
            )
        )
    return orders


def cost_fees(rows: list[dict], tz: str, currency: str, batch8: str, reverse: bool) -> list[Fee]:
    """shipping / overhead columns as Fee events (cost negative; `reverse` posts the undo)."""
    fees = []
    for r in rows:
        for column, code in (("shipping", "shipping_charge"), ("overhead", "overhead")):
            if r[column] is None or Decimal(r[column]) == 0:
                continue
            amount = Decimal(r[column]) if reverse else -Decimal(r[column])
            ext = f"{r['order_id']}:{r['line_id']}:{column}@{batch8}" + ("~undo" if reverse else "")
            fees.append(
                Fee(ext, r["order_id"], "upload_cost", code, _ts(r["date"], tz), amount, currency)
            )
    return fees


def marketplace_fees(
    rows: list[dict], tz: str, currency: str, batch8: str, reverse: bool
) -> list[Fee]:
    """Marketplace-category fee rows (Advertising rows are ad spend, see ad_days)."""
    out = []
    for r in rows:
        if r["category"] == "Advertising":
            continue
        amount = Decimal(r["fee_amount"]) if reverse else -Decimal(r["fee_amount"])
        ext = f"{r['fee_id']}@{batch8}" + ("~undo" if reverse else "")
        out.append(
            Fee(
                ext,
                r["order_id"],
                "marketplace_upload",
                fee_code(r["description"]),
                _ts(r["date"], tz),
                amount,
                currency,
            )  # fmt: skip
        )
    return out


def refund_facts(
    rows: list[dict], tz: str, tax_basis: str, currency: str, batch8: str, reverse: bool
) -> list[Refund]:
    """Refund events; `reverse` posts the compensating (negated) refund of an undo."""
    sign = Decimal(-1) if reverse else Decimal(1)
    out = []
    for r in rows:
        principal, tax = Decimal(r["refund_ex_tax"]), Decimal(r["tax_reversal"])
        amount = principal + tax if tax_basis == "inclusive" else principal
        qty = int(r["returned_quantity"])
        out.append(
            Refund(
                f"{r['refund_id']}@{batch8}" + ("~undo" if reverse else ""),
                r["order_id"],
                r["line_id"],
                _ts(r["date"], tz),
                -qty if reverse else qty,
                sign * amount,
                currency,
                sign * tax,
                return_condition="SELLABLE" if qty > 0 else "UNKNOWN",
            )
        )
    return out


def ad_dates(report_type: str, rows: list[dict]) -> set[str]:
    """Days whose upload ad spend changes with these rows."""
    if report_type == "orders":
        return {r["date"] for r in rows if r["ads"] is not None}
    if report_type == "fees":
        return {r["date"] for r in rows if r["category"] == "Advertising"}
    return set()
