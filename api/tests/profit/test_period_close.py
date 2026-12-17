# ruff: noqa: E501
"""Period close (WP-07; REQ-174, F-D09; CALC-024, GV-025; spec §4.3, §6.2 /periods).

Synthetic demo ledger (orders 2026-06-22..2026-10-20) against PostgreSQL 16. The API tests run in
file order and share one workspace: close July -> late facts -> guards -> drift -> reopen."""

import os
import random
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from app.ledger.domain.facts import Fee, Order, OrderLine, Refund
from app.ledger.service.demo_seed import seed_demo
from app.ledger.service.writer import StoreRef, WriteResult, ingest
from app.main import create_app
from app.settings import Settings
from app.workspace.domain import periods as rules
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
IST = ZoneInfo("Asia/Kolkata")
JULY = {"period": "custom", "from": "2026-07-01", "to": "2026-07-31", "currency": "INR"}
AUGUST = {"period": "custom", "from": "2026-08-01", "to": "2026-08-31", "currency": "INR"}
FUNCTIONS = {
    "finance": (
        "profit.read",
        "costing.read",
        "costing.write",
        "finance.period.close",
        "finance.period.reopen",
        "alerts.manage",
    ),
    "closer": ("profit.read", "finance.period.close"),
}


def _url():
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
    return url


def _login(client, email):
    challenge = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD, "method": "totp"}
    )
    verified = client.post(
        "/api/v1/auth/mfa/verify",
        json={
            "challenge_id": challenge.json()["challenge_id"],
            "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
        },
    )
    assert verified.status_code == 200, verified.text
    return verified.json()["csrf_token"]


@pytest.fixture(scope="module")
def env():
    url = _url()
    engine = create_engine(make_url(url), hide_parameters=True)
    workspace, role = uuid4(), uuid4()
    users = {name: uuid4() for name in FUNCTIONS}
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH periods',false)"),
            {"id": workspace},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for name, uid in users.items():
            conn.execute(
                text(
                    'INSERT INTO ws."user"(id,email,display_name,password_hash) VALUES (:id,:e,:n,:h)'
                ),
                {
                    "id": uid,
                    "e": f"{name}-{uid}@example.test",
                    "n": f"SYNTH {name}",
                    "h": PASSWORDS.hash(PASSWORD),
                },
            )
            conn.execute(
                text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
                {"u": uid, "s": secrets.encrypt(SECRET)},
            )
            for function in FUNCTIONS[name]:
                conn.execute(
                    text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                            product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"""),
                    {"ws": workspace, "u": uid, "r": role, "f": function},
                )
        seed_demo(conn, workspace, date(2026, 10, 20), days=120)
        store = conn.execute(
            text("""SELECT s.id, s.channel, s.legal_entity_id, c.id AS connector FROM ws.store s
                    JOIN ing.connector c ON c.store_id = s.id
                    WHERE s.workspace_id = :ws AND s.market = 'IN' AND s.channel = 'shopify'"""),
            {"ws": workspace},
        ).one()
        july_line = conn.execute(
            text("""SELECT h.external_order_id, l.external_line_id, l.channel_sku, l.id
                    FROM ledger.order_header h JOIN ledger.order_line l ON l.order_id = h.id
                    WHERE h.store_id = :s AND h.order_ts >= '2026-07-05' AND h.order_ts < '2026-07-25'
                      AND h.status = 'fulfilled' AND cardinality(h.tags) = 0
                      AND NOT EXISTS (SELECT 1 FROM ledger.refund_event r WHERE r.order_id = h.id)
                    ORDER BY h.order_ts LIMIT 1"""),
            {"s": store.id},
        ).one()
        variant = conn.execute(
            text(
                "SELECT id FROM cost.product_variant WHERE workspace_id=:ws AND variant_sku='SKU-GF-17L'"
            ),
            {"ws": workspace},
        ).scalar_one()
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{workspace}", 50001)) as client:
        clients = {}  # one client (one event loop); each user's session cookies swapped in
        for name in FUNCTIONS:
            client.cookies.clear()
            csrf = _login(client, f"{name}-{users[name]}@example.test")
            clients[name] = (
                client,
                {"X-Workspace-Id": str(workspace), "X-CSRF-Token": csrf},
                dict(client.cookies),
            )
        yield {
            "clients": clients,
            "engine": engine,
            "workspace": workspace,
            "users": users,
            "store": StoreRef(
                store.id, workspace, store.channel, store.legal_entity_id, store.connector
            ),
            "july_line": july_line,
            "variant": variant,
            "state": {},
        }
    engine.dispose()


def call(env, method, path, who="finance", **kwargs):
    client, headers, cookies = env["clients"][who]
    client.cookies.clear()
    client.cookies.update(cookies)
    headers = {**headers, **kwargs.pop("headers", {})}
    return client.request(method, f"/api/v1{path}", headers=headers, **kwargs)


def metrics(env, window):
    body = call(env, "GET", "/profit/summary", params={**window, "store": str(env["store"].id)})
    assert body.status_code == 200, body.text
    return body.json()["metrics"]


def amount(money) -> Decimal:
    return Decimal(money["amount"])


def period(env, key):
    rows = call(env, "GET", "/periods").json()["periods"]
    return next(p for p in rows if p["period_key"] == key)


def late_facts(env, suffix: str):
    """A July order first seen now, a refund now on an existing July order and a July fee."""
    line = env["july_line"]
    order = Order(
        f"SYNTH-LATE-{suffix}",
        "fulfilled",
        datetime(2026, 7, 15, 11, tzinfo=IST),
        "INR",
        (OrderLine("L1", line.channel_sku, 1, Decimal("1180.00")),),
        Decimal("1180.00"),
    )
    refund = Refund(
        f"SYNTH-LATE-R-{suffix}",
        line.external_order_id,
        line.external_line_id,
        datetime(2026, 7, 20, 12, tzinfo=IST),
        1,
        Decimal("500.00"),
        "INR",
    )
    fee = Fee(
        f"SYNTH-LATE-F-{suffix}",
        None,
        "Adjustment",
        "ShopifyPaymentsFee",
        datetime(2026, 7, 21, 12, tzinfo=IST),
        Decimal("-25.00"),
        "INR",
    )
    with env["engine"].begin() as conn:
        result = ingest(conn, env["store"], [order, refund, fee])
    assert result.raw_written == 3


@pytest.mark.req("REQ-174")
def test_close_returns_hash_and_validates(env):
    assert call(env, "POST", "/periods", json={"period_key": "2026-13"}).status_code == 400
    july = call(env, "POST", "/periods", json={"period_key": "2026-07"})
    assert july.status_code == 201, july.text
    again = call(env, "POST", "/periods", json={"period_key": "2026-07"}).json()
    assert again["id"] == july.json()["id"]  # idempotent materialization
    starts = datetime.fromisoformat(july.json()["starts_at"])
    assert starts == datetime(2026, 7, 1, tzinfo=IST)  # workspace timezone boundary
    future = call(env, "POST", "/periods", json={"period_key": "2099-01"}).json()
    early = call(env, "POST", f"/periods/{future['id']}/close", json={"revision": 1})
    assert early.status_code == 422 and early.json()["error"]["code"] == "PERIOD_NOT_ENDED"
    env["state"]["july_before"] = metrics(env, JULY)
    env["state"]["august_before"] = metrics(env, AUGUST)
    stale = call(env, "POST", f"/periods/{july.json()['id']}/close", json={"revision": 9})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVISION_CONFLICT"
    closed = call(
        env, "POST", f"/periods/{july.json()['id']}/close", headers={"If-Match": '"rev-1"'}, json={}
    )
    assert closed.status_code == 200, closed.text
    body = closed.json()
    assert body["is_closed"] and len(body["close_hash"]) == 64 and body["revision"] == 2
    twice = call(env, "POST", f"/periods/{body['id']}/close", json={"revision": 2})
    assert twice.status_code == 409 and twice.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    drift = call(env, "GET", f"/periods/{body['id']}/drift").json()
    assert drift["drift"] is False and drift["current_hash"] == body["close_hash"]
    with env["engine"].begin() as conn:
        audit = conn.execute(
            text("""SELECT after FROM platform.audit_log WHERE workspace_id = :ws
                    AND action = 'period.closed'"""),
            {"ws": env["workspace"]},
        ).scalar_one()
    assert audit == {"period_key": "2026-07", "close_hash": body["close_hash"]}


@pytest.mark.req("REQ-174")
def test_late_order_refund_and_fee_post_to_the_open_month_with_lineage(env):
    """GV-025 through the API: the closed month is unchanged; the open month gets the amounts."""
    late_facts(env, "1")
    assert metrics(env, JULY) == env["state"]["july_before"]  # closed_period_delta 0
    august = metrics(env, AUGUST)
    before = env["state"]["august_before"]
    assert amount(august["sales"]) - amount(before["sales"]) == Decimal("680.0000")  # 1180 - 500
    assert august["units"] == before["units"] + 1
    body = call(env, "GET", "/periods").json()
    assert body["late_postings"] == [
        {
            "posted_period_key": "2026-08",
            "original_period_key": "2026-07",
            "lineage": "ORIGINAL:2026-07",
            "orders": 1,
            "refunds": 1,
            "fees": 1,
        }
    ]
    july = period(env, "2026-07")
    assert call(env, "GET", f"/periods/{july['id']}/drift").json()["drift"] is False


@pytest.mark.req("REQ-174")
def test_restatement_of_a_closed_month_order_is_held(env):
    line = env["july_line"]
    with env["engine"].begin() as conn:
        before = conn.execute(
            text("SELECT item_price FROM ledger.order_line WHERE id = :id"), {"id": line.id}
        ).scalar_one()
        restated = Order(
            line.external_order_id,
            "fulfilled",
            datetime(2026, 7, 10, tzinfo=IST),
            "INR",
            (OrderLine(line.external_line_id, line.channel_sku, 1, before + Decimal("99")),),
            before + Decimal("99"),
        )
        result = ingest(conn, env["store"], [restated], result=WriteResult())
        after = conn.execute(
            text("SELECT item_price FROM ledger.order_line WHERE id = :id"), {"id": line.id}
        ).scalar_one()
    assert result.held_closed_period == {line.external_order_id}
    assert after == before
    assert metrics(env, JULY) == env["state"]["july_before"]


@pytest.mark.req("REQ-174")
def test_cost_batch_dated_in_a_closed_month_is_refused(env):
    path = f"/variants/{env['variant']}/cost-batches"
    refused = call(
        env, "POST", path, json={"receipt_date": "2026-07-10", "unit_cost": "1", "currency": "INR"}
    )
    assert refused.status_code == 422, refused.text
    error = refused.json()["error"]
    assert error["code"] == "PERIOD_CLOSED"
    assert error["details"] == {"closed_period": "2026-07", "suggested_period": "2026-08"}
    # earlier than the closed month: it would still reach July's orders
    earlier = call(
        env, "POST", path, json={"receipt_date": "2026-06-25", "unit_cost": "1", "currency": "INR"}
    )
    assert earlier.json()["error"]["code"] == "PERIOD_CLOSED"
    sku = env["july_line"].channel_sku
    checked = call(
        env,
        "POST",
        "/cost-import",
        json={
            "mode": "validate_only",
            "file_name": "synth.csv",
            "content": f"sku,receipt_date,unit_cost,currency\n{sku},2026-07-02,10,INR\n",
        },
    )
    assert [e["code"] for e in checked.json()["errors"]] == ["PERIOD_CLOSED"]
    allowed = call(
        env, "POST", path, json={"receipt_date": "2026-08-03", "unit_cost": "1", "currency": "INR"}
    )
    assert allowed.status_code == 201, allowed.text
    removed = call(
        env,
        "DELETE",
        f"/cost-batches/{allowed.json()['id']}",
        params={"revision": allowed.json()["revision"]},
    )
    assert removed.status_code == 204
    assert metrics(env, JULY) == env["state"]["july_before"]


@pytest.mark.req("REQ-174")
def test_expense_touching_a_closed_month_is_refused(env):
    one_off = {
        "kind": "indirect",
        "name": "SYNTH late rent",
        "amount": "1500",
        "currency": "INR",
        "frequency": "one_time",
        "starts_on": "2026-07-10",
    }
    refused = call(env, "POST", "/expenses", json=one_off)
    assert (
        refused.status_code == 422
        and refused.json()["error"]["details"]["closed_period"] == "2026-07"
    )
    monthly = {**one_off, "frequency": "monthly", "starts_on": "2026-06-01"}
    assert call(env, "POST", "/expenses", json=monthly).json()["error"]["code"] == "PERIOD_CLOSED"
    created = call(env, "POST", "/expenses", json={**monthly, "starts_on": "2026-08-01"})
    assert created.status_code == 201, created.text
    backdate = call(
        env,
        "PATCH",
        f"/expenses/{created.json()['id']}",
        json={"revision": created.json()["revision"], "starts_on": "2026-07-01"},
    )
    assert backdate.status_code == 422
    ended = call(
        env,
        "PATCH",
        f"/expenses/{created.json()['id']}",
        json={"revision": created.json()["revision"], "ends_on": "2026-09-30"},
    )
    assert ended.status_code == 200, ended.text
    assert (
        call(
            env,
            "DELETE",
            f"/expenses/{created.json()['id']}",
            params={"revision": ended.json()["revision"]},
        ).status_code
        == 204
    )
    assert metrics(env, JULY) == env["state"]["july_before"]


@pytest.mark.req("REQ-174")
def test_drift_is_detected_when_closed_totals_change_underneath(env):
    july = period(env, "2026-07")
    line = env["july_line"]
    with env["engine"].begin() as conn:  # a change that bypasses every guard
        conn.execute(
            text("UPDATE ledger.order_line SET item_price = item_price + 7 WHERE id = :id"),
            {"id": line.id},
        )
    drift = call(env, "GET", f"/periods/{july['id']}/drift").json()
    assert drift["drift"] is True and drift["code"] == "CLOSED_PERIOD_DRIFT"
    run = call(env, "POST", "/alerts/run", params={"currency": "INR"})
    assert run.status_code == 200, run.text
    alerts = call(env, "GET", "/alerts").json()
    assert any(a["rule_type"] == "CLOSED_PERIOD_DRIFT" for a in alerts["items"])
    with env["engine"].begin() as conn:
        conn.execute(
            text("UPDATE ledger.order_line SET item_price = item_price - 7 WHERE id = :id"),
            {"id": line.id},
        )
    assert call(env, "GET", f"/periods/{july['id']}/drift").json()["drift"] is False


@pytest.mark.req("REQ-174")
def test_reopen_needs_permission_latest_month_and_is_audited(env):
    july = period(env, "2026-07")
    denied = call(
        env,
        "POST",
        f"/periods/{july['id']}/reopen",
        who="closer",
        json={"revision": july["revision"]},
    )
    assert denied.status_code == 404  # no finance.period.reopen: out of scope (errors.md)
    august = call(env, "POST", "/periods", json={"period_key": "2026-08"}).json()
    closed = call(env, "POST", f"/periods/{august['id']}/close", who="closer", json={"revision": 1})
    assert closed.status_code == 200, closed.text
    blocked = call(
        env, "POST", f"/periods/{july['id']}/reopen", json={"revision": july["revision"]}
    )
    assert blocked.status_code == 422 and blocked.json()["error"]["details"] == {
        "later_period": "2026-08"
    }
    assert (
        call(env, "POST", f"/periods/{august['id']}/reopen", json={"revision": 2}).status_code
        == 200
    )
    reopened = call(
        env, "POST", f"/periods/{july['id']}/reopen", json={"revision": july["revision"]}
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["is_closed"] is False and reopened.json()["close_hash"] is None
    with env["engine"].begin() as conn:
        before = conn.execute(
            text("""SELECT before FROM platform.audit_log WHERE workspace_id = :ws
                    AND action = 'period.reopened' AND entity_id = :id"""),
            {"ws": env["workspace"], "id": july["id"]},
        ).scalar_one()
    assert before["close_hash"] == july["close_hash"] and before["period_key"] == "2026-07"
    # open again: the late postings return to their own month
    assert call(env, "GET", "/periods").json()["late_postings"] == []
    after = metrics(env, JULY)
    assert amount(after["sales"]) - amount(env["state"]["july_before"]["sales"]) == Decimal(
        "680.0000"
    )
    assert metrics(env, AUGUST) == env["state"]["august_before"]


# --- CALC-024 posting rule: Python domain and the SQL function agree -----------------------------
def _scenario(seed: int):
    rng = random.Random(seed)
    keys = [f"2026-{m:02d}" for m in range(1, 13)]
    base = datetime(2026, 2, 1, tzinfo=UTC)
    closed = {
        k: base + timedelta(days=rng.randint(0, 400)) for k in rng.sample(keys, rng.randint(0, 9))
    }
    original = rng.choice(keys)
    recorded = base + timedelta(days=rng.randint(0, 420), hours=rng.randint(0, 23))
    return closed, original, recorded


@pytest.mark.req("REQ-174")
@pytest.mark.parametrize("seed", range(40))
def test_invariant_period_close_immutability(seed):
    """A fact never posts into a month that was closed when it was recorded, so a closed month's
    totals cannot change; it posts to its own month or the earliest later open one (GV-025).
    Hypothesis is not installed: seeded random scenarios instead."""
    closed, original, recorded = _scenario(seed)
    posted, lineage = rules.posting(original, closed, recorded)
    assert not (posted in closed and closed[posted] < recorded)
    if lineage is None:
        assert posted == original
    else:
        assert lineage == f"ORIGINAL:{original}" and posted > original
        key = rules.next_key(original)
        while key != posted:  # every month skipped was closed at record time
            assert key in closed and closed[key] < recorded
            key = rules.next_key(key)


@pytest.mark.req("REQ-174")
def test_sql_posted_day_mirrors_the_domain_rule():
    engine = create_engine(make_url(_url()), hide_parameters=True)
    try:
        with engine.begin() as conn:
            for seed in range(40):
                closed, original, recorded = _scenario(seed)
                ws = uuid4()
                conn.execute(
                    text("INSERT INTO ws.workspace(id,name) VALUES (:id,'SYNTH posting')"),
                    {"id": ws},
                )
                for key, at in closed.items():
                    starts, ends = rules.bounds(key, "UTC")
                    conn.execute(
                        text("""INSERT INTO ws.period(workspace_id,grain,period_key,starts_at,ends_at,
                                is_closed,closed_at,close_hash) VALUES (:ws,'month',:k,:s,:e,true,:at,'x')"""),
                        {"ws": ws, "k": key, "s": starts, "e": ends, "at": at},
                    )
                day = rules.first_day(original) + timedelta(days=seed % 28)
                got = conn.execute(
                    text("SELECT ws.posted_day(:ws, :d, :r)"), {"ws": ws, "d": day, "r": recorded}
                ).scalar_one()
                posted, lineage = rules.posting(original, closed, recorded)
                assert rules.month_key(got) == posted, (seed, closed, original, recorded)
                assert got == (day if lineage is None else rules.first_day(posted))
    finally:
        engine.dispose()


def test_month_helpers():
    assert rules.next_key("2026-12") == "2027-01" and rules.last_day("2026-02") == date(2026, 2, 28)
    assert rules.bounds("2026-07", "Asia/Kolkata")[1] == datetime(2026, 8, 1, tzinfo=IST)
    assert (
        rules.ended(
            "2026-07",
            ["Asia/Kolkata", "America/New_York"],
            datetime.combine(date(2026, 8, 1), time(2), UTC),
        )
        is False
    )  # NY still 31 Jul
    assert rules.ended(
        "2026-07", ["Asia/Kolkata"], datetime.combine(date(2026, 8, 1), time(2), UTC)
    )
