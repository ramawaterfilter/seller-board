# ruff: noqa: E501
"""SCR-130 data freshness & completeness bar (WP-34, F-B14, REQ-081) against PostgreSQL 16.
Seeded synthetic workspace plus injected issues on 2026-11-25 (after the seed ends)."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ledger.domain.facts import Order, OrderLine
from app.ledger.service.demo_seed import seed_demo
from app.ledger.service.writer import StoreRef, ingest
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
DAY = "period=custom&from=2026-11-25&to=2026-11-25"
SEPT = "period=custom&from=2026-09-01&to=2026-09-30"


def _user(c, secrets, email, ws, role, fn):
    uid = uuid4()
    c.execute(
        text(
            "INSERT INTO ws.\"user\"(id,email,display_name,password_hash) VALUES (:id,:e,'SYNTH',:h)"
        ),
        {"id": uid, "e": email, "h": PASSWORDS.hash(PASSWORD)},
    )
    c.execute(
        text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
        {"u": uid, "s": secrets.encrypt(SECRET)},
    )
    c.execute(
        text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,product_scope,market_scope)
                VALUES (:ws,:u,:r,:f,'*','*')"""),
        {"ws": ws, "u": uid, "r": role, "f": fn},
    )


def _login(client, email):
    challenge = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD, "method": "totp"}
    )
    assert challenge.status_code == 200, challenge.text
    verified = client.post(
        "/api/v1/auth/mfa/verify",
        json={
            "challenge_id": challenge.json()["challenge_id"],
            "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
        },
    )
    assert verified.status_code == 200, verified.text
    return verified.json()["csrf_token"], client.cookies.get("rci_session")


def _inject(c, ws, store):
    """One unclassified fee, one unmatched courier charge, one unmapped Shopify location and a
    connector last synced 30 h ago, all on the IN Shopify store."""
    p = {"ws": ws, "s": store}
    c.execute(
        text("""INSERT INTO cost.fulfilment_profile(workspace_id,kind,name,currency,cost_per_unit,starts_on)
                VALUES (:ws,'shipping','SYNTH flat','INR',50,'2026-01-01')"""),
        p,
    )
    c.execute(
        text("""INSERT INTO cost.payment_fee_rule(workspace_id,store_id,name,gateway_pct,currency,starts_on)
                VALUES (:ws,:s,'SYNTH gateway',0.02,'INR','2026-01-01')"""),
        p,
    )
    c.execute(
        text("""INSERT INTO ledger.fee_event(workspace_id,store_id,event_group,fee_code,posted_ts,amount,currency,raw_json,raw_payload_id,revision_id)
                VALUES (:ws,:s,'Adjustment','SYNTH_UNKNOWN','2026-11-25T12:00:00+05:30',-12.34,'INR','{}',:raw,1)"""),
        p | {"raw": uuid4()},
    )
    file_id, invoice_id = uuid4(), uuid4()
    c.execute(
        text("""INSERT INTO ing.courier_file(id,workspace_id,store_id,provider_code,file_name,file_sha256,rows)
                VALUES (:f,:ws,:s,'synth_courier','synth.csv',:sha,'[]')"""),
        p | {"f": file_id, "sha": uuid4().hex},
    )
    c.execute(
        text("""INSERT INTO ing.courier_invoice(id,workspace_id,store_id,provider_code,invoice_no,invoice_date,currency,file_id)
                VALUES (:i,:ws,:s,'synth_courier','SYNTH-INV-1','2026-11-25','INR',:f)"""),
        p | {"i": invoice_id, "f": file_id},
    )
    c.execute(
        text("""INSERT INTO ing.courier_charge(workspace_id,store_id,courier_invoice_id,file_id,provider_code,invoice_no,invoice_date,awb,forward_charge,currency,line_hash)
                VALUES (:ws,:s,:i,:f,'synth_courier','SYNTH-INV-1','2026-11-25','SYNTHAWB1',80,'INR','synth-line-1')"""),
        p | {"i": invoice_id, "f": file_id},
    )
    connector = c.execute(
        text("SELECT id FROM ing.connector WHERE workspace_id=:ws AND store_id=:s"), p
    ).scalar_one()
    entity = c.execute(text("SELECT legal_entity_id FROM ws.store WHERE id=:s"), p).scalar_one()
    # An order on 2026-11-26 without an actual gateway fee: the payment-fee rule estimates it.
    line = OrderLine("SYNTH-DQ-1-L1", "SKU-GF-17L", 1, Decimal("1000.00"), Decimal("152.54"))
    order = Order(
        "SYNTH-DQ-1",
        "fulfilled",
        datetime(2026, 11, 26, 6, 30, tzinfo=UTC),
        "INR",
        (line,),
        Decimal("1000.00"),
    )
    ingest(c, StoreRef(store, ws, "shopify", entity, connector), [order], cause="backfill")
    c.execute(
        text("""INSERT INTO ing.raw_payload(workspace_id,connector_id,object_type,external_id,idempotency_key,content_hash,body)
                VALUES (:ws,:c,'inventory_level','SYNTH-LEVEL-1','synth-level-1','synth-hash-1',
                        '{"location": {"name": "SYNTH Backroom"}}')"""),
        p | {"c": connector},
    )
    c.execute(
        text(
            "UPDATE ing.connector SET last_success_at = now() - interval '30 hours' WHERE id = :c"
        ),
        {"c": connector},
    )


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
    ws, role = uuid4(), uuid4()
    secrets = AuthSecrets(Fernet.generate_key())
    finance, outsider = (f"{n}-{ws}@example.test" for n in ("dq-finance", "dq-outsider"))
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name) VALUES (:id,'SYNTH data quality')"),
            {"id": ws},
        )
        c.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": ws},
        )
        _user(c, secrets, finance, ws, role, "profit.read")
        _user(c, secrets, outsider, ws, role, "costing.write")  # member, no profit scope
        seed_demo(c, ws, date(2026, 11, 20), days=100)
        stores = dict(
            c.execute(
                text("SELECT market, id FROM ws.store WHERE workspace_id=:ws"), {"ws": ws}
            ).all()
        )
        _inject(c, ws, stores["IN"])
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{ws}", 50000)) as client:
        sessions = {}
        for name, email in (("finance", finance), ("outsider", outsider)):
            client.cookies.clear()
            _, cookie = _login(client, email)
            sessions[name] = {"X-Workspace-Id": str(ws), "Cookie": f"rci_session={cookie}"}
        client.cookies.clear()
        yield {
            "client": client,
            "s": sessions,
            "stores": {k: str(v) for k, v in stores.items()},
            "engine": engine,
            "ws": ws,
        }
    engine.dispose()


def get(env, query, who="finance"):
    r = env["client"].get(f"/api/v1/data-quality?{query}", headers=env["s"][who])
    assert r.status_code == 200, r.text
    return r.json()


def by_code(body):
    return {c["code"]: c for c in body["checks"] if c["code"] != "SOURCE_STALE"}


def _consistent(body):
    checks = body["checks"]
    assert body["issue_count"] == len(checks)
    severities = [c["severity"] for c in checks]
    rank = {"error": 0, "warning": 1, "info": 2}
    assert [(rank[c["severity"]], -c["count"]) for c in checks] == sorted(
        (rank[c["severity"]], -c["count"]) for c in checks
    )
    assert body["status"] == ("error" if "error" in severities else "issues" if checks else "fresh")
    for c in checks:
        assert c["count"] > 0
        assert c["amount"] is None or (
            isinstance(c["amount"]["amount"], str) and c["amount"]["currency"] == body["currency"]
        )
        assert c["share"] is None or isinstance(c["share"], str)


@pytest.mark.req("REQ-081")
@pytest.mark.req("REQ-169")
def test_seeded_month_shows_missing_cogs_and_estimates(env):
    body = get(env, f"store={env['stores']['IN']}&{SEPT}&currency=INR")
    _consistent(body)
    assert (body["from"], body["to"], body["currency"]) == ("2026-09-01", "2026-09-30", "INR")
    checks = by_code(body)
    # The candle's first cost batch arrives after September: its sales carry COGS_MISSING.
    assert checks["COGS_MISSING"]["count"] >= 1
    assert checks["COGS_MISSING"]["amount"] is None
    assert checks["COGS_MISSING"]["screen"] == "SCR-020"
    # Every order is costed from the shipping profile (no courier actuals): 100 % estimated.
    ship = checks["SHIPPING_ESTIMATED"]
    assert ship["share"] == "1.0000" and ship["screen"] == "SCR-033"
    assert Decimal(ship["amount"]["amount"]) < 0  # P&L-signed cost
    # The seed posts one deliberately unmapped fee on the 15th; kept in totals.
    fee = checks["UNCLASSIFIED_FEE"]
    assert fee["count"] == 1 and Decimal(fee["amount"]["amount"]) < 0
    assert checks["AD_SPEND_ESTIMATE"]["count"] == 30  # CSV spend, one account x 30 days
    assert checks["AD_SPEND_ESTIMATE"]["severity"] == "info"
    assert "PAYMENT_FEE_ESTIMATED" not in checks  # every seeded order has its actual gateway fee
    assert "FX_MISSING" not in checks and body["status"] == "issues"


@pytest.mark.req("REQ-081")
@pytest.mark.req("REQ-175")
def test_injected_issues_and_stale_source(env):
    body = get(env, f"store={env['stores']['IN']}&{DAY}&currency=INR")
    _consistent(body)
    checks = by_code(body)
    assert set(checks) == {"UNCLASSIFIED_FEE", "COURIER_UNMATCHED", "UNMAPPED_LOCATION"}
    assert checks["UNCLASSIFIED_FEE"]["count"] == 1
    assert checks["UNCLASSIFIED_FEE"]["amount"] == {"amount": "-12.3400", "currency": "INR"}
    assert checks["COURIER_UNMATCHED"]["count"] == 1
    assert checks["COURIER_UNMATCHED"]["amount"] == {"amount": "-80.0000", "currency": "INR"}
    assert checks["UNMAPPED_LOCATION"]["count"] == 1
    assert checks["UNMAPPED_LOCATION"]["amount"] is None
    stale = [c for c in body["checks"] if c["code"] == "SOURCE_STALE"]
    connector = next(c for c in stale if c["source"].endswith("· Connector sync"))
    assert connector["detail"] == "stale 30 h" and connector["screen"] == "SCR-114"
    sources = {s["source"]: s for s in body["sources"]}
    assert set(sources) == {"orders", "fees", "ad_spend", "connector"}
    assert sources["connector"]["status"] == "STALE"
    assert Decimal("30") <= Decimal(sources["connector"]["age_hours"]) < Decimal("31")
    assert all(s["store_id"] == env["stores"]["IN"] for s in body["sources"])
    # Every stale source is a check; MISSING / FRESH ones are not.
    assert len(stale) == sum(s["status"] == "STALE" for s in body["sources"])


@pytest.mark.req("REQ-081")
def test_order_without_actual_fee_has_estimated_payment_fee(env):
    body = get(env, f"store={env['stores']['IN']}&period=custom&from=2026-11-26&to=2026-11-26")
    _consistent(body)
    pay = by_code(body)["PAYMENT_FEE_ESTIMATED"]
    # 2 % of 1000.00, the only payment fee of the day -> fully estimated.
    assert pay["count"] == 1 and pay["severity"] == "info" and pay["screen"] == "SCR-135"
    assert pay["amount"] == {"amount": "-20.0000", "currency": "INR"}
    assert pay["share"] == "1.0000"
    assert by_code(body)["SHIPPING_ESTIMATED"]["amount"] == {
        "amount": "-50.0000",
        "currency": "INR",
    }


@pytest.mark.req("REQ-081")
def test_store_filter_excludes_other_stores_issues(env):
    other = next(v for k, v in env["stores"].items() if k != "IN")
    body = get(env, f"store={other}&{DAY}")
    _consistent(body)
    assert by_code(body) == {}  # the IN store's fee, courier row and location are out of scope
    assert {s["store_id"] for s in body["sources"]} == {other}
    assert all(
        "Connector sync" not in c["source"] or "stale 30 h" != c["detail"] for c in body["checks"]
    )


@pytest.mark.req("REQ-081")
def test_missing_fx_is_an_error_and_nulls_money(env):
    body = get(env, f"store={env['stores']['IN']}&{DAY}&currency=JPY")
    _consistent(body)
    checks = by_code(body)
    assert checks["FX_MISSING"]["severity"] == "error" and checks["FX_MISSING"]["count"] >= 1
    assert body["status"] == "error" and body["checks"][0]["code"] == "FX_MISSING"
    assert all(c["amount"] is None and c["share"] is None for c in body["checks"])


@pytest.mark.req("REQ-081")
def test_user_without_profit_scope_gets_empty_result(env):
    body = get(env, SEPT, who="outsider")
    assert body["status"] == "fresh" and body["issue_count"] == 0
    assert body["checks"] == [] and body["sources"] == []
    r = env["client"].get("/api/v1/data-quality?period=bogus", headers=env["s"]["finance"])
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


@pytest.mark.req("REQ-169")
def test_hidden_products_leave_the_missing_cogs_check_but_not_the_totals(env):
    """SCR-020 Hide is a display filter: hidden products leave data-quality checks; every other
    check (and every total) is unchanged."""
    query = f"store={env['stores']['IN']}&{SEPT}&currency=INR"
    before = by_code(get(env, query))
    assert before["COGS_MISSING"]["count"] >= 1
    hide = "UPDATE cost.product SET hidden = :h WHERE workspace_id = :ws"
    with env["engine"].begin() as c:
        c.execute(text(hide), {"h": True, "ws": env["ws"]})
    try:
        after = by_code(get(env, query))
        assert "COGS_MISSING" not in after
        # The missing data panel still explains the figure flag: hidden rows come back apart.
        panel = items(env, "cogs", query)
        assert panel["total"] == 0 and panel["items"] == []
        assert panel["others"] and all(r["note"] == "hidden" for r in panel["others"])
        assert {k: v for k, v in after.items()} == {
            k: v for k, v in before.items() if k != "COGS_MISSING"
        }
    finally:
        with env["engine"].begin() as c:
            c.execute(text(hide), {"h": False, "ws": env["ws"]})


def items(env, kind, query, who="finance"):
    r = env["client"].get(f"/api/v1/data-quality/items?kind={kind}&{query}", headers=env["s"][who])
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.req("REQ-081")
def test_missing_items_list_the_flagged_products_and_orders(env):
    query = f"store={env['stores']['IN']}&{SEPT}&currency=INR"
    cogs = items(env, "cogs", query)
    assert (cogs["kind"], cogs["from"], cogs["to"]) == ("cogs", "2026-09-01", "2026-09-30")
    assert cogs["total"] == len(cogs["items"]) == by_code(get(env, query))["COGS_MISSING"]["count"]
    for row in cogs["items"]:
        assert row["sku"] and row["title"] and row["currency"] == "INR" and row["units"] > 0
        assert "2026-09-01" <= row["first_day"] <= row["last_day"] <= "2026-09-30"
    assert cogs["stores"] == [{"id": env["stores"]["IN"], "name": cogs["stores"][0]["name"]}]

    day = f"store={env['stores']['IN']}&period=custom&from=2026-11-26&to=2026-11-26"
    courier = items(env, "courier", day)
    assert [(r["order_ref"], r["issue"], r["day"]) for r in courier["items"]] == [
        ("SYNTH-DQ-1", "estimated", "2026-11-26")
    ]
    fees = items(env, "payment_fees", day)
    assert [(r["order_ref"], r["fee"]) for r in fees["items"]] == [
        ("SYNTH-DQ-1", {"amount": "-20.0000", "currency": "INR"})
    ]


@pytest.mark.req("REQ-081")
def test_missing_items_scope_and_validation(env):
    body = items(env, "cogs", SEPT, who="outsider")
    assert body["total"] == 0 and body["items"] == [] and body["stores"] == []
    r = env["client"].get(
        f"/api/v1/data-quality/items?kind=bogus&{SEPT}", headers=env["s"]["finance"]
    )
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_courier_partial_cells_are_missing_and_rows_cap():
    from types import SimpleNamespace as NS

    from app.profit.domain.pnl import Components
    from app.reporting.service.missing import LIMIT, order_rows

    store = {"id": "s1", "name": "SYNTH store"}

    def cell(order, flags, shipping=None):
        c = Components(shipping_costs=shipping)
        c.flags |= set(flags)
        return NS(store=store, day=date(2026, 11, 26), variant=None, c=c, detail=order)

    cells = [
        cell("o1", {"COURIER_PARTIAL"}),
        cell("o2", {"FULFILMENT_ESTIMATE"}, Decimal("50")),
        cell("o3", {"FULFILMENT_ESTIMATE"}, Decimal("0")),  # pick & pack only: not shipping
        cell("o4", set(), Decimal("80")),  # actual courier charge
    ]
    total, rows = order_rows(cells, "courier")
    assert total == 2 and [(r["order_id"], r["issue"]) for r in rows] == [
        ("o1", "missing"),
        ("o2", "estimated"),
    ]
    many = [cell(f"o{i:04}", {"COURIER_PARTIAL"}) for i in range(LIMIT + 5)]
    total, rows = order_rows(many, "courier")
    assert total == LIMIT + 5 and len(rows) == LIMIT


def test_payment_fee_rule_alone_does_not_flag_orders_without_courier_charges():
    """A payment-fee rule with no shipping profile and no courier charge anywhere: shipping is
    simply not modelled, so no order is 'without courier charges' (COURIER_PARTIAL)."""
    from types import SimpleNamespace as NS

    from app.profit.service.cells import Book
    from app.profit.service.fulfilment import add_fulfilment, presence

    store = {"id": "s1", "name": "SYNTH store", "shipping_policy": "sum"}
    rule = {"store_id": None, "payment_method": "any", "starts_on": date(2026, 1, 1)}
    rule |= {"ends_on": None, "mode": "auto"}
    lookups = NS(get=lambda name: {"payment_fee_rules": [rule]}.get(name, []))
    line = {"order_id": "o1", "store_id": "s1", "day": date(2026, 12, 2), "qty": 1}
    line |= {"variant_id": None, "has_actual_payment_fee": False, "payment_method": "card"}
    line |= {"ship_country": "GB", "ship_region": None, "closed_at": None}

    def run(present_shipping, store_with_actuals="s1"):
        book = Book("GBP", [])
        row = {"store_id": store_with_actuals, "shipping": present_shipping, "returns": False}
        present = presence([row])
        days = (date(2026, 12, 1), date(2026, 12, 31))
        convert = lambda a, cur, day, c: a  # noqa: E731
        args = (book, {"s1": store}, ["s1"], *days, convert, {}, present, lookups)
        add_fulfilment(None, None, *args, lambda: [line])
        return set().union(*(c.c.flags for c in book.cells))

    assert "COURIER_PARTIAL" not in run(False)
    assert "PAYMENT_FEE_PENDING" in run(False)
    assert "COURIER_PARTIAL" in run(True)  # courier charges exist elsewhere: this order lacks one
    # another store's courier actuals never flag this store's orders (per-store presence)
    assert "COURIER_PARTIAL" not in run(True, store_with_actuals="s2")


@pytest.mark.req("REQ-081")
def test_missing_cogs_lists_unmatched_skus_per_sku(env):
    store = env["stores"]["IN"]
    with env["engine"].begin() as c:
        p = {"ws": env["ws"], "s": store}
        connector = c.execute(
            text("SELECT id FROM ing.connector WHERE workspace_id=:ws AND store_id=:s"), p
        ).scalar_one()
        entity = c.execute(text("SELECT legal_entity_id FROM ws.store WHERE id=:s"), p).scalar_one()
        line = OrderLine("SYNTH-DQ-2-L1", "SYNTH-NOMATCH", 3, Decimal("0.00"), Decimal("0.00"))
        order = Order(
            "SYNTH-DQ-2",
            "fulfilled",
            datetime(2026, 11, 28, 6, 30, tzinfo=UTC),
            "INR",
            (line,),
            Decimal("0.00"),
        )
        ingest(
            c, StoreRef(store, env["ws"], "shopify", entity, connector), [order], cause="backfill"
        )
    body = items(env, "cogs", f"store={store}&period=custom&from=2026-11-28&to=2026-11-28")
    assert [
        (u["channel_sku"], u["units"], u["orders"], u["store_id"]) for u in body["unmapped"]
    ] == [("SYNTH-NOMATCH", 3, 1, store)]
    assert all(r["note"] != "unmapped" for r in body["others"])  # listed per SKU instead
