"""Customer economics (WP-14; F-F01/F-F02/F-F05/F-F06; REQ-052, REQ-053, REQ-100, REQ-101,
REQ-171, REQ-172; CALC-033..036, CALC-084, CALC-106) against independent ledger counts."""

import os
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ledger.service.demo_seed import seed_demo
from app.main import create_app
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
WINDOW = {"period": "custom", "from": "2026-08-01", "to": "2026-10-15", "currency": "INR"}
pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def env():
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
    workspace, user, role = uuid4(), uuid4(), uuid4()
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH customers',false)"
            ),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"cust-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
        )
        conn.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for function in ("costing.read", "costing.write", "profit.read"):
            conn.execute(
                text(
                    "INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,"
                    "product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"
                ),
                {"ws": workspace, "u": user, "r": role, "f": function},
            )
        seed_demo(conn, workspace, date(2026, 10, 20), days=120)
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{workspace}", 50000)) as client:
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": f"cust-{user}@example.test", "password": PASSWORD, "method": "totp"},
        )
        verified = client.post(
            "/api/v1/auth/mfa/verify",
            json={
                "challenge_id": challenge.json()["challenge_id"],
                "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
            },
        )
        assert verified.status_code == 200, verified.text
        headers = {"X-Workspace-Id": str(workspace), "X-CSRF-Token": verified.json()["csrf_token"]}
        yield {"client": client, "headers": headers, "workspace": workspace, "engine": engine}
    engine.dispose()


def call(env, method, path, **kwargs):
    return env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kwargs)


def summary(env, **params):
    body = call(env, "GET", "/profit/summary", params={**WINDOW, **params}).json()
    return body["metrics"], body["stores"]


def amount(money) -> Decimal:
    return Decimal(money["amount"]) if money else Decimal(0)


def create(env, path, **body):
    response = call(env, "POST", path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def remove(env, path, row):
    response = call(env, "DELETE", f"{path}/{row['id']}", params={"revision": row["revision"]})
    assert response.status_code == 204, response.text


def pnl_body(env, **params):
    return call(env, "GET", "/profit/pnl", params={**WINDOW, **params}).json()


def line(body, name):
    return next((r["total"] for r in body["rows"] if r["line"] == name), "absent")


def store(env, market):
    return next(s for s in summary(env)[1] if s["market"] == market)


def sql(env, query, **params):
    with env["engine"].connect() as conn:
        return conn.execute(text(query), {"ws": env["workspace"], **params}).scalar_one()


LOCAL = "(h.order_ts AT TIME ZONE s.timezone)::date"
ORDERS = (
    "FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id WHERE h.workspace_id = :ws"
)


@pytest.mark.req("REQ-100")
def test_ltv_window_set_matches_the_ledger(env):
    body = call(env, "GET", "/customers/ltv", params=WINDOW).json()
    k = body["kpis"]
    inside = f"{ORDERS} AND {LOCAL} BETWEEN '2026-08-01' AND '2026-10-15'"
    customers = sql(env, f"SELECT count(DISTINCT (s.market, h.customer_id)) {inside}")
    assert k["customers"] == customers == body["buyer_total"]
    first = sql(
        env,
        f"""SELECT count(*) FROM (SELECT s.market, h.customer_id, min({LOCAL}) AS f {ORDERS}
            GROUP BY 1, 2) x WHERE f BETWEEN '2026-08-01' AND '2026-10-15'""",
    )
    assert k["new_customers"] == first
    repeaters = sql(
        env,
        f"""SELECT count(*) FROM (SELECT 1 {inside} GROUP BY s.market, h.customer_id
            HAVING count(*) >= 2) x""",
    )
    assert Decimal(k["repurchase_rate"]) == (Decimal(repeaters) / customers).quantize(
        Decimal("0.0001")
    )
    # LTV books each order on its order date (refunds follow their order); the Order items
    # view of the same window gives the same per-order net sales by a different book range.
    net_sales, offset = Decimal(0), 0
    while True:
        page = call(
            env, "GET", "/profit/order-items", params={**WINDOW, "limit": 200, "offset": offset}
        ).json()
        net_sales += sum(
            amount(o["metrics"]["net_sales"])
            for o in page["items"]
            if o["placed_at"] and "2026-08-01" <= o["placed_at"][:10] <= "2026-10-15"
        )
        offset += 200
        if offset >= page["total"]:
            break
    assert (
        abs(amount(k["sales_per_customer"]) * customers - net_sales)
        <= Decimal("0.0001") * customers
    )
    assert k["profit_per_customer"] is None  # candle COGS starts mid-September: unknown, not 0
    costed = {**WINDOW, "from": "2026-10-01"}
    october = call(env, "GET", "/customers/ltv", params=costed).json()["kpis"]
    assert october["profit_per_customer"] is not None
    assert Decimal(k["avg_days_between_orders"]) > 0
    top = body["buyers"][0]
    assert top["buyer"].startswith("BUY-") and "@" not in str(body)  # pseudonyms only
    assert top["label"] in ("REPEAT_ORDERS", "SINGLE_ORDER")
    assert body["product_windows"] == ["3", "6", "12", "24"]
    assert {p["sku"] for p in body["products"]} >= {"SKU-GF-17L", "SKU-CARBON-4"}
    assert body["products"][0]["windows"]["24"]["incomplete_history"] is True
    long = call(env, "GET", "/customers/ltv", params={**WINDOW, "window": "48"}).json()
    assert long["history_incomplete"] is True  # REQ-171: window reaches before the history


@pytest.mark.req("REQ-053")
@pytest.mark.req("REQ-171")
def test_cohorts_cover_every_buyer_and_stay_immature(env):
    body = call(env, "GET", "/customers/cohorts", params={"currency": "INR"}).json()
    rows = body["cohorts"]
    buyers = sql(env, f"SELECT count(DISTINCT (s.market, h.customer_id)) {ORDERS}")
    assert sum(r["new_buyers"] for r in rows) == buyers
    mature = [r for r in rows if r["cells"][0] != "IMMATURE"]
    assert mature and all(r["cells"][0] == "1.0000" for r in mature)  # month 0 retention
    assert all(r["cells"][-1] == "IMMATURE" for r in rows)  # 24 months ahead not elapsed
    october = next(r for r in rows if r["cohort"] == "2026-10")
    ads = summary(env, **{"from": "2026-10-01", "to": "2026-10-31"})[0]["ad_cost"]
    assert october["acquisition_spend"] == ads  # all advertising, no attribution
    assert abs(amount(october["cac"]) * october["new_buyers"] - amount(ads)) <= Decimal("0.01")
    sales = call(env, "GET", "/customers/cohorts", params={"currency": "INR", "metric": "sales"})
    cells = [c for c in sales.json()["cohorts"][0]["cells"] if c != "IMMATURE"]
    assert all(isinstance(c, dict) for c in cells)
    assert [amount(c) for c in cells] == sorted(amount(c) for c in cells)  # cumulative


@pytest.mark.req("REQ-055")
@pytest.mark.req("REQ-172")
def test_repeat_report_never_calls_repeats_subscriptions(env):
    body = call(env, "GET", "/customers/repeat", params=WINDOW).json()
    assert body["subscriptions"] == {"source": None, "label": "REPEAT_ORDERS"}
    inside = f"{ORDERS} AND {LOCAL} BETWEEN '2026-08-01' AND '2026-10-15'"
    repeaters = sql(
        env,
        f"""SELECT count(*) FROM (SELECT 1 {inside} GROUP BY s.market, h.customer_id
            HAVING count(*) >= 2) x""",
    )
    assert sum(b["repeat_buyers"] for b in body["brands"]) == repeaters
    for b in body["brands"]:
        assert amount(b["repeat_sales"]) <= amount(b["sales"])


@pytest.mark.req("REQ-101")
def test_replenishment_cycle_due_list_and_settings(env):
    carbon = next(
        p for p in call(env, "GET", "/products").json()["items"] if p["sku"] == "SKU-CARBON-4"
    )
    assert call(env, "GET", "/customers/replenishment").json()["products"] == []
    missing = call(
        env,
        "POST",
        "/customers/replenishment-cycles",
        json={"variant_id": str(uuid4()), "cycle_days": 30},
    )
    assert missing.status_code == 404
    cycle = call(
        env,
        "POST",
        "/customers/replenishment-cycles",
        json={"variant_id": carbon["variant_id"], "cycle_days": 30, "grace_days": 7},
    )
    assert cycle.status_code == 201, cycle.text
    again = call(
        env,
        "POST",
        "/customers/replenishment-cycles",
        json={"variant_id": carbon["variant_id"], "cycle_days": 40},
    )
    assert again.status_code == 409
    body = call(env, "GET", "/customers/replenishment", params={"currency": "INR"}).json()
    [product] = body["products"]
    assert product["sku"] == "SKU-CARBON-4" and product["buyers_due"] > 0
    assert Decimal(product["repurchase_rate"]) == (
        Decimal(product["repurchased"]) / product["buyers_due"]
    ).quantize(Decimal("0.0001"))
    buyers = sql(
        env,
        f"""SELECT count(DISTINCT (s.market, h.customer_id)) {ORDERS}
            AND EXISTS (SELECT 1 FROM ledger.order_line l WHERE l.order_id = h.id
                        AND l.variant_id = :v)""",
        v=carbon["variant_id"],
    )
    assert len(body["due"]) == buyers  # every buyer's last purchase + 30 is already due
    today = date.fromisoformat(body["as_of"])
    for d in body["due"]:
        assert date.fromisoformat(d["due_date"]) == date.fromisoformat(
            d["last_purchase"]
        ) + timedelta(days=30)
        assert d["status"] == ("overdue" if date.fromisoformat(d["due_date"]) < today else "due")
    row = cycle.json()
    patched = call(
        env,
        "PATCH",
        f"/customers/replenishment-cycles/{row['id']}",
        json={"revision": row["revision"], "cycle_days": 60},
    )
    assert patched.status_code == 200 and patched.json()["cycle_days"] == 60
    stale = call(
        env,
        "PATCH",
        f"/customers/replenishment-cycles/{row['id']}",
        json={"revision": row["revision"], "cycle_days": 90},
    )
    assert stale.status_code == 409
    gone = call(
        env,
        "DELETE",
        f"/customers/replenishment-cycles/{row['id']}",
        params={"revision": patched.json()["revision"]},
    )
    assert gone.status_code == 204


@pytest.mark.req("REQ-054")
def test_brand_repeat_rate_is_brand_scoped():
    """CALC-083 (GV-123, audit 2026-12-22): a buyer's second order of another brand is not a
    repeat; the service's repeat report uses the same function."""
    from app.customers.domain import ltv

    orders = [("b1", "RAMA"), ("b1", "RAMA"), ("b2", "RAMA"), ("b3", "PHOENIX"), ("b3", "RAMA")]
    assert ltv.brand_repeat_rate(orders) == Decimal(1) / Decimal(3)
    assert ltv.brand_repeat_rate([]) is None
