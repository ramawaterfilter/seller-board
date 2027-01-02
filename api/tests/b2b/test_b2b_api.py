# ruff: noqa: E501
"""B2B slice 31a against PostgreSQL 16 (WP-31): customers (REQ-106), invoices with maker != checker,
GST split and numbering (REQ-107), credit notes (REQ-108), import (REQ-109), tax masters and
compliance flags (REQ-113), posted immutability at the SQL level (REQ-180) and duplicates of
channel orders (REQ-182). Synthetic data only (SYNTH GSTINs, @example.test users)."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.b2b.service.demo import seed_b2b
from app.inventory.service.demo import seed_inventory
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
from sqlalchemy.exc import DBAPIError

ROOT = Path(__file__).resolve().parents[3]
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
PASSWORD = "synthetic-password-for-tests"
DAY = "2026-10-05"
pytestmark = pytest.mark.db
GRANTS = {
    "maker": ("b2b.read", "b2b.write", "tax.master.write", "tax.master.approve", "profit.read"),
    "checker": (
        "b2b.read",
        "b2b.approve",
        "tax.master.write",
        "tax.master.approve",
        "tax.identifier.read",
    ),
}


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
    workspace, role = uuid4(), uuid4()
    users = {name: uuid4() for name in GRANTS}
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH b2b',false)"),
            {"id": workspace},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'b2b')"),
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
            for function in GRANTS[name]:
                conn.execute(
                    text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,
                            product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"""),
                    {"ws": workspace, "u": uid, "r": role, "f": function},
                )
        seed_demo(conn, workspace, date(2026, 10, 20), days=60)
        seed_inventory(conn, workspace, date(2026, 10, 20), days=60)
        seeded = seed_b2b(conn, workspace, users["maker"], users["checker"])
        refs = conn.execute(
            text("""SELECT (SELECT id FROM cost.product_variant WHERE workspace_id=:ws AND variant_sku='SKU-GF-17L'),
                           (SELECT id FROM inv.warehouse WHERE workspace_id=:ws AND code='WH-IN-FACTORY')"""),
            {"ws": workspace},
        ).one()
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{workspace}", 50000)) as client:
        state = {
            "client": client,
            "workspace": workspace,
            "engine": engine,
            "users": users,
            "variant": str(refs[0]),
            "warehouse": str(refs[1]),
            **seeded,
            "headers": {},
            "who": None,
        }
        yield state
    engine.dispose()


def as_user(env, name):
    """Each user logs in once (TOTP codes are single-use); switching swaps the saved cookies."""
    if env["who"] == name:
        return
    client, sessions = env["client"], env.setdefault("sessions", {})
    client.cookies.clear()
    if name not in sessions:
        challenge = client.post(
            "/api/v1/auth/login",
            json={
                "email": f"{name}-{env['users'][name]}@example.test",
                "password": PASSWORD,
                "method": "totp",
            },
        )
        verified = client.post(
            "/api/v1/auth/mfa/verify",
            json={
                "challenge_id": challenge.json()["challenge_id"],
                "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
            },
        )
        assert verified.status_code == 200, verified.text
        sessions[name] = (dict(client.cookies), verified.json()["csrf_token"])
    cookies, csrf = sessions[name]
    for key, value in cookies.items():
        client.cookies.set(key, value)
    env["headers"] = {"X-Workspace-Id": str(env["workspace"]), "X-CSRF-Token": csrf}
    env["who"] = name


def call(env, who, method, path, expect=None, **kwargs):
    as_user(env, who)
    r = env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kwargs)
    if expect is not None:
        assert r.status_code == expect, r.text
    return r


def code(r):
    return r.json()["error"]["code"]


def invoice_body(env, customer="C-001", **extra):
    line = {"variant_id": env["variant"], "warehouse_id": env["warehouse"], "hsn": "842121"}
    return {
        "customer_id": str(env["customers"][customer]),
        "doc_date": DAY,
        "invoice_discount": "1000",
        "lines": [
            line | {"qty": "10", "list_price": "1000", "disc_pct": "0.1"},
            line | {"qty": "5", "list_price": "2000"},
        ],
    } | extra


def draft(env, **kw):
    return call(env, "maker", "POST", "/b2b/invoices", 201, json=invoice_body(env, **kw)).json()


def approve_and_post(env, inv, doc_no=None):
    a = call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{inv['id']}/approve",
        200,
        json={"revision": inv["revision"]},
    ).json()
    body = {"revision": a["revision"]} | ({"doc_no": doc_no} if doc_no else {})
    return call(env, "checker", "POST", f"/b2b/invoices/{inv['id']}/post", 200, json=body).json()


def detail(env, inv_id):
    return call(env, "maker", "GET", f"/b2b/invoices/{inv_id}", 200).json()


@pytest.mark.req("REQ-107")
@pytest.mark.req("REQ-180")
def test_maker_checker_gst_and_internal_numbering(env):
    inv = draft(env)
    d = detail(env, inv["id"])
    assert (
        d["taxable_total"],
        d["cgst_total"],
        d["sgst_total"],
        d["igst_total"],
        d["grand_total"],
    ) == (
        "18000.0000",
        "1620.0000",
        "1620.0000",
        "0.0000",
        "21240.0000",
    )  # GV-105 / GV-106 through the API
    assert d["supply_type"] == "intra_state" and d["doc_no"] is None
    r = call(env, "checker", "POST", f"/b2b/invoices/{inv['id']}/approve", json={"revision": 0})
    assert r.status_code == 409 and code(r) == "REVISION_CONFLICT"
    # the maker has no b2b.approve at all; with it, the service still refuses (403)
    with env["engine"].begin() as c:
        c.execute(
            text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,product_scope,
                          market_scope) SELECT workspace_id,user_id,role_id,'b2b.approve','*','*' FROM ws.permission_scope
                          WHERE user_id=:u LIMIT 1"""),
            {"u": env["users"]["maker"]},
        )
    r = call(env, "maker", "POST", f"/b2b/invoices/{inv['id']}/approve", json={"revision": 1})
    assert r.status_code == 403 and code(r) == "MAKER_CHECKER_VIOLATION"
    a = call(
        env, "checker", "POST", f"/b2b/invoices/{inv['id']}/approve", 200, json={"revision": 1}
    ).json()
    assert detail(env, inv["id"])["checker"] == "SYNTH checker"
    r = call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{inv['id']}/post",
        json={"revision": a["revision"], "doc_no": "X1"},
    )
    assert r.status_code == 422 and code(r) == "DOC_NO_NOT_ALLOWED"
    first = call(  # spec §7.4: once someone else approved it, the maker may post it
        env,
        "maker",
        "POST",
        f"/b2b/invoices/{inv['id']}/post",
        200,
        json={"revision": a["revision"]},
    ).json()
    draft(env)  # a draft never consumes a number
    second = approve_and_post(env, draft(env))
    n1, n2 = int(first["doc_no"][-4:]), int(second["doc_no"][-4:])
    assert first["doc_no"].startswith("B2B/26-27/") and n2 == n1 + 1
    # REQ-180 at the SQL level: posted rows and lines never change, cannot be deleted
    with env["engine"].connect() as c:
        for sql in (
            "UPDATE b2b.invoice SET grand_total = 1 WHERE id = :id",
            "DELETE FROM b2b.invoice WHERE id = :id",
            "UPDATE b2b.invoice_line SET qty = 1 WHERE invoice_id = :id",
            "UPDATE b2b.invoice SET checker_id = maker_id WHERE id = :id",
        ):
            with pytest.raises(
                DBAPIError, match="B2B_DOC_IMMUTABLE|MAKER_CHECKER|check constraint"
            ):
                with c.begin():
                    c.execute(text(sql), {"id": inv["id"]})
        with pytest.raises(DBAPIError, match="permission denied"):
            with c.begin():
                c.execute(text("SET LOCAL ROLE app_rw"))
                c.execute(
                    text("SELECT set_config('app.workspace_id', :ws, true)"),
                    {"ws": str(env["workspace"])},
                )
                c.execute(text("DELETE FROM b2b.invoice WHERE id = :id"), {"id": inv["id"]})
    r = call(
        env, "maker", "PUT", f"/b2b/invoices/{inv['id']}", json=invoice_body(env) | {"revision": 3}
    )
    assert r.status_code == 409


@pytest.mark.req("REQ-107")
def test_inter_state_missing_rate_and_rate_change(env):
    inv = draft(env, customer="C-002")  # Tamil Nadu -> Karnataka
    d = detail(env, inv["id"])
    assert (
        d["supply_type"] == "inter_state"
        and d["igst_total"] == "3240.0000"
        and d["cgst_total"] == "0.0000"
    )
    body = invoice_body(env)
    body["lines"][0]["hsn"] = "9999"
    missing = draft(env, lines=body["lines"])
    assert detail(env, missing["id"])["rate_missing"] is True
    r = call(env, "checker", "POST", f"/b2b/invoices/{missing['id']}/approve", json={"revision": 1})
    assert r.status_code == 422 and code(r) == "HSN_RATE_MISSING"
    # rate maker-checker: own approval refused, overlap refused
    rate = call(
        env,
        "checker",
        "POST",
        "/tax/hsn-rates",
        201,
        json={
            "hsn_code": "842121",
            "gst_rate": "0.12",
            "effective_from": "2026-01-01",
            "source_note": "SYNTH test",
        },
    ).json()
    r = call(env, "checker", "POST", f"/tax/hsn-rates/{rate['id']}/approve", json={"revision": 1})
    assert r.status_code == 403 and code(r) == "MAKER_CHECKER_VIOLATION"
    r = call(
        env,
        "maker",
        "POST",
        "/tax/hsn-rates",
        json={
            "hsn_code": "842121",
            "gst_rate": "0.12",
            "effective_from": "2026-06-01",
            "source_note": "SYNTH overlap",
        },
    )
    assert r.status_code == 409 and code(r) == "HSN_RATE_OVERLAP"
    a = call(
        env, "checker", "POST", f"/b2b/invoices/{inv['id']}/approve", 200, json={"revision": 1}
    ).json()
    # someone other than its maker approves the 6-digit rate: the longer prefix now wins for
    # this line, so posting refuses until the invoice is re-approved
    call(env, "maker", "POST", f"/tax/hsn-rates/{rate['id']}/approve", 200, json={"revision": 1})
    r = call(
        env, "checker", "POST", f"/b2b/invoices/{inv['id']}/post", json={"revision": a["revision"]}
    )
    assert r.status_code == 409 and code(r) == "TAX_RATE_CHANGED"


@pytest.mark.req("REQ-108")
def test_credit_notes_bounds_external_numbers_and_cancellation(env):
    inv = draft(
        env,
        customer="C-003",
        invoice_discount="0",
        lines=[
            {
                "variant_id": env["variant"],
                "warehouse_id": env["warehouse"],
                "hsn": "8421",
                "qty": "10",
                "list_price": "1000",
            }
        ],
    )
    approve_and_post(env, inv)
    line = detail(env, inv["id"])["lines"][0]
    cn = call(
        env,
        "maker",
        "POST",
        "/b2b/credit-notes",
        201,
        json={
            "invoice_id": inv["id"],
            "doc_date": DAY,
            "reason": "sales_return",
            "lines": [{"invoice_line_id": line["id"], "qty": "2"}],
        },
    ).json()
    assert cn["grand_total"] == "2360.0000"  # 2 x 1000 + 18 % GST
    a = call(
        env, "checker", "POST", f"/b2b/credit-notes/{cn['id']}/approve", 200, json={"revision": 1}
    ).json()
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/credit-notes",
        json={
            "invoice_id": inv["id"],
            "doc_date": DAY,
            "reason": "sales_return",
            "lines": [{"invoice_line_id": line["id"], "qty": "9"}],
        },
    )
    assert r.status_code == 422 and code(r) == "CN_EXCEEDS_INVOICE"  # 2 approved + 9 > 10
    r = call(
        env,
        "checker",
        "POST",
        f"/b2b/credit-notes/{cn['id']}/post",
        json={"revision": a["revision"]},
    )
    assert r.status_code == 422 and code(r) == "DOC_NO_REQUIRED"
    call(
        env,
        "checker",
        "POST",
        f"/b2b/credit-notes/{cn['id']}/post",
        200,
        json={"revision": a["revision"], "doc_no": "CN-0001"},
    )
    # a posted invoice is cancelled only through a posted full-value cancellation note
    head = detail(env, inv["id"])
    r = call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{inv['id']}/cancel",
        json={"revision": head["revision"], "reason": "wrong buyer"},
    )
    assert r.status_code == 422 and code(r) == "CANCEL_REQUIRES_FULL_CREDIT_NOTE"
    other = draft(
        env,
        customer="C-003",
        invoice_discount="0",
        freight_charged="500",
        lines=[
            {
                "variant_id": env["variant"],
                "warehouse_id": env["warehouse"],
                "hsn": "8421",
                "qty": "3",
                "list_price": "999.99",
            }
        ],
    )
    approve_and_post(env, other)
    full = call(
        env,
        "maker",
        "POST",
        "/b2b/credit-notes",
        201,
        json={"invoice_id": other["id"], "doc_date": DAY, "reason": "invoice_cancellation"},
    ).json()
    a = call(
        env, "checker", "POST", f"/b2b/credit-notes/{full['id']}/approve", 200, json={"revision": 1}
    ).json()
    call(
        env,
        "checker",
        "POST",
        f"/b2b/credit-notes/{full['id']}/post",
        200,
        json={"revision": a["revision"], "doc_no": "CN-0002"},
    )
    r = call(
        env,
        "checker",
        "POST",
        f"/b2b/credit-notes/{cn['id']}/post",
        json={"revision": 3, "doc_no": "CN-0002"},
    )
    assert r.status_code in (409, 422)
    head = detail(env, other["id"])
    call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{other['id']}/cancel",
        200,
        json={
            "revision": head["revision"],
            "reason": "duplicate order",
            "credit_note_id": full["id"],
        },
    )
    assert detail(env, other["id"])["status"] == "cancelled"
    done = detail(env, other["id"])
    r = call(  # a second cancel never overwrites who cancelled, when and why
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{other['id']}/cancel",
        json={"revision": done["revision"], "reason": "again", "credit_note_id": full["id"]},
    )
    assert r.status_code == 409 and code(r) == "INVALID_STATE_TRANSITION"
    assert detail(env, other["id"]) == done
    with env["engine"].connect() as c:  # the sales fact nets the cancelled invoice to zero
        net = c.execute(
            text("""SELECT sum(taxable) FROM b2b.v_posted_sales_fact
                                WHERE doc_id = :i OR doc_id = :n"""),
            {"i": other["id"], "n": full["id"]},
        ).scalar_one()
    assert net == Decimal("0")


@pytest.mark.req("REQ-182")
def test_duplicates_of_channel_orders(env):
    with env["engine"].begin() as c:
        order = c.execute(
            text("""UPDATE ledger.order_header SET sales_channel_detail = 'draft_orders',
            external_reference = 'DO-1001' WHERE id = (SELECT id FROM ledger.order_header WHERE workspace_id = :ws
            AND channel = 'shopify' AND legal_entity_id = :e ORDER BY order_ts LIMIT 1) RETURNING order_total, order_ts"""),
            {"ws": env["workspace"], "e": env["entity"]},
        ).one()
    inv = draft(env, external_ref_type="shopify_draft_order", external_ref="do-1001")
    r = call(env, "checker", "POST", f"/b2b/invoices/{inv['id']}/approve", json={"revision": 1})
    assert r.status_code == 422 and code(r) == "B2B_DUPLICATE_OF_CHANNEL_ORDER"
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/invoices",
        json=invoice_body(env, external_ref_type="shopify_draft_order", external_ref="DO-1001"),
    )
    assert r.status_code == 409 and code(r) == "B2B_DUPLICATE_REF"
    call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{inv['id']}/dedup-override",
        200,
        json={"revision": 1, "reason": "B2B invoice is the source of truth"},
    )
    call(env, "checker", "POST", f"/b2b/invoices/{inv['id']}/approve", 200, json={"revision": 2})
    # amount/date window: same total within 3 days, no reference -> maker must acknowledge
    near = draft(
        env,
        doc_date=order.order_ts.date().isoformat(),
        invoice_discount="0",
        lines=[
            {
                "variant_id": env["variant"],
                "warehouse_id": env["warehouse"],
                "hsn": "8421",
                "qty": "1",
                "list_price": str(
                    (order.order_total / Decimal("1.18")).quantize(Decimal("0.0001"))
                ),
            }
        ],
    )
    if order.order_ts.date() >= date(2026, 4, 1):
        r = call(
            env, "checker", "POST", f"/b2b/invoices/{near['id']}/approve", json={"revision": 1}
        )
        assert r.status_code == 422 and code(r) == "DEDUP_WARNING_UNACKNOWLEDGED"
        call(
            env,
            "maker",
            "POST",
            f"/b2b/invoices/{near['id']}/acknowledge",
            200,
            json={"revision": 1},
        )
        call(
            env, "checker", "POST", f"/b2b/invoices/{near['id']}/approve", 200, json={"revision": 2}
        )


@pytest.mark.req("REQ-109")
def test_import_validate_then_commit_drafts_only(env):
    def count():
        with env["engine"].connect() as c:
            return c.execute(
                text("""SELECT (SELECT count(*) FROM b2b.invoice), (SELECT count(*) FROM b2b.invoice_line),
                                     (SELECT count(*) FROM b2b.import_batch)""")
            ).one()

    header = "invoice_key,customer_code,doc_date,place_of_supply,external_ref_type,external_ref,sku,hsn,qty,list_price,disc_pct,warehouse_code,foc,invoice_discount,freight_charged\n"
    bad = header + (
        "A,C-001,2026-10-05,33,,,SKU-NOPE,8421,2,100,0,WH-IN-FACTORY,false,0,0\n"
        "B,C-001,05/10/2026,33,,,SKU-GF-17L,84,x,100,0,WH-IN-FACTORY,false,0,0\n"
        "C,=cmd(),2026-10-05,33,,,SKU-GF-17L,8421,1,100,0,WH-IN-FACTORY,false,0,0\n"
        "D,C-001,2026-10-05,33,shopify_draft_order,DO-1001,SKU-GF-17L,8421,1,100,0,WH-IN-FACTORY,false,0,0\n"
    )
    before = count()
    out = call(
        env,
        "maker",
        "POST",
        "/b2b/import",
        200,
        json={"mode": "validate_only", "file_name": "bad.csv", "content": bad},
    ).json()
    codes = {e["code"] for e in out["errors"]}
    assert {
        "UNKNOWN_SKU",
        "INVALID_DATE",
        "INVALID_HSN",
        "INVALID_NUMBER",
        "FORMULA_REJECTED",
    } <= codes
    assert out["duplicates"] and count() == before  # validate_only writes nothing
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/import",
        json={"mode": "commit", "file_name": "bad.csv", "content": bad},
    )
    assert r.status_code == 422 and code(r) == "IMPORT_HAS_ERRORS" and count() == before
    good = header + (
        "P,C-002,2026-10-06,29,customer_po,PO-500,SKU-GF-17L,842121,4,4200,0.05,WH-IN-FACTORY,false,0,250\n"
        "P,C-002,2026-10-06,29,customer_po,PO-500,SKU-GF-17L,842121,1,4200,0,WH-IN-FACTORY,true,0,250\n"
        "Q,C-001,2026-10-07,33,,,SKU-GF-17L,8421,2,1000,0,WH-IN-FACTORY,false,100,0\n"
    )
    out = call(
        env,
        "maker",
        "POST",
        "/b2b/import",
        200,
        json={"mode": "commit", "file_name": "good.csv", "content": good},
    ).json()
    assert out["documents"] == 2 and out["already_committed"] is False
    again = call(
        env,
        "maker",
        "POST",
        "/b2b/import",
        200,
        json={"mode": "commit", "file_name": "good.csv", "content": good},
    ).json()
    assert again["already_committed"] is True
    after = count()
    assert after[0] == before[0] + 2 and after[1] == before[1] + 3 and after[2] == before[2] + 1
    items = call(env, "maker", "GET", "/b2b/invoices", 200, params={"status": "draft"}).json()[
        "items"
    ]
    assert (
        sum(1 for i in items if i["source"] == "import") == 2
    )  # drafts only, never approved or posted


@pytest.mark.req("REQ-106")
def test_customers_gstin_rules_and_masking(env):
    base = {
        "legal_entity_id": str(env["entity"]),
        "customer_code": "C-010",
        "legal_name": "Dealer 0010",
        "customer_type": "dealer",
        "state_code": "33",
        "gstin": "33SYNTH0001A1ZX",
    }
    r = call(env, "maker", "POST", "/b2b/customers", json=base)
    assert r.status_code == 422 and code(r) == "GSTIN_INVALID"  # checksum
    r = call(env, "maker", "POST", "/b2b/customers", json=base | {"gstin": "29SYNTH0002B1ZC"})
    assert r.status_code == 422 and code(r) == "GSTIN_INVALID"  # state mismatch
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/customers",
        json=base
        | {"customer_type": "intercompany", "gstin": None, "gst_registration_type": "overseas"},
    )
    assert r.status_code == 422 and code(r) == "COUNTERPARTY_REQUIRED"
    created = call(
        env,
        "maker",
        "POST",
        "/b2b/customers",
        201,
        json=base | {"gstin": None, "gst_registration_type": "unregistered"},
    ).json()
    call(
        env,
        "maker",
        "PATCH",
        f"/b2b/customers/{created['id']}",
        200,
        json={"revision": 1, "credit_terms_days": 15},
    )
    masked = call(env, "maker", "GET", "/b2b/customers", 200).json()
    row = next(c for c in masked["items"] if c["customer_code"] == "C-001")
    assert masked["unmasked"] is False and row["gstin"].startswith("33") and "•" in row["gstin"]
    clear = call(env, "checker", "GET", "/b2b/customers", 200).json()
    assert (
        next(c for c in clear["items"] if c["customer_code"] == "C-001")["gstin"]
        == "33SYNTH0001A1ZQ"
    )


@pytest.mark.req("REQ-113")
def test_compliance_flags_and_set_once_refs(env):
    settings = call(env, "maker", "GET", "/tax/masters", 200).json()["settings"]
    india = next(s for s in settings if s["legal_entity_id"] == str(env["entity"]))
    call(
        env,
        "maker",
        "PUT",
        f"/tax/entity-settings/{env['entity']}",
        200,
        json={
            "revision": india["revision"],
            "state_code": "33",
            "gstin": "33SYNTH0009Z1Z3",
            "aato_cr": "15",
        },
    )
    inv = draft(
        env,
        doc_date="2026-08-01",
        invoice_discount="0",
        lines=[
            {
                "variant_id": env["variant"],
                "warehouse_id": env["warehouse"],
                "hsn": "8421",
                "qty": "60",
                "list_price": "1000",
            }
        ],
    )
    approve_and_post(env, inv)
    flags = call(
        env, "maker", "GET", "/tax/compliance-flags", 200, params={"as_of": "2026-09-05"}
    ).json()["items"]
    mine = next(f for f in flags if f["invoice_id"] == inv["id"])
    assert {"irn_missing", "irn_late", "ewb_missing"} <= set(
        mine["flags"]
    )  # GV-115 on a posted invoice
    rev = detail(env, inv["id"])["revision"]
    call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{inv['id']}/compliance-refs",
        200,
        json={"revision": rev, "irn": "a" * 64},
    )
    r = call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{inv['id']}/compliance-refs",
        json={"revision": rev + 1, "irn": "b" * 64},
    )
    assert r.status_code == 409 and code(r) == "COMPLIANCE_REF_SET_ONCE"
    flags = call(
        env, "maker", "GET", "/tax/compliance-flags", 200, params={"as_of": "2026-09-05"}
    ).json()["items"]
    assert "irn_missing" not in next(f for f in flags if f["invoice_id"] == inv["id"])["flags"]


@pytest.mark.req("REQ-106")
@pytest.mark.req("REQ-113")
def test_masters_drafts_lut_and_settings_paths(env):
    lk = call(env, "maker", "GET", "/b2b/lookups", 200).json()
    assert any(s["doc_type"] == "invoice" for s in lk["series"]) and lk["warehouses"]
    entity = str(env["entity"])
    other = next(e["id"] for e in lk["entities"] if e["id"] != entity)
    call(
        env,
        "maker",
        "POST",
        "/b2b/territories",
        201,
        json={"legal_entity_id": entity, "code": "NORTH", "name": "North"},
    )
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/territories",
        json={"legal_entity_id": entity, "code": "NORTH", "name": "North"},
    )
    assert r.status_code == 409 and code(r) == "TERRITORY_EXISTS"
    call(
        env,
        "maker",
        "POST",
        "/b2b/salespeople",
        201,
        json={"legal_entity_id": entity, "code": "SP-02", "name": "Salesperson 02"},
    )
    call(
        env,
        "maker",
        "POST",
        "/tax/doc-series",
        201,
        json={
            "legal_entity_id": entity,
            "fy": "2027-28",
            "doc_type": "invoice",
            "prefix": "B2B/27-28/",
            "pad_width": 4,
            "numbering_mode": "internal",
        },
    )
    r = call(
        env,
        "maker",
        "POST",
        "/tax/doc-series",
        json={"legal_entity_id": entity, "fy": "2027-28", "doc_type": "invoice"},
    )
    assert r.status_code == 409 and code(r) == "DOC_SERIES_EXISTS"
    r = call(
        env,
        "maker",
        "POST",
        "/tax/doc-series",
        json={
            "legal_entity_id": entity,
            "fy": "2028-29",
            "doc_type": "invoice",
            "prefix": "ABCDEFGHIJ/",
            "pad_width": 9,
        },
    )
    assert r.status_code == 422 and code(r) == "DOC_NO_INVALID"
    # customers: duplicate code, stale revision, on hold blocks drafts, entity without a B2B store
    cust = call(env, "maker", "GET", "/b2b/customers", 200).json()["items"]
    c2 = next(c for c in cust if c["customer_code"] == "C-002")
    r = call(
        env,
        "maker",
        "PATCH",
        f"/b2b/customers/{c2['id']}",
        json={"revision": c2["revision"], "customer_code": "C-001"},
    )
    assert r.status_code == 409 and code(r) == "CUSTOMER_EXISTS"
    r = call(
        env,
        "maker",
        "PATCH",
        f"/b2b/customers/{c2['id']}",
        json={"revision": 99, "legal_name": "X"},
    )
    assert r.status_code == 409 and code(r) == "REVISION_CONFLICT"
    abroad = call(
        env,
        "maker",
        "POST",
        "/b2b/customers",
        201,
        json={
            "legal_entity_id": other,
            "customer_code": "C-020",
            "legal_name": "Overseas 0020",
            "customer_type": "dealer",
            "gst_registration_type": "overseas",
            "country": "GB",
        },
    ).json()
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/invoices",
        json=invoice_body(env) | {"customer_id": abroad["id"]},
    )
    assert r.status_code == 422 and code(r) == "B2B_STORE_MISSING"
    hold = call(
        env,
        "maker",
        "POST",
        "/b2b/customers",
        201,
        json={
            "legal_entity_id": entity,
            "customer_code": "C-021",
            "legal_name": "Dealer 0021",
            "customer_type": "dealer",
            "gst_registration_type": "unregistered",
            "state_code": "33",
        },
    ).json()
    call(
        env,
        "maker",
        "PATCH",
        f"/b2b/customers/{hold['id']}",
        200,
        json={"revision": 1, "status": "on_hold"},
    )
    r = call(
        env, "maker", "POST", "/b2b/invoices", json=invoice_body(env) | {"customer_id": hold["id"]}
    )
    assert r.status_code == 422 and code(r) == "CUSTOMER_INACTIVE"
    # drafts: edit, delete; approved -> reopen clears the checker; drafts cancel without a note
    inv = draft(env)
    body = invoice_body(env, invoice_discount="0") | {"revision": 1}
    body["lines"] = body["lines"][:1]
    call(env, "maker", "PUT", f"/b2b/invoices/{inv['id']}", 200, json=body)
    assert detail(env, inv["id"])["taxable_total"] == "9000.0000"
    a = call(
        env, "checker", "POST", f"/b2b/invoices/{inv['id']}/approve", 200, json={"revision": 2}
    ).json()
    call(
        env,
        "maker",
        "POST",
        f"/b2b/invoices/{inv['id']}/reopen",
        200,
        json={"revision": a["revision"]},
    )
    again = detail(env, inv["id"])
    assert again["status"] == "draft" and again["checker_id"] is None
    call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{inv['id']}/cancel",
        200,
        json={"revision": again["revision"], "reason": "not needed"},
    )
    gone = draft(env)
    call(env, "maker", "DELETE", f"/b2b/invoices/{gone['id']}", 204, params={"revision": 1})
    assert call(env, "maker", "GET", f"/b2b/invoices/{gone['id']}").status_code == 404
    # SEZ under LUT: zero-rated only with a LUT valid on the invoice date
    sez = draft(env, export_mode="sez_lut")
    r = call(env, "checker", "POST", f"/b2b/invoices/{sez['id']}/approve", json={"revision": 1})
    assert r.status_code == 422 and code(r) == "LUT_MISSING"
    r = call(
        env,
        "maker",
        "POST",
        "/tax/lut",
        json={
            "legal_entity_id": entity,
            "lut_ref": "SYNTH-LUT-1",
            "valid_from": "2026-04-01",
            "valid_to": "2026-03-31",
        },
    )
    assert r.status_code == 400
    call(
        env,
        "maker",
        "POST",
        "/tax/lut",
        201,
        json={
            "legal_entity_id": entity,
            "lut_ref": "SYNTH-LUT-1",
            "valid_from": "2026-04-01",
            "valid_to": "2027-03-31",
        },
    )
    r = call(
        env,
        "maker",
        "POST",
        "/tax/lut",
        json={
            "legal_entity_id": entity,
            "lut_ref": "SYNTH-LUT-2",
            "valid_from": "2026-05-01",
            "valid_to": "2027-03-31",
        },
    )
    assert r.status_code == 409 and code(r) == "LUT_EXISTS"
    call(env, "checker", "POST", f"/b2b/invoices/{sez['id']}/approve", 200, json={"revision": 1})
    z = detail(env, sez["id"])
    assert (
        z["supply_type"] == "sez_lut"
        and z["igst_total"] == z["cgst_total"] == "0.0000"
        and z["grand_total"] == z["taxable_total"]
    )
    # settings and seed rates
    masters = call(env, "maker", "GET", "/tax/masters", 200).json()
    india = next(s for s in masters["settings"] if s["legal_entity_id"] == entity)
    r = call(
        env,
        "maker",
        "PUT",
        f"/tax/entity-settings/{entity}",
        json={"revision": india["revision"], "state_code": "33", "gstin": "33SYNTH0009Z1Z4"},
    )
    assert r.status_code == 422 and code(r) == "GSTIN_INVALID"
    r = call(
        env,
        "maker",
        "PUT",
        f"/tax/entity-settings/{entity}",
        json={"revision": 0, "state_code": "33"},
    )
    assert r.status_code == 409
    r = call(env, "maker", "PUT", f"/tax/entity-settings/{uuid4()}", json={"state_code": "33"})
    assert r.status_code == 404
    first = call(env, "maker", "POST", "/tax/hsn-rates/seed", 201).json()["proposed"]
    assert (
        call(env, "maker", "POST", "/tax/hsn-rates/seed", 201).json()["proposed"] == 0
        and first >= 0
    )
    assert "invoice_key" in call(env, "maker", "GET", "/b2b/import", 200).json()["template"]
    unknown = call(env, "maker", "GET", "/tax/compliance-flags", 200).json()["items"]
    assert all(isinstance(f["flags"], list) for f in unknown)


def _customer(env, code, **extra):
    body = {
        "legal_entity_id": str(env["entity"]),
        "customer_code": code,
        "legal_name": f"Buyer {code}",
        "customer_type": "institution",
        "gst_registration_type": "unregistered",
        "state_code": "27",
    } | extra
    return call(env, "maker", "POST", "/b2b/customers", 201, json=body).json()["id"]


def _posted(env, customer_id, qty="10", price="1000", **extra):
    body = (
        invoice_body(
            env,
            invoice_discount="0",
            lines=[
                {
                    "variant_id": env["variant"],
                    "warehouse_id": env["warehouse"],
                    "hsn": "8421",
                    "qty": qty,
                    "list_price": price,
                }
            ],
        )
        | {"customer_id": customer_id}
        | extra
    )
    inv = call(env, "maker", "POST", "/b2b/invoices", 201, json=body).json()
    return inv | approve_and_post(env, inv)


def _row(env, inv_id, as_of):
    out = call(env, "maker", "GET", "/b2b/receivables", 200, params={"as_of": as_of}).json()
    return out, next(r for r in out["invoices"] if r["id"] == inv_id)


@pytest.mark.req("REQ-110")
def test_receivables_tds_aging_msme_and_reversal(env):
    cust = _customer(env, "C-030", tds_194q_deductor=True)
    inv = _posted(env, cust)  # 10 x 1000 + 18 % IGST (MH) = 11,800.00
    receipt = call(
        env,
        "maker",
        "POST",
        "/b2b/receipts",
        201,
        json={
            "customer_id": cust,
            "receipt_date": "2026-10-20",
            "mode": "bank_transfer",
            "amount_received": "9000",
            "tds_withheld": "10",
            "bank_charges": "50",
            "allocations": [
                {"invoice_id": inv["id"], "amount": "9000", "tds": "10", "bank_charges": "50"}
            ],
        },
    ).json()
    out, row = _row(env, inv["id"], "2026-11-25")
    assert (row["outstanding"], row["age_days"], row["bucket"], row["days_overdue"]) == (
        "2740.0000",
        51,
        "46-60",
        21,
    )
    assert (
        row["msme_flag"] is None and out["udyam_unknown"] is True
    )  # seller Udyam unknown -> UNKNOWN, never true
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/receipts",
        json={
            "customer_id": cust,
            "receipt_date": "2026-10-21",
            "mode": "upi",
            "amount_received": "5000",
            "allocations": [{"invoice_id": inv["id"], "amount": "5000"}],
        },
    )
    assert r.status_code == 422 and code(r) == "ALLOCATION_EXCEEDS_OUTSTANDING"
    fifo = call(
        env,
        "maker",
        "POST",
        "/b2b/receipts",
        201,
        json={
            "customer_id": cust,
            "receipt_date": "2026-10-22",
            "mode": "cash",
            "amount_received": "1000",
        },
    ).json()
    assert fifo["allocations"][0]["invoice_id"] == inv["id"] and fifo["unallocated"] == "0.0000"
    _, row = _row(env, inv["id"], "2026-11-25")
    assert row["outstanding"] == "1740.0000"
    call(
        env,
        "checker",
        "POST",
        f"/b2b/receipts/{receipt['id']}/reverse",
        201,
        json={"reason": "cheque bounced"},
    )
    r = call(
        env, "checker", "POST", f"/b2b/receipts/{receipt['id']}/reverse", json={"reason": "again"}
    )
    assert r.status_code == 409
    out, row = _row(env, inv["id"], "2026-11-25")
    assert row["outstanding"] == "10800.0000"
    customer = next(c for c in out["customers"] if c["customer_id"] == cust)
    assert (
        customer["dso"] is not None
        and Decimal(customer["ecl"]) > 0
        and customer["buckets"]["46-60"] == "10800.0000"
    )
    settings = call(env, "maker", "GET", "/tax/masters", 200).json()["settings"]
    india = next(s for s in settings if s["legal_entity_id"] == str(env["entity"]))
    call(
        env,
        "maker",
        "PUT",
        f"/tax/entity-settings/{env['entity']}",
        200,
        json={
            "revision": india["revision"],
            "state_code": "33",
            "gstin": "33SYNTH0009Z1Z3",
            "aato_cr": india["aato_cr"],
            "udyam_registered": True,
        },
    )
    _, row = _row(env, inv["id"], "2026-11-25")
    assert row["msme_flag"] is True  # 51 days > min(30, 45) and money still owed


@pytest.mark.req("REQ-111")
def test_export_invoice_fx_realisation(env):
    cust = _customer(
        env,
        "C-031",
        customer_type="dealer",
        gst_registration_type="overseas",
        state_code=None,
        country="US",
    )
    lut = call(
        env,
        "maker",
        "POST",
        "/tax/lut",
        json={
            "legal_entity_id": str(env["entity"]),
            "lut_ref": "SYNTH-LUT-EXP",
            "valid_from": "2026-04-01",
            "valid_to": "2027-03-31",
        },
    )
    assert lut.status_code in (201, 409)
    inv = _posted(
        env,
        cust,
        qty="10",
        price="1000",
        export_mode="export_lut",
        currency="USD",
        fx_rate="83.5",
        doc_date="2026-07-10",
    )
    d = detail(env, inv["id"])
    assert (d["doc_type"], d["currency"], d["igst_total"], d["grand_total"]) == (
        "export_invoice",
        "USD",
        "0.0000",
        "10000.0000",
    )
    assert d["realisation_due_date"] == "2027-04-10" and inv["doc_no"].startswith("EXP/26-27/")
    # CALC-102 (audit 2026-12-22): the e-way-bill threshold is compared in INR (10,000 USD x
    # 83.5 = 835,000 > 50,000), not against the document-currency figure
    ewb = call(env, "maker", "GET", "/tax/compliance-flags", 200).json()["items"]
    assert "ewb_missing" in next(f for f in ewb if f["invoice_id"] == inv["id"])["flags"]
    # CALC-099 (audit 2026-12-22): a foreign-currency receipt never assumes a rate of 1
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/receipts",
        json={
            "customer_id": cust,
            "receipt_date": "2026-09-01",
            "mode": "bank_transfer",
            "amount_received": "10000",
            "currency": "USD",
        },
    )
    assert r.status_code == 422 and code(r) == "FX_RATE_REQUIRED"
    paid = call(
        env,
        "maker",
        "POST",
        "/b2b/receipts",
        201,
        json={
            "customer_id": cust,
            "receipt_date": "2026-09-01",
            "mode": "bank_transfer",
            "amount_received": "10000",
            "currency": "USD",
            "fx_rate": "84.1",
        },
    ).json()
    assert (
        paid["allocations"][0]["fx_gain_loss"] == "6000.0000"
    )  # GV-112 through the API, never Sales
    _, row = _row(env, inv["id"], "2026-09-02")
    assert row["outstanding"] == "0.0000"
    rev = detail(env, inv["id"])["revision"]
    call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{inv['id']}/compliance-refs",
        200,
        json={
            "revision": rev,
            "shipping_bill_no": "SYNTH-SB-1",
            "shipping_bill_date": "2026-07-12",
            "port_code": "INMAA1",
        },
    )


@pytest.mark.req("REQ-114")
def test_stock_deduction_on_dispatch_and_sellable_return(env):
    policy = call(env, "maker", "GET", "/b2b/policy", 200).json()["items"]
    mine = next(p for p in policy if p["legal_entity_id"] == str(env["entity"]))
    call(
        env,
        "checker",
        "PUT",
        f"/b2b/policy/{env['entity']}",
        200,
        json={
            "revision": mine["revision"],
            "dso_window_days": 90,
            "stock_deduction": True,
            "ecl_matrix": mine["ecl_matrix"],
        },
    )
    inv = _posted(env, str(env["customers"]["C-001"]), qty="7")
    line = detail(env, inv["id"])["lines"][0]
    cn = call(
        env,
        "maker",
        "POST",
        "/b2b/credit-notes",
        201,
        json={
            "invoice_id": inv["id"],
            "doc_date": DAY,
            "reason": "sales_return",
            "restock": True,
            "lines": [{"invoice_line_id": line["id"], "qty": "2"}],
        },
    ).json()
    a = call(
        env, "checker", "POST", f"/b2b/credit-notes/{cn['id']}/approve", 200, json={"revision": 1}
    ).json()
    call(
        env,
        "checker",
        "POST",
        f"/b2b/credit-notes/{cn['id']}/post",
        200,
        json={"revision": a["revision"], "doc_no": "CN-STOCK-1"},
    )
    with env["engine"].connect() as c:
        moves = c.execute(
            text("""SELECT kind, qty FROM inv.stock_movement WHERE workspace_id = :ws
                                  AND (reference = :a OR reference = :b) ORDER BY kind"""),
            {"ws": env["workspace"], "a": f"B2B {inv['doc_no']}", "b": "B2B return CN-STOCK-1"},
        ).all()
    assert [tuple(m) for m in moves] == [("adjust", 2), ("removed", 7)]
    call(
        env,
        "checker",
        "PUT",
        f"/b2b/policy/{env['entity']}",
        200,
        json={
            "revision": (mine["revision"] or 0) + 1,
            "dso_window_days": 90,
            "stock_deduction": False,
            "ecl_matrix": mine["ecl_matrix"],
        },
    )


@pytest.mark.req("REQ-115")
@pytest.mark.req("REQ-182")
def test_b2b_in_profit_commission_and_elimination(env):
    window = {"period": "custom", "from": "2026-10-01", "to": "2026-10-31", "currency": "INR"}
    with env["engine"].connect() as c:
        expected = c.execute(
            text("""SELECT sum(taxable * fx_rate), count(DISTINCT doc_id) FILTER (WHERE doc_kind = 'invoice')
                                     FROM b2b.v_posted_sales_fact WHERE workspace_id = :ws AND day BETWEEN '2026-10-01' AND '2026-10-31'
                                     AND counterparty_legal_entity_id IS NULL"""),
            {"ws": env["workspace"]},
        ).one()
    m = call(
        env, "maker", "GET", "/profit/summary", 200, params=window | {"channel": "b2b"}
    ).json()["metrics"]
    assert (
        Decimal(m["net_sales"]["amount"]) == expected[0] and m["orders"] == expected[1]
    )  # CALC-095 in the P&L
    whole = call(
        env,
        "maker",
        "GET",
        "/profit/summary",
        200,
        params={"period": "all", "channel": "b2b", "currency": "INR"},
    ).json()
    assert whole["metrics"]["orders"] >= expected[1]  # "all" starts at the first B2B document
    # intercompany: an ordinary sale in the India view, eliminated where both group entities are in view
    lk = call(env, "maker", "GET", "/b2b/lookups", 200).json()
    uk = next(e["id"] for e in lk["entities"] if e["id"] != str(env["entity"]))
    ic = _customer(
        env,
        "C-032",
        customer_type="intercompany",
        counterparty_legal_entity_id=uk,
        gst_registration_type="overseas",
        state_code=None,
        country="GB",
    )
    _posted(env, ic, qty="3", price="2000", export_mode="export_lut", currency="INR")
    india = call(
        env, "maker", "GET", "/profit/summary", 200, params=window | {"entity": str(env["entity"])}
    ).json()["metrics"]
    group = call(env, "maker", "GET", "/profit/summary", 200, params=window).json()["metrics"]
    b2b_india = call(
        env,
        "maker",
        "GET",
        "/profit/summary",
        200,
        params=window | {"entity": str(env["entity"]), "channel": "b2b"},
    ).json()["metrics"]
    b2b_group = call(
        env, "maker", "GET", "/profit/summary", 200, params=window | {"channel": "b2b"}
    ).json()["metrics"]
    assert Decimal(b2b_india["net_sales"]["amount"]) - Decimal(
        b2b_group["net_sales"]["amount"]
    ) == Decimal("6000")
    assert india["orders"] > 0 and group["orders"] > 0
    # commission on invoiced net sales (CALC-103) and contribution per salesperson (CALC-097)
    sp = next(s["id"] for s in lk["salespeople"] if s["code"] == "SP-01")
    call(
        env,
        "checker",
        "POST",
        "/b2b/commission-rules",
        201,
        json={
            "legal_entity_id": str(env["entity"]),
            "salesperson_id": sp,
            "basis": "invoiced",
            "rate": "0.02",
            "valid_from": "2026-04-01",
        },
    )
    perf = call(
        env,
        "maker",
        "GET",
        "/b2b/performance",
        200,
        params={"from": "2026-10-01", "to": "2026-10-31"},
    ).json()
    row = next(r for r in perf["items"] if r["label"] == "Salesperson 01")
    assert Decimal(row["commission"]) == (Decimal(row["net_sales"]) * Decimal("0.02")).quantize(
        Decimal("0.0001")
    )
    assert row["contribution"] is not None and row["realisation"] is not None
    # a checker override makes the B2B invoice the source of truth: the draft order leaves Shopify sales
    with env["engine"].begin() as c:
        c.execute(
            text("""UPDATE ledger.order_header SET sales_channel_detail = 'draft_orders', external_reference = 'DO-2002'
            WHERE id = (SELECT id FROM ledger.order_header WHERE workspace_id = :ws AND channel = 'shopify' AND legal_entity_id = :e
                        AND order_ts >= '2026-10-02' ORDER BY order_ts LIMIT 1)"""),
            {"ws": env["workspace"], "e": env["entity"]},
        )
    before = call(
        env, "maker", "GET", "/profit/summary", 200, params=window | {"channel": "shopify"}
    ).json()["metrics"]["orders"]
    dup = draft(env, external_ref_type="shopify_draft_order", external_ref="DO-2002")
    call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{dup['id']}/dedup-override",
        200,
        json={"revision": 1, "reason": "B2B is the record"},
    )
    approve_and_post(env, dup | {"revision": 2})
    after = call(
        env, "maker", "GET", "/profit/summary", 200, params=window | {"channel": "shopify"}
    ).json()["metrics"]["orders"]
    assert after == before - 1  # a sale is never counted twice


@pytest.mark.req("REQ-107")
def test_demo_seed_posts_documents_through_the_workflow(env):
    """The demo B2B seed uses the same draft -> approve -> post path (maker != checker)."""
    from app.b2b.service.demo import seed_b2b_documents

    workspace = uuid4()
    with env["engine"].begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH b2b seed',false)"),
            {"id": workspace},
        )
        seed_demo(c, workspace, date(2026, 10, 20), days=30)
        seed_inventory(c, workspace, date(2026, 10, 20), days=30)
        seed_b2b(c, workspace, env["users"]["maker"], env["users"]["checker"])
        made = seed_b2b_documents(
            c, workspace, env["users"]["maker"], env["users"]["checker"], date(2026, 10, 20)
        )
        again = seed_b2b_documents(
            c, workspace, env["users"]["maker"], env["users"]["checker"], date(2026, 10, 20)
        )
        posted = c.execute(
            text("""SELECT count(*), count(*) FILTER (WHERE maker_id <> checker_id)
                                   FROM b2b.invoice WHERE workspace_id = :ws AND status = 'posted'"""),
            {"ws": workspace},
        ).one()
    assert made == [f"B2B/26-27/{n:04d}" for n in range(1, 9)] and again == []
    assert tuple(posted) == (8, 8)


def _price_list(env, code, items, who="maker", expect=201, **extra):
    body = {
        "legal_entity_id": str(env["entity"]),
        "code": code,
        "name": f"SYNTH list {code}",
        "valid_from": "2026-04-01",
        "items": items,
    } | extra
    return call(env, who, "POST", "/b2b/price-lists", expect, json=body)


def _quote(env, customer, qty, day=DAY):
    params = {"customer_id": customer, "variant_id": env["variant"], "qty": qty, "doc_date": day}
    return call(env, "maker", "GET", "/b2b/price-lists/quote", 200, params=params).json()["price"]


@pytest.mark.req("REQ-106")
def test_price_lists_crud_tiers_and_invoice_fill(env):
    """F-M01: price lists with quantity tiers (ex-GST, NUMERIC + currency, 4-dp strings); a
    customer references one and invoice entry fills an empty list price from it on the
    document date, while an explicit price wins. Writes are revisioned and audited."""
    v = env["variant"]
    tiers = [
        {"variant_id": v, "min_qty": "1", "list_price": "1000"},
        {"variant_id": v, "min_qty": "10", "list_price": "900", "max_disc_pct": "0.05"},
    ]
    pl = _price_list(env, "PL-DIST", tiers).json()
    assert pl["revision"] == 1
    r = _price_list(env, "PL-DIST", tiers, expect=409)
    assert code(r) == "PRICE_LIST_EXISTS"
    r = _price_list(env, "PL-DUP", [tiers[0], tiers[0]], expect=409)
    assert code(r) == "PRICE_LIST_ITEM_DUPLICATE"
    r = _price_list(env, "PL-BAD", tiers, expect=400, valid_to="2026-01-01")
    assert code(r) == "VALIDATION_ERROR"
    r = _price_list(
        env, "PL-NOPE", tiers, who="checker", expect=404
    )  # b2b.write edits (404: no grant)
    listed = call(env, "maker", "GET", "/b2b/price-lists", 200).json()["items"]
    mine = next(x for x in listed if x["id"] == pl["id"])
    assert mine["currency"] == "INR" and [
        (i["min_qty"], i["list_price"]) for i in mine["items"]
    ] == [
        ("1.0000", "1000.0000"),
        ("10.0000", "900.0000"),
    ]
    lk = call(env, "maker", "GET", "/b2b/lookups", 200).json()
    uk = next(e["id"] for e in lk["entities"] if e["id"] != str(env["entity"]))
    other = _price_list(env, "PL-UK", tiers, legal_entity_id=uk).json()
    body = {
        "legal_entity_id": str(env["entity"]),
        "customer_code": "C-040",
        "legal_name": "Buyer C-040",
        "customer_type": "dealer",
        "gst_registration_type": "unregistered",
        "state_code": "27",
    }
    r = call(
        env, "maker", "POST", "/b2b/customers", 422, json=body | {"price_list_id": other["id"]}
    )
    assert code(r) == "PRICE_LIST_INVALID"
    cust = call(
        env, "maker", "POST", "/b2b/customers", 201, json=body | {"price_list_id": pl["id"]}
    ).json()["id"]
    row = next(
        c
        for c in call(env, "maker", "GET", "/b2b/customers", 200).json()["items"]
        if c["id"] == cust
    )
    assert row["price_list_id"] == pl["id"] and row["price_list"] == "PL-DIST"
    # tiers: highest min_qty <= qty on the document date; nothing before the list starts
    assert _quote(env, cust, "5")["list_price"] == "1000.0000"
    assert (_quote(env, cust, "12")["list_price"], _quote(env, cust, "12")["min_qty"]) == (
        "900.0000",
        "10.0000",
    )
    assert _quote(env, cust, "12", day="2026-03-31") is None
    line = {"variant_id": v, "warehouse_id": env["warehouse"], "hsn": "8421"}
    inv = call(
        env,
        "maker",
        "POST",
        "/b2b/invoices",
        201,
        json={
            "customer_id": cust,
            "doc_date": DAY,
            "lines": [line | {"qty": "12"}, line | {"qty": "2", "list_price": "950"}],
        },
    ).json()
    detail = call(env, "maker", "GET", f"/b2b/invoices/{inv['id']}", 200).json()
    assert [ln["list_price"] for ln in detail["lines"]] == ["900.0000", "950.0000"]
    assert detail["price_list_id"] == pl["id"] and detail["taxable_total"] == "12700.0000"
    plain = _customer(env, "C-041")
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/invoices",
        422,
        json={"customer_id": plain, "doc_date": DAY, "lines": [line | {"qty": "1"}]},
    )
    assert code(r) == "LIST_PRICE_REQUIRED"
    # revisioned replace: stale revision refused, then the new tier applies
    update = {
        "code": "PL-DIST",
        "name": "SYNTH distributor list",
        "valid_from": "2026-04-01",
        "items": [tiers[0], tiers[1] | {"list_price": "880"}],
    }
    r = call(
        env, "maker", "PUT", f"/b2b/price-lists/{pl['id']}", 409, json=update | {"revision": 7}
    )
    assert code(r) == "REVISION_CONFLICT"
    upd = call(
        env, "maker", "PUT", f"/b2b/price-lists/{pl['id']}", 200, json=update | {"revision": 1}
    ).json()
    assert upd["revision"] == 2 and _quote(env, cust, "12")["list_price"] == "880.0000"
    call(env, "maker", "DELETE", f"/b2b/price-lists/{pl['id']}", 409, params={"revision": 1})
    call(env, "maker", "DELETE", f"/b2b/price-lists/{pl['id']}", 204, params={"revision": 2})
    assert _quote(env, cust, "12") is None  # a deleted list no longer fills
    assert pl["id"] not in {
        x["id"] for x in call(env, "maker", "GET", "/b2b/price-lists", 200).json()["items"]
    }
    with env["engine"].connect() as c:
        actions = set(
            c.execute(
                text(
                    "SELECT action FROM platform.audit_log WHERE workspace_id = :ws AND action LIKE 'b2b.price_list%'"
                ),
                {"ws": env["workspace"]},
            ).scalars()
        )
        kept = c.execute(
            text("SELECT count(*) FROM b2b.price_list_item WHERE price_list_id = :pl"),
            {"pl": pl["id"]},
        ).scalar_one()
    assert actions == {"b2b.price_list_created", "b2b.price_list_updated", "b2b.price_list_deleted"}
    assert kept == 4  # replaced items are retired, never removed


@pytest.mark.req("REQ-110")
def test_tds_certificate_per_customer_quarter(env):
    """F-M05 / CALC-098 (owner decision 2026-12-17): one certificate (number, date, amount) per
    customer x Indian FY quarter clears the EXPECTED TDS on that customer's receipts dated in the
    quarter; RECEIVED when the amount equals the TDS withheld, MISMATCH with the difference
    otherwise. Recorded once and audited; reversed receipts owe nothing; per-receipt references
    recorded before the change stay readable and still count as RECEIVED."""
    cust = _customer(env, "C-042", tds_194q_deductor=True)
    inv = _posted(env, cust)

    def receipt(tds, day, customer=cust, invoice=inv):
        body = {
            "customer_id": customer,
            "receipt_date": day,
            "mode": "bank_transfer",
            "amount_received": "1000",
            "tds_withheld": tds,
            "allocations": [{"invoice_id": invoice["id"], "amount": "1000", "tds": tds}],
        }
        return call(env, "maker", "POST", "/b2b/receipts", 201, json=body).json()["id"]

    def state():
        out = call(env, "maker", "GET", "/b2b/receivables", 200).json()
        quarters = {(q["customer_id"], q["fy"], q["quarter"]): q for q in out["tds_quarters"]}
        return out["tds"], quarters, {r["id"]: r for r in out["receipts"]}

    def certify(quarter, amount, fy="2026-27", customer=cust, who="maker", expect=201):
        body = {
            "customer_id": customer,
            "fy": fy,
            "quarter": quarter,
            "certificate_no": f"SYNTH16A-Q{quarter}",
            "certificate_date": "2027-02-15",
            "amount": amount,
        }
        return call(env, who, "POST", "/b2b/tds-certificates", expect, json=body)

    before, _, _ = state()
    oct_r, nov_r = receipt("12.5", "2026-10-20"), receipt("7.5", "2026-11-05")
    jan_r = receipt("5", "2027-01-10")
    bounced = receipt("5", "2026-12-01")
    call(
        env, "checker", "POST", f"/b2b/receipts/{bounced}/reverse", 201, json={"reason": "bounced"}
    )
    totals, quarters, receipts = state()
    q3, q4 = quarters[(cust, "2026-27", 3)], quarters[(cust, "2026-27", 4)]
    assert (q3["tds_withheld"], q3["receipts"], q3["status"], q3["difference"]) == (
        "20.0000",
        2,
        "EXPECTED",
        None,
    )  # the reversed receipt is not owed
    assert q4["status"] == "EXPECTED" and receipts[oct_r]["tds_status"] == "EXPECTED"
    assert receipts[bounced]["tds_status"] is None
    assert Decimal(totals["expected"]) - Decimal(before["expected"]) == Decimal("25")

    assert certify(3, "20").json()["quarter"] == 3
    certify(4, "4")
    totals, quarters, receipts = state()
    q3, q4 = quarters[(cust, "2026-27", 3)], quarters[(cust, "2026-27", 4)]
    assert (q3["status"], q3["difference"], q3["certificate_no"], q3["certificate_amount"]) == (
        "RECEIVED",
        "0.0000",
        "SYNTH16A-Q3",
        "20.0000",
    )
    assert (q4["status"], q4["difference"]) == ("MISMATCH", "-1.0000")
    assert [receipts[r]["tds_status"] for r in (oct_r, nov_r, jan_r)] == [
        "RECEIVED",
        "RECEIVED",
        "MISMATCH",
    ]
    assert totals["expected"] == before["expected"]
    assert Decimal(totals["received"]) - Decimal(before["received"]) == Decimal("25")
    # a certificate for a quarter without TDS shows the whole amount as the difference
    certify(1, "3")
    q1 = state()[1][(cust, "2026-27", 1)]
    assert (q1["tds_withheld"], q1["status"], q1["difference"]) == ("0.0000", "MISMATCH", "3.0000")

    assert code(certify(3, "20", expect=409)) == "TDS_CERTIFICATE_SET_ONCE"
    assert code(certify(2, "1", fy="2026-28", expect=400)) == "VALIDATION_ERROR"
    certify(2, "1", fy="2026-27x", expect=400)
    certify(2, "1", customer=str(uuid4()), expect=404)
    certify(2, "1", who="checker", expect=404)  # b2b.write records certificates

    # a per-receipt reference recorded before the change (0030 rows) still reads RECEIVED
    other = _customer(env, "C-044", tds_194q_deductor=True)
    legacy = receipt("3", "2026-10-25", customer=other, invoice=_posted(env, other))
    with env["engine"].begin() as c:
        c.execute(
            text("""INSERT INTO b2b.tds_certificate (workspace_id, receipt_id, form, certificate_ref,
                    certificate_date, recorded_by) VALUES (:ws, :r, '16A', 'SYNTHOLD01', '2027-01-15', :u)"""),
            {"ws": env["workspace"], "r": legacy, "u": env["users"]["maker"]},
        )
    _, quarters, receipts = state()
    assert quarters[(other, "2026-27", 3)]["status"] == "RECEIVED"
    assert (receipts[legacy]["tds_status"], receipts[legacy]["certificate_ref"]) == (
        "RECEIVED",
        "SYNTHOLD01",
    )
    with env["engine"].connect() as c:
        audited = c.execute(
            text("""SELECT count(*) FROM platform.audit_log WHERE workspace_id = :ws
                    AND action = 'b2b.tds_certificate_recorded' AND entity_id = :c"""),
            {"ws": env["workspace"], "c": cust},
        ).scalar_one()
    assert audited == 3


@pytest.mark.req("REQ-106")
def test_discount_above_list_maximum_needs_a_reason(env):
    """Owner decision 2026-12-17: a line discount above the price-list tier's max_disc_pct is
    accepted only with a typed reason (one per document), stored on the draft, audited and shown
    to the checker; at or below the maximum no reason is needed or kept. Maker != checker stays."""
    v = env["variant"]
    pl = _price_list(
        env,
        "PL-MAXD",
        [{"variant_id": v, "min_qty": "1", "list_price": "1000", "max_disc_pct": "0.05"}],
    ).json()
    cust = _customer(env, "C-045", price_list_id=pl["id"])
    line = {"variant_id": v, "warehouse_id": env["warehouse"], "hsn": "8421", "qty": "2"}

    def body(*discs, **extra):
        return {
            "customer_id": cust,
            "doc_date": DAY,
            "lines": [line | {"disc_pct": d} for d in discs],
        } | extra

    r = call(env, "maker", "POST", "/b2b/invoices", 422, json=body("0.05", "0.1"))
    assert code(r) == "DISCOUNT_REASON_REQUIRED" and r.json()["error"]["details"] == {"lines": [2]}
    r = call(env, "maker", "POST", "/b2b/invoices", 422, json=body("0.1", discount_reason="   "))
    assert code(r) == "DISCOUNT_REASON_REQUIRED"
    # an explicit list price is still held to the tier's maximum
    explicit = body("0.1") | {"lines": [line | {"disc_pct": "0.1", "list_price": "1200"}]}
    assert code(call(env, "maker", "POST", "/b2b/invoices", 422, json=explicit)) == (
        "DISCOUNT_REASON_REQUIRED"
    )
    reason = "SYNTH festival scheme agreed by sales head"
    inv = call(
        env, "maker", "POST", "/b2b/invoices", 201, json=body("0.1", discount_reason=reason)
    ).json()
    assert inv["discount_reason"] == reason
    d = call(env, "checker", "GET", f"/b2b/invoices/{inv['id']}", 200).json()
    assert d["discount_reason"] == reason
    listed = call(env, "checker", "GET", "/b2b/invoices", 200, params={"status": "draft"}).json()
    assert next(i for i in listed["items"] if i["id"] == inv["id"])["discount_reason"] == reason
    with env["engine"].connect() as c:
        after = c.execute(
            text("""SELECT after FROM platform.audit_log WHERE workspace_id = :ws
                    AND action = 'b2b.invoice_drafted' AND entity_id = :id"""),
            {"ws": env["workspace"], "id": inv["id"]},
        ).scalar_one()
    assert after == {"discount_reason": reason}
    approved = call(
        env, "checker", "POST", f"/b2b/invoices/{inv['id']}/approve", 200, json={"revision": 1}
    ).json()
    assert approved["revision"] == 2
    # at the maximum: no reason needed, and a typed one is not kept
    ok = call(
        env, "maker", "POST", "/b2b/invoices", 201, json=body("0.05", discount_reason=reason)
    ).json()
    assert ok["discount_reason"] is None
    # editing a draft re-checks: lowering the discount clears the stored reason
    big = call(
        env, "maker", "POST", "/b2b/invoices", 201, json=body("0.2", discount_reason=reason)
    ).json()
    r = call(
        env, "maker", "PUT", f"/b2b/invoices/{big['id']}", 422, json=body("0.2") | {"revision": 1}
    )
    assert code(r) == "DISCOUNT_REASON_REQUIRED"
    upd = call(
        env, "maker", "PUT", f"/b2b/invoices/{big['id']}", 200, json=body("0") | {"revision": 1}
    ).json()
    assert upd["discount_reason"] is None
    assert (
        call(env, "maker", "GET", f"/b2b/invoices/{big['id']}", 200).json()["discount_reason"]
        is None
    )


def _import(env, content, mode="validate_only", expect=200, name="prices.csv"):
    body = {
        "legal_entity_id": str(env["entity"]),
        "mode": mode,
        "file_name": name,
        "content": content,
    }
    return call(env, "maker", "POST", "/b2b/price-lists/import", expect, json=body)


@pytest.mark.req("REQ-106")
def test_price_list_import_validate_then_commit(env):
    """REQ-106 / owner decision 2026-12-17: price-list CSV import. validate_only returns row
    errors and writes nothing (no audit); commit creates missing lists and puts tiers, replacing
    the live tier with the same list + SKU + min qty + valid_from (retired, never removed), bumps
    the list revision, writes one audit row and is idempotent per file. Prices are ex-GST: a
    tax-inclusive list is refused on create and on import. Limits: 1 MB / 5,000 rows, 200 errors."""
    v = env["variant"]
    tier = {"variant_id": v, "min_qty": "1", "list_price": "1000"}
    r = _price_list(env, "PL-INCL", [tier], expect=400, tax_inclusive=True)
    assert (
        code(r) == "VALIDATION_ERROR" and "tax_inclusive" in r.json()["error"]["details"]["fields"]
    )
    existing = _price_list(env, "PL-EXIST", [tier]).json()
    cust = _customer(env, "C-046", price_list_id=existing["id"])
    head = "list_code,list_name,sku,min_qty,price,currency,valid_from,valid_to,max_disc_pct,tax_inclusive\n"

    def audits():
        with env["engine"].connect() as c:
            return c.execute(
                text("""SELECT count(*) FROM platform.audit_log WHERE workspace_id = :ws
                        AND action = 'b2b.price_list_imported'"""),
                {"ws": env["workspace"]},
            ).scalar_one()

    bad = head + "\n".join(
        [
            "PL-NEW1,,SKU-GF-17L,1,900,INR,2026-04-01,,,",  # new list without a name
            "PL-EXIST,,SKU-NOPE,1,900,INR,2026-04-01,,,",
            "PL-EXIST,,SKU-GF-17L,1,=1+1,INR,2026-04-01,,,",
            "PL-EXIST,,SKU-GF-17L,1,900,USD,2026-04-01,,,",
            "PL-EXIST,,SKU-GF-17L,1,900,INR,2026-03-01,,,",  # before the list starts
            "PL-EXIST,,SKU-GF-17L,2,900,INR,2026-04-01,,1.5,",
            "PL-EXIST,,SKU-GF-17L,3,900,INR,2026-04-01,,,true",
            "PL-EXIST,,SKU-GF-17L,4,900,INR,2026-04-01,2026-01-01,,",
            "PL-EXIST,,SKU-GF-17L,5,900.12345,INR,2026-04-01,,,",
            "PL-EXIST,,SKU-GF-17L,6,900,INR,2026-04-01,,,",
            "PL-EXIST,,SKU-GF-17L,6,950,INR,2026-04-01,,,",
        ]
    )
    out = _import(env, bad).json()
    assert [(e["row"], e["code"]) for e in out["errors"]] == [
        (2, "LIST_NAME_REQUIRED"),
        (3, "UNKNOWN_SKU"),
        (4, "FORMULA_REJECTED"),
        (5, "CURRENCY_MISMATCH"),
        (6, "OUTSIDE_LIST_DATES"),
        (7, "INVALID_PERCENT"),
        (8, "TAX_INCLUSIVE_REJECTED"),
        (9, "INVALID_DATE"),
        (10, "INVALID_AMOUNT"),
        (12, "DUPLICATE_ROW"),
    ]
    r = _import(env, bad, mode="commit", expect=422)
    assert code(r) == "IMPORT_HAS_ERRORS" and len(r.json()["error"]["details"]["fields"]) == 10
    good = head + "\n".join(
        [
            "PL-EXIST,ignored for existing lists,SKU-GF-17L,1,980,INR,2026-04-01,,0.05,false",
            "PL-EXIST,,SKU-GF-17L,5,940.5,INR,2026-04-01,,,",
            "pl-new1,SYNTH imported list,SKU-GF-17L,1,1100,INR,2026-05-01,2027-03-31,,",
            "PL-NEW1,,SKU-GF-17L,10,1050,INR,2026-04-15,,0.1,",
        ]
    )
    out = _import(env, good).json()
    assert out == {"rows": 4, "valid_rows": 4, "lists_created": 1, "replaced": 1, "errors": []}
    assert audits() == 0 and "PL-NEW1" not in {
        x["code"] for x in call(env, "maker", "GET", "/b2b/price-lists", 200).json()["items"]
    }  # validate_only writes nothing
    done = _import(env, good, mode="commit").json()
    assert (done["lists_created"], done["replaced"], done["already_committed"]) == (1, 1, False)
    lists = {
        x["code"]: x for x in call(env, "maker", "GET", "/b2b/price-lists", 200).json()["items"]
    }
    assert lists["PL-EXIST"]["revision"] == 2 and lists["PL-EXIST"]["name"] == "SYNTH list PL-EXIST"
    assert [
        (i["min_qty"], i["list_price"], i["max_disc_pct"]) for i in lists["PL-EXIST"]["items"]
    ] == [
        ("1.0000", "980.0000", "0.050000"),
        ("5.0000", "940.5000", None),
    ]
    new = lists["PL-NEW1"]
    assert (new["name"], new["currency"], new["valid_from"], new["valid_to"]) == (
        "SYNTH imported list",
        "INR",
        "2026-04-15",
        None,
    )
    assert _quote(env, cust, "6")["list_price"] == "940.5000"
    again = _import(env, good, mode="commit").json()
    assert again["already_committed"] is True and audits() == 2
    with env["engine"].connect() as c:
        kept = c.execute(
            text("SELECT count(*) FROM b2b.price_list_item WHERE price_list_id = :pl"),
            {"pl": existing["id"]},
        ).scalar_one()
    assert kept == 3  # the replaced tier is retired, never removed
    history = call(env, "maker", "GET", "/b2b/price-lists/import", 200).json()
    assert "list_code" in history["template"]
    assert [(h["file_name"], h["documents"]) for h in history["items"]] == [("prices.csv", 4)]
    # limits: 200 errors returned, 5,000 rows, columns
    many = head + "\n".join("PL-EXIST,,SKU-NOPE,1,1,INR,2026-04-01,,," for _ in range(250))
    assert len(_import(env, many).json()["errors"]) == 200
    huge = head + "\n".join(
        f"PL-BIG,Big,SKU-GF-17L,{n},1,INR,2026-04-01,,," for n in range(1, 5002)
    )
    assert code(_import(env, huge, expect=422)) == "IMPORT_TOO_LARGE"
    assert code(_import(env, "sku,price\nA,1", expect=422)) == "IMPORT_COLUMNS"
    body = {
        "legal_entity_id": str(uuid4()),
        "mode": "validate_only",
        "file_name": "x.csv",
        "content": good,
    }
    call(env, "maker", "POST", "/b2b/price-lists/import", 404, json=body)
    body["legal_entity_id"] = str(env["entity"])
    call(env, "checker", "POST", "/b2b/price-lists/import", 404, json=body)  # b2b.write


@pytest.mark.req("REQ-015")
def test_b2b_regions_by_place_of_supply(env):
    """CALC-111 / F-B06: B2B sales sit in the region of the invoice's place of supply (GST
    state -> IN-<ISO>), never UNKNOWN when it is known; regions sum back to the dashboard."""
    ka = _customer(env, "C-043", state_code="29")
    _posted(env, ka, qty="2", price="1500")  # place of supply 29 Karnataka
    window = {"period": "custom", "from": "2026-10-01", "to": "2026-10-31", "currency": "INR"}
    params = window | {"channel": "b2b"}
    body = call(env, "maker", "GET", "/profit/regions", 200, params=params).json()
    total = call(env, "maker", "GET", "/profit/summary", 200, params=params).json()["metrics"]
    keys = {r["key"]: r for r in body["items"]}
    assert "UNKNOWN" not in keys and {"IN-KA", "IN-MH"} <= keys.keys()
    assert (keys["IN-KA"]["country"], keys["IN-KA"]["region"], keys["IN-KA"]["detail"]) == (
        "IN",
        "KA",
        "region",
    )
    with env["engine"].connect() as c:
        expected = dict(
            c.execute(
                text("""SELECT region_key, count(DISTINCT doc_id) FROM b2b.v_posted_sales_fact
                        WHERE workspace_id = :ws AND day BETWEEN '2026-10-01' AND '2026-10-31' AND doc_kind = 'invoice'
                          AND counterparty_legal_entity_id IS NULL GROUP BY 1"""),
                {"ws": env["workspace"]},
            ).all()
        )
    assert {k: r["orders"] for k, r in keys.items()} == expected
    assert sum(r["orders"] for r in body["items"]) == total["orders"]
    rest = [body["unallocated"]] if body["unallocated"] else []
    for metric in ("sales", "net_profit"):
        parts = [r["metrics"][metric] for r in body["items"]] + [m[metric] for m in rest]
        summed = sum((Decimal(p["amount"]) for p in parts if p), Decimal(0))
        assert abs(summed - Decimal(total[metric]["amount"])) <= Decimal("0.0001") * len(parts)
    assert body["totals"]["sales"] == total["sales"]


@pytest.mark.req("REQ-174")
def test_posted_b2b_lines_bound_a_product_merge(env):
    """A merge starts after the latest closed month of every store the duplicate sold in; posted
    B2B lines map through cost.effective_variant too, so their store counts (audit 2026-12-18)."""
    from uuid import UUID

    from app.costing.repo.merges import sold_stores

    with env["engine"].connect() as c:
        b2b_stores = set(
            c.execute(
                text("""SELECT DISTINCT store_id FROM b2b.v_posted_sales_fact
                        WHERE workspace_id = :ws AND variant_id = :v"""),
                {"ws": env["workspace"], "v": env["variant"]},
            ).scalars()
        )
    assert b2b_stores  # the seeded B2B book posts this variant

    async def stores():
        async with env["client"].app.state.database.transaction(env["workspace"]) as s:
            return set(await sold_stores(s, env["workspace"], UUID(env["variant"])))

    assert b2b_stores <= env["client"].portal.call(stores)


@pytest.mark.req("REQ-110")
def test_aging_defaults_to_the_business_date_of_the_b2b_store(env):
    """CALC-098 (audit 2026-12-22): as_of is today in the B2B store's timezone, never UTC."""
    from zoneinfo import ZoneInfo

    with env["engine"].connect() as c:
        c.execute(
            text(
                "UPDATE ws.store SET timezone = 'Pacific/Kiritimati' WHERE workspace_id = :ws AND channel = 'b2b'"
            ),
            {"ws": env["workspace"]},
        )
        c.commit()
    try:
        body = call(env, "maker", "GET", "/b2b/receivables", 200).json()
        expected = datetime.now(ZoneInfo("Pacific/Kiritimati")).date().isoformat()
        assert body["as_of"] == expected  # UTC+14: differs from the UTC date 14 h a day
        flags = call(env, "maker", "GET", "/tax/compliance-flags", 200)
        assert flags.status_code == 200
    finally:
        with env["engine"].connect() as c:
            c.execute(
                text(
                    "UPDATE ws.store SET timezone = 'Asia/Kolkata' WHERE workspace_id = :ws AND channel = 'b2b'"
                ),
                {"ws": env["workspace"]},
            )
            c.commit()


def _b2b_cogs(env) -> tuple[Decimal, Decimal]:
    """(P&L B2B COGS as a positive cost, SCR-127 performance COGS) for October 2026."""
    pnl = call(
        env,
        "maker",
        "GET",
        "/profit/pnl",
        200,
        params={
            "period": "custom",
            "from": "2026-10-01",
            "to": "2026-10-31",
            "currency": "INR",
            "channel": "b2b",
        },
    ).json()
    line = next(r for r in pnl["rows"] if r["line"] == "cogs")
    perf = call(
        env,
        "maker",
        "GET",
        "/b2b/performance",
        200,
        params={"from": "2026-10-01", "to": "2026-10-31"},
    ).json()
    return -Decimal(line["total"]["amount"]), sum(
        (Decimal(r["cogs"]) for r in perf["items"] if r["cogs"] is not None), Decimal(0)
    )


@pytest.mark.req("REQ-107")
@pytest.mark.req("REQ-114")
def test_sellable_return_reduces_pnl_cogs_like_performance(env):
    """CALC-096 (audit 2026-12-22): a sellable credit-note return restores COGS in the profit
    P&L by the same amount SCR-127 performance restores it; an unsellable one restores nothing."""
    inv = _posted(env, str(env["customers"]["C-001"]), qty="6", doc_date=DAY)
    line = detail(env, inv["id"])["lines"][0]
    before = _b2b_cogs(env)

    def credit(qty: str, restock: bool, doc_no: str):
        cn = call(
            env,
            "maker",
            "POST",
            "/b2b/credit-notes",
            201,
            json={
                "invoice_id": inv["id"],
                "doc_date": DAY,
                "reason": "sales_return",
                "restock": restock,
                "lines": [{"invoice_line_id": line["id"], "qty": qty}],
            },
        ).json()
        a = call(
            env,
            "checker",
            "POST",
            f"/b2b/credit-notes/{cn['id']}/approve",
            200,
            json={"revision": 1},
        ).json()
        call(
            env,
            "checker",
            "POST",
            f"/b2b/credit-notes/{cn['id']}/post",
            200,
            json={"revision": a["revision"], "doc_no": doc_no},
        )

    credit("2", True, "CN-COGS-SELL")
    after_sellable = _b2b_cogs(env)
    restored_pnl, restored_perf = before[0] - after_sellable[0], before[1] - after_sellable[1]
    assert restored_pnl == restored_perf > 0  # 2 units x unit cost, on both surfaces
    credit("1", False, "CN-COGS-UNSELL")
    assert _b2b_cogs(env) == after_sellable  # unsellable: COGS stays on both surfaces


@pytest.mark.req("REQ-107")
def test_a_draft_cancelled_before_posting_never_was_a_sale(env):
    """b2b.v_posted_sales_fact (migration 0042): a cancelled invoice counts only when it had been
    posted (its credit note reverses it); a draft cancelled without posting has no rows."""
    inv = draft(env)
    call(
        env,
        "checker",
        "POST",
        f"/b2b/invoices/{inv['id']}/cancel",
        200,
        json={"revision": inv["revision"], "reason": "never posted"},
    )
    assert detail(env, inv["id"])["status"] == "cancelled"
    with env["engine"].connect() as c:
        rows = c.execute(
            text("SELECT count(*) FROM b2b.v_posted_sales_fact WHERE doc_id = :i"),
            {"i": inv["id"]},
        ).scalar_one()
    assert rows == 0
