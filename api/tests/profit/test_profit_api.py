"""Profit API over the seeded synthetic ledger (WP-07/08/32/34; REQ-079, REQ-117)."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ledger.service.demo_seed import seed_demo
from app.main import create_app
from app.profit.domain import pnl
from app.profit.service import views
from app.settings import Settings
from app.workspace.service.auth import PASSWORDS
from app.workspace.service.auth_secrets import AuthSecrets
from app.workspace.service.totp import totp_code
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parents[3]
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
PASSWORD = "synthetic-password-for-tests"
AS_OF = date(2026, 10, 20)
WINDOW = {"period": "custom", "from": "2026-10-01", "to": "2026-10-20"}
pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def api():
    url = os.environ.get("RCI_TEST_DATABASE_URL")
    if not url:
        pytest.skip("RCI_TEST_DATABASE_URL not configured; needs real PostgreSQL and Redis")
    assert make_url(url).host in {"localhost", "127.0.0.1"}
    old = os.environ.get("RCI_DATABASE_URL")
    os.environ["RCI_DATABASE_URL"] = url
    try:
        command.upgrade(Config(str(ROOT / "api/alembic.ini")), "head")
    finally:
        if old is None:
            os.environ.pop("RCI_DATABASE_URL", None)
        else:
            os.environ["RCI_DATABASE_URL"] = old
    engine = create_engine(make_url(url), hide_parameters=True)
    workspace, finance, india = uuid4(), uuid4(), uuid4()
    secrets = AuthSecrets(Fernet.generate_key())
    emails = {finance: f"finance-{finance}@example.test", india: f"india-{india}@example.test"}
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH profit',true)"),
            {"id": workspace},
        )
        for user, email in emails.items():
            conn.execute(
                text(
                    'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                    "VALUES (:id,:email,'SYNTH',:hash)"
                ),
                {"id": user, "email": email, "hash": PASSWORDS.hash(PASSWORD)},
            )
            conn.execute(
                text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
                {"u": user, "s": secrets.encrypt(SECRET)},
            )
        role = uuid4()
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for user, market in ((finance, "*"), (india, "country:IN")):
            conn.execute(
                text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                product_scope,market_scope) VALUES (:ws,:u,:r,'profit.read','*',:m)"""),
                {"ws": workspace, "u": user, "r": role, "m": market},
            )
        seed_demo(
            conn, workspace, AS_OF, days=120
        )  # candle COGS starts on day 90: October complete
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{workspace}", 50000)) as client:
        yield {
            "client": client,
            "workspace": workspace,
            "emails": emails,
            "finance": finance,
            "india": india,
            "engine": engine,
            "sessions": {},
        }
    engine.dispose()


def _login(api, user):
    """Sign in once per user (TOTP codes are single-use) and reuse the session cookie."""
    client = api["client"]
    client.cookies.clear()
    if user in api["sessions"]:
        client.cookies.update(api["sessions"][user])
        return client
    challenge = client.post(
        "/api/v1/auth/login",
        json={"email": api["emails"][api[user]], "password": PASSWORD, "method": "totp"},
    )
    assert challenge.status_code == 200, challenge.text
    code = totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30)
    verified = client.post(
        "/api/v1/auth/mfa/verify",
        json={"challenge_id": challenge.json()["challenge_id"], "code": code},
    )
    assert verified.status_code == 200, verified.text
    api["sessions"][user] = dict(client.cookies)
    return client


def _get(api, user, path, **params):
    client = _login(api, user)
    response = client.get(
        f"/api/v1/profit/{path}", params=params, headers={"X-Workspace-Id": str(api["workspace"])}
    )
    assert response.status_code == 200, response.text
    return response.json()


def amount(money) -> Decimal:
    return Decimal(money["amount"])


@pytest.mark.req("REQ-079")
def test_consolidated_summary_is_complete_with_fx_lineage(api):
    body = _get(api, "finance", "summary", currency="INR", **WINDOW)
    m = body["metrics"]
    assert body["currency"] == "INR" and len(body["stores"]) == 4 and body["fx_rate_ids"]
    assert m["status"] == "fresh" and "COGS_MISSING" not in m["flags"]
    assert "AD_SPEND_ESTIMATE" in m["flags"] and "UNCLASSIFIED_FEE" in m["flags"]
    for key in ("sales", "net_sales", "ad_cost", "cogs", "gross_profit", "net_profit"):
        assert m[key]["currency"] == "INR" and len(m[key]["amount"].split(".")[1]) == 4
    assert amount(m["sales"]) > amount(m["net_sales"]) > 0
    assert m["orders"] > 0 and m["units"] >= m["orders"]
    assert m["np_margin"] is not None and m["roas"] is not None


def test_consolidated_equals_sum_of_stores(api):
    total = _get(api, "finance", "summary", currency="INR", **WINDOW)
    parts = [
        _get(api, "finance", "summary", currency="INR", store=str(s["id"]), **WINDOW)
        for s in total["stores"]
    ]
    for key in ("sales", "net_profit", "ad_cost"):
        assert abs(
            sum(amount(p["metrics"][key]) for p in parts) - amount(total["metrics"][key])
        ) <= Decimal("0.0004")


def test_compat_and_cm_net_profit_match_and_months_are_columns(api):
    compat = _get(
        api,
        "finance",
        "pnl",
        currency="INR",
        grain="month",
        basis="compat",
        period="custom",
        **{"from": "2026-09-15", "to": "2026-10-20"},
    )
    cm = _get(
        api,
        "finance",
        "pnl",
        currency="INR",
        grain="month",
        basis="cm",
        period="custom",
        **{"from": "2026-09-15", "to": "2026-10-20"},
    )
    assert compat["columns"] == ["2026-09", "2026-10"] == cm["columns"]
    net = lambda body: next(r for r in body["rows"] if r["line"] == "net_profit")  # noqa: E731
    assert net(compat)["total"] == net(cm)["total"]
    assert net(compat)["values"] == net(cm)["values"]
    assert [r["line"] for r in compat["rows"]][:2] == ["sales", "advertising"]
    assert "PL_MODE_MISMATCH" not in compat["metrics"]["flags"]


def test_product_rows_reconcile_to_the_total(api):
    total = _get(api, "finance", "summary", currency="INR", **WINDOW)
    rows = _get(api, "finance", "products", currency="INR", group_by="sku", **WINDOW)["items"]
    assert {r["sku"] for r in rows if r["sku"]} == {
        "SKU-GF-17L",
        "SKU-GF-22L",
        "SKU-CARBON-4",
        "SKU-CANDLE-2",
    }
    assert rows[-1]["key"] == "unallocated"  # account-level unclassified fees stay in totals
    for key in ("sales", "net_profit", "ad_cost"):
        summed = sum(amount(r["metrics"][key]) for r in rows if r["metrics"][key])
        assert abs(summed - amount(total["metrics"][key])) <= Decimal("0.0001") * len(rows)


def test_missing_cogs_is_null_and_incomplete_never_zero(api):
    early = _get(
        api,
        "finance",
        "summary",
        currency="INR",
        period="custom",
        **{"from": "2026-07-01", "to": "2026-07-10"},
    )["metrics"]
    assert early["cogs"] is None and early["net_profit"] is None and early["roi"] is None
    assert early["status"] == "incomplete" and "COGS_MISSING" in early["flags"]
    assert early["sales"] is not None


@pytest.mark.req("REQ-018")
def test_asp_is_net_sales_ex_tax_per_non_refunded_unit(api):
    """CALC-016 (audit 2026-12-22 P1): ASP reachable on the summary, ex tax, refunded units out."""
    m = _get(api, "finance", "summary", **WINDOW)["metrics"]
    units = m["units"] - m["returned_units"]
    assert units > 0 and m["asp"] is not None
    expected = Decimal(m["net_sales"]["amount"]) / units
    assert abs(Decimal(m["asp"]) - expected) <= Decimal("0.0001")


def test_missing_fx_rate_nulls_money(api):
    m = _get(api, "finance", "summary", currency="JPY", **WINDOW)["metrics"]
    assert "FX_MISSING" in m["flags"] and m["sales"] is None and m["status"] == "incomplete"
    # Money-based ratios are unknown too (never a ratio of placeholder-zero sums, CALC-026);
    # the unit-based refund rate does not depend on FX.
    for key in ("np_margin", "gp_margin", "roi", "roas", "poas", "mer", "tacos", "aov", "asp"):
        assert m[key] is None, key
    assert m["units"] > 0 and m["pct_refunds"] is not None


def test_missing_fx_rate_nulls_the_tile_change():
    """The helper rule: a rate gap on either side -> no change; an empty period stays a true
    0 vs 0 (end to end with a pinned today: test_missing_fx_rate_nulls_tile_changes_end_to_end)."""
    sold = pnl.Components(gross=Decimal("100"))
    gap = pnl.Components(gross=Decimal("40"))
    gap.flags.add("FX_MISSING")
    assert views.sales_change(sold, gap, "JPY", []) == {"delta": None, "pct": None}
    assert views.sales_change(gap, sold, "JPY", ["FX_MISSING"]) == {"delta": None, "pct": None}
    empty = views.sales_change(pnl.Components(), pnl.Components(), "JPY", [])
    assert empty == {"delta": {"amount": "0.0000", "currency": "JPY"}, "pct": None}
    up = views.sales_change(sold, pnl.Components(gross=Decimal("80")), "INR", [])
    assert up == {"delta": {"amount": "20.0000", "currency": "INR"}, "pct": "0.2500"}


@pytest.fixture
def pinned_today(monkeypatch):
    """Freeze "today" through the report.today_in seam; record the timezone it was asked for."""
    from app.profit.service import report

    asked: list[str] = []

    def today_in(tz):
        asked.append(tz)
        return AS_OF

    monkeypatch.setattr(report, "today_in", today_in)
    return asked


@pytest.mark.req("REQ-010")
@pytest.mark.req("REQ-004")
def test_tiles_follow_the_store_local_today(api, pinned_today):
    """CALC-108 tiles: Today / Yesterday / MTD / Last month are computed server-side from the
    store's (one store) or workspace's timezone; each tile equals a custom-period summary."""
    body = _get(api, "finance", "tiles", currency="INR")
    tiles = {t["key"]: t for t in body["tiles"]}
    assert body["today"] == AS_OF.isoformat()
    assert (tiles["today"]["from"], tiles["today"]["to"]) == ("2026-10-20", "2026-10-20")
    assert (tiles["yesterday"]["from"], tiles["yesterday"]["to"]) == ("2026-10-19", "2026-10-19")
    assert (tiles["mtd"]["from"], tiles["mtd"]["to"]) == ("2026-10-01", "2026-10-20")
    assert tiles["mtd"]["prior"] == {"from": "2026-09-01", "to": "2026-09-20"}
    assert (tiles["last_month"]["from"], tiles["last_month"]["to"]) == ("2026-09-01", "2026-09-30")
    for key, period in (("today", ("2026-10-20",) * 2), ("mtd", ("2026-10-01", "2026-10-20"))):
        summary = _get(
            api,
            "finance",
            "summary",
            currency="INR",
            period="custom",
            **dict(zip(("from", "to"), period, strict=True)),
        )["metrics"]
        assert tiles[key]["metrics"]["sales"] == summary["sales"], key
    assert amount(tiles["mtd"]["metrics"]["sales"]) > 0
    india = next(
        s for s in _get(api, "finance", "summary", **WINDOW)["stores"] if s["market"] == "IN"
    )
    pinned_today.clear()
    _get(api, "finance", "tiles", currency="INR", store=str(india["id"]))
    assert pinned_today == ["Asia/Kolkata"]  # one store: that store's timezone decides today


@pytest.mark.req("REQ-118")
def test_missing_fx_rate_nulls_tile_changes_end_to_end(api, pinned_today):
    tiles = _get(api, "finance", "tiles", currency="JPY")["tiles"]
    changed = [t for t in tiles if "sales_vs_prior" in t]
    assert changed  # today, yesterday and MTD carry a prior-period change
    for t in changed:
        assert "FX_MISSING" in t["metrics"]["flags"], t["key"]
        assert t["sales_vs_prior"] == {"delta": None, "pct": None}, t["key"]


def test_market_scope_limits_stores(api):
    body = _get(api, "india", "summary", **WINDOW)
    assert [s["market"] for s in body["stores"]] == ["IN"]
    finance_stores = _get(api, "finance", "summary", **WINDOW)["stores"]
    uk = next(s for s in finance_stores if s["market"] == "UK")
    hidden = _get(api, "india", "summary", store=str(uk["id"]), **WINDOW)
    assert hidden["stores"] == [] and hidden["metrics"]["orders"] == 0


def test_tiles_shape_and_forecast_is_an_estimate(api):
    body = _get(api, "finance", "tiles", currency="INR")
    keys = [t["key"] for t in body["tiles"]]
    assert keys == ["today", "yesterday", "mtd", "forecast", "last_month"]
    forecast = next(t for t in body["tiles"] if t["key"] == "forecast")
    assert "ESTIMATE" in forecast["metrics"]["flags"]
    assert "sales_vs_prior" in body["tiles"][0]


def test_errors_use_the_envelope(api):
    client = _login(api, "finance")
    bad = client.get(
        "/api/v1/profit/summary",
        params={"period": "forever"},
        headers={"X-Workspace-Id": str(api["workspace"])},
    )
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "VALIDATION_ERROR"
    client.cookies.clear()
    anon = client.get("/api/v1/profit/summary", headers={"X-Workspace-Id": str(api["workspace"])})
    assert anon.status_code == 401 and "trace_id" in anon.json()["error"]


def _total_of(rows, key):
    return sum((amount(r["metrics"][key]) for r in rows if r["metrics"][key]), Decimal(0))


@pytest.mark.req("REQ-015")
def test_regions_reconcile_to_the_total(api):
    """SCR-014 / CALC-111: ship-to regions plus the unallocated remainder sum back to the
    P&L, and distinct orders per region add up to the order count (GV-149 in golden)."""
    total = _get(api, "finance", "summary", currency="INR", **WINDOW)["metrics"]
    body = _get(api, "finance", "regions", currency="INR", **WINDOW)
    keys = {r["key"] for r in body["items"]}
    assert {"IN-KA", "GB-ENG", "US-CA"} <= keys and all(
        r["detail"] != "unknown" for r in body["items"]
    )
    assert next(r for r in body["items"] if r["key"] == "IN-KA")["country"] == "IN"
    assert sum(r["orders"] for r in body["items"]) == total["orders"]
    rest = [{"metrics": body["unallocated"]}] if body["unallocated"] else []
    for key in ("sales", "net_profit"):
        summed = _total_of(body["items"] + rest, key)
        assert abs(summed - amount(total[key])) <= Decimal("0.0001") * (len(body["items"]) + 1)
    assert body["totals"]["net_profit"] == total["net_profit"]


@pytest.mark.req("REQ-016")
def test_order_items_sum_to_the_total_search_and_paging(api):
    total = _get(api, "finance", "summary", currency="INR", **WINDOW)["metrics"]
    first = _get(api, "finance", "order-items", currency="INR", limit=200, **WINDOW)
    rows, offset = list(first["items"]), 200
    while offset < first["total"]:
        rows += _get(
            api, "finance", "order-items", currency="INR", limit=200, offset=offset, **WINDOW
        )["items"]
        offset += 200
    assert len(rows) == first["total"] >= total["orders"]
    rest = [{"metrics": first["unallocated"]}] if first["unallocated"] else []
    summed = _total_of(rows + rest, "net_profit")
    assert abs(summed - amount(total["net_profit"])) <= Decimal("0.0001") * (len(rows) + 1)
    dated = [r["placed_at"] for r in rows if r["placed_at"]]
    instants = [datetime.fromisoformat(d) for d in dated]  # ISO 8601 with the store offset
    assert all(i.tzinfo for i in instants) and instants == sorted(instants, reverse=True)
    one = rows[0]
    found = _get(
        api, "finance", "order-items", currency="INR", q=one["order_ref"].lower(), **WINDOW
    )
    assert [r["order_id"] for r in found["items"]] == [one["order_id"]]
    assert one["skus"] and one["refund_state"] in ("none", "partial", "full")
    by_sales = _get(api, "finance", "order-items", currency="INR", sort="sales", limit=5, **WINDOW)
    sales = [amount(r["metrics"]["sales"]) for r in by_sales["items"]]
    assert sales == sorted(sales, reverse=True)


@pytest.mark.req("REQ-014")
@pytest.mark.req("REQ-118")
def test_trends_months_totals_and_previous_period(api):
    window = {"period": "custom", "from": "2026-09-01", "to": "2026-10-20"}
    total = _get(api, "finance", "summary", currency="INR", **window)["metrics"]
    body = _get(
        api, "finance", "trends", currency="INR", metric="sales", compare="previous", **window
    )
    assert body["months"] == ["2026-09", "2026-10"] and body["forecast_month"] is None
    everything = body["rows"][0]
    assert everything["key"] == "all" and everything["total"] == total["sales"]
    assert sum(amount(v) for v in everything["values"]) == amount(total["sales"])
    assert {r["sku"] for r in body["rows"][1:] if r["sku"]} >= {"SKU-GF-17L", "SKU-GF-22L"}
    assert body["compare"] == {"mode": "previous", "from": "2026-07-13", "to": "2026-08-31"}
    before = _get(
        api,
        "finance",
        "summary",
        currency="INR",
        period="custom",
        **{"from": "2026-07-13", "to": "2026-08-31"},
    )["metrics"]["sales"]
    assert everything["compare"] == before
    assert amount(everything["delta"]) == amount(total["sales"]) - amount(before)
    margin = _get(
        api, "finance", "trends", currency="INR", metric="gp_margin", compare="previous", **window
    )["rows"][0]
    assert margin["delta_pct"] is None  # ratios compare in percentage points only
    bad = api["client"].get(
        "/api/v1/profit/trends",
        params={"metric": "nope"},
        headers={"X-Workspace-Id": str(api["workspace"])},
    )
    assert bad.status_code in (401, 400)


@pytest.mark.req("REQ-013")
def test_pnl_compare_with_previous_period(api):
    body = _get(api, "finance", "pnl", currency="INR", compare="previous", **WINDOW)
    assert body["compare"]["mode"] == "previous"
    prior = _get(
        api,
        "finance",
        "pnl",
        currency="INR",
        period="custom",
        **{"from": body["compare"]["from"], "to": body["compare"]["to"]},
    )
    before = {r["line"]: r["total"] for r in prior["rows"]}
    for r in body["rows"]:
        if r["line"] in before and r["total"] and before[r["line"]]:
            assert r["compare"] == before[r["line"]]
            assert amount(r["delta"]) == amount(r["total"]) - amount(before[r["line"]])
