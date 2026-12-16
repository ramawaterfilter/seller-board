# ruff: noqa: E501
"""SCR-121 channel & entity mix, consolidation and intercompany elimination (WP-36, F-M07;
CALC-101 / CALC-100 / CALC-110 / CALC-026 / CALC-081) against PostgreSQL 16. One synthetic
intercompany invoice India -> UK is drafted, approved by a second person and posted through
the B2B services; the GV-114 identity is then checked on real data."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.b2b.service import invoices, masters, workflow
from app.b2b.service.demo import seed_b2b
from app.inventory.service.demo import seed_inventory
from app.ledger.service.demo_seed import seed_demo
from app.main import create_app
from app.profit.api.mix import router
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
PERIOD = "period=custom&from=2026-10-01&to=2026-11-20"  # spans two monthly rates (CALC-081)
CENT = Decimal("0.0005")  # 4-dp wire rounding of several exact parts


def _user(c, secrets, ws, role) -> UUID:
    uid = uuid4()
    c.execute(
        text(
            "INSERT INTO ws.\"user\"(id,email,display_name,password_hash) VALUES (:id,:e,'SYNTH',:h)"
        ),
        {"id": uid, "e": f"mix-{uid}@example.test", "h": PASSWORDS.hash(PASSWORD)},
    )
    c.execute(
        text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
        {"u": uid, "s": secrets.encrypt(SECRET)},
    )
    c.execute(
        text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,product_scope,market_scope)
                VALUES (:ws,:u,:r,'profit.read','*','*')"""),
        {"ws": ws, "u": uid, "r": role},
    )
    return uid


def _intercompany_invoice(c, ws, maker, checker) -> str:
    seeded = seed_b2b(c, ws, maker, checker)
    uk = c.execute(
        text("SELECT id FROM ws.legal_entity WHERE workspace_id=:ws AND country='GB'"), {"ws": ws}
    ).scalar_one()
    customer = masters.create_customer(
        c,
        ws,
        maker,
        seeded["entity"],
        {
            "customer_code": "IC-UK",
            "legal_name": "Phoenix Water UK (SYNTH)",
            "customer_type": "intercompany",
            "counterparty_legal_entity_id": uk,
            "gst_registration_type": "unregistered",
            "state_code": "33",
            "place_of_supply_default": "33",
            "country": "IN",
            "credit_terms_days": 30,
            "msme_registered": False,
            "tds_194q_deductor": False,
        },
    )
    variant, warehouse = c.execute(
        text("""SELECT (SELECT id FROM cost.product_variant WHERE workspace_id=:ws AND variant_sku='SKU-GF-17L'),
                       (SELECT id FROM inv.warehouse WHERE workspace_id=:ws AND code='WH-IN-FACTORY')"""),
        {"ws": ws},
    ).one()
    inv = invoices.create_draft(
        c,
        ws,
        maker,
        {
            "customer_id": customer["id"],
            "doc_date": date(2026, 11, 10),
            "lines": [
                {
                    "variant_id": variant,
                    "warehouse_id": warehouse,
                    "hsn": "842121",
                    "qty": Decimal(10),
                    "list_price": Decimal(4000),
                    "disc_pct": Decimal(0),
                }
            ],
        },
    )
    workflow.approve(c, ws, checker, inv["id"], 1)
    return workflow.post(c, ws, checker, inv["id"], 2, None)["doc_no"]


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
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH mix',false)"),
            {"id": ws},
        )
        c.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": ws},
        )
        maker, checker = _user(c, secrets, ws, role), _user(c, secrets, ws, role)
        seed_demo(c, ws, date(2026, 11, 20), days=60)
        seed_inventory(c, ws, date(2026, 11, 20), days=60)
        doc_no = _intercompany_invoice(c, ws, maker, checker)
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    if not any(getattr(r, "path", "") == "/api/v1/profit/mix" for r in app.routes):
        app.include_router(router, prefix="/api/v1")
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{ws}", 50000)) as client:
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": f"mix-{maker}@example.test", "password": PASSWORD, "method": "totp"},
        )
        verified = client.post(
            "/api/v1/auth/mfa/verify",
            json={
                "challenge_id": challenge.json()["challenge_id"],
                "code": totp_code(SECRET, int(datetime.now(UTC).timestamp()) // 30),
            },
        )
        assert verified.status_code == 200, verified.text
        headers = {"X-Workspace-Id": str(ws), "X-CSRF-Token": verified.json()["csrf_token"]}
        yield {"client": client, "headers": headers, "doc_no": doc_no}
    engine.dispose()


def get(env, path):
    r = env["client"].get(f"/api/v1{path}", headers=env["headers"])
    assert r.status_code == 200, r.text
    return r.json()


def amt(m) -> Decimal | None:
    return None if m is None else Decimal(m["amount"])


def rows(body, kind):
    return [r for r in body["rows"] if r["kind"] == kind]


@pytest.mark.req("REQ-112")
@pytest.mark.req("REQ-181")
def test_mix_entity_rows_elimination_and_consolidation(env):
    body = get(env, f"/profit/mix?{PERIOD}&currency=INR")
    assert body["channels"] == ["amazon", "shopify", "b2b_external", "b2b_intercompany", "other"]
    assert body["basis"] == "compat" and body["fx"] == "ledger" and body["status"] == "complete"
    entities = rows(body, "entity")
    assert len(entities) == 4  # IN, UK, US, EU (every visible entity, no filter)
    for r in entities:  # entity total = sum of its channels, in both currencies
        for side in ("entity", "reporting"):
            parts = sum(amt(r["cells"][ch][side]) for ch in body["channels"])
            assert abs(parts - amt(r["cells"]["total"][side])) <= CENT
        known = [Decimal(v) for v in r["shares"].values() if v is not None]
        assert not known or abs(sum(known) - 1) <= CENT  # CALC-101: shares sum to 1
    india = next(r for r in entities if r["entity_currency"] == "INR")
    ic = amt(india["cells"]["b2b_intercompany"]["reporting"])
    assert ic > 0 and amt(india["cells"]["b2b_intercompany"]["entity"]) == ic
    assert all(
        amt(r["cells"]["b2b_intercompany"]["reporting"]) == 0 for r in entities if r is not india
    )
    (elim,) = rows(body, "elimination")
    assert (
        amt(elim["cells"]["b2b_intercompany"]["reporting"])
        == -ic
        == amt(elim["cells"]["total"]["reporting"])
    )
    (cons,) = rows(body, "consolidated")
    total = amt(cons["cells"]["total"]["reporting"])
    entity_sum = sum(amt(r["cells"]["total"]["reporting"]) for r in entities)
    assert abs(total - (entity_sum - ic)) <= CENT  # GV-114: consolidated = sum(entities) - IC
    assert "b2b_intercompany" not in cons["cells"]
    assert abs(sum(Decimal(v) for v in cons["shares"].values()) - 1) <= CENT
    summary = get(env, f"/profit/summary?entity=consolidated&{PERIOD}&currency=INR")
    assert abs(amt(summary["metrics"]["sales"]) - total) <= CENT
    (entry,) = body["eliminations"]
    assert entry["invoice_ref"] == env["doc_no"] and amt(entry["amount"]) == ic
    assert entry["seller_entity"] == india["entity_name"] and "UK" in entry["buyer_entity"]
    assert [u["invoice_ref"] for u in body["unmatched"]] == [env["doc_no"]]
    assert "IC_MISMATCH" in body["flags"] and "FX_MISSING" not in body["flags"]
    assert body["unrealised"]["status"] == "unknown" and body["unrealised"]["amount"] is None
    assert {r["base"] for r in body["fx_rates"]} >= {"GBP", "USD", "EUR"}


@pytest.mark.req("REQ-181")
def test_period_end_fx_changes_reporting_only(env):
    ledger = get(env, f"/profit/mix?{PERIOD}&currency=INR")
    shown = get(env, f"/profit/mix?{PERIOD}&currency=INR&fx=period_end")
    pairs = zip(rows(ledger, "entity"), rows(shown, "entity"), strict=True)
    for a, b in pairs:
        assert a["cells"]["total"]["entity"] == b["cells"]["total"]["entity"]
        if a["entity_currency"] == "INR":
            assert a["cells"]["total"]["reporting"] == b["cells"]["total"]["reporting"]
        else:  # CALC-081: the last day's rate differs from October's ledger rates
            assert a["cells"]["total"]["reporting"] != b["cells"]["total"]["reporting"]
    assert amt(shown["eliminations"][0]["amount"]) == amt(ledger["eliminations"][0]["amount"])


@pytest.mark.req("REQ-112")
def test_cm_basis_and_missing_fx(env):
    compat = get(env, f"/profit/mix?{PERIOD}&currency=INR")
    cm = get(env, f"/profit/mix?{PERIOD}&currency=INR&basis=cm")
    india = lambda b: next(r for r in rows(b, "entity") if r["entity_currency"] == "INR")  # noqa: E731
    assert amt(india(cm)["cells"]["b2b_intercompany"]["entity"]) < amt(
        india(compat)["cells"]["b2b_intercompany"]["entity"]
    )  # CM net sales exclude the GST charged on top
    jpy = get(env, f"/profit/mix?{PERIOD}&currency=JPY")
    assert jpy["status"] == "incomplete" and "FX_MISSING" in jpy["flags"]
    (cons,) = rows(jpy, "consolidated")
    assert cons["cells"]["total"]["reporting"] is None
    assert all(r["cells"]["total"]["entity"] is not None for r in rows(jpy, "entity"))
    assert jpy["eliminations"][0]["amount"] is None
    shown = get(env, f"/profit/mix?{PERIOD}&currency=JPY&fx=period_end")  # no rate: null, not 0
    assert "FX_MISSING" in shown["flags"] and shown["eliminations"][0]["amount"] is None
    assert all(r["cells"]["total"]["reporting"] is None for r in rows(shown, "entity"))
