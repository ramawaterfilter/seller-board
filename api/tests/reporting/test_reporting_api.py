"""Reports catalogue, exports, schedules and signed links (WP-11; REQ-150..152), cashflow and
the journal export (WP-25; REQ-153, REQ-154; CALC-073) on the seeded workspace."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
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
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH reporting',false)"
            ),
            {"id": workspace},
        )
        conn.execute(
            text(
                'INSERT INTO ws."user"(id,email,display_name,password_hash) '
                "VALUES (:id,:email,'SYNTH',:hash)"
            ),
            {"id": user, "email": f"rep-{user}@example.test", "hash": PASSWORDS.hash(PASSWORD)},
        )
        conn.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        conn.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": workspace},
        )
        for function in (
            "costing.read",
            "costing.write",
            "profit.read",
            "inventory.write",
            "reports.schedule",
        ):
            conn.execute(
                text(
                    "INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,"
                    "product_scope,market_scope) VALUES (:ws,:u,:r,:f,'*','*')"
                ),
                {"ws": workspace, "u": user, "r": role, "f": function},
            )
        seed_demo(conn, workspace, date(2026, 10, 20), days=120)
        seed_inventory(conn, workspace, date(2026, 10, 20), days=365)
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
            json={"email": f"rep-{user}@example.test", "password": PASSWORD, "method": "totp"},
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


import csv  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import zipfile  # noqa: E402

WINDOW = {"period": "custom", "from": "2026-09-01", "to": "2026-10-20", "currency": "INR"}


def sql(env, query, **params):
    with env["engine"].begin() as conn:
        return conn.execute(text(query), {"ws": env["workspace"], **params})


class Anonymous:
    """The same client with its session cookies removed: no session, no workspace header."""

    def __init__(self, client):
        self.client = client

    def get(self, url):
        saved = dict(self.client.cookies)
        self.client.cookies.clear()
        try:
            return self.client.get(url)
        finally:
            self.client.cookies.update(saved)


def rows(response) -> list[dict]:
    assert response.status_code == 200, response.text
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


@pytest.mark.req("REQ-150")
def test_every_report_exports_and_reconciles_with_the_profit_api(env):
    codes = [r["code"] for r in call(env, "GET", "/reports").json()["items"]]
    assert len(codes) == 10
    for code in codes:
        got = call(env, "GET", f"/reports/{code}/export", params={**WINDOW, "format": "csv"})
        assert got.status_code == 200, (code, got.text)
        assert "attachment" in got.headers["content-disposition"]
    summary = call(env, "GET", "/profit/summary", params=WINDOW).json()["metrics"]
    months = rows(call(env, "GET", "/reports/dashboard_by_month/export", params=WINDOW))
    assert sum(Decimal(r["sales"]) for r in months) == amount(summary["sales"])
    assert [r["month"] for r in months] == ["2026-09", "2026-10"]
    costed = {**WINDOW, "from": "2026-10-01"}  # candle COGS starts mid-September in the seed
    october = call(env, "GET", "/profit/summary", params=costed).json()["metrics"]
    pnl = rows(call(env, "GET", "/reports/pnl/export", params=costed))
    net = next(r for r in pnl if r["line"] == "net_profit")["total"]
    assert net == october["net_profit"]["amount"]
    products = rows(call(env, "GET", "/reports/products/export", params=WINDOW))
    assert abs(
        sum(Decimal(r["sales"]) for r in products if r["sales"]) - amount(summary["sales"])
    ) < Decimal("0.01")


@pytest.mark.req("REQ-151")
@pytest.mark.req("REQ-152")
def test_saved_exports_xlsx_and_claude_bundle(env):
    run = call(env, "POST", "/reports/products/run", json={"format": "xlsx", "params": {**WINDOW}})
    assert run.status_code == 201, run.text
    xlsx = call(env, "GET", f"/exports/{run.json()['export_id']}")
    with zipfile.ZipFile(io.BytesIO(xlsx.content)) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    assert "SKU-GF-17L" in sheet and "<v>" in sheet  # numbers as numeric cells
    bundle = call(
        env, "POST", "/reports/orders/run", json={"format": "bundle", "params": {**WINDOW}}
    ).json()
    with zipfile.ZipFile(
        io.BytesIO(call(env, "GET", f"/exports/{bundle['export_id']}").content)
    ) as z:
        assert set(z.namelist()) == {"data.csv", "schema.json", "README.md"}
        schema = json.loads(z.read("schema.json"))
        header = z.read("data.csv").decode("utf-8-sig").splitlines()[0].split(",")
        readme = z.read("README.md").decode()
    assert [c["name"] for c in schema["columns"]] == header
    assert schema["conventions"]["null"].startswith("unknown") and "never zero" in readme
    history = call(env, "GET", "/exports").json()["items"]
    assert {h["format"] for h in history} >= {"xlsx", "bundle"}


def test_signed_link_schedule_lifecycle(env):
    bad = call(
        env,
        "POST",
        "/report-schedules",
        json={"name": "x", "report_code": "pnl", "destination": "email"},
    )
    assert bad.status_code == 400
    mail = call(
        env,
        "POST",
        "/report-schedules",
        json={
            "name": "SYNTH monthly P&L",
            "report_code": "pnl",
            "destination": "email",
            "destination_ref": "finance@example.test",
            "frequency": "monthly",
        },
    ).json()
    assert "not sent" in mail["delivery"] and "link" not in mail
    made = call(
        env,
        "POST",
        "/report-schedules",
        json={
            "name": "SYNTH weekly stock",
            "report_code": "stock",
            "format": "csv",
            "frequency": "weekly",
            "params": {"currency": "INR"},
        },
    )
    assert made.status_code == 201, made.text
    link = made.json()["link"]
    outsider = Anonymous(env["client"])  # no session, no workspace header
    assert outsider.get(link).status_code == 404  # nothing produced yet
    sql(
        env,
        "UPDATE rep.report_schedule SET next_run_at = now() - interval '1 minute' "
        "WHERE workspace_id = :ws",
    )
    ran = call(env, "POST", "/report-schedules/run-due").json()["ran"]
    assert {r["schedule"] for r in ran} == {"SYNTH weekly stock", "SYNTH monthly P&L"}
    shared = outsider.get(link)
    assert shared.status_code == 200 and shared.content.decode("utf-8-sig").startswith(
        "warehouse,sku"
    )
    assert outsider.get(link[:-2] + "xx").status_code == 404
    current = next(
        s
        for s in call(env, "GET", "/report-schedules").json()["items"]
        if s["id"] == made.json()["id"]
    )
    renewed = call(
        env,
        "POST",
        f"/report-schedules/{current['id']}/renew-link",
        json={"revision": current["revision"]},
    )
    assert renewed.status_code == 200
    assert (
        outsider.get(link).status_code == 404
        and outsider.get(renewed.json()["link"]).status_code == 200
    )
    gone = call(
        env,
        "DELETE",
        f"/report-schedules/{current['id']}",
        params={"revision": renewed.json()["revision"]},
    )
    assert gone.status_code == 204 and outsider.get(renewed.json()["link"]).status_code == 404


@pytest.mark.req("REQ-153")
def test_cashflow_running_balance_and_entries(env):
    opening = call(
        env,
        "POST",
        "/finance/cashflow/entries",
        json={
            "day": "2026-05-31",
            "kind": "opening",
            "amount": "1000000",
            "currency": "INR",
            "note": "SYNTH bank",
        },
    )
    assert opening.status_code == 201, opening.text
    call(
        env,
        "POST",
        "/finance/cashflow/entries",
        json={"day": "2026-08-15", "kind": "investment", "amount": "50000", "currency": "INR"},
    )
    body = call(
        env,
        "GET",
        "/finance/cashflow",
        params={"period": "custom", "from": "2026-06-01", "to": "2026-10-20", "currency": "INR"},
    ).json()
    months = body["rows"]
    assert months[0]["opening"] == {"amount": "1000000.0000", "currency": "INR"}
    for prev, cur in zip(months, months[1:], strict=False):
        assert cur["opening"] == prev["closing"]  # CALC-073 running balance
    aug = next(m for m in months if m["month"] == "2026-08")
    assert aug["investments"]["amount"] == "50000.0000"
    assert amount(aug["closing"]) == (
        amount(aug["opening"])
        + amount(aug["payouts"])
        + amount(aug["investments"])
        - amount(aug["expenses"])
        - amount(aug["goods"])
        - amount(aug["dividends"])
    )
    assert body["forecast_next_net"] is not None  # three complete months exist
    entry = next(e for e in body["entries"] if e["kind"] == "investment")
    stale = call(env, "DELETE", f"/finance/cashflow/entries/{entry['id']}", params={"revision": 9})
    assert stale.status_code == 409


@pytest.mark.req("REQ-154")
def test_journal_export_balances_with_mapped_accounts(env):
    mapped = call(env, "PUT", "/finance/accounts", json={"accounts": {"sales": "4000 Sales"}})
    assert mapped.status_code == 200
    assert (
        next(a for a in mapped.json()["items"] if a["pnl_line"] == "sales")["account"]
        == "4000 Sales"
    )
    assert call(env, "PUT", "/finance/accounts", json={"accounts": {"ppc": "x"}}).status_code == 400
    lines = rows(
        call(env, "GET", "/finance/accounting-export", params={**WINDOW, "from": "2026-10-01"})
    )
    assert lines and any(r["account"] == "4000 Sales" for r in lines)
    by_entry: dict = {}
    for r in lines:
        if r["account"]:
            d, c = by_entry.setdefault((r["month"], r["store"]), [Decimal(0), Decimal(0)])
            by_entry[(r["month"], r["store"])] = [
                d + Decimal(r["debit"] or 0),
                c + Decimal(r["credit"] or 0),
            ]
    assert by_entry and all(d == c for d, c in by_entry.values())  # every entry balances
