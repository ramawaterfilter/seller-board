"""Owner's UK dealer sheet -> B2B import template rows (CC-002, SCR-126, REQ-109). Pure: no I/O.

Sheet columns: Dealer Name, Invioce Number, Date, Month, SKU, Category, Selling Price, Quantity,
Total, Currency, Month. The invoice number and date appear on an invoice's first row only and
carry down to the blank rows under it until the next number. Rows whose SKU is a freight marker
carry the freight in Total and no price. Prices are before VAT (UNVERIFIED, CA)."""

from datetime import date, datetime
from decimal import Decimal, InvalidOperation

SHEET_HEADERS = (
    "dealer name",
    "invioce number",
    "date",
    "month",
    "sku",
    "category",
    "selling price",
    "quantity",
    "total",
    "currency",
)
FREIGHT_MARKERS = {
    "shipping charges",
    "freight charges",
    "shipping",
    "freight",
    "postage",
    "carriage",
}
TOLERANCE = Decimal("0.01")
DATE_FORMATS = ("%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d")


def is_sheet(headers: list[str] | None) -> bool:
    cols = [h.strip().lower() for h in headers or []]
    return tuple(cols[: len(SHEET_HEADERS)]) == SHEET_HEADERS


def parse_day(value: str) -> date | None:
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(value.strip(), fmt).date()  # noqa: DTZ007  (a calendar day)
        except ValueError:
            continue
    return None


def _dec(value: str) -> Decimal | None:
    try:
        out = Decimal(value.replace(",", "").strip() or "0")
    except InvalidOperation:
        return None
    return out if out.is_finite() else None


def to_template(
    rows: list[dict],
    *,
    warehouse_code: str,
    tax_code: str,
    currency: str,
    customers: dict[str, str],
) -> tuple[list[tuple[int, dict]], list[dict]]:
    """rows: sheet rows as dicts keyed by the lower-cased header (row 2 = first data row).
    customers: lower-cased legal / trade name -> customer_code of the chosen entity.
    Returns (template rows as (sheet row number, template dict), errors). Freight rows add to the
    freight_charged of the invoice they follow (template keeps it on every row; the validator
    takes the first row's value), so the returned rows carry the invoice total freight."""
    out: list[tuple[int, dict]] = []
    errors: list[dict] = []
    current: dict | None = None  # the open invoice: key, customer_code, doc_date, rows
    freight: dict[str, Decimal] = {}
    lined: set[str] = set()  # invoices that already have a product row

    def bad(n, field, code, message):
        errors.append({"row": n, "field": field, "code": code, "message": message})

    for n, raw in enumerate(rows, start=2):
        row = {k: (raw.get(k) or "").strip() for k in SHEET_HEADERS}
        if not any(row.values()):
            continue
        if any(v and v[0] in "=+@" for v in row.values()):
            bad(n, "*", "FORMULA_REJECTED", "Cells may not start with = + or @.")
            continue
        number = row["invioce number"]
        if number:
            day = parse_day(row["date"])
            if day is None:
                bad(n, "date", "INVALID_DATE", "Use d/m/yyyy or dd-mm-yyyy.")
            dealer = row["dealer name"].lower()
            code = customers.get(dealer)
            if code is None:
                bad(
                    n,
                    "dealer name",
                    "UNKNOWN_CUSTOMER",
                    f"No active customer of this entity named '{row['dealer name']}'.",
                )
            current = {
                "key": number,
                "customer_code": code or "",
                "doc_date": day.isoformat() if day else "",
            }
            freight.setdefault(number, Decimal(0))
        elif current is None:
            bad(n, "invioce number", "REQUIRED", "The first row needs an invoice number.")
            continue
        if row["currency"] and row["currency"].upper() != currency:
            bad(n, "currency", "IMPORT_CURRENCY", f"This entity's B2B store trades in {currency}.")
        sku = row["sku"]
        total = _dec(row["total"])
        if sku.lower() in FREIGHT_MARKERS:
            if row["selling price"] or row["quantity"]:
                bad(n, "sku", "FREIGHT_ROW", "A freight row carries only the amount in Total.")
            elif current["key"] not in lined:
                bad(n, "sku", "FREIGHT_ROW", "A freight row must follow a product row.")
            elif total is None or total < 0:
                bad(n, "total", "INVALID_NUMBER", "Total is not a valid amount.")
            else:
                freight[current["key"]] += total
            continue
        price, qty = _dec(row["selling price"]), _dec(row["quantity"])
        known = price is not None and qty is not None and total is not None
        if known and abs(price * qty - total) > TOLERANCE:
            bad(n, "total", "TOTAL_MISMATCH",
                f"Total {total} differs from price x qty {price * qty}")
        lined.add(current["key"])
        out.append(
            (
                current["key"],
                {
                    "_row": n,
                    "invoice_key": current["key"],
                    "customer_code": current["customer_code"],
                    "doc_date": current["doc_date"],
                    "place_of_supply": "",
                    "external_ref_type": "legacy_invoice",
                    "external_ref": current["key"],
                    "sku": sku,
                    "hsn": "",
                    "tax_code": tax_code,
                    "qty": row["quantity"],
                    "list_price": row["selling price"],
                    "disc_pct": "0",
                    "warehouse_code": warehouse_code,
                    "foc": "false",
                    "invoice_discount": "0",
                    "freight_charged": "0",
                },
            )
        )
    result = []
    for key, t in out:
        t["freight_charged"] = str(freight.get(key, Decimal(0)))
        result.append((t.pop("_row"), t))
    return result, errors
