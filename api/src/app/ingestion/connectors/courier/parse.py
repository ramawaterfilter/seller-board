"""CON-32 courier / 3PL charge files: canonical CSV layout (integration/connector_contracts.md,
CON-32 source fields). Pure: no framework imports.

Read only. Only allow-listed columns are kept; consignee name / address / phone and any other
column are dropped at parse and never stored (DPDP / GDPR, spec §5.5). Provider-specific
layouts and any provider API are DISC-33 / DISC-39: until confirmed, a file must use the
canonical column names below.
"""

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

MAX_BYTES = 10 * 1024 * 1024
MAX_ROWS = 50_000
FOOTING_TOLERANCE = Decimal("1.00")  # PROPOSED (spec §3.8), currency units
MONEY = (
    "forward_charge",
    "return_charge",
    "cod_charge",
    "rto_charge",
    "other_charge",
    "gst_on_charges",
)
TEXT = ("awb", "order_ref", "invoice_no", "other_charge_label", "zone")
DATES = ("invoice_date", "pickup_date", "closed_date")
INTS = ("charged_weight_g", "declared_weight_g")
ENUMS = {
    "payment_type": ("prepaid", "cod", "unknown"),
    "shipment_status": ("delivered", "rto", "in_transit", "lost", "unknown"),
}
ALLOWED = (
    set(MONEY)
    | set(TEXT)
    | set(DATES)
    | set(INTS)
    | set(ENUMS)
    | {
        "currency",
        "invoice_total",
    }
)
AMOUNT = re.compile(r"^\d{1,14}(\.\d{1,4})?$")


@dataclass
class Parsed:
    rows: list[dict] = field(default_factory=list)
    dropped_columns: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    invoice_totals: dict[str, Decimal] = field(default_factory=dict)


def normalise_awb(value: str | None) -> str | None:
    value = re.sub(r"[\s-]", "", value or "").upper()
    return value or None


def normalise_ref(value: str | None) -> str | None:
    value = (value or "").strip().lstrip("#").strip().upper()
    return value or None


def line_hash(row: dict) -> str:
    body = {k: (str(v) if v is not None else None) for k, v in sorted(row.items())}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def line_total(row: dict) -> Decimal:
    """Σ of a line for footing: every charge plus GST on charges."""
    return sum((row[k] for k in MONEY), Decimal(0))


def footing(line_sum: Decimal, invoice_total: Decimal | None) -> tuple[str, Decimal | None]:
    if invoice_total is None:
        return "no_header_total", None
    variance = line_sum - invoice_total
    return ("balanced" if abs(variance) <= FOOTING_TOLERANCE else "unbalanced"), variance


def parse(content: str, default_currency: str) -> Parsed:
    out = Parsed()
    if len(content.encode()) > MAX_BYTES:
        out.errors.append("File is larger than 10 MB.")
        return out
    reader = csv.DictReader(io.StringIO(content.lstrip("﻿")))
    headers = [h.strip().lower() for h in (reader.fieldnames or [])]
    reader.fieldnames = headers
    out.dropped_columns = sorted(h for h in headers if h and h not in ALLOWED)
    for need in ("invoice_no", "invoice_date"):
        if need not in headers:
            out.errors.append(f"Missing required column {need}.")
    if "awb" not in headers and "order_ref" not in headers:
        out.errors.append("The file needs an awb or an order_ref column.")
    if out.errors:
        return out
    for n, raw in enumerate(reader, start=2):  # line 1 is the header
        if n - 1 > MAX_ROWS:
            out.errors.append("File has more than 50,000 rows.")
            break
        if not any((v or "").strip() for k, v in raw.items() if k in ALLOWED):
            continue
        row, problems = _row(raw, default_currency)
        if problems:
            out.errors.extend(f"Line {n}: {p}" for p in problems)
            if len(out.errors) >= 20:
                break
            continue
        total = (raw.get("invoice_total") or "").strip()
        if total:
            if not AMOUNT.match(total):
                out.errors.append(f"Line {n}: invoice_total is not an amount.")
                continue
            previous = out.invoice_totals.setdefault(row["invoice_no"], Decimal(total))
            if previous != Decimal(total):
                out.errors.append(f"Line {n}: invoice_total differs within {row['invoice_no']}.")
                continue
        out.rows.append(row)
    return out


def _row(raw: dict, default_currency: str) -> tuple[dict, list[str]]:
    get = lambda k: (raw.get(k) or "").strip()  # noqa: E731
    problems, row = [], {}
    for k in MONEY:
        value = get(k) or "0"
        if not AMOUNT.match(value):
            problems.append(f"{k} must be a non-negative amount with up to 4 decimals.")
            continue
        row[k] = Decimal(value)
    for k in DATES:
        value = get(k)
        try:
            row[k] = date.fromisoformat(value) if value else None
        except ValueError:
            problems.append(f"{k} must be YYYY-MM-DD.")
    for k in INTS:
        value = get(k)
        if value and not value.isdigit():
            problems.append(f"{k} must be a whole number of grams.")
        row[k] = int(value) if value.isdigit() else None
    for k, allowed in ENUMS.items():
        value = get(k).lower() or "unknown"
        if value not in allowed:
            problems.append(f"{k} must be one of {', '.join(allowed)}.")
        row[k] = value
    row["currency"] = (get("currency") or default_currency).upper()
    if not re.fullmatch(r"[A-Z]{3}", row["currency"]):
        problems.append("currency must be an ISO 4217 code.")
    row["invoice_no"] = get("invoice_no")[:120] or None
    row["awb"] = normalise_awb(get("awb"))
    row["order_ref"] = normalise_ref(get("order_ref"))
    row["other_charge_label"] = get("other_charge_label")[:120] or None
    row["zone"] = get("zone")[:60] or None
    if not row["invoice_no"]:
        problems.append("invoice_no is required.")
    if row.get("invoice_date") is None and "invoice_date must be YYYY-MM-DD." not in problems:
        problems.append("invoice_date is required.")
    if not row["awb"] and not row["order_ref"]:
        problems.append("awb or order_ref is required.")
    try:
        if not problems and line_total(row) == 0:
            problems.append("the line carries no charge.")
    except (InvalidOperation, KeyError):
        pass
    return row, problems


def match(awb_orders: set, ref_orders: set) -> tuple[str, str | None, object]:
    """Spec §3.8 steps 1-3: (status, method, order_id). Several candidates on one side, or
    the two sides naming different orders, is ambiguous and never applied."""
    if len(awb_orders) > 1 or len(ref_orders) > 1:
        return "ambiguous", None, None
    a = next(iter(awb_orders), None)
    r = next(iter(ref_orders), None)
    if a and r:
        return ("matched", "awb_and_order_ref", a) if a == r else ("ambiguous", None, None)
    if a:
        return "matched", "awb", a
    if r:
        return "matched", "order_ref", r
    return "unmatched", None, None
