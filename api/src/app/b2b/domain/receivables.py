# ruff: noqa: E501
"""Pure B2B slice 31b rules (WP-31; cookbook §12G): CALC-096 COGS and free goods, CALC-097
contribution, CALC-098 receivables (incremental TDS, aging, MSME 45-day flag, DSO), CALC-099
export FX and realisation deadline, CALC-103 commission, price realisation and ECL. Inputs are
positive magnitudes (§0.2 exception list); ⚠ rates and thresholds are settings, never literals."""

import calendar
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

ZERO = Decimal(0)
BUCKETS = ("0-30", "31-45", "46-60", "61-90", ">90")


def bucket(age_days: int) -> str:
    if age_days <= 30:
        return "0-30"
    if age_days <= 45:
        return "31-45"
    if age_days <= 60:
        return "46-60"
    return "61-90" if age_days <= 90 else ">90"


def tds_incremental(
    rate: Decimal, taxable: Decimal, cum_before: Decimal, threshold: Decimal
) -> Decimal:
    """Buyer TDS (s.194Q / s.393 ⚠) on the part of this invoice's taxable value (ex-GST) that
    takes the buyer's FY purchases from this seller above the threshold."""
    after = cum_before + taxable
    return rate * (max(ZERO, after - threshold) - max(ZERO, cum_before - threshold))


def india_fy_quarter(day: date) -> tuple[str, int]:
    """Indian financial year and quarter of a date: ("2026-27", 1) for April-June 2026."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02d}", (day.month - 4) % 12 // 3 + 1


def tds_quarter_status(
    withheld: Decimal, certificate: Decimal | None, legacy_cleared: bool
) -> tuple[str, Decimal | None]:
    """F-M05 (owner decision 2026-12-17): one certificate per customer x quarter clears the TDS
    withheld on that customer's receipts dated in the quarter. Returns (status, certificate minus
    withheld). Without a quarter certificate the TDS stays EXPECTED unless every receipt carries
    a per-receipt reference recorded before the change (legacy_cleared)."""
    if certificate is None:
        return ("RECEIVED" if legacy_cleared else "EXPECTED"), None
    difference = certificate - withheld
    return ("RECEIVED" if difference == 0 else "MISMATCH"), difference


def dso(outstanding: Decimal, credit_sales: Decimal, window_days: int) -> Decimal | None:
    """Days sales outstanding over the measurement window; no credit sales -> None (1 dp)."""
    if credit_sales == 0:
        return None
    return (outstanding / credit_sales * window_days).quantize(
        Decimal("0.1"), rounding=ROUND_HALF_EVEN
    )


def msme_flag(
    udyam_registered: bool | None,
    outstanding: Decimal,
    age_days: int,
    terms: int,
    msme_days: int = 45,
):
    """Seller-side MSME flag: None (shown UNKNOWN) while the seller's Udyam status is unknown."""
    if udyam_registered is None:
        return None
    return bool(udyam_registered and outstanding > 0 and age_days > min(terms, msme_days))


def receivable(
    total: Decimal,
    receipts: Decimal,
    tds: Decimal,
    credit_notes: Decimal,
    invoice_date: date,
    as_of: date,
    terms: int,
    udyam_registered: bool | None,
    msme_days: int = 45,
) -> dict:
    """CALC-098 per invoice: outstanding after receipts, TDS and credit notes, by age."""
    out = total - receipts - tds - credit_notes
    age = (as_of - invoice_date).days
    return {
        "outstanding": out,
        "age_days": age,
        "bucket": bucket(age),
        "days_overdue": max(0, age - terms),
        "msme_flag": msme_flag(udyam_registered, out, age, terms, msme_days),
    }


def add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year, month = day.year + month // 12, month % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def export_fx(
    fcy: Decimal,
    invoice_rate: Decimal,
    receipt_rate: Decimal | None,
    invoice_date: date,
    months: int = 9,
) -> dict:
    """CALC-099: INR at the invoice-date rate (Sales never moves), realised gain / loss on receipt,
    realisation deadline invoice date + months (⚠ FEMA)."""
    inr_invoice = fcy * invoice_rate
    inr_received = None if receipt_rate is None else fcy * receipt_rate
    return {
        "inr_invoice": inr_invoice,
        "inr_received": inr_received,
        "fx_gain": None if inr_received is None else inr_received - inr_invoice,
        "realisation_deadline": add_months(invoice_date, months),
    }


def cogs_split(billed_units: Decimal, foc_units: Decimal, unit_cogs: Decimal | None) -> dict:
    """CALC-096 (GV-109): billed units to COGS, free units to 'Free goods & samples'; missing
    cost -> None (COGS_MISSING). Stock relieved = billed + free."""
    if unit_cogs is None:
        return {"cogs": None, "free_goods_expense": None, "stock_units": billed_units + foc_units}
    return {
        "cogs": billed_units * unit_cogs,
        "free_goods_expense": foc_units * unit_cogs,
        "stock_units": billed_units + foc_units,
    }


def contribution(
    net_sales: Decimal,
    cogs: Decimal | None,
    freight_borne: Decimal,
    schemes: Decimal,
    commission_rate: Decimal,
    bank_charges: Decimal,
    free_goods: Decimal | None,
) -> dict:
    """CALC-097 (GV-110): contribution after COGS, free goods, freight, schemes, commission
    (invoiced basis) and bank charges; a missing cost propagates None."""
    commission = commission_rate * net_sales
    if cogs is None or free_goods is None:
        return {"commission": commission, "contribution": None}
    return {
        "commission": commission,
        "contribution": net_sales
        - cogs
        - freight_borne
        - schemes
        - commission
        - bank_charges
        - free_goods,
    }


def commission(rate: Decimal, basis: str, net_sales: Decimal, collected: Decimal) -> Decimal:
    """CALC-103 (GV-116): rate × invoiced net sales or × collected amount, by the rule's basis."""
    if basis not in ("invoiced", "collected"):
        raise ValueError(f"unknown commission basis {basis}")
    return rate * (net_sales if basis == "invoiced" else collected)


def realisation(net_price: Decimal, list_price: Decimal) -> Decimal | None:
    return None if list_price == 0 else net_price / list_price


def ecl(buckets: list[tuple[Decimal, Decimal]]) -> Decimal:
    """CALC-103: Σ bucket outstanding (TDS excluded) × provision % (⚠ management estimate)."""
    return sum((amount * pct for amount, pct in buckets), ZERO)
