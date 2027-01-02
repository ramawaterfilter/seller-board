"""Calculation lineage for one metric (SCR-129, F-B14, REQ-081, WP-34).

Values come from the same `Components` total the P&L uses, so a number in the drawer is the
number on the screen. Inputs are listed in formula order with their signed values; their
CALC contract comes from the register through the help catalogue. Source counts read the
same ledger rows (and inclusion rules) the book is built from; B2B only through
b2b.v_posted_sales_fact. Only external order references are returned, never buyer data.
"""

from decimal import Decimal

from app.platform.help import calculation
from app.platform.http.report_query import Filters, money
from app.profit.domain import pnl
from app.profit.repo.lineage import sources as sources  # the drawer's source counts
from app.profit.service import report
from app.profit.service.views import context_of, envelope, fx_ratio, period_range

STACK = (
    "sales",
    "advertising",
    "shipping_costs",
    "pick_pack",
    "return_costs",
    "payment_fees",
    "unclassified_fees",
    "other_fees",
    "cogs",
    "tax",
)
CM_GP = ("net_sales", *STACK[2:9])
# Lines /profit/pnl hides unless a profile (or courier actual) exists for them.
OPTIONAL = {"shipping_costs": "shipping", "pick_pack": "pick_pack", "return_costs": "returns"}
RATIO_INPUTS = {
    "np_margin": ("net_profit", "net_sales"),  # CALC-014 net-sales basis (GV-135)
    "gp_margin": ("gross_profit", "net_sales"),
    "roi": ("net_profit", "cogs"),  # CALC-015: COGS as a positive cost
    "roas": ("sales", "ad_cost"),  # CALC-059 blended ROAS on tax-inclusive Sales
    "poas": ("net_profit", "ad_cost"),
    # ponytail: MER's numerator is D2C sales (B2B excluded), not exposed as a metric yet, so
    # only the spend operand is listed; add d2c_sales to pnl.metrics to show it.
    "mer": ("ad_cost",),
    "aov": ("sales", "orders"),  # CALC-017
    "asp": ("net_sales", "units"),  # CALC-016: net sales ex tax / non-refunded units
}
INPUTS = {
    "compat": {
        "gross_profit": STACK,  # CALC-050 §12A.2
        "net_profit": ("gross_profit", "expenses"),  # CALC-051
        "net_sales": ("sales", "tax"),
        "expenses": ("variable_expenses", "indirect_expenses"),
    },
    "cm": {
        "gross_profit": CM_GP,  # CALC-010
        "net_profit": ("gross_profit", "variable_expenses", "advertising", "indirect_expenses"),
        "contribution_before_ads": ("gross_profit", "variable_expenses"),  # CALC-011
        "contribution_after_ads": ("contribution_before_ads", "advertising"),  # CALC-012
        "net_sales": ("sales", "tax"),
        "expenses": ("variable_expenses", "indirect_expenses"),
    },
}
LABELS = {
    "sales": "Sales",
    "net_sales": "Net sales",
    "advertising": "Advertising cost",
    "shipping_costs": "Shipping costs",
    "pick_pack": "Pick & pack",
    "return_costs": "Return costs",
    "payment_fees": "Payment fees",
    "unclassified_fees": "Unclassified fees",
    "other_fees": "Other fees",
    "cogs": "Cost of goods",
    "tax": "Tax",
    "gross_profit": "Gross profit",
    "expenses": "Expenses",
    "variable_expenses": "Variable expenses",
    "contribution_before_ads": "Contribution before advertising",
    "contribution_after_ads": "Contribution after advertising",
    "indirect_expenses": "Indirect expenses",
    "net_profit": "Net profit",
    "np_margin": "Net margin",
    "gp_margin": "Gross margin",
    "roi": "ROI",
    "roas": "Blended ROAS",
    "poas": "POAS",
    "mer": "MER",
    "aov": "Average order value",
    "asp": "Average selling price ex. tax",
    "ad_cost": "Advertising spend",
    "orders": "Orders",
    "units": "Units",
}
RATIOS = set(RATIO_INPUTS)
COUNTS = {"orders", "units"}
CALCS = {
    "sales": "CALC-076",  # Shopify revenue composition (compat Sales line)
    "net_sales": "CALC-002",
    "advertising": "CALC-079",
    "shipping_costs": "CALC-020",  # profile estimate; actual replaces it (CALC-105)
    "pick_pack": "CALC-021",
    "return_costs": "CALC-077",
    "payment_fees": "CALC-022",
    "unclassified_fees": "CALC-003",
    "other_fees": "CALC-003",
    "cogs": "CALC-005",  # period method is what the book applies
    "tax": "CALC-052",
    "expenses": "CALC-024",
    "variable_expenses": "CALC-091",
    "indirect_expenses": "CALC-024",
    "contribution_before_ads": "CALC-011",
    "contribution_after_ads": "CALC-012",
    "np_margin": "CALC-014",
    "gp_margin": "CALC-014",
    "roi": "CALC-015",
    "roas": "CALC-059",
    "poas": "CALC-059",
    "mer": "CALC-059",
    "aov": "CALC-017",
    "asp": "CALC-016",
    "ad_cost": "CALC-079",
}
BASIS_CALCS = {
    "compat": {"gross_profit": "CALC-050", "net_profit": "CALC-051"},
    "cm": {"gross_profit": "CALC-010", "net_profit": "CALC-013"},
}
LINE_FLAGS = {
    "advertising": {"AD_SPEND_ESTIMATE", "AD_SPEND_MEMO"},
    "ad_cost": {"AD_SPEND_ESTIMATE", "AD_SPEND_MEMO"},
    "shipping_costs": {
        "SHIPPING_COST_MISSING",
        "FULFILMENT_ESTIMATE",
        "COURIER_UNMATCHED",
        "COURIER_PARTIAL",
        "COURIER_INVOICE_UNBALANCED",
    },
    "pick_pack": {"PICK_PACK_MISSING", "FULFILMENT_ESTIMATE"},
    "return_costs": {"RETURN_COST_MISSING", "FULFILMENT_ESTIMATE", "COURIER_PARTIAL"},
    "payment_fees": {"PAYMENT_FEE_ESTIMATE", "PAYMENT_FEE_PENDING"},
    "unclassified_fees": {"UNCLASSIFIED_FEE"},
    "cogs": {"COGS_MISSING"},
    "net_profit": {"PL_MODE_MISMATCH"},
}
ESTIMATES = {"FULFILMENT_ESTIMATE", "PAYMENT_FEE_ESTIMATE", "AD_SPEND_ESTIMATE"}
INCOMPLETE = {
    "COGS_MISSING",
    "FX_MISSING",
    "PL_MODE_MISMATCH",
    "SHIPPING_COST_MISSING",
    "PICK_PACK_MISSING",
    "RETURN_COST_MISSING",
}
NOTES = {
    "compat": "Compat mode: gross profit includes advertising; net profit equals the "
    "contribution view.",
    "cm": "Contribution view: variable expenses before advertising, indirect expenses after; "
    "net profit equals compat mode.",
}
METRICS = set(LABELS)


def kind(metric: str) -> str:
    return "ratio" if metric in RATIOS else "count" if metric in COUNTS else "money"


def calc_id(metric: str, basis: str) -> str | None:
    return BASIS_CALCS[basis].get(metric) or CALCS.get(metric)


def calc(metric: str, basis: str) -> dict | None:
    cid = calc_id(metric, basis)
    return calculation(cid) if cid else None


def values(c: pnl.Components, basis: str) -> dict:
    """Every explainable value for one basis (exact Decimals; counts as int)."""
    compat, cm, m = pnl.compat_lines(c), pnl.cm_lines(c), pnl.metrics(c)
    own = compat if basis == "compat" else cm
    out = {**compat, **cm, **own, "orders": c.orders, "units": c.units}
    out.update({k: m[k] for k in RATIOS})
    out["ad_cost"] = m["ad_cost"]  # spend as a positive amount (ROAS / POAS / MER operand)
    return out


def operands(metric: str, basis: str) -> tuple[str, ...]:
    return RATIO_INPUTS.get(metric) or INPUTS[basis].get(metric, ())


def flags_of(metric: str, basis: str, scope: set[str]) -> list[str]:
    """Scope flags that bear on this metric: its own and those of its operands."""
    if metric in COUNTS:
        return []
    found = LINE_FLAGS.get(metric, set()) | {"FX_MISSING"}
    for name in operands(metric, basis):
        found |= set(flags_of(name, basis, scope))
    return sorted(found & scope)


def inputs(c: pnl.Components, metric: str, basis: str, configured: set[str]) -> list[dict]:
    """Operands in formula order: (name, exact value, flags, estimated, calc id)."""
    scope = set(pnl.metrics(c)["flags"])
    if metric in RATIOS:  # ratio operands as pnl.metrics uses them (compat GP, positive COGS)
        m = pnl.metrics(c)
        pairs = [(n, m[n], "compat") for n in RATIO_INPUTS[metric]]
    else:
        v = values(c, basis)
        pairs = [
            (n, v[n], basis)
            for n in operands(metric, basis)
            if n not in OPTIONAL or OPTIONAL[n] in configured
        ]
    out = []
    for name, value, on in pairs:
        flags = flags_of(name, on, scope)
        out.append(
            {
                "metric": name,
                "label": LABELS[name],
                "value": value,
                "calc_id": calc_id(name, on),
                "flags": flags,
                "estimated": bool(ESTIMATES & set(flags)),
            }
        )
    return out


def status(flags: list[str]) -> str:
    return "incomplete" if INCOMPLETE & set(flags) else "fresh"


def same(a: Decimal | None, b: Decimal | None) -> bool | None:
    """GV-074 identity at storage precision; None when either side is unknown."""
    return None if a is None or b is None else pnl.same_at_storage_precision(a, b)


def drawer(conn, workspace, user, f: Filters, metric: str, basis: str) -> dict:
    stores, currency, today = context_of(conn, workspace, user, f)
    start, end = period_range(conn, workspace, stores, f, today)
    book = report.build_book(conn, workspace, stores, start, end, currency) if stores else None
    c = report.total(book.cells) if book else pnl.Components()
    scope = sorted(c.flags)  # money nulls on FX_MISSING exactly as /profit/pnl totals do
    shape = kind(metric)
    value = values(c, basis)[metric]
    flags = flags_of(metric, basis, set(pnl.metrics(c)["flags"]))
    exact = pnl.compat_lines(c)["net_profit"], pnl.cm_lines(c)["net_profit"]
    np_compat, np_cm = (money(v, currency, scope) for v in exact)
    head = envelope(conn, workspace, stores, currency, start, end, book)
    return {
        "metric": metric,
        "label": LABELS[metric],
        "basis": basis,
        "kind": shape,
        "value": money(value, currency, scope) if shape == "money" else None,
        "ratio": fx_ratio(metric, value, scope) if shape == "ratio" else None,
        "count": value if shape == "count" else None,
        "currency": currency,
        "from": start,
        "to": end,
        "calc": calc(metric, basis),
        "note": NOTES[basis],
        "inputs": [
            i
            | {
                # a count operand (orders, units) travels as `count`, money as `value`
                "value": None if i["metric"] in COUNTS else money(i["value"], currency, scope),
                "count": i["value"] if i["metric"] in COUNTS else None,
            }
            for i in inputs(c, metric, basis, book.configured if book else set())
        ],
        "flags": flags,
        "status": status(flags),
        "reconciliation": {
            "np_compat": np_compat,
            "np_cm": np_cm,
            "equal": None if np_compat is None or np_cm is None else same(*exact),
        },
        "sources": sources(conn, workspace, stores, start, end),
        "fx_rate_ids": head["fx_rate_ids"],
        "data_as_of": head["data_as_of"],
    }
