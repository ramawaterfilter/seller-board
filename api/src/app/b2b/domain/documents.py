"""Pure B2B document arithmetic (WP-31; cookbook §12G): CALC-093 taxable value with invoice
discount allocation, CALC-094 GST per line and on freight, CALC-095 net sales, CALC-100 dedup,
DC-10 document numbers. Exact Decimal; quantised only at posting (§3.1 tax-document rounding)."""

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.tax.domain.gst import ZERO, quantise, tax_split

DOC_NO = re.compile(r"^[A-Za-z0-9/-]{1,16}$")
_EXT_REF_STRIP = re.compile(r"\s+")


@dataclass(frozen=True)
class LineIn:
    qty: Decimal
    list_price: Decimal
    disc_pct: Decimal
    rate: Decimal
    foc: bool = False


@dataclass(frozen=True)
class LineOut:
    value: Decimal  # qty x list x (1 - disc), before the invoice discount
    alloc: Decimal  # share of the invoice discount
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    vat: Decimal = ZERO  # CC-002: VAT_SELLER documents; 0 on GST documents


@dataclass(frozen=True)
class DocTotals:
    lines: list[LineOut]
    freight_taxable: Decimal
    freight_rate: Decimal
    freight_tax: tuple[Decimal, Decimal, Decimal, Decimal]  # cgst, sgst, igst, vat
    taxable_total: Decimal  # lines + taxable freight (CALC-095 basis)
    cgst_total: Decimal
    sgst_total: Decimal
    igst_total: Decimal
    grand_total: Decimal
    vat_total: Decimal = ZERO


def allocate(amount: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """CALC-023: `amount` split by weight at 0.0001; the remainder goes to the largest weight
    so the parts sum back exactly."""
    total = sum(weights, ZERO)
    if not weights or total == 0:
        return [ZERO for _ in weights]
    q = Decimal("0.0001")
    parts = [(amount * w / total).quantize(q) for w in weights]
    parts[max(range(len(weights)), key=lambda i: weights[i])] += amount - sum(parts, ZERO)
    return parts


def line_values(lines: list[LineIn]) -> list[Decimal]:
    """CALC-093 line value; free-of-cost lines carry no value (GV-109 FOC to expense)."""
    return [ZERO if ln.foc else ln.qty * ln.list_price * (1 - ln.disc_pct) for ln in lines]


def taxable(lines: list[LineIn], invoice_discount: Decimal) -> tuple[list[Decimal], Decimal]:
    """CALC-093 (GV-105): line taxable after the allocated invoice discount, and the total."""
    values = line_values(lines)
    if invoice_discount > sum(values, ZERO):
        raise ValueError("invoice discount exceeds the line values")
    alloc = allocate(invoice_discount, values)
    return [v - a for v, a in zip(values, alloc, strict=True)], sum(values, ZERO) - invoice_discount


def principal_rate(lines: list[LineIn], taxables: list[Decimal]) -> Decimal:
    """Freight follows the principal supply: the line with the highest taxable value, ties ->
    the higher rate (⚠ CA to confirm)."""
    best = max(range(len(lines)), key=lambda i: (taxables[i], lines[i].rate), default=None)
    return ZERO if best is None else lines[best].rate


def compute(
    lines: list[LineIn],
    invoice_discount: Decimal,
    freight_charged: Decimal,
    supply: str,
    posting: bool = False,
) -> DocTotals:
    """Whole-document CALC-093/094. With `posting` every line amount is quantised to the minor
    unit first and totals are sums of the quantised lines, so the legal document foots."""
    q = quantise if posting else (lambda v: v)
    values = line_values(lines)
    taxables, _ = taxable(lines, invoice_discount)
    alloc = allocate(invoice_discount, values)
    outs = []
    for ln, value, a, t in zip(lines, values, alloc, taxables, strict=True):
        tq = q(t)
        c, s, i, v = (q(x) for x in tax_split(tq, ln.rate, supply))
        outs.append(LineOut(value, a, tq, c, s, i, v))
    f_rate = principal_rate(lines, taxables) if freight_charged else ZERO
    f_taxable = q(freight_charged)
    f_tax = tuple(q(x) for x in tax_split(f_taxable, f_rate, supply))
    taxable_total = sum((o.taxable for o in outs), ZERO) + f_taxable
    cgst = sum((o.cgst for o in outs), ZERO) + f_tax[0]
    sgst = sum((o.sgst for o in outs), ZERO) + f_tax[1]
    igst = sum((o.igst for o in outs), ZERO) + f_tax[2]
    vat = sum((o.vat for o in outs), ZERO) + f_tax[3]
    return DocTotals(
        outs,
        f_taxable,
        f_rate,
        f_tax,
        taxable_total,
        cgst,
        sgst,
        igst,
        taxable_total + cgst + sgst + igst + vat,
        vat,
    )


def net_sales(
    taxable_total: Decimal, freight_taxable: Decimal, credit_note_taxable: Decimal
) -> Decimal:
    """CALC-095 (GV-108): ex-GST B2B sales after credit notes."""
    return taxable_total + freight_taxable - credit_note_taxable


def normalise_ref(ref: str | None) -> str | None:
    """External references compare upper-cased with whitespace removed."""
    if ref is None:
        return None
    out = _EXT_REF_STRIP.sub("", ref).upper()
    return out or None


def dedup_status(
    ref: str | None, shopify_draft_refs: set[str], amazon_business_refs: set[str]
) -> str:
    """CALC-100 (GV-113) exact rule: a reference equal to a Shopify draft order or an Amazon
    Business order is blocked; otherwise clear (the amount / date window rule is in the service)."""
    norm = normalise_ref(ref)
    if norm and norm in {normalise_ref(r) for r in shopify_draft_refs | amazon_business_refs}:
        return "BLOCKED_DUPLICATE"
    return "CLEAR"


def window_match(total: Decimal, day: date, other_total: Decimal, other_day: date) -> bool:
    """PROPOSED fuzzy rule: |Δ total| <= 1.00 and within ±3 days -> warning to acknowledge."""
    return abs(total - other_total) <= Decimal("1.00") and abs((day - other_day).days) <= 3


def internal_doc_no(prefix: str, pad_width: int, n: int) -> str:
    out = f"{prefix}{n:0{pad_width}d}"
    if not DOC_NO.fullmatch(out):
        raise ValueError("document number exceeds 16 characters")
    return out
