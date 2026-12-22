"""Golden vectors replayed through the application's own domain functions.

Parametrised over the in-scope vectors only (vectors of OMITTED v0.3 calcs carry the
marker omitted_v03 and run only in engineering/reference_calcs.py). A vector whose calc
has no application implementation yet is xfail(strict=True) naming its work package, so
it turns into a failure the moment an implementation exists but disagrees, and an
xpass forces the adapter to be registered. Never edit golden_vectors.json to pass.
"""

import json
from collections import defaultdict
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path

import pytest
from app.profit.domain import calcs, pnl
from app.workspace.domain import periods as period_rules

ROOT = Path(__file__).resolve().parents[3]
REGISTER = json.loads((ROOT / "engineering/scope_register.json").read_text(encoding="utf-8"))
VECTORS = json.loads((ROOT / "engineering/golden_vectors.json").read_text(encoding="utf-8"))[
    "vectors"
]
IN_SCOPE_CALCS = {c["id"] for c in REGISTER["calculations"] if c["scope"] == "IN"}
CALC_WPS: dict[str, set[str]] = defaultdict(set)
for feature in REGISTER["features"]:
    if feature["disposition"] in ("IN", "CONDITIONAL"):
        for calc in filter(None, feature["calcs"].split(",")):
            CALC_WPS[calc].add(feature["wp"])

RATIO_KEYS = {
    "margin",
    "mean_of_row_margins_WRONG",
    "roi",
    "rate",
    "repurchase_rate",
    "repeat_rate",
    "tacos",
    "poas",
    "pct",
    "pct_refunds",
    "sellable_pct",
    "margin_net_basis",
    "margin_gross_basis",
}
KNOWN_FEES = {
    "Commission",
    "FBAPerUnitFulfillmentFee",
    "FixedClosingFee",
    "TechnologyFee",
    "FBAStorageFee",
    "FBAWeightBasedFee",
    "ItemTDS",
    "AffordabilityExpense",
    "PaymentRetraction",
}


def D(x) -> Decimal:  # noqa: N802 - test shorthand
    return Decimal(str(x))


def _age_hours(since: str, until: str) -> Decimal:
    parse = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))  # noqa: E731
    return D(int((parse(until) - parse(since)).total_seconds())) / 3600


def _late_correction(i):
    """CALC-024 / GV-025 (REQ-174): a correction recorded after its month was closed (here at the
    end of that month) posts to the earliest open month with lineage; the closed month is 0."""
    closed = i["closed_period"]
    close_time = datetime.combine(
        period_rules.first_day(period_rules.next_key(closed)), time(), UTC
    )
    recorded = datetime.combine(date.fromisoformat(i["correction_date"]), time(), UTC)
    posted, lineage = period_rules.posting(i["original_period"], {closed: close_time}, recorded)
    return {
        "posted_period": posted,
        "closed_period_delta": D(i["amount"]) if posted == closed else D(0),
        "lineage": lineage,
    }


def _fees(i):
    total, unclassified = calcs.fees_by_taxonomy(
        [(f["code"], D(f["amt"])) for f in i["fees"]], KNOWN_FEES
    )
    out = {"fees_total": total, "unclassified": unclassified}
    if unclassified:
        out["alert"] = "UNKNOWN_FEE_CODE"
    return out


def _cogs_periods(i):
    periods = [(date.fromisoformat(p["from"]), D(p["cost"])) for p in i["periods"]]
    return {
        "cogs": calcs.cogs(
            calcs.unit_cost_at(periods, date.fromisoformat(i["order_date"])), i["qty"]
        )
    }


def _cogs_missing(i):
    value = calcs.cogs(None if i["cost"] is None else D(i["cost"]), i["qty"])
    return {"cogs": None, "flag": "COGS_MISSING"} if value is None else {"cogs": value}


def _gross_profit(i):
    keys = ("net_sales", "fees", "refund_cost", "cogs", "shipping", "payment_fees")
    return {"gross_profit": calcs.gross_profit(*(D(i[k]) for k in keys))}


def _single_count(i):
    gross, promo, principal = D(i["gross_sales"]), D(i["promo"]), D(i["refunded_principal"])
    reversal, admin, fees, cogs = (
        D(i["fee_reversal"]),
        D(i["refund_admin_fee"]),
        D(i["fees"]),
        D(i["cogs"]),
    )
    in_sales = calcs.gross_profit(
        calcs.net_sales(gross, promo, principal),
        -calcs.refund_cost(D(0), reversal, admin),
        fees,
        cogs,
    )
    in_cost = calcs.gross_profit(
        calcs.net_sales(gross, promo, D(0)),
        -calcs.refund_cost(principal, reversal, admin),
        fees,
        cogs,
    )
    return {
        "gp_principal_in_net_sales": in_sales,
        "gp_principal_in_refund_cost": in_cost,
        "equal": in_sales == in_cost,
    }


def _chain(i):
    return calcs.net_profit_chain(
        D(i["gross_profit"]), D(i["variable_expenses"]), D(i["ad_spend"]), D(i["indirect_alloc"])
    )


def _compat_amazon(i):
    keys = (
        "sales",
        "promo",
        "advertising",
        "shipping",
        "giftwrap",
        "refund_cost",
        "amazon_fees",
        "cogs",
        "output_tax",
    )
    return calcs.gross_profit(*(D(i[k]) for k in keys))


def _compat_vs_cm(i):
    gp = _compat_amazon(i)
    np_compat = gp + D(i["indirect"])
    net_sales = D(i["sales"]) + D(i["promo"]) + D(i["output_tax"])  # CM: ex output tax
    gp_cm = calcs.gross_profit(
        net_sales,
        D(i["shipping"]),
        D(i["giftwrap"]),
        D(i["refund_cost"]),
        D(i["amazon_fees"]),
        D(i["cogs"]),
    )
    np_cm = calcs.net_profit_chain(gp_cm, D(0), -D(i["advertising"]), -D(i["indirect"]))[
        "net_profit"
    ]
    return {"np_compat": np_compat, "np_cm": np_cm, "equal": np_compat == np_cm}


def _compat_shopify(i):
    keys = (
        "sales",
        "advertising",
        "shipping_costs",
        "pick_pack",
        "payment_fees",
        "cogs",
        "tax",
        "chargebacks",
    )
    return {"gross_profit": calcs.gross_profit(*(D(i[k]) for k in keys))}


def _shopify_stack_identity():
    """The app's own stack (pnl.py) keeps compat NP == CM NP (GV-074 identity)."""
    c = pnl.Components(
        gross=D("50000"),
        promo=D("1000"),
        output_tax=D("7474.58"),
        payment_fees=D("-1000"),
        ad_spend=D("8000"),
        cogs=D("20000"),
    )
    assert pnl.compat_lines(c)["net_profit"] == pnl.cm_lines(c)["net_profit"]


def _variable_bases(i):
    basis = {"pct_sales": "pct_of_sales", "per_order": "per_order", "pct_facebook": "pct_ad_spend"}
    total = under = D(0)
    for code, value, show_under_ads in i["rules"]:
        pct = code.startswith("pct")
        amount = calcs.variable_expense(
            basis[code],
            rate=D(value) if pct else None,
            amount=None if pct else D(value),
            sales=D(i["sales"]),
            orders=i["orders"],
            units=0,
            ad_spend=D(i["facebook_spend"]),
        )
        total += amount
        under += amount if show_under_ads else D(0)
    return {"total": total, "under_advertising": under}


def _gateway_fee(i):
    estimate = calcs.payment_fee_estimate(D(i["amount"]), D(0), D(i["rate"]), D(i["fixed"]))
    applied, source = calcs.actual_or_estimate(
        None if i["actual"] is None else D(i["actual"]), estimate
    )
    return {"estimate": estimate, "applied": applied, "source": source}


def _courier_actuals(i):
    pairs = [
        calcs.actual_or_estimate(None if o["actual"] is None else D(o["actual"]), D(o["estimate"]))
        for o in i["orders"]
    ]
    return {"applied": [a for a, _ in pairs], "source": [s.upper() for _, s in pairs]}


def _profile_precedence(i):
    profiles = [
        {
            "starts_on": date.fromisoformat(p["start"]),
            "cost": D(p["cost"]),
            "variant_id": "SKU" if p["scope"] == "product" else None,
        }
        for p in i["profiles"]
    ]
    chosen = calcs.effective_profile(profiles, date.fromisoformat(i["order_date"]), "SKU")
    return {"cost": chosen["cost"]}


def _inclusion(i):
    rules = [{"rule_type": "status", "value": v} for v in i["exclude_status"]]
    rules += [{"rule_type": "tag", "value": v} for v in i["exclude_tags"]]
    rules += [{"rule_type": "channel", "value": v} for v in i["exclude_channels"]]
    return {"included": D(sum(not calcs.matching_rules(o, rules) for o in i["orders"]))}


def _returns(i):
    surcharge = D(i["surcharges"].get(i["country"], 0))
    return calcs.return_costs(
        i["returned_items"],
        i["packages"],
        D(i["return_ship_per_item"]),
        D(i["proc_per_package"]),
        D(i["proc_per_item"]),
        surcharge,
    )


def _rto(i):
    rule = {"rule_type": "status", "value": "rto", "treat_as_rto": True}
    excluded = calcs.matching_rules({"status": "rto"}, [rule])
    return {
        "rto_cost": calcs.rto_cost(
            D(i["forward"]), D(i["return"]), D(i["cod_fee"]), D(i["damage"])
        ),
        "sales_recognised": D(0) if excluded else D(i["order_value"]),
    }


def _window_set(i):
    from app.customers.domain import ltv

    orders = [
        ltv.OrderFact(
            f"o{n}",
            ("IN", o["buyer"]),
            date.fromisoformat(o["date"]),
            D(o["sales"]),
            D(o["profit"]),
            None,
        )
        for n, o in enumerate(i["orders"])
    ]
    first = {}
    for o in i["orders"]:  # first_ever=False means an earlier order exists before the window
        key = ("IN", o["buyer"])
        day = date.fromisoformat(o["date"])
        first[key] = min(first.get(key, day), day if o["first_ever"] else date(2000, 1, 1))
    got = ltv.window_set(orders, first, date(2026, 9, 1), date(2026, 9, 30), D(i["ad_spend"]))
    return {
        **got,
        "customers": D(got["customers"]),
        "new_customers": D(got["new_customers"]),
        "orders_per_customer": got["orders_per_customer"].quantize(D("0.01")),
    }


def _ltv_maturity(i):
    from app.customers.domain import ltv

    end, as_of = date.fromisoformat(i["cohort_end"]), date.fromisoformat(i["as_of"])
    value = D(i["cum_sales_per_buyer"])
    long, maturity = ltv.ltv(value, end, as_of, i["window_days"])
    return {"ltv_365": long, "maturity": maturity, "ltv_30": ltv.ltv(value, end, as_of, 30)[0]}


def _payback(i):
    from app.customers.domain import ltv

    month, flag = ltv.payback_month(D(i["cac"]), [D(v) for v in i["monthly_contribution"]])
    return {"payback_month": None if month is None else D(month), "flag": flag}


def _replenishment(i):
    from app.customers.domain import ltv

    due = ltv.due_date(date.fromisoformat(i["last_purchase"]), i["cycle_days"])
    rate = ltv.repurchase_rate(i["buyers_due"], i["repurchased_within_grace"])
    return {"due_date": due.isoformat(), "repurchase_rate": rate}


def _inventory():
    from app.inventory.domain import planner

    return planner


def _reorder(i):
    p = _inventory()
    if "lead_days" in i:  # GV-038: lead + cover days, safety stock, available + inbound
        raw = p.reorder_raw(
            D(i["velocity"]),
            i["lead_days"] + i["cover_days"],
            i["available"] + i["inbound"],
            i["safety"],
        )
    else:  # GV-134: seasonality and lead-time components, pipeline incl. ordered
        days = i["mfg"] + i["ship"] + i["buffer"] + i["target"]
        pipe = i["available"] + i["reserved"] + i["incoming"] + i["ordered"]
        raw = p.reorder_raw(D(i["velocity"]), days, pipe, season=D(i["season"]))
    return {"raw": raw, "reorder_qty": D(p.round_up(raw, i["carton"], None))}


def _next_order(i, pipeline):
    args = [i[k] for k in ("available", "reserved", "incoming", "ordered")]
    return {
        "days_until_next_order": _inventory().days_until_next_order(
            *args, D(i["velocity"]), i["mfg"], i["ship"], i["buffer"], pipeline=pipeline
        )
    }


def _velocity(i):
    p = _inventory()
    if "windows" in i:
        v = p.weighted_velocity([tuple(w) for w in i["windows"]], [D(w) for w in i["weights"]])
        o = i["oos_case"]
        return {
            "velocity": v,
            "oos_window_velocity": p.window_velocity(o["units"], o["days"], o["oos_days"]),
        }
    return {"velocity": p.window_velocity(i["units"], i["days"])}


def _reconcile(i):
    got = _inventory().reconcile(
        i["open"], i["received"], i["shipped"], i["removed"], i["adjust"], i["close_reported"]
    )
    return {
        "close_calc": D(got["close_calc"]),
        "variance": D(got["variance"]),
        "status": got["status"],
    }


def _b2b():
    from app.b2b.domain import documents

    return documents


def _gst():
    from app.tax.domain import gst

    return gst


def _split(c):
    supply = (
        "export_lut"
        if c["export_lut"]
        else _gst().supply_type(c["supplier_state"], c["pos_state"], None)
    )
    cgst, sgst, igst = _gst().gst_split(D(c["taxable"]), D(c["rate"]), supply)
    return {
        "cgst": cgst,
        "sgst": sgst,
        "igst": igst,
        "invoice_total": D(c["taxable"]) + cgst + sgst + igst,
    }


def _taxable(i):
    lines = [_b2b().LineIn(D(x["qty"]), D(x["list"]), D(x["disc"]), D(0)) for x in i["lines"]]
    return {
        "line_values": _b2b().line_values(lines),
        "taxable": _b2b().taxable(lines, D(i["invoice_discount"]))[1],
    }


def _flags(i):
    return _gst().compliance_flags(
        D(i["aato_cr"]),
        i["irn"],
        date.fromisoformat(i["doc_date"]),
        date.fromisoformat(i["as_of"]),
        D(i["consignment_value"]),
        D(i["ewb_threshold"]),
    )


def _recv():
    from app.b2b.domain import receivables

    return receivables


def _ltv():
    from app.customers.domain import ltv

    return ltv


def _receivable(i):
    r = _recv()
    tds = r.tds_incremental(
        D(i["tds_rate"]), D(i["taxable"]), D(i["cum_taxable_fy_before"]), D(i["tds_threshold"])
    )
    out = r.receivable(
        D(i["invoice_total"]),
        D(i["receipts"]),
        tds,
        D(i["credit_notes"]),
        date.fromisoformat(i["invoice_date"]),
        date.fromisoformat(i["as_of"]),
        i["terms_days"],
        i["udyam_registered"],
    )
    return out | {
        "tds": tds,
        "age_days": D(out["age_days"]),
        "days_overdue": D(out["days_overdue"]),
        "dso": r.dso(out["outstanding"], D(i["credit_sales_period"]), i["window_days"]),
    }


def _export(i):
    out = _recv().export_fx(
        D(i["usd"]),
        D(i["invoice_rate"]),
        D(i["receipt_rate"]) if i["received"] else None,
        date.fromisoformat(i["invoice_date"]),
    )
    return out | {"realisation_deadline": out["realisation_deadline"].isoformat()}


def _rules():
    from app.costing.domain import rules

    return rules


def _claims():
    from app.moneyback.domain import claims

    return claims


def _alert_dedup(i):
    from datetime import datetime

    from app.alerts.domain import engine

    findings = [
        {
            "hash": engine.dedup_hash(a["type"], {"sku": a["sku"]}),
            "ts": datetime.fromisoformat(a["ts"].replace("Z", "+00:00")),
        }
        for a in i["alerts"]
    ]
    return {"emitted": D(len(engine.dedup(findings, {}, i["ttl_hours"])))}


def _refund_no_return(i):
    candidate, amount, _ = _claims().refund_without_return(
        date.fromisoformat(i["refund_date"]),
        date.fromisoformat(i["as_of"]),
        i["return_received"],
        i["reimbursed"],
        D(i["amount"]),
        i["policy_days"],
        i["lookback_days"],
    )
    return {"candidate": candidate, "amount": amount}


def _finance():
    from app.reporting.domain import finance

    return finance


def _bridge(i):
    variance, status = _finance().settlement_bridge(D(i["events_sum"]), D(i["payout"]))
    return {"variance": variance, "status": status}


def _cashflow(i):
    f = _finance()
    cash = f.cash_step(
        *(
            D(i[k])
            for k in ("cash_prev", "payouts", "investments", "expenses", "goods", "dividends")
        )
    )
    return {"cash": cash, "forecast_next": f.forecast_next([D(x) for x in i["last3_net"]])}


def _customers():
    from app.customers.domain import ltv

    return ltv


ADAPTERS = {
    "GV-001": lambda i: {
        "gross_sales": calcs.gross_sales((D(x["price"]), x["qty"]) for x in i["items"])
    },
    "GV-002": lambda i: {
        "net_sales": calcs.net_sales(D(i["gross"]), D(i["promo"]), D(i["refund_product"]))
    },
    "GV-003": lambda i: {"net_sales": calcs.ex_tax(D(i["gross_incl"]), D(i["vat_rate"]))},
    "GV-004": _fees,
    "GV-011": _fees,
    "GV-005": lambda i: {
        "refund_cost": calcs.refund_cost(
            D(i["refunded"]), D(i["fee_reversal"]), D(i["refund_admin_fee"])
        )
    },
    "GV-006": _cogs_periods,
    "GV-018": _cogs_missing,
    "GV-069": lambda i: {"cogs": calcs.cogs_pct(D(i["net_sales_item"]), D(i["pct"]))},
    "GV-014": _gross_profit,
    "GV-143": _single_count,
    "GV-015": _chain,
    "GV-066": lambda i: {
        "contribution_before_ads": calcs.net_profit_chain(
            D(i["gross_profit"]), D(i["variable_expenses"]), None, D(0)
        )["contribution_before_ads"]
    },
    "GV-067": lambda i: {
        "contribution_after_ads": calcs.net_profit_chain(
            D(i["contribution_before_ads"]), D(0), D(i["ad_spend"]), D(0)
        )["contribution_after_ads"]
    },
    "GV-017": lambda i: {
        "margin": calcs.margin_of_rows((D(r["profit"]), D(r["sales"])) for r in i["rows"]),
        "mean_of_row_margins_WRONG": sum(D(r["profit"]) / D(r["sales"]) for r in i["rows"])
        / len(i["rows"]),
    },
    "GV-019": lambda i: {"margin": calcs.ratio(D(i["profit"]), D(i["sales"]))},
    "GV-135": lambda i: {
        "margin_net_basis": calcs.ratio(D(i["net_profit"]), D(i["sales"]) - D(i["output_tax"])),
        "margin_gross_basis": calcs.ratio(D(i["net_profit"]), D(i["sales"])),
    },
    "GV-030": lambda i: {"sales": calcs.gross_sales([(D(i["business_sales"]), 1)])},
    "GV-053": lambda i: {"roi": calcs.roi(D(i["net_profit"]), D(i["cogs"]))},
    "GV-054": lambda i: {"roi": calcs.roi(D(i["net_profit"]), D(i["cogs"]))},
    "GV-068": lambda i: {"roi": calcs.roi(D(i["net_profit"]), D(i["cogs"]))},
    "GV-055": lambda i: {"asp": calcs.asp(D(i["revenue"]), i["units_sold"], i["units_refunded"])},
    "GV-056": lambda i: {"aov": calcs.aov(D(i["gross_sales"]), i["orders"])},
    "GV-045": lambda i: {
        "forecast": calcs.run_rate(D(i["mtd_sales"]), i["elapsed_days"], i["days_in_month"])
    },
    "GV-046": lambda i: {
        "status": calcs.freshness(_age_hours(i["last_sync"], i["as_of"]), D(i["max_age_hours"])),
        "sales": D(i["sales_cached"]),
        "treated_as_zero": False,
    },
    "GV-033": lambda i: {
        "inr": calcs.fx(
            D(i["amount_gbp"]),
            D(i["rates"][i["order_date" if i["policy"] == "order" else "posted_date"]]),
        )
    },
    "GV-083": lambda i: {
        "blended_roas": calcs.roas(D(i["sales"]), D(i["ad_spend"])),
        "poas": calcs.poas(D(i["net_profit"]), D(i["ad_spend"])),
    },
    "GV-103": lambda i: {
        "advertising_cost": calcs.advertising_cost(
            [D(x) for x in i["platform_spend"]],
            D(i["flagged_expenses"]),
            D(i["local_tax_rate"]),
            i["tax_recoverable"],
        )
    },
    "GV-155": lambda i: {
        case: calcs.split_ad_spend(
            D(i["connector_spend"]), [(c, D(a)) for c, a in i["settlement"]], i["mapping"], case
        )
        for case in i["cases"]
    },
    "GV-048": lambda i: {"tacos": calcs.tacos(D(i["ad_spend"]), D(i["total_sales"]))},
    "GV-141": lambda i: {"tacos": calcs.tacos(D(i["advertising_cost"]), D(i["compat_sales"]))},
    "GV-073": lambda i: {"gross_profit": _compat_amazon(i)},
    "GV-074": _compat_vs_cm,
    "GV-075": _compat_shopify,
    "GV-077": lambda i: {"pct_refunds": calcs.units_ratio(i["returned_units"], i["units_sold"])},
    "GV-078": lambda i: {"sellable_pct": calcs.units_ratio(i["sellable_returned"], i["returned"])},
    "GV-146": lambda i: {
        "results": [
            dict(zip(("delta", "pct"), calcs.change(D(c), D(p)), strict=True))
            for c, p in i["cases"]
        ]
    },
    "GV-020": _gateway_fee,
    "GV-021": _gateway_fee,
    "GV-022": lambda i: {
        "shipping": calcs.mixed_order_shipping([D(c) for c in i["item_costs"]], i["policy"])
    },
    "GV-023": lambda i: {
        "shipping": calcs.mixed_order_shipping([D(c) for c in i["item_costs"]], i["policy"])
    },
    "GV-024": lambda i: {
        "pick_pack": calcs.pick_pack(
            D(i["per_order"]), D(i["per_item"]), i["items"], i["first_x"], D(i["first_x_rate"])
        )
    },
    "GV-117": _courier_actuals,
    "GV-136": lambda i: {
        "rule_fee": calcs.payment_fee_estimate(
            D(i["amount"]), D(i["platform_pct"]), D(i["gateway_pct"]), D(i["fixed"])
        ),
        "auto_fee": calcs.actual_or_estimate(D(i["auto_actual"]), None)[0],
    },
    "GV-137": _profile_precedence,
    "GV-101": _returns,
    "GV-118": _rto,
    "GV-130": _inclusion,
    "GV-035": _ltv_maturity,
    "GV-036": lambda i: {
        "buyer_count": D(
            _customers().buyer_count((b["market"], b["email_hash"]) for b in i["buyers"])
        )
    },
    "GV-037": lambda i: _customers().repeat_label(
        [date.fromisoformat(o["date"]) for o in i["orders"]], i["contract_source"]
    ),
    "GV-061": lambda i: {"cac": _customers().cac(D(i["acquisition_spend"]), i["new_customers"])},
    "GV-062": _payback,
    "GV-065": _payback,
    "GV-071": _payback,
    "GV-119": _replenishment,
    "GV-124": _window_set,
    "GV-038": _reorder,
    "GV-134": _reorder,
    "GV-039": lambda i: {
        "days_of_cover": _inventory().days_of_cover(i["available"], 0, D(i["velocity"]))
    },
    "GV-052": _reconcile,
    "GV-063": _velocity,
    "GV-133": _velocity,
    "GV-085": lambda i: _next_order(i, False),
    "GV-142": lambda i: _next_order(i, True),
    "GV-086": lambda i: _inventory().stock_value(
        i["units"], D(i["unit_cogs"]), D(i["price"]), D(i["profit_per_unit"])
    ),
    "GV-087": lambda i: _inventory().at_risk(
        i["reorder_qty"],
        D(i["unit_cost"]),
        D(i["velocity"]),
        D(i["price"]),
        D(i["profit_per_unit"]),
        i["lead_days"],
        D(i["days_of_stock"]),
    ),
    "GV-088": lambda i: {
        "missed_profit": _inventory().missed_profit(
            i["oos_days"], D(i["velocity"]), D(i["avg_profit_per_unit"])
        )
    },
    "GV-126": lambda i: {
        "landed_unit": _inventory().landed_costs(
            i["units"], [D(x) for x in i["unit_prices"]], D(i["freight"])
        )
    },
    "GV-129": lambda i: {
        "forecast": _inventory().profit_forecast(
            D(i["velocity"]), i["available"], D(i["profit_per_unit"])
        )
    },
    "GV-132": lambda i: {
        "units_by_warehouse": {
            k: D(v) for k, v in _inventory().pool_units(i["records"], i["mapping"]).items()
        }
    },
    "GV-044": _alert_dedup,
    "GV-050": lambda i: _claims().realization(
        D(i["candidate"]), [D(r["amt"]) for r in i["realized"]]
    ),
    "GV-092": lambda i: {
        "gap": _claims().reimbursement_gap(
            D(i["unit_cogs"]), D(i["reimbursement_per_unit"]), i["units"]
        )
    },
    "GV-094": lambda i: {
        "overcharges": [
            _claims().fee_overcharge(
                D(c["new_fee"]), D(c["ref_fee"]), c["units"], D(i["tolerance"])
            )
            for c in i["cases"]
        ]
    },
    "GV-095": _refund_no_return,
    "GV-096": lambda i: (lambda r: {"units": D(r["units"]), "value": r["value"]})(
        _claims().lost_damaged(
            i["lost"], i["damaged"], i["found"], i["reimbursed"], D(i["unit_cogs"])
        )
    ),
    "GV-105": _taxable,
    "GV-106": _split,
    "GV-107": lambda i: {"results": [_split(c) for c in i["cases"]]},
    "GV-108": lambda i: {
        "net_sales": _b2b().net_sales(
            D(i["taxable"]), D(i["freight_charged_taxable"]), D(i["credit_note_taxable"])
        )
    },
    "GV-114": lambda i: (
        lambda r: {
            "entity_IN_total": r["entity_totals"]["IN"],
            "consolidated_external": r["consolidated"],
            "eliminated": r["eliminated"],
        }
    )(calcs.consolidate({e: {k: D(v) for k, v in ch.items()} for e, ch in i["entities"].items()})),
    "GV-139": lambda i: {"shares": calcs.shares({k: D(v) for k, v in i["channels"].items()})},
    "GV-120": lambda i: dict(
        zip(
            ("variance", "variance_pct"),
            calcs.variance(D(i["actual"]), D(i["target"])),
            strict=True,
        )
    ),
    "GV-121": lambda i: {
        "compat_display_inr": calcs.period_end_fx(
            [D(a) for a in i["amounts_gbp"]], D(i["period_end_rate"])
        ),
        "ledger_inr": calcs.total(
            calcs.fx(D(a), D(r)) for a, r in zip(i["amounts_gbp"], i["daily_rates"], strict=True)
        ),
    },
    "GV-148": lambda i: {
        "unrealised_profit": calcs.unrealised_profit(
            D(i["ic_sales"]), D(i["ic_cost"]), D(i["unsold_share"])
        ),
        "eliminated_sales": D(i["ic_sales"]),
    },
    "GV-113": lambda i: {
        "status": _b2b().dedup_status(
            i["b2b_ref"], set(i["shopify_draft_refs"]), set(i["amazon_business_refs"])
        )
    },
    "GV-115": _flags,
    "GV-144": _flags,
    "GV-109": lambda i: _recv().cogs_split(
        D(i["billed_units"]), D(i["foc_units"]), D(i["unit_cogs"])
    ),
    "GV-110": lambda i: _recv().contribution(
        D(i["net_sales"]),
        D(i["cogs"]),
        D(i["freight_borne"]),
        D(i["schemes"]),
        D(i["commission_rate"]),
        D(i["bank_charges"]),
        D(i["free_goods_expense"]),
    ),
    "GV-111": _receivable,
    "GV-112": _export,
    "GV-116": lambda i: {
        "commission": _recv().commission(
            D(i["commission_rate"]), "collected", D(0), D(i["collected"])
        ),
        "realisation": _recv().realisation(D(i["net_price"]), D(i["list_price"])),
        "ecl": _recv().ecl([(D(a), D(p)) for a, p in i["buckets"]]),
    },
    "GV-012": lambda i: {
        "landed_unit": _rules().landed_unit(
            {k: D(i[k]) for k in ("purchase", "freight", "duty", "insurance")}, D(i["units"])
        )
    },
    "GV-013": lambda i: {
        "cogs": D(i["landed_unit"]) * i["qty"],
        "expense_duty": _rules().duty_expense(D(i["duty_expense_also_booked"]), i["policy"]),
    },
    "GV-016": lambda i: (
        lambda r: r
        | {
            "unsellable_cost": r["unsellable_loss"],
            "saleable_inventory_delta": D(r["saleable_delta"]),
        }
    )(_rules().return_cost(i["return_condition"], D(i["unit_cogs"]), i["qty"], D(i["disposal"]))),
    "GV-138": lambda i: _rules().return_cost(
        "UNSELLABLE", D(i["unit_cogs"]), i["qty"], D(i["disposal"]), D(i["recovery_pct"])
    ),
    "GV-122": lambda i: {
        "refund_date_policy": _rules().refund_period(
            date.fromisoformat(i["order_date"]), date.fromisoformat(i["refund_date"])
        ),
        "order_date_policy": _rules().refund_period(
            date.fromisoformat(i["order_date"]), date.fromisoformat(i["refund_date"]), "order_date"
        ),
    },
    "GV-127": lambda i: {
        "matches": [_rules().match_master([i["master"]], x) for x in i["incoming"]]
    },
    "GV-034": _bridge,
    "GV-123": lambda i: {
        "repeat_rate": _ltv().brand_repeat_rate([(b, br) for b, br in i["orders"]])
    },
    "GV-098": _cashflow,
    "GV-149": lambda i: {"by_region": calcs.by_region((k, D(v)) for k, v in i["rows"])},
    "GV-025": _late_correction,
    "GV-026": lambda i: {
        "amortized": calcs.amortize(D(i["fee"]), i["days_in_month"], i["day_count"])
    },
    "GV-131": _variable_bases,
    "GV-027": lambda i: (lambda parts: {"allocations": parts, "sum": sum(parts, D(0))})(
        calcs.allocate(D(i["total"]), [D(w) for w in i["weights"]], D("0.01"))
    ),
}


def _matches(expected, got, key="") -> bool:
    if isinstance(expected, dict):
        return isinstance(got, dict) and all(
            _matches(v, got.get(k), k) for k, v in expected.items()
        )
    if isinstance(expected, list):
        return (
            isinstance(got, list)
            and len(got) == len(expected)
            and all(_matches(e, g, key) for e, g in zip(expected, got, strict=True))
        )
    if expected is None or isinstance(expected, (bool, str)):
        return got == expected
    if not isinstance(got, Decimal):
        return False
    return got.quantize(D("0.0001" if key in RATIO_KEYS else "0.01")) == D(expected)


def _params():
    for vector in VECTORS:
        if vector["calc"] not in IN_SCOPE_CALCS:
            continue
        marks = []
        if vector["id"] not in ADAPTERS:
            owner = ", ".join(sorted(CALC_WPS[vector["calc"]])) or "unassigned"
            marks.append(
                pytest.mark.xfail(
                    strict=True,
                    raises=NotImplementedError,
                    reason=f"{vector['calc']} not implemented yet ({owner})",
                )
            )
        yield pytest.param(vector, id=f"{vector['id']}-{vector['calc']}", marks=marks)


def test_in_scope_vector_count():
    assert sum(1 for v in VECTORS if v["calc"] in IN_SCOPE_CALCS) == 139


@pytest.mark.parametrize("vector", list(_params()))
def test_golden_vector(vector):
    adapter = ADAPTERS.get(vector["id"])
    if adapter is None:
        raise NotImplementedError(vector["id"])
    got = adapter(json.loads(json.dumps(vector["input"])))
    assert _matches(vector["expected"], got), (vector["expected"], got)


def test_invariant_compat_equals_cm_net_profit():
    _shopify_stack_identity()
