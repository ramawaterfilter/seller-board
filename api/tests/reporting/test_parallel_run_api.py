# ruff: noqa: E501
"""Parallel run vs Sellerboard exports (WP-34, F-B16, REQ-083, CALC-051) against PostgreSQL 16.
The "Sellerboard" files are built from this app's own compat P&L (synthetic data), with costs
written as positive amounts and one line deliberately off, then compared back."""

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
HEADERS = {
    "sales": "Sales",
    "advertising": "Advertising cost",
    "payment_fees": "Payment fees",
    "cogs": "Cost of goods",
    "tax": "Tax",
    "gross_profit": "Gross profit",
    "expenses": "Expenses",
    "net_profit": "Net profit",
}


def _user(c, secrets, email, ws, fns, role):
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
    for w, fn in fns:
        c.execute(
            text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,product_scope,market_scope)
                    VALUES (:ws,:u,:r,:f,'*','*')"""),
            {"ws": w, "u": uid, "r": role[w], "f": fn},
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
    ws, demo = uuid4(), uuid4()
    role = {ws: uuid4(), demo: uuid4()}
    secrets = AuthSecrets(Fernet.generate_key())
    maker, checker, viewer = (
        f"{n}-{ws}@example.test" for n in ("pr-maker", "pr-checker", "pr-viewer")
    )
    with engine.begin() as c:
        for w, is_demo in ((ws, False), (demo, True)):
            c.execute(
                text(
                    "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH parallel run',:d)"
                ),
                {"id": w, "d": is_demo},
            )
            c.execute(
                text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
                {"id": role[w], "ws": w},
            )
        finance = [
            (ws, "profit.read"),
            (ws, "costing.write"),
            (demo, "profit.read"),
            (demo, "costing.write"),
        ]
        _user(c, secrets, maker, ws, finance, role)
        _user(c, secrets, checker, ws, finance, role)
        _user(c, secrets, viewer, ws, [(ws, "profit.read")], role)
        seed_demo(c, ws, date(2026, 11, 20), days=100)
        store = c.execute(
            text(
                "SELECT id FROM ws.store WHERE workspace_id=:ws AND market='IN' AND channel='shopify'"
            ),
            {"ws": ws},
        ).scalar_one()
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
        for name, email in (("viewer", viewer), ("checker", checker), ("maker", maker)):
            client.cookies.clear()
            csrf, cookie = _login(client, email)
            sessions[name] = {
                "X-Workspace-Id": str(ws),
                "X-CSRF-Token": csrf,
                "Cookie": f"rci_session={cookie}",
            }
        client.cookies.clear()
        yield {"client": client, "s": sessions, "ws": ws, "demo": demo, "store": str(store)}
    engine.dispose()


def call(env, method, path, who="maker", **kw):
    return env["client"].request(method, f"/api/v1{path}", headers=env["s"][who], **kw)


def code(r):
    return r.json()["error"]["code"]


def _ours(env, start: str, end: str) -> dict:
    """This app's compat P&L for the store over one period, read through the public API."""
    r = call(
        env,
        "GET",
        f"/profit/pnl?entity=consolidated&store={env['store']}&period=custom&from={start}&to={end}&grain=month&currency=INR",
    )
    assert r.status_code == 200, r.text
    body = r.json()
    lines = {row["line"]: row["total"] for row in body["rows"]}
    out = {m: (lines[m]["amount"] if lines.get(m) else None) for m in HEADERS}
    out["orders"] = body["metrics"]["orders"]
    return out


def _export(rows: list[tuple[str, dict]]) -> str:
    head = ["Month", "Orders", *HEADERS.values(), "Promo"]
    lines = [",".join(head)]
    for period, v in rows:
        cells = [period, str(v["orders"])]
        for metric in HEADERS:
            amount = v[metric]
            if amount is None:
                cells.append("")
                continue
            amount = Decimal(amount)
            if metric not in ("sales", "gross_profit", "net_profit"):
                amount = abs(amount)  # this export shows costs as positive amounts
            cells.append(f'"{amount:,.2f}"')
        lines.append(",".join([*cells, "0"]))
    return "\n".join(lines) + "\n"


@pytest.mark.req("REQ-083")
def test_parallel_run_month_flow_with_second_person_sign_off(env):
    sept, octo = _ours(env, "2026-09-01", "2026-09-30"), _ours(env, "2026-10-01", "2026-10-31")
    assert sept["sales"] and octo["sales"]
    # Viewers read but cannot create (404 for missing function, per the scope convention).
    body = {
        "store_id": env["store"],
        "name": "SYNTH Sep-Oct run",
        "starts_on": "2026-09-01",
        "ends_on": "2026-10-31",
        "settings_profile": "as_configured",
    }
    assert call(env, "POST", "/parallel-runs", who="viewer", json=body).status_code in (403, 404)
    r = call(env, "POST", "/parallel-runs", json=body)
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["status"] == "planned" and run["currency"] == "INR"
    assert run["created_by_email"].startswith("pr-maker-")
    rid = run["id"]

    bad = call(
        env,
        "POST",
        f"/parallel-runs/{rid}/imports",
        json={
            "file_name": "bad.csv",
            "export_kind": "dashboard_by_month",
            "content": "Month,Sales\n2026-09,=1+1\n",
            "validate_only": True,
        },
    ).json()
    assert bad["import"]["status"] == "rejected" and bad["import"]["id"] is None
    assert bad["import"]["errors"][0]["code"] == "FORMULA_CELL"

    # COGS (and so gross / net profit) is missing in the seed for candles sold before their
    # first cost batch: null, never 0, so those lines are not compared. The gap is on advertising.
    assert sept["cogs"] is None and sept["net_profit"] is None
    off = dict(sept, advertising=str(Decimal(sept["advertising"]) - Decimal("5000")))
    content = _export([("2026-09", off), ("Oct 2026", octo)])
    checked = call(
        env,
        "POST",
        f"/parallel-runs/{rid}/imports",
        json={
            "file_name": "sb-month.csv",
            "export_kind": "dashboard_by_month",
            "content": content,
            "validate_only": True,
        },
    ).json()["import"]
    assert checked["status"] == "parsed" and checked["errors"] == []
    assert checked["ignored_columns"] == ["Promo"]  # never guessed
    applied = call(
        env,
        "POST",
        f"/parallel-runs/{rid}/imports",
        json={
            "file_name": "sb-month.csv",
            "export_kind": "dashboard_by_month",
            "content": content,
            "validate_only": False,
        },
    ).json()
    assert applied["import"]["id"] and applied["compared"] > 0 and not applied["already_applied"]
    again = call(
        env,
        "POST",
        f"/parallel-runs/{rid}/imports",
        json={
            "file_name": "again.csv",
            "export_kind": "dashboard_by_month",
            "content": content,
            "validate_only": False,
        },
    ).json()
    assert again["already_applied"]

    res = call(env, "GET", f"/parallel-runs/{rid}/results?grain=month").json()
    assert res["currency"] == "INR"
    by = {(i["grain_key"], i["metric_code"]): i for i in res["items"]}
    sales = by[("2026-09", "sales")]
    assert (
        sales["within_tolerance"] and sales["diff"] == "0.0000"
    )  # costs negated, rounding to 2 dp tolerated
    assert by[("2026-09", "payment_fees")]["within_tolerance"]  # positive costs were negated
    ads = by[("2026-09", "advertising")]
    assert not ads["within_tolerance"] and ads["diff"] == "5000.0000"  # costs were negated
    assert ("2026-10", "net_profit") not in by  # no Sellerboard value given: nothing to compare
    out = call(env, "GET", f"/parallel-runs/{rid}/results?grain=month&status=out").json()["items"]
    assert {i["metric_code"] for i in out} == {"advertising"}
    assert all(not i["within_tolerance"] for i in out)

    detail = call(env, "GET", f"/parallel-runs/{rid}").json()
    assert detail["status"] == "running" and len(detail["imports"]) == 1
    checks = {c["code"]: c["passed"] for c in detail["exit_criteria"]["checks"]}
    assert checks["TWO_CLOSED_MONTHS"] and not checks["ALL_EXPLAINED"]
    assert not detail["exit_criteria"]["met"]

    # Explain every out-of-tolerance month row; explanations survive a re-comparison.
    for item in out:
        e = call(
            env,
            "PATCH",
            f"/parallel-runs/{rid}/results/{item['id']}",
            json={
                "explained_by": "known_config_gap",
                "explanation": "SYNTH difference in the test export",
            },
        )
        assert e.status_code == 200, e.text
        assert e.json()["reviewed_by_email"].startswith("pr-maker-")
    assert call(env, "POST", f"/parallel-runs/{rid}/compare").json()["results"] > 0
    unexplained = call(
        env, "GET", f"/parallel-runs/{rid}/results?grain=month&status=unexplained"
    ).json()
    assert unexplained["items"] == []

    # Daily rows for the two months: our own figures, so every day is within tolerance.
    days = call(
        env,
        "GET",
        f"/profit/pnl?entity=consolidated&store={env['store']}&period=custom&from=2026-09-01&to=2026-10-31&grain=day&currency=INR",
    ).json()
    cols = days["columns"]
    sales_row = next(row for row in days["rows"] if row["line"] == "sales")
    day_csv = "Date,Sales\n" + "".join(
        f"{k},{(v or {}).get('amount', '0')}\n"
        for k, v in zip(cols, sales_row["values"], strict=True)
    )
    call(
        env,
        "POST",
        f"/parallel-runs/{rid}/imports",
        json={
            "file_name": "sb-day.csv",
            "export_kind": "dashboard_by_day",
            "content": day_csv,
            "validate_only": False,
        },
    )
    detail = call(env, "GET", f"/parallel-runs/{rid}").json()
    assert detail["exit_criteria"]["met"], detail["exit_criteria"]

    assert (
        code(
            call(
                env, "POST", f"/parallel-runs/{rid}/sign-off", json={"revision": detail["revision"]}
            )
        )
        == "SECOND_PERSON_REQUIRED"
    )
    stale = call(
        env,
        "POST",
        f"/parallel-runs/{rid}/sign-off",
        who="checker",
        json={"revision": detail["revision"] - 1},
    )
    assert stale.status_code == 409
    signed = call(
        env,
        "POST",
        f"/parallel-runs/{rid}/sign-off",
        who="checker",
        json={"revision": detail["revision"]},
    )
    assert signed.status_code == 200, signed.text
    assert signed.json()["status"] == "passed" and signed.json()["signed_off_by_email"].startswith(
        "pr-checker-"
    )
    closed = call(
        env,
        "POST",
        f"/parallel-runs/{rid}/imports",
        json={
            "file_name": "late.csv",
            "export_kind": "dashboard_by_day",
            "content": day_csv + "\n",
            "validate_only": False,
        },
    )
    assert code(closed) == "PARALLEL_RUN_CLOSED"
    listed = call(env, "GET", "/parallel-runs", who="viewer").json()["items"]
    assert listed[0]["id"] == rid and listed[0]["summary"]["imports"] == 2


@pytest.mark.req("REQ-083")
def test_mirror_mode_needs_every_month_within_and_guards(env):
    rid = call(
        env,
        "POST",
        "/parallel-runs",
        json={
            "store_id": env["store"],
            "name": "SYNTH mirror",
            "starts_on": "2026-09-01",
            "ends_on": "2026-10-31",
        },
    ).json()
    assert rid["settings_profile"] == "mirror"  # stored as the spec's sellerboard_mirror
    rid = rid["id"]
    sept = _ours(env, "2026-09-01", "2026-09-30")
    content = _export([("2026-09", dict(sept, sales=str(Decimal(sept["sales"]) * 2)))])
    call(
        env,
        "POST",
        f"/parallel-runs/{rid}/imports",
        json={
            "file_name": "m.csv",
            "export_kind": "dashboard_by_month",
            "content": content,
            "validate_only": False,
        },
    )
    sales = next(
        i
        for i in call(env, "GET", f"/parallel-runs/{rid}/results?grain=month").json()["items"]
        if i["metric_code"] == "sales"
    )
    call(
        env,
        "PATCH",
        f"/parallel-runs/{rid}/results/{sales['id']}",
        json={"explained_by": "other", "explanation": "SYNTH"},
    )
    detail = call(env, "GET", f"/parallel-runs/{rid}").json()
    checks = {c["code"]: c["passed"] for c in detail["exit_criteria"]["checks"]}
    assert not checks["MONTHS_WITHIN"]  # explained is not enough in mirror mode
    r = call(
        env,
        "POST",
        f"/parallel-runs/{rid}/sign-off",
        who="checker",
        json={"revision": detail["revision"]},
    )
    assert r.status_code == 422 and code(r) == "EXIT_CRITERIA_NOT_MET"

    assert call(env, "GET", f"/parallel-runs/{uuid4()}").status_code == 404
    assert (
        call(
            env,
            "PATCH",
            f"/parallel-runs/{rid}/results/999999999",
            json={"explained_by": "other", "explanation": "x"},
        ).status_code
        == 404
    )
    b2b = call(
        env,
        "POST",
        "/parallel-runs",
        json={
            "store_id": str(uuid4()),
            "name": "x",
            "starts_on": "2026-09-01",
            "ends_on": "2026-09-30",
        },
    )
    assert b2b.status_code == 404
    backwards = call(
        env,
        "POST",
        "/parallel-runs",
        json={
            "store_id": env["store"],
            "name": "x",
            "starts_on": "2026-09-30",
            "ends_on": "2026-09-01",
        },
    )
    assert backwards.status_code == 400


@pytest.mark.req("REQ-083")
def test_tolerances_default_then_workspace_override(env):
    items = call(env, "GET", "/parallel-run-tolerances").json()["items"]
    sales = next(t for t in items if (t["metric_code"], t["grain"]) == ("sales", "month"))
    assert sales == {
        "metric_code": "sales",
        "grain": "month",
        "abs_tolerance": "500.0000",
        "pct_tolerance": "0.001000",
        "currency": "INR",
        "source": "default",
    }
    r = call(
        env,
        "PUT",
        "/parallel-run-tolerances",
        json={
            "metric_code": "sales",
            "grain": "month",
            "abs_tolerance": "250",
            "pct_tolerance": "0.002",
            "currency": "INR",
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["source"] == "workspace" and r.json()["abs_tolerance"] == "250.0000"
    assert (
        call(
            env,
            "PUT",
            "/parallel-run-tolerances",
            json={
                "metric_code": "bogus",
                "grain": "month",
                "abs_tolerance": "1",
                "pct_tolerance": "0",
            },
        ).status_code
        == 400
    )
    assert call(
        env,
        "PUT",
        "/parallel-run-tolerances",
        who="viewer",
        json={"metric_code": "sales", "grain": "day", "abs_tolerance": "1", "pct_tolerance": "0"},
    ).status_code in (403, 404)


@pytest.mark.req("REQ-083")
def test_demo_workspace_is_read_only(env):
    headers = dict(env["s"]["maker"], **{"X-Workspace-Id": str(env["demo"])})
    r = env["client"].post(
        "/api/v1/parallel-runs",
        headers=headers,
        json={
            "store_id": env["store"],
            "name": "x",
            "starts_on": "2026-09-01",
            "ends_on": "2026-09-30",
        },
    )
    assert r.status_code == 403 and code(r) == "DEMO_READ_ONLY"
