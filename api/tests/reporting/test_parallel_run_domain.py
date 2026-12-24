"""Parallel run vs Sellerboard exports — pure domain (WP-34; F-B16, REQ-083). Synthetic figures."""

from datetime import date
from decimal import Decimal

import pytest
from app.reporting.domain.parallel_run import (
    MAX_BYTES,
    MAX_ROWS,
    METRICS,
    compare,
    default_tolerance,
    exit_criteria,
    parse_export,
)

pytestmark = pytest.mark.req("REQ-083")
D = Decimal


def values(parsed):
    return {(k, m): v for k, m, v in parsed.values}


def codes(parsed):
    return [(p.row, p.code) for p in parsed.problems]


def test_unknown_export_kind_raises():
    with pytest.raises(ValueError):
        parse_export("Date,Sales\n", "orders")


def test_day_export_aliases_currency_headers_and_ignored_columns():
    csv_text = (
        "\ufeffDate,Sales (INR),Orders,Units sold,Advertising cost,Pick & pack,Payment fees,"
        "Cost of goods,VAT/GST,Gross profit,Indirect expenses,Net profit,Refunds,Promo,Margin\n"
        "2026-10-01,1000.00,3,4,50,10,20,300,90,530,40,490,15,5,49%\n"
        "02/10/2026,2000.00,5,6,60,10,30,400,180,1320,40,1280,0,0,64%\n"
        "Total,3000.00,8,10,110,20,50,700,270,1850,80,1770,15,5,\n"
    )
    p = parse_export(csv_text, "dashboard_by_day")
    assert p.problems == [] and p.grain == "day" and p.row_count == 2
    assert p.ignored_columns == ["Refunds", "Promo", "Margin"]
    v = values(p)
    assert v[("2026-10-01", "sales")] == D("1000.00")
    assert v[("2026-10-02", "orders")] == 5 and v[("2026-10-01", "units")] == 4
    assert v[("2026-10-01", "cogs")] == D("-300")  # positive cost column negated
    assert v[("2026-10-02", "tax")] == D("-180")
    assert v[("2026-10-01", "net_profit")] == D("490")
    assert {m for _, m in v} == set(METRICS) - {"shipping_costs"}
    assert (p.period_from, p.period_to) == (date(2026, 10, 1), date(2026, 10, 2))


def test_signed_cost_column_kept_and_own_codes_accepted():
    csv_text = "day;sales;cogs;shipping_costs\n01.10.2026;10;-5;0\n02.10.2026;20;3;0\n"
    v = values(parse_export(csv_text, "dashboard_by_day"))
    assert v[("2026-10-01", "cogs")] == D("-5") and v[("2026-10-02", "cogs")] == D("3")
    assert v[("2026-10-01", "shipping_costs")] == 0


def test_month_export_formats_and_period_bounds():
    csv_text = (
        "Month\tSales, ₹\tNet profit\n"
        "Aug 2026\t100\t10\n"
        "09/2026\t200\t20\n"
        "October 2026\t300\t30\n"
        "2026-11-15\t400\t40\n"
        "2026-12\t500\t50\n"
        "Totals\t1500\t150\n"
    )
    p = parse_export(csv_text, "dashboard_by_month")
    assert p.problems == []
    assert sorted({k for k, _, _ in p.values}) == [
        "2026-08",
        "2026-09",
        "2026-10",
        "2026-11",
        "2026-12",
    ]
    assert (p.period_from, p.period_to) == (date(2026, 8, 1), date(2026, 12, 31))


@pytest.mark.parametrize("cell", ["13/2026", "Foo 2026", "2026-13", "2026-02-30", "Q3 2026"])
def test_month_invalid_dates(cell):
    p = parse_export(f"Period,Sales\n{cell},1\n", "dashboard_by_month")
    assert codes(p) == [(2, "INVALID_DATE")] and p.values == []


@pytest.mark.parametrize("cell", ["2026-02-30", "10/2026", "Oct 2026", "31/02/2026", "x"])
def test_day_invalid_dates(cell):
    assert codes(parse_export(f"Date,Sales\n{cell},1\n", "dashboard_by_day")) == [
        (2, "INVALID_DATE")
    ]


def test_duplicate_period():
    p = parse_export("Date,Sales\n2026-10-01,1\n01/10/2026,2\n", "dashboard_by_day")
    assert codes(p) == [(3, "DUPLICATE_PERIOD")]
    assert p.values == [("2026-10-01", "sales", D("1"))]


@pytest.mark.parametrize(
    ("cell", "expected"),
    [
        ('"1,234.56"', "1234.56"),
        ('"1.234,56"', "1234.56"),
        ('"₹ 1,234.50"', "1234.50"),
        ('"INR 12,34,567.89"', "1234567.89"),
        ("1234 EUR", "1234"),
        ('"1,234"', "1234"),
        ('"12,5"', "12.5"),
        ("1.234.567", "1234567"),
        ("(250.00)", "-250.00"),
        ("−75.5", "-75.5"),
        ("+42", "42"),
        ("-£3", "-3"),
    ],
)
def test_amount_conventions(cell, expected):
    p = parse_export(f"Date,Net profit\n2026-10-01,{cell}\n", "dashboard_by_day")
    assert p.problems == []
    assert p.values == [("2026-10-01", "net_profit", D(expected))]


@pytest.mark.parametrize("cell", ["", "—", "-", "n/a", "N/A"])
def test_empty_cells_are_no_value_never_zero(cell):
    p = parse_export(f"Date,Sales,Orders\n2026-10-01,{cell},1\n", "dashboard_by_day")
    assert p.problems == [] and p.values == [("2026-10-01", "orders", D("1"))]


@pytest.mark.parametrize("cell", ["=1+2", "@SUM(A1)", "+cmd"])
def test_formula_cells_rejected(cell):
    p = parse_export(f"Date,Sales\n2026-10-01,{cell}\n", "dashboard_by_day")
    assert [(x.row, x.field, x.code) for x in p.problems] == [(2, "Sales", "FORMULA_CELL")]
    assert p.values == []


@pytest.mark.parametrize("cell", ["abc", '"1,2345"', '"1,23,4"', "1.23.4", '"1,234.567"', "1-2"])
def test_invalid_numbers(cell):
    p = parse_export(f"Date,Sales\n2026-10-01,{cell}\n", "dashboard_by_day")
    assert codes(p) == [(2, "INVALID_NUMBER")]


def test_counts_must_be_whole():
    p = parse_export("Date,Units\n2026-10-01,2.5\n2026-10-02,3.0\n", "dashboard_by_day")
    assert codes(p) == [(2, "INVALID_NUMBER")]
    assert p.values == [("2026-10-02", "units", D("3.0"))]


def test_blank_and_short_rows():
    p = parse_export("Date,Sales,Orders\n\n2026-10-01,5\n", "dashboard_by_day")
    assert p.problems == [] and p.row_count == 1
    assert p.values == [("2026-10-01", "sales", D("5"))]


def test_missing_period_or_metric_columns():
    p = parse_export("Month,Sales\n2026-10-01,1\n", "dashboard_by_day")
    assert codes(p) == [(0, "IMPORT_COLUMNS")] and p.values == []
    p = parse_export("Date,Promo,Chargebacks\n2026-10-01,1,2\n", "dashboard_by_day")
    assert codes(p) == [(0, "IMPORT_COLUMNS")]
    assert p.ignored_columns == ["Promo", "Chargebacks"]
    assert codes(parse_export("", "dashboard_by_day")) == [(0, "IMPORT_COLUMNS")]


def test_size_limits():
    big = "Date,Sales\n" + "x" * MAX_BYTES
    assert codes(parse_export(big, "dashboard_by_day")) == [(0, "IMPORT_TOO_LARGE")]
    many = "Month,Sales\n" + "2026-10,1\n" * (MAX_ROWS + 1)
    p = parse_export(many, "dashboard_by_month")
    assert codes(p) == [(0, "IMPORT_TOO_LARGE")] and p.values == []


def test_default_tolerances():
    assert default_tolerance("orders", "day") == (0, 0)
    assert default_tolerance("units", "month") == (0, 0)
    assert default_tolerance("sales", "day") == (D("100"), D("0.005"))
    assert default_tolerance("sales", "month") == (D("500"), D("0.001"))
    assert default_tolerance("cogs", "day") == (D("100"), D("0.01"))
    assert default_tolerance("expenses", "month") == (D("500"), D("0.005"))
    assert default_tolerance("gross_profit", "day") == (D("200"), D("0.02"))
    assert default_tolerance("net_profit", "month") == (D("500"), D("0.01"))
    with pytest.raises(ValueError):
        default_tolerance("refunds", "day")


def test_compare():
    assert compare(None, None, D("1"), D("0")) == (None, None, True)
    assert compare(D("1"), None, D("1"), D("0")) == (None, None, False)
    assert compare(None, D("0"), D("1"), D("0")) == (None, None, False)
    assert compare(D("5"), D("0"), D("10"), D("0.01")) == (D("5"), None, True)
    # boundary equality is within: abs tolerance and pct tolerance
    assert compare(D("1100"), D("1000"), D("100"), D("0")) == (D("100"), D("0.1"), True)
    assert compare(D("-1020"), D("-1000"), D("0"), D("0.02"))[2] is True
    diff, pct, within = compare(D("1100.01"), D("1000"), D("100"), D("0.05"))
    assert (diff, pct, within) == (D("100.01"), D("0.10001"), False)


def _r(grain, key, within=True, explained=None, reviewed=None, metric="sales"):
    return {
        "grain": grain,
        "grain_key": key,
        "metric_code": metric,
        "within_tolerance": within,
        "explained_by": explained,
        "reviewed_at": reviewed,
    }


def _days(n_within, n_out, **kw):
    return [_r("day", f"2026-10-{i % 28 + 1:02d}", metric=f"m{i}") for i in range(n_within)] + [
        _r("day", "2026-11-01", within=False, metric=f"o{i}", **kw) for i in range(n_out)
    ]


RUN = {"starts_on": date(2026, 10, 1), "ends_on": date(2026, 11, 30), "today": date(2026, 12, 2)}


def _checks(out):
    return {c["code"]: c["passed"] for c in out["checks"]}


def test_exit_criteria_mirror_met():
    results = [_r("month", "2026-10"), _r("month", "2026-11")] + _days(
        98, 2, explained="timing_lag", reviewed=True
    )
    out = exit_criteria(results, mode="sellerboard_mirror", **RUN)
    assert out["met"] is True and out["months"] == ["2026-10", "2026-11"]
    assert [c["code"] for c in out["checks"]] == [
        "TWO_CLOSED_MONTHS",
        "MONTHS_WITHIN",
        "DAYS_WITHIN",
        "ALL_EXPLAINED",
    ]
    assert out["checks"][2]["detail"] == "98 of 100 store-days within tolerance (98.0 %)"


def test_exit_criteria_mirror_failures():
    results = [
        _r("month", "2026-10"),
        _r("month", "2026-11", within=False, explained="other"),
    ] + _days(97, 3)
    out = exit_criteria(results, mode="sellerboard_mirror", **RUN)
    assert out["met"] is False
    assert _checks(out) == {
        "TWO_CLOSED_MONTHS": True,
        "MONTHS_WITHIN": False,
        "DAYS_WITHIN": False,
        "ALL_EXPLAINED": False,
    }
    assert out["checks"][2]["detail"] == "97 of 100 store-days within tolerance (97.0 %)"


def test_exit_criteria_months_not_closed_or_not_consecutive():
    results = [_r("month", "2026-10"), _r("month", "2026-11")] + _days(1, 0)
    early = exit_criteria(
        results, mode="sellerboard_mirror", **(RUN | {"today": date(2026, 11, 30)})
    )
    assert early["months"] == ["2026-10"] and _checks(early)["TWO_CLOSED_MONTHS"] is False
    gap = [_r("month", "2026-10"), _r("month", "2026-12")] + _days(1, 0)
    out = exit_criteria(
        gap, date(2026, 9, 15), date(2027, 1, 31), date(2027, 2, 1), "sellerboard_mirror"
    )
    assert out["months"] == ["2026-10", "2026-12"] and out["met"] is False


def test_exit_criteria_year_boundary_and_no_results():
    results = [_r("month", "2026-12"), _r("month", "2027-01")] + _days(1, 0)
    out = exit_criteria(
        results, date(2026, 12, 1), date(2027, 1, 31), date(2027, 2, 1), "sellerboard_mirror"
    )
    assert out["met"] is True
    empty = exit_criteria([], mode="sellerboard_mirror", **RUN)
    assert empty["met"] is False and empty["months"] == []
    assert empty["checks"][1]["detail"] == "no monthly results"
    assert empty["checks"][2]["detail"] == "no daily results"


def test_exit_criteria_as_configured():
    results = [
        _r("month", "2026-10"),
        _r("month", "2026-11", within=False, explained="known_config_gap", reviewed=True),
    ] + _days(5, 5, explained="known_config_gap", reviewed=True)
    out = exit_criteria(results, mode="as_configured", **RUN)
    assert out["met"] is True
    assert out["checks"][2]["detail"] == "10 of 10 store-days within tolerance or explained"
    unexplained = results + [_r("day", "2026-11-02", within=False)]
    assert _checks(exit_criteria(unexplained, mode="as_configured", **RUN)) == {
        "TWO_CLOSED_MONTHS": True,
        "MONTHS_WITHIN": True,
        "DAYS_WITHIN": False,
        "ALL_EXPLAINED": False,
    }
    unreviewed = results + [_r("day", "2026-11-03", within=False, explained="other")]
    assert _checks(exit_criteria(unreviewed, mode="as_configured", **RUN))["ALL_EXPLAINED"] is False


def test_exit_criteria_unknown_mode():
    with pytest.raises(ValueError):
        exit_criteria([], mode="strict", **RUN)


def test_settlement_bridge_only_an_exact_match_is_reconciled():
    """CALC-027 (audit 2026-12-22 P2): amounts are stored at 4 dp, so a cent is a real gap."""
    from decimal import Decimal

    from app.reporting.domain.finance import settlement_bridge

    assert settlement_bridge(Decimal("100.0100"), Decimal("100")) == (
        Decimal("0.0100"),
        "UNRECONCILED",
    )
    assert settlement_bridge(Decimal("100"), Decimal("100")) == (Decimal("0"), "RECONCILED")
