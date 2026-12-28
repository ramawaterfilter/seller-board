"""Pure GST rules (WP-31; cookbook §12G). Rates are never constants here: they come from the
effective-dated, maker-checker HSN master (tax.hsn_rate). ⚠ items need CA confirmation."""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal

CENT = Decimal("0.01")
ZERO = Decimal(0)
_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
EXPORT_LUT = {"export_lut", "sez_lut"}
IGST_SUPPLIES = {"inter_state", "export_igst", "sez_igst"}
VAT = "vat"  # CC-002: supply type of a VAT_SELLER entity's documents (one VAT bucket)


def india_fy(day: date) -> str:
    """Indian financial year label: 2026-04-01 .. 2027-03-31 -> '2026-27' (= SQL tax.india_fy)."""
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start}-{(start + 1) % 100:02d}"


def gstin_check_char(gstin: str) -> str:
    total = 0
    for i, ch in enumerate(gstin[:14]):
        value = _GSTIN_CHARS.index(ch) * (2 if i % 2 else 1)
        total += value // 36 + value % 36
    return _GSTIN_CHARS[(36 - total % 36) % 36]


def gstin_valid(gstin: str, state_code: str | None = None) -> bool:
    """Format, checksum and (when given) state-code match. Synthetic SYNTH GSTINs pass."""
    if len(gstin) != 15 or any(c not in _GSTIN_CHARS for c in gstin) or not gstin[:2].isdigit():
        return False
    if state_code is not None and gstin[:2] != state_code:
        return False
    return gstin[14] == gstin_check_char(gstin)


@dataclass(frozen=True)
class Rate:
    id: str
    hsn_code: str
    gst_rate: Decimal
    effective_from: date
    effective_to: date | None
    approved: bool


def resolve_rate(hsn: str, day: date, rates: list[Rate]) -> Rate | None:
    """Longest HSN prefix match valid on `day`, approved rows only; None -> HSN_RATE_MISSING."""
    usable = [
        r
        for r in rates
        if r.approved
        and hsn.startswith(r.hsn_code)
        and r.effective_from <= day
        and (r.effective_to is None or day <= r.effective_to)
    ]
    return max(usable, key=lambda r: len(r.hsn_code), default=None)


@dataclass(frozen=True)
class VatRate:
    id: str
    code: str
    rate: Decimal
    effective_from: date
    effective_to: date | None
    approved: bool


def resolve_vat_rate(code: str, day: date, rates: list[VatRate]) -> VatRate | None:
    """CC-002: the approved rate of exactly this tax code valid on `day`; None -> VAT_RATE_MISSING
    (never a default rate)."""
    for r in rates:
        if (
            r.approved
            and r.code == code
            and r.effective_from <= day
            and (r.effective_to is None or day <= r.effective_to)
        ):
            return r
    return None


REGIMES = ("VAT_SELLER", "GST_SELLER", "CONSUMPTION_TAX", "SALES_TAX_MF", "MF_VAT")


def supply_type(supplier_state: str, place_of_supply: str | None, export_mode: str | None) -> str:
    """CALC-094 classification. export_mode: None or one of export_lut / export_igst /
    sez_lut / sez_igst."""
    if export_mode:
        return export_mode
    if place_of_supply is None:
        raise ValueError("place of supply required for a domestic supply")
    return "intra_state" if place_of_supply == supplier_state else "inter_state"


def gst_split(taxable: Decimal, rate: Decimal, supply: str) -> tuple[Decimal, Decimal, Decimal]:
    """CALC-094 (GV-106, GV-107): (cgst, sgst, igst), exact (quantised at posting only).
    CGST and SGST are the same expression, so they are always equal."""
    if supply == VAT:
        raise ValueError("VAT is not split into GST heads; use tax_split")
    if supply in EXPORT_LUT:
        return ZERO, ZERO, ZERO
    if supply in IGST_SUPPLIES:
        return ZERO, ZERO, taxable * rate
    half = taxable * rate / 2
    return half, half, ZERO


def tax_split(
    taxable: Decimal, rate: Decimal, supply: str
) -> tuple[Decimal, Decimal, Decimal, Decimal]:
    """(cgst, sgst, igst, vat): GST supplies split as gst_split; a VAT_SELLER document (CC-002)
    carries the whole tax as VAT, exact (quantised at posting only)."""
    if supply == VAT:
        return ZERO, ZERO, ZERO, taxable * rate
    return (*gst_split(taxable, rate, supply), ZERO)


def quantise(value: Decimal) -> Decimal:
    """§3.1 tax-document rounding: line amounts to the minor unit, HALF_EVEN, at posting."""
    return value.quantize(CENT, rounding=ROUND_HALF_EVEN)


def compliance_flags(
    aato_cr: Decimal | None,
    irn: str | None,
    doc_date: date,
    as_of: date,
    consignment_value: Decimal,
    ewb_threshold: Decimal,
    ewb_no: str | None = None,
    hsn_codes: tuple[str, ...] = (),
    irn_required_aato: Decimal = Decimal(5),
    irn_late_aato: Decimal = Decimal(10),
    irn_days: int = 30,
) -> dict:
    """CALC-102 (GV-115, GV-144): read-only reminders; the app never generates IRN or e-way bills.
    Unknown AATO -> the IRN / HSN flags are 'UNKNOWN', never true."""
    ewb_required = consignment_value > ewb_threshold
    flags: dict = {"ewb_required": ewb_required, "ewb_missing": ewb_required and ewb_no is None}
    if aato_cr is None:
        return flags | dict.fromkeys(
            ("irn_required", "irn_missing", "irn_late", "hsn_digits_ok"), "UNKNOWN"
        )
    irn_required = aato_cr > irn_required_aato
    irn_missing = irn_required and irn is None
    digits = 6 if aato_cr > irn_required_aato else 4
    return flags | {
        "irn_required": irn_required,
        "irn_missing": irn_missing,
        "irn_late": irn_missing and aato_cr >= irn_late_aato and (as_of - doc_date).days > irn_days,
        "hsn_digits_ok": all(len(h) >= digits for h in hsn_codes),
    }


def cn_deadline(invoice_date: date) -> date:
    """s.34 credit-note GST deadline: 30 November after the FY end (⚠ the annual-return date
    may be earlier; CA to confirm)."""
    fy_end_year = invoice_date.year + 1 if invoice_date.month >= 4 else invoice_date.year
    return date(fy_end_year, 11, 30)
