"""Parallel run vs Sellerboard exports (WP-34; F-B16, REQ-083; spec §3.10, SOW §15.2).

Pure domain: parse an export the user downloaded from the Sellerboard UI (untrusted content),
compare our compat lines with theirs under a tolerance, and evaluate the PROPOSED exit criteria.
Decimal only; nothing is rounded here (percentages in check details are text only).

Exact Sellerboard export headers are UNVERIFIED (no sample in the research): metric aliases are
limited to our own metric codes and the compat line names recorded in the UI Atlas §0.5. Any
other header is reported in `ignored_columns`, never guessed.
"""

import calendar
import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

METRICS: tuple[str, ...] = (
    "orders",
    "units",
    "sales",
    "advertising",
    "shipping_costs",
    "pick_pack",
    "payment_fees",
    "cogs",
    "tax",
    "gross_profit",
    "expenses",
    "net_profit",
)
COST_METRICS = frozenset(
    {"advertising", "shipping_costs", "pick_pack", "payment_fees", "cogs", "tax", "expenses"}
)
COUNT_METRICS = frozenset({"orders", "units"})
EXPORT_GRAIN = {"dashboard_by_day": "day", "dashboard_by_month": "month"}
MAX_BYTES = 1_000_000
MAX_ROWS = 5000

ZERO = Decimal("0")

# Atlas §0.5 compat line names (normalised) -> metric code. Returns/Refunds are deliberately
# absent: compat Sales are already net of refunds, so those columns are ignored.
_ALIASES = {m: m for m in METRICS} | {
    "units sold": "units",
    "advertising cost": "advertising",
    "shipping costs": "shipping_costs",
    "pick & pack": "pick_pack",
    "payment fees": "payment_fees",
    "cost of goods": "cogs",
    "vat/gst": "tax",
    "vat": "tax",
    "gst": "tax",
    "gross profit": "gross_profit",
    "indirect expenses": "expenses",
    "net profit": "net_profit",
}
_PERIOD_HEADERS = {"day": ("date", "day"), "month": ("month", "period", "date")}
_CURRENCY = r"(?:[a-z]{3}|[₹£$€])"
_HEADER_CURRENCY = re.compile(rf"\s*(?:[(\[]\s*{_CURRENCY}\s*[)\]]|,\s*{_CURRENCY})$")
_MONTH_NAMES = (
    "january",
    "february",
    "march",
    "april",
    "may",
    "june",
    "july",
    "august",
    "september",
    "october",
    "november",
    "december",
)
_MONTHS = {n: i for i, full in enumerate(_MONTH_NAMES, 1) for n in (full, full[:3])} | {"sept": 9}
_EMPTY = {"", "\u2014", "\u2013", "-", "n/a"}
_AMOUNT_CURRENCY = re.compile(r"^[A-Z]{3}|[A-Z]{3}$|[\u20b9\u00a3$\u20ac]")


@dataclass(frozen=True)
class Problem:
    row: int
    field: str
    code: str
    message: str


@dataclass
class ParsedExport:
    grain: str
    values: list[tuple[str, str, Decimal]] = field(default_factory=list)
    period_from: date | None = None
    period_to: date | None = None
    row_count: int = 0
    problems: list[Problem] = field(default_factory=list)
    ignored_columns: list[str] = field(default_factory=list)


class _CellError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _norm_header(text: str) -> str:
    h = " ".join(text.strip().lower().split())
    return _HEADER_CURRENCY.sub("", h)


def _parse_period(cell: str, grain: str) -> tuple[str, date, date]:
    """-> (grain_key, first_day, last_day); raises ValueError on anything ambiguous/invalid."""
    s = cell.strip()
    if grain == "day":
        if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s):
            d = date(int(m[1]), int(m[2]), int(m[3]))
        elif m := re.fullmatch(r"(\d{1,2})([/.])(\d{1,2})\2(\d{4})", s):
            d = date(int(m[4]), int(m[3]), int(m[1]))
        else:
            raise ValueError(s)
        return d.isoformat(), d, d
    if m := re.fullmatch(r"(\d{4})-(\d{2})(?:-(\d{2}))?", s):
        year, month = int(m[1]), int(m[2])
        if m[3]:
            date(year, month, int(m[3]))  # validate the day too
    elif m := re.fullmatch(r"(\d{1,2})/(\d{4})", s):
        year, month = int(m[2]), int(m[1])
    elif m := re.fullmatch(r"([a-z]+)\.?[\s-]+(\d{4})", s.lower()):
        if m[1] not in _MONTHS:
            raise ValueError(s)
        year, month = int(m[2]), _MONTHS[m[1]]
    else:
        raise ValueError(s)
    first = date(year, month, 1)
    return f"{year:04d}-{month:02d}", first, date(year, month, calendar.monthrange(year, month)[1])


def _parse_amount(cell: str) -> Decimal | None:
    s = cell.strip()
    if s.lower() in _EMPTY:
        return None
    if s[0] in "=@" or (s[0] == "+" and not s[1:2].isdigit()):
        raise _CellError("FORMULA_CELL", "formula cells are not accepted (never evaluated)")
    negative = s.startswith("(") and s.endswith(")")
    if negative:
        s = s[1:-1]
    s = re.sub(r"\s", "", s.replace("\u2212", "-"))
    s = _AMOUNT_CURRENCY.sub("", s)
    m = re.fullmatch(r"([+-]?)([\d.,]+)", s)
    if not m:
        raise _CellError("INVALID_NUMBER", "not a number")
    negative ^= m[1] == "-"
    s = m[2]
    if "," in s and "." in s:  # the last separator is the decimal one
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        whole, _, frac = s.rpartition(dec)
        s = whole.replace("." if dec == "," else ",", "") + "." + frac
        if not re.fullmatch(r"\d+\.\d{1,2}", s):
            s = "x"
    elif re.fullmatch(r"\d+,\d{1,2}", s):  # decimal comma
        s = s.replace(",", ".")
    elif "," in s:  # thousands: a lone ',' + exactly 3 digits, or Indian/western grouping
        s = s.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{2,3})+", s) else "x"
    elif s.count(".") > 1:
        s = s.replace(".", "") if re.fullmatch(r"\d{1,3}(\.\d{3})+", s) else "x"
    if not re.fullmatch(r"\d+(\.\d+)?", s):
        raise _CellError("INVALID_NUMBER", "not a number")
    value = Decimal(s)
    return -value if negative else value


def _rows(text: str) -> list[list[str]]:
    sample = "\n".join(text.splitlines()[:20])
    try:
        delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
    except csv.Error:
        delimiter = ","
    return list(csv.reader(io.StringIO(text), delimiter=delimiter))


def parse_export(content: str, export_kind: str) -> ParsedExport:
    if export_kind not in EXPORT_GRAIN:
        raise ValueError(f"unsupported export kind: {export_kind}")
    grain = EXPORT_GRAIN[export_kind]
    out = ParsedExport(grain=grain)
    too_large = Problem(
        0, "", "IMPORT_TOO_LARGE", f"file exceeds {MAX_BYTES} bytes or {MAX_ROWS} rows"
    )
    if len(content.encode("utf-8")) > MAX_BYTES:
        out.problems.append(too_large)
        return out
    rows = _rows(content.removeprefix("\ufeff"))
    if not rows:
        out.problems.append(Problem(0, "", "IMPORT_COLUMNS", "the file has no header row"))
        return out
    header, data = rows[0], rows[1:]
    if sum(1 for r in data if any(c.strip() for c in r)) > MAX_ROWS:
        out.problems.append(too_large)
        return out

    normed = [_norm_header(h) for h in header]
    period_col = next((normed.index(p) for p in _PERIOD_HEADERS[grain] if p in normed), None)
    metric_cols: dict[int, str] = {}
    for i, h in enumerate(normed):
        if i == period_col:
            continue
        metric = _ALIASES.get(h)
        if metric and metric not in metric_cols.values():
            metric_cols[i] = metric
        elif header[i].strip():
            out.ignored_columns.append(header[i].strip())
    if period_col is None:
        out.problems.append(
            Problem(
                0, "", "IMPORT_COLUMNS", f"no period column ({' / '.join(_PERIOD_HEADERS[grain])})"
            )
        )
        return out
    if not metric_cols:
        out.problems.append(Problem(0, "", "IMPORT_COLUMNS", "no recognised metric column"))
        return out

    period_name = header[period_col].strip()
    seen: set[str] = set()
    firsts: list[date] = []
    lasts: list[date] = []
    columns: dict[int, list[tuple[str, Decimal]]] = {i: [] for i in metric_cols}
    for row_no, row in enumerate(data, start=2):
        cells = row + [""] * (len(header) - len(row))
        if not any(c.strip() for c in cells):
            continue
        period_cell = cells[period_col].strip()
        if period_cell.lower().startswith("total"):
            continue
        out.row_count += 1
        try:
            key, first, last = _parse_period(period_cell, grain)
        except ValueError:
            out.problems.append(
                Problem(row_no, period_name, "INVALID_DATE", f"unrecognised {grain}")
            )
            continue
        if key in seen:
            out.problems.append(
                Problem(row_no, period_name, "DUPLICATE_PERIOD", f"{key} appears twice")
            )
            continue
        seen.add(key)
        firsts.append(first)
        lasts.append(last)
        for i, metric in metric_cols.items():
            try:
                value = _parse_amount(cells[i])
                if (
                    value is not None
                    and metric in COUNT_METRICS
                    and value != value.to_integral_value()
                ):
                    raise _CellError("INVALID_NUMBER", "counts must be whole numbers")
            except _CellError as err:
                out.problems.append(Problem(row_no, header[i].strip(), err.code, str(err)))
                continue
            if value is not None:
                columns[i].append((key, value))

    for i, metric in metric_cols.items():
        pairs = columns[i]
        # ponytail: per-column sign heuristic. A cost column with no negative value is read as
        # "costs shown positive" and negated to our signed compat convention; any negative keeps
        # the column as signed. An all-zero/positive signed column is indistinguishable; replace
        # with the real export's convention once a sample exists (DISC item, headers UNVERIFIED).
        if metric in COST_METRICS and all(v >= 0 for _, v in pairs):
            pairs = [(k, ZERO - v) for k, v in pairs]
        out.values.extend((k, metric, v) for k, v in pairs)
    out.values.sort(key=lambda t: (t[0], METRICS.index(t[1])))
    out.period_from = min(firsts, default=None)
    out.period_to = max(lasts, default=None)
    return out


_TOLERANCES = {
    "count": {"day": ("0", "0"), "month": ("0", "0")},
    "sales": {"day": ("100", "0.005"), "month": ("500", "0.001")},
    "cost": {"day": ("100", "0.01"), "month": ("500", "0.005")},
    "profit": {"day": ("200", "0.02"), "month": ("500", "0.01")},
}


def default_tolerance(metric: str, grain: str) -> tuple[Decimal, Decimal]:
    """PROPOSED defaults (spec §3.10): (abs tolerance in the run's currency, pct as a ratio)."""
    if metric in COUNT_METRICS:
        group = "count"
    elif metric in COST_METRICS:
        group = "cost"
    elif metric in ("gross_profit", "net_profit"):
        group = "profit"
    elif metric == "sales":
        group = "sales"
    else:
        raise ValueError(f"unknown metric: {metric}")
    abs_tol, pct_tol = _TOLERANCES[group][grain]
    return Decimal(abs_tol), Decimal(pct_tol)


def compare(
    ours: Decimal | None, theirs: Decimal | None, abs_tol: Decimal, pct_tol: Decimal
) -> tuple[Decimal | None, Decimal | None, bool]:
    """within = |ours − theirs| ≤ max(abs_tol, pct_tol × |theirs|); a missing side is never 0."""
    if ours is None or theirs is None:
        return None, None, ours is None and theirs is None
    diff = ours - theirs
    diff_pct = diff / abs(theirs) if theirs else None
    return diff, diff_pct, abs(diff) <= max(abs_tol, pct_tol * abs(theirs))


def _pct(n: int, total: int) -> str:
    return str((Decimal(n) * 100 / Decimal(total)).quantize(Decimal("0.1")))


def _within_check(
    results: list[dict], unit: str, empty: str, mode: str, min_pct: int
) -> tuple[bool, str]:
    total = len(results)
    if not total:
        return False, empty
    if mode == "as_configured":
        ok = sum(1 for r in results if r["within_tolerance"] or r.get("explained_by"))
        return ok == total, f"{ok} of {total} {unit} within tolerance or explained"
    ok = sum(1 for r in results if r["within_tolerance"])
    return (
        ok * 100 >= min_pct * total,
        f"{ok} of {total} {unit} within tolerance ({_pct(ok, total)} %)",
    )


def exit_criteria(
    results: list[dict], starts_on: date, ends_on: date, today: date, mode: str
) -> dict:
    """PROPOSED exit criteria (spec §3.10, SOW §15.2); Finance sign-off is the service's check."""
    if mode not in ("sellerboard_mirror", "as_configured"):
        raise ValueError(f"unknown mode: {mode}")
    month_rows = [r for r in results if r["grain"] == "month"]
    day_rows = [r for r in results if r["grain"] == "day"]
    with_results = {r["grain_key"] for r in month_rows}

    complete: list[tuple[int, int]] = []
    y, m = starts_on.year, starts_on.month
    while (y, m) <= (ends_on.year, ends_on.month):
        last = date(y, m, calendar.monthrange(y, m)[1])
        if date(y, m, 1) >= starts_on and last <= ends_on and last < today:
            if f"{y:04d}-{m:02d}" in with_results:
                complete.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    months = [f"{y:04d}-{m:02d}" for y, m in complete]
    consecutive = any(
        b == ((a[0] + 1, 1) if a[1] == 12 else (a[0], a[1] + 1))
        for a, b in zip(complete, complete[1:])
    )

    months_ok, months_detail = _within_check(
        month_rows, "store-months", "no monthly results", mode, 100
    )
    days_ok, days_detail = _within_check(day_rows, "store-days", "no daily results", mode, 98)
    out_rows = [r for r in results if not r["within_tolerance"]]
    explained = sum(1 for r in out_rows if r.get("explained_by") and r.get("reviewed_at"))
    checks = [
        {
            "code": "TWO_CLOSED_MONTHS",
            "label": "Two consecutive closed months",
            "passed": consecutive,
            "detail": f"{len(months)} closed month(s) with results: {', '.join(months) or 'none'}",
        },
        {
            "code": "MONTHS_WITHIN",
            "label": "Store-months within tolerance",
            "passed": months_ok,
            "detail": months_detail,
        },
        {
            "code": "DAYS_WITHIN",
            "label": "Store-days within tolerance",
            "passed": days_ok,
            "detail": days_detail,
        },
        {
            "code": "ALL_EXPLAINED",
            "label": "Every out-of-tolerance row explained and reviewed",
            "passed": explained == len(out_rows),
            "detail": f"{explained} of {len(out_rows)} out-of-tolerance rows explained + reviewed",
        },
    ]
    return {"met": all(c["passed"] for c in checks), "months": months, "checks": checks}
