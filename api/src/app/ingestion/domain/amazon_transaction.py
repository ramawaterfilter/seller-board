"""Amazon "Date Range" transaction report -> marketplace-upload templates (WP-23, REQ-186,
SCR-138; owner request 2026-12-26). Pure: no framework imports, Decimal only.

The monthly transaction download carries every settlement line of the account: Order and
Refund lines with their fees, non-order fees (advertising, FBA inventory, voucher fees),
adjustments and bank transfers. `uploads.read_file` detects its header (`MARKERS`, after the
report's preamble lines) and asks this module for the rows of the chosen report type:
- orders:      Order lines, one template row per order x SKU (split lines summed);
- refunds:     Refund lines (units counted as returned, PENDING: no COGS restoration);
- fees:        per-line selling / FBA / other fees of Order and Refund lines (a positive value
               on a refund line is a fee reversal) plus store-level non-order lines, Cost of
               Advertising as category Advertising;
- settlements: Transfer lines (deposit = money moved to the bank).
Facilitator tax ("marketplace withheld tax") is added to the tax column so it nets to zero and
never enters Sales or the tax line (CALC-113). Buyer city / postcode columns are never read.
"""

import re
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.ingestion.domain.amazon_report import (
    NUMBER,
    ORDER_COLUMNS,
    FileError,
    check_numbers,
    vat_notes,
)

MARKERS = frozenset(
    {"date/time", "settlement id", "type", "order id", "sku", "description", "quantity",
     "product sales", "selling fees", "fba fees", "total"}
)  # fmt: skip
REFUND_COLUMNS = (
    "refund_id", "order_id", "line_id", "date", "refund_ex_tax", "tax_reversal",
    "returned_quantity", "cogs_reversal", "currency", "settlement_id", "settlement_amount",
    "return_condition",
)  # fmt: skip
FEE_COLUMNS = (
    "fee_id", "order_id", "line_id", "date", "fee_amount", "description", "currency",
    "settlement_id", "settlement_amount", "category",
)  # fmt: skip
SETTLEMENT_COLUMNS = ("settlement_id", "date", "deposit", "currency")
CURRENCY_NOTE = re.compile(r"All amounts in ([A-Z]{3})")
SLUG = re.compile(r"[^a-z0-9]+")
Q4, ZERO = Decimal("0.0001"), Decimal("0")
REVENUE = ("product sales", "postage credits", "gift wrap credits", "promotional rebates")
TAXES = (
    "product sales tax", "shipping credits tax", "giftwrap credits tax",
    "promotional rebates tax", "marketplace withheld tax",
)  # fmt: skip
LINE_FEES = (
    ("selling fees", "Selling fees"), ("fba fees", "FBA fees"),
    ("other transaction fees", "Other transaction fees"), ("other", "Other"),
)  # fmt: skip
AD_WORDS = re.compile(r"advertis|sponsored", re.IGNORECASE)
NUMERIC = (*REVENUE, *TAXES, *(c for c, _ in LINE_FEES), "quantity", "total")
# ponytail: zone abbreviations Amazon prints for the marketplaces we sell on (UK, EU, US, IN, JP,
# AU); an unknown abbreviation is read in the store timezone and named in the file notes
ZONES = {
    "UTC": 0, "GMT": 0, "BST": 60, "WET": 0, "WEST": 60, "CET": 60, "CEST": 120, "EET": 120,
    "EEST": 180, "IST": 330, "JST": 540, "AEST": 600, "AEDT": 660, "AWST": 480,
    "PST": -480, "PDT": -420, "MST": -420, "MDT": -360, "CST": -360, "CDT": -300, "EST": -300,
    "EDT": -240,
}  # fmt: skip


def _dec(value: str) -> Decimal:
    value = value.strip()
    return Decimal(value.replace(",", "")) if value and NUMBER.fullmatch(value) else ZERO


def _money(value: Decimal) -> str:
    return format(value.quantize(Q4), "f")


def _stamp(value: str, tz: str) -> tuple[str, str | None]:
    """'1 Nov 2026 01:07:39 UTC' -> (business day in the store timezone, unknown zone abbreviation
    or None); bad text passes through so normalize() reports INVALID_DATE on it."""
    text = value.strip()
    head, _, zone = text.rpartition(" ")
    minutes = ZONES.get(zone.upper())
    offset = ZoneInfo(tz) if minutes is None else timezone(timedelta(minutes=minutes))
    try:
        stamp = datetime.strptime(head, "%d %b %Y %H:%M:%S").replace(tzinfo=offset)  # noqa: DTZ007
    except ValueError:
        return text, None
    day = stamp.astimezone(ZoneInfo(tz)).date().isoformat()
    return day, (zone if minutes is None else None)


def _day(value: str, tz: str) -> str:
    return _stamp(value, tz)[0]


def report_currency(preamble: list[list[str]], fallback: str) -> str:
    for cells in preamble:
        for cell in cells:
            m = CURRENCY_NOTE.search(cell)
            if m:
                return m.group(1)
    return fallback


def to_template(
    report_type: str,
    headers: list[str],
    rows: list[tuple[int, list[str]]],
    tz: str,
    currency: str,
    rate_on=None,
) -> tuple[list[str], list[tuple[int, list[str]]], list[str]]:
    """(template headers, [(file row, cells)], notes) for `report_type`. `rate_on`: day -> the
    entity's approved STD VAT rate or None; given, a line whose tax columns are all 0 carries
    VAT inside its amounts (a UK seller's report) and the tax is derived from that rate."""
    idx = {h.strip().lower(): i for i, h in enumerate(headers)}

    def cell(cells: list[str], name: str) -> str:
        i = idx.get(name)
        return cells[i].strip() if i is not None and i < len(cells) else ""

    def kind_of(c) -> str:  # "A-to-z Guarantee Refund", "Chargeback Refund" are refunds too
        k = cell(c, "type").lower()
        return "refund" if k.endswith("refund") else k

    for n, c in rows:
        for column in NUMERIC:
            check_numbers(n, cell(c, column), column)
    typed = [(n, c, kind_of(c)) for n, c in rows]
    counts = {"order": 0, "refund": 0, "transfer": 0, "fee": 0}
    for _, _, kind in typed:
        counts[kind if kind in counts else "fee"] += 1
    unknown_zones = sorted({z for _, c, _ in typed if (z := _stamp(cell(c, "date/time"), tz)[1])})
    if report_type == "orders":
        out, notes = _orders(typed, cell, tz, currency, counts, rate_on)
    elif report_type == "refunds":
        out, notes = _refunds(typed, cell, tz, currency, counts, rate_on)
    elif report_type == "fees":
        out, notes = _fees(typed, cell, tz, currency, counts)
    else:
        out, notes = _settlements(typed, cell, tz, currency, counts)
    if not out:
        raise FileError(
            "IMPORT_FORMAT", f"This transaction report has no {report_type} lines to import."
        )
    headers_out = {
        "orders": ORDER_COLUMNS, "refunds": REFUND_COLUMNS, "fees": FEE_COLUMNS,
        "settlements": SETTLEMENT_COLUMNS,
    }[report_type]  # fmt: skip
    summary = (
        f"Amazon transaction report detected ({len(rows)} lines: {counts['order']} order,"
        f" {counts['refund']} refund, {counts['fee']} fee or adjustment, {counts['transfer']}"
        f" transfer); {len(out)} {report_type} rows prepared (row numbers count prepared rows,"
        " one file line can yield several fee rows)."
    )
    # one file line may yield several template rows (fees) and ing.upload_record keys on
    # (batch, row_no), so prepared rows are numbered 2.. in file order
    numbered = [(i, cells) for i, (_, cells) in enumerate(out, start=2)]
    if unknown_zones:
        notes.append(
            f"Timestamps in {', '.join(unknown_zones)} (unknown time zone) were read in the"
            f" store timezone {tz}."
        )
    return list(headers_out), numbered, [summary, *notes]


def _settle(cells, cell, sign: int) -> tuple[str, str]:
    """settlement link of a line when its total has the expected sign (else blank pair)."""
    total, sid = _dec(cell(cells, "total")), cell(cells, "settlement id")
    if sid and (total >= ZERO if sign >= 0 else total <= ZERO):
        return sid, _money(total)
    return "", ""


def _vat(rate_on, day: str, tax: Decimal, *amounts: Decimal):
    """(tax, ex-tax amounts, 'derived' | 'untaxed' | None): a line without reported tax on a VAT
    entity carries the VAT inside `amounts`; split it out at the day's approved STD rate."""
    if rate_on is None or tax != ZERO or not any(amounts):
        return tax, amounts, None
    rate = rate_on(day)
    if rate is None:
        return tax, amounts, "untaxed"
    net = sum(amounts, ZERO)
    return net - net / (1 + rate), tuple(a / (1 + rate) for a in amounts), "derived"


def _orders(typed, cell, tz, currency, counts, rate_on=None):
    groups: OrderedDict[tuple[str, str], dict] = OrderedDict()
    vat = {"derived": 0, "untaxed": 0}
    for n, c, kind in typed:
        if kind != "order":
            continue
        key = (cell(c, "order id"), cell(c, "sku"))
        day = _day(cell(c, "date/time"), tz)
        g = groups.setdefault(key, {
            "row": n, "date": day, "product": cell(c, "description"),
            "qty": 0, "gross": ZERO, "tax": ZERO, "promo": ZERO, "total": ZERO,
            "settlement": cell(c, "settlement id"),
        })  # fmt: skip
        gross = sum(_dec(cell(c, k)) for k in REVENUE if k != "promotional rebates")
        promo = _dec(cell(c, "promotional rebates"))
        tax, (gross, promo), note = _vat(
            rate_on, day, sum(_dec(cell(c, k)) for k in TAXES), gross, promo
        )
        if note:
            vat[note] += 1
        g["qty"] += int(_dec(cell(c, "quantity")))
        g["gross"] += gross
        g["tax"] += tax
        g["promo"] += promo
        g["total"] += _dec(cell(c, "total"))
    # lines of one order post on different days (shipments); the template wants one order
    # date, so every line takes the order's earliest posted day
    order_day: dict[str, str] = {}
    for (order_id, _), g in groups.items():
        order_day[order_id] = min(order_day.get(order_id, g["date"]), g["date"])
    out = []
    for (order_id, sku), g in groups.items():
        settlement = (g["settlement"], _money(g["total"])) if g["total"] >= ZERO else ("", "")
        out.append((g["row"], [
            order_id, sku, order_day[order_id], sku, g["product"][:200], str(g["qty"]),
            _money(g["gross"]),
            _money(-g["promo"]), _money(g["tax"]), "", "", "", "", "no", currency, *settlement,
        ]))  # fmt: skip
    merged = counts["order"] - len(out)
    notes = [
        "Order lines: sales include postage and gift-wrap credits; promotional rebates become"
        " the discount; marketplace-withheld tax is netted into the tax column (CALC-113);"
        " settlement_amount is the line total after Amazon fees; every line of an order takes"
        " the order's earliest posted day; fees_complete = no until the fees of this report are"
        " uploaded and confirmed."
    ]
    if merged:
        notes.append(f"{merged} split order lines were summed into their order x SKU row.")
    return out, notes + vat_notes(vat["derived"], vat["untaxed"])


def _refunds(typed, cell, tz, currency, counts, rate_on=None):
    out, seen = [], {}
    vat = {"derived": 0, "untaxed": 0}
    for n, c, kind in typed:
        if kind != "refund":
            continue
        order_id, sku = cell(c, "order id"), cell(c, "sku")
        day = _day(cell(c, "date/time"), tz)
        base = f"AMZ-REFUND|{order_id}|{sku}|{day}"
        seen[base] = seen.get(base, 0) + 1
        refund_id = base if seen[base] == 1 else f"{base}|{seen[base]}"
        revenue = -sum(_dec(cell(c, k)) for k in REVENUE)
        tax, (revenue,), note = _vat(rate_on, day, -sum(_dec(cell(c, k)) for k in TAXES), revenue)
        if note:
            vat[note] += 1
        qty = abs(int(_dec(cell(c, "quantity") or "0")))
        out.append((n, [
            refund_id, order_id, sku, day, _money(revenue), _money(tax), str(qty), "", currency,
            *_settle(c, cell, -1), "PENDING" if qty else "",
        ]))  # fmt: skip
    notes = [
        "Refund lines: refunded units count as returned but the report does not say whether"
        " they came back resalable, so they are PENDING (no COGS restoration); mark them"
        " SELLABLE with a template file once stock was restocked. A-to-z Guarantee and"
        " chargeback refunds are refunds of their order."
    ]
    return out, notes + vat_notes(vat["derived"], vat["untaxed"])


def _fees(typed, cell, tz, currency, counts):
    out, seen = [], {}

    def fee_id(*parts: str) -> str:
        base = "|".join(p for p in parts if p)
        seen[base] = seen.get(base, 0) + 1
        return base if seen[base] == 1 else f"{base}|{seen[base]}"

    for n, c, kind in typed:
        day = _day(cell(c, "date/time"), tz)
        if kind in ("order", "refund"):
            order_id, sku = cell(c, "order id"), cell(c, "sku")
            for column, label in LINE_FEES:
                value = _dec(cell(c, column))
                if value == ZERO:
                    continue
                out.append((n, [
                    fee_id("AMZ-FEE", order_id, sku, SLUG.sub("_", column), day), order_id, sku,
                    day, _money(-value), label, currency, "", "", "Marketplace",
                ]))  # fmt: skip
            continue
        if kind == "transfer":
            continue
        total = _dec(cell(c, "total"))
        if total == ZERO:
            continue
        description = cell(c, "description") or cell(c, "type") or "Amazon fee"
        category = "Advertising" if AD_WORDS.search(description) else "Marketplace"
        sid = cell(c, "settlement id")
        out.append((n, [
            fee_id("AMZ-FEE", sid, SLUG.sub("_", kind)[:16],
                   SLUG.sub("_", description.lower())[:24], day),
            "", "", day, _money(-total), description[:300], currency,
            *((sid, _money(total)) if sid else ("", "")), category,
        ]))  # fmt: skip
    notes = [
        "Fee rows: selling, FBA and other fees of each order or refund line are linked to that"
        " line (a positive fee on a refund line reverses the charge) and carry no settlement"
        " link, because the order row's settlement_amount already nets them; advertising, FBA"
        " inventory, voucher and adjustment lines are store-level fees without an order and"
        " carry their settlement link, so a settlement's linked total reconciles to its deposit."
    ]
    return out, notes


def _settlements(typed, cell, tz, currency, counts):
    out = []
    for n, c, kind in typed:
        if kind != "transfer":
            continue
        out.append((n, [
            cell(c, "settlement id"), _day(cell(c, "date/time"), tz),
            _money(-_dec(cell(c, "total"))), currency,
        ]))  # fmt: skip
    return out, ["Transfer lines become deposits (money moved to the bank account)."]
