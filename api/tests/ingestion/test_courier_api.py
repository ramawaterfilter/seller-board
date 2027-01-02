"""CON-32 courier / 3PL actual charges replacing estimates (WP-35; F-D16, REQ-092, REQ-183;
CALC-105 GV-117, CALC-104 GV-118; spec §3.8)."""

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
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH courier',false)"),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"courier-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
        )
        conn.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for function in ("costing.read", "costing.write", "profit.read", "logistics.write"):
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
        courier_actuals=True,
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{workspace}", 50000)) as client:
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": f"courier-{user}@example.test", "password": PASSWORD, "method": "totp"},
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
        yield {
            "client": client,
            "headers": headers,
            "workspace": workspace,
            "engine": engine,
            "app": app,
        }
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


HEADER = (
    "awb,order_ref,invoice_no,invoice_date,forward_charge,return_charge,rto_charge,"
    "other_charge,shipment_status,invoice_total,consignee_name,consignee_phone\n"
)


def orders(env, n=3):
    """Untagged India orders in the window: (id, external ref, units), oldest first."""
    with env["engine"].connect() as conn:
        return conn.execute(
            text(
                "SELECT h.id, h.external_order_id, sum(l.qty_ordered) FROM ledger.order_header h "
                "JOIN ledger.order_line l ON l.order_id = h.id "
                "JOIN ws.store s ON s.id = h.store_id "
                "WHERE h.workspace_id = :ws AND s.market = 'IN' AND h.tags = '{}' "
                "AND NOT EXISTS (SELECT 1 FROM ledger.refund_event r WHERE r.order_id = h.id) "
                "AND (h.order_ts AT TIME ZONE s.timezone)::date "
                "BETWEEN '2026-09-05' AND '2026-10-10' "
                "GROUP BY h.id, h.external_order_id, h.order_ts ORDER BY h.order_ts LIMIT :n"
            ),
            {"ws": env["workspace"], "n": n},
        ).all()


def upload(env, store_id, lines, name, provider="courier_b"):
    return call(
        env,
        "POST",
        "/courier/imports",
        json={
            "store_id": store_id,
            "provider_code": provider,
            "file_name": name,
            "content": HEADER + "".join(lines),
        },
    )


@pytest.mark.req("REQ-183")
def test_actual_replaces_estimate_and_rto_and_unmatched(env):
    india = store(env, "IN")
    (o1, ref1, u1), (o2, ref2, u2), (o3, ref3, _) = orders(env)
    ship = create(
        env,
        "/fulfilment-profiles",
        kind="shipping",
        name="SYNTH courier est.",
        currency="INR",
        cost_per_unit="80",
        starts_on="2026-01-01",
        store_id=india["id"],
    )
    ret = create(
        env,
        "/return-cost-profiles",
        name="SYNTH no-cost returns",
        currency="INR",
        starts_on="2026-01-01",
        store_id=india["id"],
    )
    before = pnl_body(env, store=india["id"])
    first = upload(
        env,
        india["id"],
        [
            f"synth-awb-001,#{ref1},SYNTH-INV-1,2026-10-12,112,0,0,0,delivered,,"
            "SYNTH Person,0000\n",
            f"SYNTHAWB003,{ref3},SYNTH-INV-1,2026-10-12,70,0,70,0,rto,,SYNTH Person,0000\n",
            "SYNTHAWB404,NOPE-1,SYNTH-INV-1,2026-10-12,50,0,0,0,delivered,,SYNTH Person,0000\n",
        ],
        "synth-week-41.csv",
    )
    assert first.status_code == 201, first.text
    body = first.json()
    assert body["by_status"] == {"matched": 2, "unmatched": 1}
    assert body["dropped_columns"] == ["consignee_name", "consignee_phone"]
    assert body["invoices"][0]["footing_status"] == "no_header_total"
    after = pnl_body(env, store=india["id"])
    ship_delta = amount(line(after, "shipping_costs")) - amount(line(before, "shipping_costs"))
    # GV-117: o1 112 actual replaces 80 x units; o3 (RTO) forward 70 replaces its estimate;
    # the unmatched 50 stays in totals on the invoice day.
    o3_units = next(u for i, _, u in orders(env, 50) if i == o3)
    expected = -(Decimal(112) - 80 * u1) - (Decimal(70) - 80 * o3_units) - Decimal(50)
    assert ship_delta == expected
    assert after["metrics"]["orders"] == before["metrics"]["orders"] - 1  # GV-118 sale out
    assert amount(line(after, "return_costs")) == Decimal("-70")  # RTO charge, actual
    assert "COURIER_UNMATCHED" in after["metrics"]["flags"]
    assert line(after, "net_profit") == line(
        pnl_body(env, store=india["id"], basis="cm"), "net_profit"
    )

    # An AWB-only re-bill finds o1 through the AWB learned from the first file.
    rebill = upload(
        env,
        india["id"],
        ["SYNTH-AWB-001,,SYNTH-INV-2,2026-10-13,0,0,0,10,unknown,10,,\n"],
        "synth-rebill.csv",
    )
    assert rebill.json()["by_status"] == {"matched": 1}
    assert rebill.json()["invoices"][0]["footing_status"] == "balanced"
    rebilled = pnl_body(env, store=india["id"])
    assert amount(line(rebilled, "shipping_costs")) == amount(line(after, "shipping_costs")) - 10

    # Manual match of the unknown reference to o2: its 50 replaces o2's estimate.
    queue = call(env, "GET", "/courier/charges", params={"match_status": "open"}).json()
    [open_row] = queue["items"]
    assert open_row["order_ref"] == "NOPE-1" and open_row["forward_charge"]["amount"] == "50.0000"
    wrong = call(
        env,
        "PATCH",
        f"/courier/charges/{open_row['id']}",
        json={"revision": open_row["revision"], "action": "match", "order_ref": "NOPE-1"},
    )
    assert wrong.status_code == 400
    matched = call(
        env,
        "PATCH",
        f"/courier/charges/{open_row['id']}",
        json={"revision": open_row["revision"], "action": "match", "order_ref": ref2},
    )
    assert matched.status_code == 200 and matched.json()["match_status"] == "manual"
    final = pnl_body(env, store=india["id"])
    assert (
        amount(line(final, "shipping_costs")) == amount(line(rebilled, "shipping_costs")) + 80 * u2
    )
    assert "COURIER_UNMATCHED" not in final["metrics"]["flags"]
    stale = call(
        env,
        "PATCH",
        f"/courier/charges/{open_row['id']}",
        json={"revision": open_row["revision"], "action": "ignore"},
    )
    assert stale.status_code == 409
    remove(env, "/fulfilment-profiles", ship)
    remove(env, "/return-cost-profiles", ret)


@pytest.mark.req("REQ-092")
def test_unbalanced_invoice_is_held_duplicates_and_pii(env):
    india = store(env, "IN")
    before = pnl_body(env, store=india["id"])
    _, ref, _ = orders(env, 6)[5]
    lines = [f"SYNTHAWB900,{ref},SYNTH-INV-9,2026-10-14,40,0,0,0,delivered,99,SYNTH Person,0000\n"]
    held = upload(env, india["id"], lines, "synth-unbalanced.csv")
    assert held.status_code == 201 and held.json()["invoices"][0]["footing_status"] == "unbalanced"
    after = pnl_body(env, store=india["id"])
    assert line(after, "shipping_costs") == line(before, "shipping_costs")  # rows held
    assert "COURIER_INVOICE_UNBALANCED" in after["metrics"]["flags"]
    listing = call(env, "GET", "/courier/charges").json()
    assert any(h["invoice_no"] == "SYNTH-INV-9" for h in listing["held_invoices"])
    again = upload(env, india["id"], lines, "synth-unbalanced-copy.csv")
    assert again.status_code == 409 and again.json()["error"]["code"] == "FILE_ALREADY_IMPORTED"
    bad = upload(env, india["id"], ["X1,,SYNTH-INV-8,2026-14-01,1,0,0,0,delivered,,,\n"], "bad.csv")
    assert bad.status_code == 400 and "Line 2" in bad.json()["error"]["message"]
    with env["engine"].connect() as conn:
        stored = (
            conn.execute(
                text("SELECT rows::text FROM ing.courier_file WHERE workspace_id = :ws"),
                {"ws": env["workspace"]},
            )
            .scalars()
            .all()
        )
    assert stored and not any("SYNTH Person" in s or "consignee" in s for s in stored)


def test_feature_flag_off_hides_the_routes(env):
    env["app"].state.settings.courier_actuals = False
    try:
        assert call(env, "GET", "/courier/charges").status_code == 404
        assert call(env, "GET", "/courier/status").json() == {"enabled": False}
    finally:
        env["app"].state.settings.courier_actuals = True
    assert call(env, "GET", "/courier/status").json() == {"enabled": True}


def test_actuals_without_profiles_are_partial_not_unknown(env):
    """No profile exists (the first test removed them): matched charges still count as
    actuals, orders without a charge are not modelled and the P&L says so with
    COURIER_PARTIAL instead of marking shipping or returns unknown."""
    india = store(env, "IN")
    body = pnl_body(env, store=india["id"])
    # From the first test: o1 112 + 10 re-bill, o2 50 by hand, o3 RTO 70 forward + 70 RTO.
    assert amount(line(body, "shipping_costs")) == Decimal("-242")
    assert amount(line(body, "return_costs")) == Decimal("-70")
    assert "COURIER_PARTIAL" in body["metrics"]["flags"]
    assert not {"SHIPPING_COST_MISSING", "RETURN_COST_MISSING"} & set(body["metrics"]["flags"])


@pytest.mark.req("REQ-183")
def test_courier_reference_matches_the_shopify_order_name(env):
    """Couriers print the order name (#1001), not the Shopify gid: a charge matches either
    (CON-05 Order.name stored as ledger.order_header.order_name)."""
    india = store(env, "IN")
    order_id = orders(env, n=6)[-1][0]
    with env["engine"].begin() as conn:
        conn.execute(
            text("""UPDATE ledger.order_header SET external_order_id = 'gid://shopify/Order/7001',
                      order_name = '#7001' WHERE id = :id"""),
            {"id": order_id},
        )
    r = upload(
        env,
        india["id"],
        ["AWB-NAME-1,#7001,SYNTH-INV-NAME,2026-10-12,40,0,0,0,delivered,40,,\n"],
        "by-name.csv",
    )
    assert r.status_code == 201, r.text
    with env["engine"].connect() as conn:
        matched = conn.execute(
            text("""SELECT matched_order_id FROM ing.courier_charge
                    WHERE workspace_id = :ws AND awb = 'AWBNAME1'"""),
            {"ws": env["workspace"]},
        ).scalar_one()
    assert matched == order_id


@pytest.mark.req("REQ-183")
def test_courier_actuals_read_only_the_orders_a_book_can_touch(env):
    """CALC-105 window (audit 2026-12-18): a book reads the courier actuals of orders posted in
    its period, plus orders with a return posted there (so a return's estimate is never added
    next to an actual return charge booked on the older order's day); nothing else."""
    from datetime import timedelta

    from app.profit.repo import courier

    india = store(env, "IN")
    with env["engine"].connect() as conn:
        order_id, ref, order_day, return_day = conn.execute(
            text("""SELECT h.id, h.external_order_id, (h.order_ts AT TIME ZONE s.timezone)::date,
                           min((r.posted_ts AT TIME ZONE s.timezone)::date)
                    FROM ledger.order_header h JOIN ws.store s ON s.id = h.store_id
                    JOIN ledger.refund_event r ON r.order_id = h.id
                    WHERE h.workspace_id = :ws AND s.market = 'IN' AND h.tags = '{}'
                    GROUP BY h.id, h.external_order_id, h.order_ts, s.timezone
                    HAVING min((r.posted_ts AT TIME ZONE s.timezone)::date)
                           > (h.order_ts AT TIME ZONE s.timezone)::date
                    ORDER BY h.order_ts LIMIT 1"""),
            {"ws": env["workspace"]},
        ).one()
    r = upload(
        env,
        india["id"],
        [f"SYNTHAWB777,{ref},SYNTH-INV-777,2026-10-14,0,30,0,0,delivered,30,,\n"],
        "synth-window.csv",
    )
    assert r.status_code == 201 and r.json()["by_status"] == {"matched": 1}, r.text

    def actual_orders(start, end):
        with env["engine"].begin() as conn:
            conn.execute(
                text("SELECT set_config('app.workspace_id', :ws, true)"),
                {"ws": str(env["workspace"])},
            )
            rows = courier.courier_actuals(conn, env["workspace"], [india["id"]], start, end)
            present = courier.courier_actuals(
                conn, env["workspace"], [india["id"]], start, end, presence=True
            )
        return {row["order_id"] for row in rows}, present[0]

    assert order_id in actual_orders(order_day, order_day)[0]  # posted in the period
    assert order_id in actual_orders(return_day, return_day)[0]  # its return is in the period
    far = return_day + timedelta(days=400)
    outside, present = actual_orders(far, far)
    assert order_id not in outside  # neither: not read
    assert present["returns"] is not None  # history still says return actuals exist (since)
