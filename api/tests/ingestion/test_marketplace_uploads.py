"""Marketplace uploads API (WP-23, F-J06, REQ-186, SCR-138): validate -> commit of normalised
Amazon / Walmart files, duplicates and conflicts, store currency, fee lines (Advertising vs
Unclassified with totals conserved, GV-011), settlement reconciliation, undo by compensating
facts (administrators only; dependents first) and fee-coverage attestation."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.ledger.service.demo_seed import seed_demo
from app.main import create_app
from app.profit.repo import read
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
NOV = {"period": "custom", "from": "2026-11-01", "to": "2026-11-30", "currency": "INR"}
pytestmark = [pytest.mark.db, pytest.mark.req("REQ-186")]

ORDERS = (
    "order_id,line_id,date,sku,product,quantity,gross_ex_tax,discount_ex_tax,tax,cogs,shipping,"
    "ads,overhead,fees_complete,currency,settlement_id,settlement_amount\n"
    "SYNTH-ORD-1,L1,2026-11-03,SKU-GF-17L,Gravity Filter,2,10000.00,500.00,1710.00,,150.00,"
    "20.00,50.00,no,INR,SYNTH-STL-1,11210.00\n"
    "SYNTH-ORD-1,L2,2026-11-03,SKU-CANDLE,Candle,1,1000.00,0,180.00,,,,,no,INR,,\n"
    "SYNTH-ORD-2,L1,2026-11-05,SKU-GF-17L,Gravity Filter,1,5000.00,0,855.00,,,,,yes,INR,"
    "SYNTH-STL-2,5855.00\n"
)
REFUNDS = (
    "refund_id,order_id,line_id,date,refund_ex_tax,tax_reversal,returned_quantity,cogs_reversal,"
    "currency,settlement_id,settlement_amount\n"
    "SYNTH-REF-1,SYNTH-ORD-1,L1,2026-11-10,4750.00,855.00,1,,INR,SYNTH-STL-1,-5605.00\n"
)
FEES = (
    "fee_id,order_id,line_id,date,fee_amount,description,currency,settlement_id,"
    "settlement_amount,category\n"
    "SYNTH-FEE-1,SYNTH-ORD-1,L1,2026-11-04,450.00,Referral fee,INR,SYNTH-STL-1,-450.00,"
    "Marketplace\n"
    "SYNTH-FEE-2,SYNTH-ORD-1,L1,2026-11-04,80.00,Sponsored products,INR,,,Advertising\n"
)
SETTLEMENTS = (
    "settlement_id,date,deposit,currency\n"
    "SYNTH-STL-1,2026-11-12,5155.00,INR\n"
    "SYNTH-STL-2,2026-11-12,5855.00,INR\n"
    "SYNTH-STL-3,2026-11-12,10.00,INR\n"
)


def _user(conn, workspace, role, secrets, email, functions):
    user = uuid4()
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
    for function in functions:
        conn.execute(
            text(
                "INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,"
                "product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"
            ),
            {"ws": workspace, "u": user, "r": role, "f": function},
        )
    return user


def _login(client, email, workspace):
    """Logs `email` in on the shared client; returns (headers, cookies) so a second identity can
    be replayed per request (one TestClient: one event loop for the async engine)."""
    client.cookies.clear()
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
    headers = {"X-Workspace-Id": str(workspace), "X-CSRF-Token": verified.json()["csrf_token"]}
    return headers, dict(client.cookies)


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
    workspace, role, store = uuid4(), uuid4(), uuid4()
    secrets = AuthSecrets(Fernet.generate_key())
    admin_email, finance_email = (
        f"up-admin-{workspace}@example.test",
        f"up-fin-{workspace}@example.test",
    )
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH uploads',false)"),
            {"id": workspace},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        base = ("costing.read", "costing.write", "profit.read")
        admin = _user(conn, workspace, role, secrets, admin_email, base + ("users.manage",))
        _user(conn, workspace, role, secrets, finance_email, base)
        seed_demo(conn, workspace, datetime(2026, 10, 20, tzinfo=UTC).date(), days=30)
        entity = conn.execute(
            text("SELECT legal_entity_id FROM ws.store WHERE workspace_id=:ws AND market='IN'"),
            {"ws": workspace},
        ).scalar_one()
        conn.execute(
            text("""INSERT INTO ws.store(id,workspace_id,name,channel,market,currency,timezone,
                      legal_entity_id,tax_basis)
                    VALUES (:id,:ws,'SYNTH Amazon IN','amazon','IN','INR','Asia/Kolkata',
                      :entity,'inclusive')"""),
            {"id": store, "ws": workspace, "entity": entity},
        )
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_TEST_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    client = TestClient(app, client=(f"SYNTH-{workspace}", 50000))
    client.__enter__()
    finance_headers, finance_cookies = _login(client, finance_email, workspace)
    headers, _ = _login(client, admin_email, workspace)
    yield {
        "client": client,
        "headers": headers,
        "finance_headers": finance_headers,
        "finance_cookies": finance_cookies,
        "workspace": workspace,
        "admin": admin,
        "engine": engine,
        "store": str(store),
    }
    client.__exit__(None, None, None)
    engine.dispose()


def call(env, method, path, **kwargs):
    return env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kwargs)


def upload(env, report_type, content, mode="commit", file_name="file.csv", **extra):
    body = {
        "mode": mode,
        "store_id": env["store"],
        "report_type": report_type,
        "file_name": file_name,
        "content": content,
    } | extra
    return call(env, "POST", "/marketplace-uploads", json=body)


def metrics(env):
    r = call(env, "GET", "/profit/summary", params={**NOV, "store": env["store"]})
    assert r.status_code == 200, r.text
    return r.json()["metrics"]


def amount(money) -> Decimal:
    return Decimal(money["amount"]) if money else Decimal(0)


def sql(env, statement, **params):
    with env["engine"].begin() as conn:
        conn.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])}
        )
        params = {"store": env["store"], "ws": str(env["workspace"]), **params}
        return conn.execute(text(statement), params).all()


def return_lines(env) -> list[dict]:
    """Costed physical returns of the store in November (profit read model, CALC-077)."""
    with env["engine"].begin() as conn:
        conn.execute(
            text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(env["workspace"])}
        )
        return read.return_lines(
            conn, env["workspace"], [UUID(env["store"])], date(2026, 11, 1), date(2026, 11, 30)
        )


def fee_lines(env) -> dict:
    rows = sql(
        env,
        """SELECT coalesce(t.pnl_line, 'unclassified'), sum(f.amount) FROM ledger.fee_event f
           LEFT JOIN ledger.fee_taxonomy t ON t.id = f.taxonomy_id
           WHERE f.store_id = CAST(:store AS uuid) GROUP BY 1""",
    )
    return {line: total for line, total in rows}


def test_templates_follow_the_mockup_columns(env):
    blank = call(env, "GET", "/marketplace-uploads/templates/orders")
    assert blank.status_code == 200, blank.text
    assert blank.json()["file_name"] == "marketplace-orders-template.csv"
    assert blank.json()["content"].strip() == ORDERS.split("\n")[0]
    example = call(env, "GET", "/marketplace-uploads/templates/fees", params={"example": "true"})
    header, row = example.json()["content"].strip().split("\n")
    assert header.endswith(",settlement_amount,category") and row.startswith("SYNTH-FEE-001")
    assert call(env, "GET", "/marketplace-uploads/templates/invoices").status_code == 400
    overview = call(env, "GET", "/marketplace-uploads").json()
    assert [s["channel"] for s in overview["stores"]] == ["amazon"]
    assert {k: overview["stores"][0][k] for k in ("currency", "timezone")} == {
        "currency": "INR",
        "timezone": "Asia/Kolkata",
    }
    assert overview["batches"] == [] and overview["summary"]["active_records"] == 0


def test_validate_only_writes_nothing_and_commit_books_orders(env):
    before = metrics(env)
    checked = upload(env, "orders", ORDERS, mode="validate_only")
    assert checked.status_code == 200, checked.text
    body = checked.json()
    assert (body["rows"], body["new_count"], body["duplicate_count"]) == (3, 3, 0)
    assert body["can_commit"] and body["batch_id"] is None and body["errors"] == []
    assert [p["status"] for p in body["preview"]] == ["new", "new", "new"]
    assert any("missing or unconfirmed costs" in w for w in body["warnings"])
    assert any("settlement link" in w for w in body["warnings"])
    assert (
        sql(env, "SELECT count(*) FROM ing.upload_batch WHERE workspace_id = CAST(:ws AS uuid)")[0][
            0
        ]
        == 0
    )
    assert metrics(env) == before

    done = upload(env, "orders", ORDERS)
    assert done.status_code == 200, done.text
    assert done.json()["new_count"] == 3 and done.json()["batch_id"]
    after = metrics(env)
    # Sales = gross - discounts + tax: (10000-500+1710) + (1000+180) + (5000+855)
    assert amount(after["sales"]) == amount(before["sales"]) + Decimal("18245")
    assert after["orders"] == before["orders"] + 2 and after["units"] == before["units"] + 4
    # the ads column is ad spend (settlement-fed account, one spend_source); shipping and
    # overhead are fee events on the order
    assert amount(after["ad_cost"]) == amount(before["ad_cost"]) + Decimal("20")
    assert fee_lines(env) == {"shipping": Decimal("-150"), "other": Decimal("-50")}
    overview = call(env, "GET", "/marketplace-uploads").json()
    (batch,) = overview["batches"]
    assert batch["report_type"] == "orders" and batch["row_count"] == 3
    assert batch["status"] == "committed" and batch["fee_coverage"] == "none"
    assert overview["summary"] == {
        "active_records": 3,
        "unlinked_records": 1,
        "last_import": batch["created_at"],
    }
    env["orders_batch"] = batch["id"]


@pytest.mark.req("REQ-186")
def test_hidden_upload_connector_is_not_a_shopify_connection(env):
    """The store's hidden upload row (config manual_marketplace_upload, no shop_domain) must not
    reach the connectors screen: GET /connectors/shopify answered 500 on the office server once an
    Amazon upload existed (2026-12-28)."""
    upload(env, "orders", ORDERS)  # creates the store's hidden row on first use (a repeat is fine)
    hidden = env["engine"].connect().execute(
        text("SELECT id FROM ing.connector WHERE config->>'manual_marketplace_upload' IS NOT NULL")
    ).scalars().first()
    assert hidden is not None
    r = call(env, "GET", "/connectors/shopify")
    assert r.status_code == 200, r.text
    assert all("shop_domain" in c for c in r.json()["connections"])
    assert call(env, "GET", f"/connectors/shopify/{hidden}").status_code == 404


def test_identical_rows_are_duplicates_and_changed_rows_conflict(env):
    again = upload(env, "orders", ORDERS, mode="validate_only").json()
    assert (again["new_count"], again["duplicate_count"], again["can_commit"]) == (0, 3, False)
    nothing = upload(env, "orders", ORDERS)
    assert nothing.status_code == 422 and nothing.json()["error"]["code"] == "IMPORT_NOTHING_NEW"
    changed = ORDERS.replace("2,10000.00,500.00", "2,10001.00,500.00")
    conflict = upload(env, "orders", changed, mode="validate_only").json()
    assert [(e["row"], e["code"]) for e in conflict["errors"]] == [(2, "IMPORT_CONFLICT")]
    assert conflict["duplicate_count"] == 2 and not conflict["can_commit"]
    blocked = upload(env, "orders", changed)
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "IMPORT_HAS_ERRORS"
    assert (
        sql(env, "SELECT count(*) FROM ing.upload_batch WHERE workspace_id = CAST(:ws AS uuid)")[0][
            0
        ]
        == 1
    )
    foreign = upload(env, "orders", ORDERS.replace("INR", "USD"), mode="validate_only").json()
    assert {e["code"] for e in foreign["errors"]} == {"IMPORT_CURRENCY"}
    unlinked = upload(env, "refunds", REFUNDS.replace("SYNTH-ORD-1,L1", "SYNTH-ORD-9,L1")).json()
    assert unlinked["error"]["code"] == "IMPORT_HAS_ERRORS"
    assert "Import orders first" in unlinked["error"]["details"]["fields"][0]["message"]


def test_fees_land_on_advertising_and_unclassified_with_totals_conserved(env):
    before = metrics(env)
    done = upload(env, "fees", FEES)
    assert done.status_code == 200, done.text
    assert any("not classified" in w for w in done.json()["warnings"])
    after = metrics(env)
    assert amount(after["ad_cost"]) == amount(before["ad_cost"]) + Decimal("80")  # CALC-079
    assert amount(after["sales"]) == amount(before["sales"])  # fees never touch Sales
    lines = fee_lines(env)
    assert lines["unclassified"] == Decimal("-450")  # GV-011: unknown code, still in totals
    assert sum(lines.values()) == Decimal("-650")  # Σ fee events == Σ source cost columns
    assert "UNCLASSIFIED_FEE" in after["flags"]
    refunds = upload(env, "refunds", REFUNDS)
    assert refunds.status_code == 200, refunds.text
    refunded = metrics(env)
    assert amount(refunded["sales"]) == amount(after["sales"]) - Decimal("5605")  # CALC-002
    assert refunded["returned_units"] == after["returned_units"] + 1


def test_settlement_reconciliation_states(env):
    assert upload(env, "settlements", SETTLEMENTS).status_code == 200
    recon = call(env, "GET", "/marketplace-uploads/reconciliation")
    assert recon.status_code == 200, recon.text
    by_id = {i["settlement_id"]: i for i in recon.json()["items"]}
    one = by_id["SYNTH-STL-1"]  # 11210 - 5605 - 450 = 5155 linked
    assert one["state"] == "balanced" and one["movement_count"] == 3
    assert one["linked"] == {"amount": "5155.0000", "currency": "INR"}
    assert one["difference"] == {"amount": "0.0000", "currency": "INR"}
    assert by_id["SYNTH-STL-2"]["state"] == "balanced"
    three = by_id["SYNTH-STL-3"]
    assert three["state"] == "no_linked_movements" and three["deposit"]["amount"] == "10.0000"
    assert recon.json()["unlinked_records"] == 2  # candle line and the advertising fee
    # a deposit with linked movements that do not add up
    variance = upload(env, "fees", FEES.split("\n")[0] + "\nSYNTH-FEE-3,SYNTH-ORD-2,L1,2026-11-06,"
                      "30.00,Closing fee,INR,SYNTH-STL-2,-30.00,Marketplace\n")  # fmt: skip
    assert variance.status_code == 200, variance.text
    items = call(env, "GET", "/marketplace-uploads/reconciliation").json()["items"]
    two = next(i for i in items if i["settlement_id"] == "SYNTH-STL-2")
    assert two["state"] == "variance" and two["difference"]["amount"] == "30.0000"


def test_fee_coverage_is_superseded_by_later_fee_uploads(env):
    batch = env["orders_batch"]
    refused = call(
        env, "POST", f"/marketplace-uploads/batches/{batch}/fee-coverage",
        json={"note": "statement checked", "acknowledged": False},
    )  # fmt: skip
    assert refused.status_code == 400
    ok = call(
        env, "POST", f"/marketplace-uploads/batches/{batch}/fee-coverage",
        json={"note": "Statement Nov 2026 checked line by line.", "acknowledged": True},
    )  # fmt: skip
    assert ok.status_code == 201, ok.text
    assert ok.json()["batch_id"] == batch and ok.json()["fee_revision"] == 2
    state = {
        b["id"]: b["fee_coverage"]
        for b in call(env, "GET", "/marketplace-uploads").json()["batches"]
    }
    assert state[batch] == "current"
    later = upload(env, "fees", FEES.split("\n")[0] + "\nSYNTH-FEE-4,SYNTH-ORD-2,L1,2026-11-07,"
                   "5.00,Storage fee,INR,,,Marketplace\n")  # fmt: skip
    assert later.status_code == 200, later.text
    state = {
        b["id"]: b["fee_coverage"]
        for b in call(env, "GET", "/marketplace-uploads").json()["batches"]
    }
    assert state[batch] == "superseded"
    env["fee_batch_4"] = later.json()["batch_id"]


def test_undo_needs_users_manage_dependents_first_and_removes_facts(env):
    batches = call(env, "GET", "/marketplace-uploads").json()["batches"]
    orders = env["orders_batch"]
    denied = env["client"].post(
        f"/api/v1/marketplace-uploads/batches/{orders}/undo",
        headers=env["finance_headers"],
        cookies=env["finance_cookies"],
    )
    assert denied.status_code == 404, denied.text  # no users.manage -> out of scope
    blocked = call(env, "POST", f"/marketplace-uploads/batches/{orders}/undo")
    assert blocked.status_code == 422 and blocked.json()["error"]["code"] == "IMPORT_DEPENDENTS"
    before = metrics(env)
    before_lines = fee_lines(env)
    assert sum(r["items"] for r in return_lines(env)) == 1  # SYNTH-REF-1 returned one unit
    for b in batches:
        if b["report_type"] in ("refunds", "fees"):
            r = call(env, "POST", f"/marketplace-uploads/batches/{b['id']}/undo")
            assert r.status_code == 200 and r.json()["status"] == "undone", r.text
    mid = metrics(env)
    assert amount(mid["sales"]) == amount(before["sales"]) + Decimal("5605")  # refund reversed
    assert return_lines(env) == []  # the undone return is not costed (compensating refund nets it)
    assert amount(mid["ad_cost"]) == amount(before["ad_cost"]) - Decimal("80")
    lines = fee_lines(env)  # reversal events net the marketplace fees to zero, nothing deleted
    assert lines["unclassified"] == 0 and lines["shipping"] == before_lines["shipping"]
    assert (
        sql(env, "SELECT count(*) FROM ledger.fee_event WHERE store_id = CAST(:store AS uuid)")[0][
            0
        ]
        > 4
    )
    twice = call(env, "POST", f"/marketplace-uploads/batches/{env['fee_batch_4']}/undo")
    assert twice.status_code == 422 and twice.json()["error"]["code"] == "INVALID_STATE_TRANSITION"

    undone = call(env, "POST", f"/marketplace-uploads/batches/{orders}/undo")
    assert undone.status_code == 200, undone.text
    after = metrics(env)
    assert after["orders"] == 0 and after["units"] == 0 and amount(after["sales"]) == 0
    assert amount(after["ad_cost"]) == 0
    assert sum(fee_lines(env).values()) == 0
    overview = call(env, "GET", "/marketplace-uploads").json()
    assert overview["summary"]["active_records"] == 3  # settlements stay
    assert {b["fee_coverage"] for b in overview["batches"] if b["id"] == orders} == {"superseded"}
    assert (
        sql(
            env,
            """SELECT count(*) FROM platform.audit_log
           WHERE workspace_id = CAST(:ws AS uuid) AND action LIKE 'marketplace_upload.%'""",
        )[0][0]
        >= 9
    )
    # re-uploading the orders after the undo books them again (new raw receipts)
    assert upload(env, "orders", ORDERS).status_code == 200
    again = metrics(env)
    assert again["orders"] == 2 and amount(again["sales"]) == Decimal("18245")


AMAZON_REPORT = (
    "Account,Date,amazon-order-id,merchant-order-id,purchase-date,last-updated-date,order-status,"
    "fulfillment-channel,sales-channel,order-channel,url,ship-service-level,product-name,sku,asin,"
    "item-status,quantity,currency,item-price,item-tax,shipping-price,shipping-tax,"
    "gift-wrap-price,gift-wrap-tax,item-promotion-discount,ship-promotion-discount,ship-city,"
    "ship-state,ship-postal-code,ship-country,promotion-ids,is-business-order\n"
    "PWF,1-Nov-26,SYNTH-AMZ-901,SYNTH-AMZ-901,2026-11-05T10:00:00+00:00,2026-11-06T02:00:00+00:00,"
    "Shipped,Amazon,Amazon.in,,,Expedited,Gravity Filter,SKU-GF-17L,B0SYNTH001,Shipped,2,INR,"
    "11800,1800,,,,,,,SYNTH Town,,560001,IN,,FALSE\n"
    "PWF,1-Nov-26,SYNTH-AMZ-902,SYNTH-AMZ-902,2026-11-05T11:00:00+00:00,2026-11-05T11:00:00+00:00,"
    "Pending,Amazon,Amazon.in,,,Expedited,Gravity Filter,SKU-GF-17L,B0SYNTH001,Unshipped,1,INR,"
    "5900,900,,,,,,,SYNTH Town,,560001,IN,,FALSE\n"
    "RPW,1-Nov-26,SYNTH-AMZ-903,SYNTH-AMZ-903,2026-11-05T12:00:00+00:00,2026-11-06T02:00:00+00:00,"
    "Shipped,Merchant,Amazon.in,,,Standard,Cartridge,SKU-GF-17L,B0SYNTH002,Shipped,1,INR,"
    "2360,360,,,,,,,SYNTH Town,,560001,IN,,FALSE\n"
)


def test_amazon_all_orders_report_imports_shipped_lines_of_one_account(env):
    """Owner request 2026-12-24: the native Amazon report is accepted for orders (REQ-186)."""
    mixed = upload(env, "orders", AMAZON_REPORT, mode="validate_only")
    assert mixed.status_code == 422 and mixed.json()["error"]["code"] == "IMPORT_FORMAT"
    assert "PWF" in mixed.json()["error"]["message"]

    before = metrics(env)
    done = upload(env, "orders", AMAZON_REPORT, account="PWF", file_name="all-orders.csv")
    assert done.status_code == 200, done.text
    body = done.json()
    assert (body["rows"], body["new_count"]) == (1, 1)
    assert any("1 shipped lines imported" in w and "1 pending" in w for w in body["warnings"])
    assert any("Account PWF" in w for w in body["warnings"])
    after = metrics(env)
    assert amount(after["sales"]) == amount(before["sales"]) + Decimal("11800")  # 10000 + 1800
    assert after["units"] == before["units"] + 2
    row = sql(
        env,
        "SELECT payload->>'order_id', payload->>'date', payload->>'gross_ex_tax' FROM "
        "ing.upload_record WHERE workspace_id = CAST(:ws AS uuid) AND payload->>'order_id' LIKE "
        "'SYNTH-AMZ-%'",
    )
    assert row == [("SYNTH-AMZ-901", "2026-11-05", "10000.0000")]


def _txn(kind, order, sku, qty, sales, tax, selling, fba, other, total, desc="Gravity Filter",
         when="5 Nov 2026 10:00:00 UTC", settlement="SYNTH-STL-TX1"):
    return (
        f'"{when}","{settlement}","{kind}","{order}","{sku}","{desc}","{qty}","amazon.in",'
        f'"Amazon","SYNTH Town","","560001","","{sales}","{tax}","0","0","0","0","0","0","0",'
        f'"{selling}","{fba}","0","{other}","{total}","Released","9 Nov 2026 19:10:51 UTC"'
    )


TXN_REPORT = (
    '"Includes Amazon Marketplace, Fulfilment by Amazon (FBA), and Amazon Webstore transactions"\n'
    '"All amounts in INR, unless specified"\n"Definitions:"\n'
    '"date/time","settlement id","type","order id","sku","description","quantity","marketplace",'
    '"fulfilment","order city","order state","order postal","tax collection model",'
    '"product sales","product sales tax","postage credits","shipping credits tax",'
    '"gift wrap credits","giftwrap credits tax","promotional rebates","promotional rebates tax",'
    '"marketplace withheld tax","selling fees","fba fees","other transaction fees","other",'
    '"total","Transaction status","Transaction Release Date"\n'
    + _txn("Order", "SYNTH-AMZ-T801", "SKU-GF-17L", 1, "10000", "1800", "-1500", "-300", "0",
           "10000") + "\n"
    + _txn("Service Fee", "", "", "", "0", "0", "0", "0", "-700", "-700",
           desc="Cost of Advertising") + "\n"
    # an advertising credit the day before any charge: nets against the month's charges
    + _txn("Service Fee", "", "", "", "0", "0", "0", "0", "100", "100",
           desc="Cost of Advertising", when="4 Nov 2026 10:00:00 UTC") + "\n"
    # refund of an order placed in an earlier month (not in this report)
    + _txn("Refund", "SYNTH-AMZ-T700", "SKU-GF-17L", 1, "-5000", "-900", "750", "0", "0",
           "-5150", when="6 Nov 2026 10:00:00 UTC") + "\n"
    + _txn("Transfer", "", "", "", "0", "0", "0", "0", "-9300", "-9300", desc="To account ending",
           settlement="SYNTH-STL-TX2") + "\n"
)


def test_amazon_transaction_report_feeds_orders_fees_and_settlements(env):
    """Owner request 2026-12-26: the monthly transaction download is accepted for every report
    type; store-level fees (advertising) need no order (REQ-186, CALC-079)."""
    before = metrics(env)
    orders = upload(env, "orders", TXN_REPORT, file_name="2026NovMonthlyTransaction.csv")
    assert orders.status_code == 200, orders.text
    assert orders.json()["new_count"] == 1
    assert any("Amazon transaction report detected" in w for w in orders.json()["warnings"])
    mid = metrics(env)
    assert amount(mid["sales"]) == amount(before["sales"]) + Decimal("11800")
    assert sql(
        env,
        "SELECT count(*) FROM ledger.order_header WHERE store_id = CAST(:store AS uuid)"
        " AND fulfillment_channel IS NOT NULL",
        store=env["store"],
    )[0][0] == 0  # the report does not say FBA or FBM: null, never a Shopify default

    fees = upload(env, "fees", TXN_REPORT, file_name="2026NovMonthlyTransaction.csv")
    assert fees.status_code == 200, fees.text
    assert fees.json()["new_count"] == 4  # selling, FBA, advertising charge + credit (store-level)
    assert [p["status"] for p in fees.json()["preview"]].count("skipped") == 1  # old refund fee
    assert any("skipped" in w for w in fees.json()["warnings"])
    assert not any("exceed" in w for w in fees.json()["warnings"])  # the credit was absorbed
    after = metrics(env)
    assert amount(after["ad_cost"]) == amount(mid["ad_cost"]) + Decimal("600")  # CALC-079, net
    assert sql(
        env,
        "SELECT sum(spend) FROM ads.ad_spend_day WHERE store_id = CAST(:store AS uuid)"
        " AND day = DATE '2026-11-04'",
    )[0][0] == 0  # never negative
    assert amount(after["sales"]) == amount(mid["sales"])
    assert sql(
        env,
        "SELECT count(*) FROM ledger.fee_event WHERE store_id = CAST(:store AS uuid)"
        " AND order_id IS NULL AND amount <> 0",
    )[0][0] == 0  # advertising is ad spend, not a fee event; line fees carry their order

    refunds = upload(env, "refunds", TXN_REPORT, mode="validate_only",
                     file_name="2026NovMonthlyTransaction.csv")
    assert refunds.status_code == 200, refunds.text
    assert refunds.json()["new_count"] == 0  # the only refund belongs to an earlier month
    assert refunds.json()["can_commit"] is False and refunds.json()["errors"] == []

    settled = upload(env, "settlements", TXN_REPORT, file_name="2026NovMonthlyTransaction.csv")
    assert settled.status_code == 200, settled.text
    recon = call(env, "GET", "/marketplace-uploads/reconciliation")
    assert recon.status_code == 200, recon.text
    assert any(i["settlement_id"] == "SYNTH-STL-TX2" and i["deposit"]["amount"] == "9300.0000"
               for i in recon.json()["items"])


def test_later_shipments_of_an_imported_order_join_it_from_the_next_report(env):
    """U3: a month-boundary order appears in two monthly reports; the later lines join the
    imported order (its date, a further line for a SKU already imported) instead of refusing
    the file with IMPORT_CONFLICT or a second order date (REQ-186)."""
    before = metrics(env)
    later = (
        TXN_REPORT.split('"date/time"')[0]
        + '"date/time"' + TXN_REPORT.split('"date/time"')[1].split("\n")[0] + "\n"
        + _txn("Order", "SYNTH-AMZ-T801", "SKU-CANDLE", 1, "500", "90", "-50", "0", "0", "540",
               when="12 Nov 2026 10:00:00 UTC", settlement="SYNTH-STL-TX3") + "\n"
        + _txn("Order", "SYNTH-AMZ-T801", "SKU-GF-17L", 1, "10000", "1800", "-1500", "-300", "0",
               "10000", when="12 Nov 2026 11:00:00 UTC", settlement="SYNTH-STL-TX3") + "\n"
    )
    r = upload(env, "orders", later, file_name="2026NovMonthlyTransaction-2.csv")
    assert r.status_code == 200, r.text
    assert r.json()["new_count"] == 2 and r.json()["errors"] == []
    assert [p["reason"] for p in r.json()["preview"]] == ["", "Later shipment of an imported line."]
    lines = sql(
        env,
        """SELECT l.external_line_id, (h.order_ts AT TIME ZONE 'Asia/Kolkata')::date
           FROM ledger.order_line l JOIN ledger.order_header h ON h.id = l.order_id
           WHERE h.store_id = CAST(:store AS uuid) AND h.external_order_id = 'SYNTH-AMZ-T801'
           ORDER BY 1""",
    )
    assert [tuple(x) for x in lines] == [
        ("SKU-CANDLE", date(2026, 11, 5)), ("SKU-GF-17L", date(2026, 11, 5)),
        ("SKU-GF-17L|2", date(2026, 11, 5)),
    ]  # one order, its first posted day
    after = metrics(env)
    assert amount(after["sales"]) == amount(before["sales"]) + Decimal("12390")
    again = upload(env, "orders", later, file_name="2026NovMonthlyTransaction-2.csv")
    assert again.status_code == 422 and again.json()["error"]["code"] == "IMPORT_NOTHING_NEW"


@pytest.mark.req("REQ-117")
def test_manual_ad_spend_is_a_memo_on_days_the_settlement_account_has_spend(env):
    """C4 / U8 (CALC-079): a store with both a manual ad account and the settlement-fed upload
    account counts one source per day: on days the settlement account has spend the manual
    estimate is excluded and flagged, on the other days it counts."""
    before = metrics(env)
    acc = call(
        env,
        "POST",
        "/ad-spend/accounts",
        json={
            "name": "SYNTH Amazon Ads manual",
            "platform": "amazon_ads",
            "store_id": env["store"],
        },
    )
    assert acc.status_code == 201, acc.text
    month = call(
        env, "PUT", f"/ad-spend/accounts/{acc.json()['id']}/months/2026-11", json={"amount": "3000"}
    )
    assert month.status_code == 200, month.text
    assert month.json()["written_days"] == 30  # 100 a day
    after = metrics(env)
    # settlement spend exists on 3 Nov (orders ads) and 5 Nov (advertising charge): 28 days count
    assert amount(after["ad_cost"]) == amount(before["ad_cost"]) + Decimal("2800")
    assert {"AD_SPEND_ESTIMATE", "AD_SPEND_MEMO"} <= set(after["flags"])
