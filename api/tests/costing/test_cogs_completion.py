# ruff: noqa: E501
"""Products & COGS completion (WP-09 / WP-07, replica M11a) against PostgreSQL 16: landed-cost
elements (REQ-023, REQ-166), bundles (REQ-025), cost import / export (REQ-026), recurring feeds
(REQ-027; no network, the fetch is replaced) and the refunds report with COGS restoration and the
booking period (REQ-031, REQ-167). Synthetic data only."""

import os
import socket
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.costing.service import feed_fetch
from app.errors import AppError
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
WINDOW = {"period": "custom", "from": "2026-08-01", "to": "2026-10-20", "currency": "INR"}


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
    ws, user, role, bundle_product, bundle_variant = (uuid4() for _ in range(5))
    secrets = AuthSecrets(Fernet.generate_key())
    with engine.begin() as c:
        c.execute(
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH costs',false)"),
            {"id": ws},
        )
        c.execute(
            text(
                "INSERT INTO ws.\"user\"(id,email,display_name,password_hash) VALUES (:id,:e,'SYNTH',:h)"
            ),
            {"id": user, "e": f"cost-{user}@example.test", "h": PASSWORDS.hash(PASSWORD)},
        )
        c.execute(
            text("INSERT INTO ws.mfa_secret(user_id,method,secret_enc) VALUES (:u,'totp',:s)"),
            {"u": user, "s": secrets.encrypt(SECRET)},
        )
        c.execute(
            text("INSERT INTO ws.role(id,workspace_id,name) VALUES (:id,:ws,'finance')"),
            {"id": role, "ws": ws},
        )
        for fn in ("costing.read", "costing.write", "profit.read"):
            c.execute(
                text("""INSERT INTO ws.permission_scope(workspace_id,user_id,role_id,function_code,product_scope,market_scope)
                              VALUES (:ws,:u,:r,:f,'*','*')"""),
                {"ws": ws, "u": user, "r": role, "f": fn},
            )
        seed_demo(c, ws, date(2026, 10, 20), days=90)
        c.execute(
            text(
                "INSERT INTO cost.product(id,workspace_id,internal_sku,title) VALUES (:id,:ws,'SYNTH-BUNDLE-1','SYNTH Filter + 2 cartridges')"
            ),
            {"id": bundle_product, "ws": ws},
        )
        c.execute(
            text(
                "INSERT INTO cost.product_variant(id,workspace_id,product_id,variant_sku) VALUES (:id,:ws,:p,'SYNTH-BUNDLE-1')"
            ),
            {"id": bundle_variant, "ws": ws, "p": bundle_product},
        )
        variants = dict(
            c.execute(
                text("SELECT variant_sku, id FROM cost.product_variant WHERE workspace_id = :ws"),
                {"ws": ws},
            ).all()
        )
    settings = Settings(
        _env_file=None,
        env="test",
        database_url=url,
        redis_url=os.environ.get("RCI_REDIS_URL", "redis://127.0.0.1:6379/0"),
    )
    app = create_app(settings)
    app.state.auth_secrets = secrets
    with TestClient(app, client=(f"SYNTH-{ws}", 50000)) as client:
        challenge = client.post(
            "/api/v1/auth/login",
            json={"email": f"cost-{user}@example.test", "password": PASSWORD, "method": "totp"},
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
        yield {
            "client": client,
            "headers": headers,
            "engine": engine,
            "ws": ws,
            "variants": variants,
            "bundle": bundle_variant,
        }
    engine.dispose()


def call(env, method, path, **kw):
    return env["client"].request(method, f"/api/v1{path}", headers=env["headers"], **kw)


def code(r):
    return r.json()["error"]["code"]


def batch_of(env, sku):
    items = call(env, "GET", "/landed-cost").json()["items"]
    return next(b for b in items if b["sku"] == sku and b["source"] == "manual")


@pytest.mark.req("REQ-023")
@pytest.mark.req("REQ-166")
def test_landed_cost_elements(env):
    b = batch_of(env, "SKU-GF-22L")
    els = [
        {"element": k, "amount": v, "currency": "INR", "element_date": "2026-09-01", "final": True}
        for k, v in (
            ("purchase", "90000"),
            ("freight", "6000"),
            ("duty", "4500"),
            ("insurance", "500"),
        )
    ]
    out = call(
        env,
        "PUT",
        f"/cost-batches/{b['id']}/elements",
        json={"revision": b["revision"], "units_received": "100", "elements": els},
    ).json()
    assert (out["unit_cost"], out["cost_status"]) == (
        "1010.0000",
        "actual",
    )  # GV-012 through the API
    out = call(
        env,
        "PUT",
        f"/cost-batches/{b['id']}/elements",
        json={
            "revision": out["revision"],
            "units_received": "100",
            "duty_policy": "expense",
            "elements": [els[0] | {"final": False}, *els[1:]],
        },
    ).json()
    assert (out["unit_cost"], out["cost_status"]) == (
        "965.0000",
        "estimate",
    )  # duty booked as an expense instead (GV-013)
    r = call(
        env,
        "PUT",
        f"/cost-batches/{b['id']}/elements",
        json={"revision": out["revision"], "units_received": "0", "elements": els},
    )
    assert r.status_code == 422 and code(r) == "UNITS_REQUIRED"
    r = call(
        env,
        "PUT",
        f"/cost-batches/{b['id']}/elements",
        json={
            "revision": out["revision"],
            "units_received": "10",
            "elements": [els[0] | {"currency": "USD"}],
        },
    )
    assert r.status_code == 422 and code(r) == "CURRENCY_MISMATCH"
    r = call(
        env,
        "PUT",
        f"/cost-batches/{b['id']}/elements",
        json={"revision": 1, "units_received": "10", "elements": els},
    )
    assert r.status_code == 409
    again = batch_of(env, "SKU-GF-22L")
    assert (
        again["landed"]
        and len(again["elements"]) == 4
        and again["unit_cost"]["amount"] == "965.0000"
    )


@pytest.mark.req("REQ-025")
def test_bundles_derive_costs_and_follow_components(env):
    gf, carbon, bundle = (
        env["variants"]["SKU-GF-17L"],
        env["variants"]["SKU-CARBON-4"],
        env["bundle"],
    )
    r = call(
        env,
        "PUT",
        f"/bundles/{bundle}",
        json={"components": [{"variant_id": str(bundle), "units": "1"}]},
    )
    assert r.status_code == 422 and code(r) == "BUNDLE_SELF_REFERENCE"
    made = call(
        env,
        "PUT",
        f"/bundles/{bundle}",
        json={
            "components": [
                {"variant_id": str(gf), "units": "1"},
                {"variant_id": str(carbon), "units": "2"},
            ]
        },
    ).json()
    assert made["derived_batches"] >= 1
    row = next(
        b for b in call(env, "GET", "/bundles").json()["items"] if b["variant_id"] == str(bundle)
    )
    costs = {c["sku"]: Decimal(c["unit_cost"]["amount"]) for c in row["components"]}
    assert Decimal(row["unit_cost"]["amount"]) == costs["SKU-GF-17L"] + 2 * costs["SKU-CARBON-4"]
    r = call(
        env,
        "PUT",
        f"/bundles/{gf}",
        json={"components": [{"variant_id": str(bundle), "units": "1"}]},
    )
    assert r.status_code == 422 and code(r) == "BUNDLE_NESTED"
    derived = call(env, "GET", f"/variants/{bundle}/cost-batches").json()["items"]
    r = call(
        env,
        "PATCH",
        f"/cost-batches/{derived[0]['id']}",
        json={"revision": derived[0]["revision"], "unit_cost": "1"},
    )
    assert r.status_code == 422 and code(r) == "BUNDLE_BATCH_DERIVED"
    created = call(
        env,
        "POST",
        f"/variants/{carbon}/cost-batches",
        json={"receipt_date": "2026-10-15", "unit_cost": "1000", "currency": "INR"},
    )
    assert created.status_code == 201, created.text
    after = call(env, "GET", f"/variants/{bundle}/cost-batches").json()["items"]
    assert (
        len(after) == len(derived) + 1
    )  # a new component cost date gives the bundle a new derived cost


@pytest.mark.req("REQ-026")
def test_cost_import_validate_commit_and_export(env):
    exported = call(env, "GET", "/cost-export").text
    assert (
        exported.startswith("﻿sku,title,receipt_date,unit_cost,currency")
        and "SKU-CANDLE-2" in exported
    )
    bad = "sku,receipt_date,unit_cost,currency,comment\nNOPE,2026-10-01,10,INR,\nSKU-CANDLE-2,01/10/2026,10,INR,\nSKU-CANDLE-2,2026-10-01,-1,INR,\n=cmd,2026-10-01,1,INR,\n"
    out = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "validate_only", "file_name": "bad.csv", "content": bad},
    ).json()
    assert {e["code"] for e in out["errors"]} == {
        "UNMATCHED_IDENTIFIER",
        "INVALID_DATE",
        "INVALID_AMOUNT",
        "FORMULA_REJECTED",
    }
    r = call(
        env, "POST", "/cost-import", json={"mode": "commit", "file_name": "bad.csv", "content": bad}
    )
    assert r.status_code == 422 and code(r) == "IMPORT_HAS_ERRORS"
    good = "sku,receipt_date,unit_cost,currency,comment\nSKU-CANDLE-2,2026-10-02,575.5,INR,SYNTH supplier list\n"
    first = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "commit", "file_name": "good.csv", "content": good},
    ).json()
    again = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "commit", "file_name": "good.csv", "content": good},
    ).json()
    assert first["batches"] == 1 and not first["already_applied"] and again["already_applied"]
    assert call(env, "GET", "/cost-import").json()["items"][0]["file_name"] == "good.csv"


@pytest.mark.req("REQ-026")
def test_cost_import_keeps_one_batch_per_product_and_date(env):
    """Same rule as manual entry (BATCH_EXISTS): re-sends with the same cost are skipped as
    unchanged, a different cost on an existing date or a repeated row is refused (LLD finding)."""
    head = "sku,receipt_date,unit_cost,currency,comment\n"
    base = head + "SKU-CARBON-4,2027-01-05,120.5,INR,SYNTH base\n"
    first = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "commit", "file_name": "base.csv", "content": base},
    ).json()
    assert first["batches"] == 1
    clash = head + (
        "SKU-CARBON-4,2027-01-05,120.5000,INR,SYNTH resend\n"  # unchanged: same cost, same date
        "SKU-CARBON-4,2027-01-06,1,INR,\n"
        "SKU-CARBON-4,2027-01-06,2,INR,\n"  # repeated in the file
    )
    out = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "validate_only", "file_name": "clash.csv", "content": clash},
    ).json()
    assert [(e["row"], e["code"]) for e in out["errors"]] == [(4, "DUPLICATE_ROW")]
    assert out["unchanged"] == 1 and out["rows"] == 3
    other = head + "SKU-CARBON-4,2027-01-05,130,INR,\n"  # different cost on an existing date
    out = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "validate_only", "file_name": "other.csv", "content": other},
    ).json()
    assert [(e["row"], e["code"]) for e in out["errors"]] == [(2, "BATCH_EXISTS")]
    r = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "commit", "file_name": "clash.csv", "content": clash},
    )
    assert r.status_code == 422 and code(r) == "IMPORT_HAS_ERRORS"
    clean = (
        head + "SKU-CARBON-4,2027-01-05,120.5,INR,SYNTH resend\nSKU-CARBON-4,2027-01-07,125,INR,\n"
    )
    ok = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "commit", "file_name": "clean.csv", "content": clean},
    ).json()
    assert ok["batches"] == 1 and ok["unchanged"] == 1 and ok["valid_rows"] == 2
    with env["engine"].connect() as conn:
        dates = conn.execute(
            text(
                "SELECT receipt_date, count(*) FROM cost.cost_batch WHERE variant_id = :v"
                " AND receipt_date >= '2027-01-01' AND deleted_at IS NULL GROUP BY 1"
            ),
            {"v": env["variants"]["SKU-CARBON-4"]},
        ).all()
    assert {d.isoformat(): n for d, n in dates} == {"2027-01-05": 1, "2027-01-07": 1}


def test_concurrent_commits_of_one_file_apply_it_once(env):
    """Two commits of the same file at once: the second waits for the first and answers
    already_applied instead of a 500 from the unique file hash (LLD finding)."""
    import threading

    from app.costing.service import costs

    content = "sku,receipt_date,unit_cost,currency\nSKU-CARBON-4,2027-03-03,77.25,INR\n"
    first_done, release = threading.Event(), threading.Event()
    results: dict = {}

    def commit(name, hold):
        with env["engine"].begin() as conn:
            results[name] = costs.run_import(conn, env["ws"], None, "race.csv", content, "commit")
            if hold:
                first_done.set()
                release.wait(10)  # keep the first transaction (and its lock) open

    a = threading.Thread(target=commit, args=("a", True))
    a.start()
    assert first_done.wait(10)
    b = threading.Thread(target=commit, args=("b", False))
    b.start()
    b.join(0.5)
    assert b.is_alive()  # waiting on the first commit, not racing it
    release.set()
    a.join(10)
    b.join(10)
    assert results["a"]["already_applied"] is False and results["a"]["batches"] == 1
    assert results["b"]["already_applied"] is True and results["b"]["batches"] == 1
    with env["engine"].connect() as conn:
        assert (
            conn.execute(
                text("""SELECT count(*) FROM cost.cost_batch WHERE variant_id = :v
                          AND receipt_date = '2027-03-03' AND deleted_at IS NULL"""),
                {"v": env["variants"]["SKU-CARBON-4"]},
            ).scalar_one()
            == 1
        )


def test_existing_same_date_batches_resolve_to_the_latest_entered(env):
    """Duplicates already in the table (from before the import check) are resolved the same way
    everywhere: latest start date, then most recently entered (created_at, id)."""
    today = call(env, "GET", "/products").json()["as_of"]
    variant = env["variants"]["SKU-CARBON-4"]
    with env["engine"].begin() as conn:
        for cost, at in (
            ("90.0000", "2026-01-01T00:00:00+00:00"),
            ("95.0000", "2026-01-02T00:00:00+00:00"),
        ):
            conn.execute(
                text(
                    "INSERT INTO cost.cost_batch (workspace_id, variant_id, method, receipt_date,"
                    " unit_cost, currency, source, created_at) VALUES (:ws, :v, 'period', :d, :c,"
                    " 'INR', 'import', :at)"
                ),
                {"ws": env["ws"], "v": variant, "d": today, "c": cost, "at": at},
            )
    try:
        item = next(
            i
            for i in call(env, "GET", "/products").json()["items"]
            if i["variant_id"] == str(variant)
        )
        assert item["current_unit_cost"] == {"amount": "95.0000", "currency": "INR"}
    finally:
        with env["engine"].begin() as conn:
            conn.execute(
                text(
                    "DELETE FROM cost.cost_batch WHERE variant_id = :v AND receipt_date = :d"
                    " AND unit_cost IN (90, 95)"
                ),
                {"v": variant, "d": today},
            )


@pytest.mark.req("REQ-027")
def test_feed_url_guard_and_run(env, monkeypatch):
    with pytest.raises(AppError) as err:
        feed_fetch.check_url("http://feeds.example.test/a.csv")
    assert err.value.code == "FEED_URL_INVALID"
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("10.0.0.5", 443))]
    )
    with pytest.raises(AppError) as err:
        feed_fetch.check_url("https://intranet.example.test/a.csv")
    assert err.value.code == "FEED_URL_BLOCKED"  # private address: SSRF refused
    monkeypatch.setattr(feed_fetch, "check_url", lambda url: url)
    monkeypatch.setattr(
        feed_fetch,
        "fetch",
        lambda url: "sku,receipt_date,unit_cost,currency\nSKU-GF-17L,2026-10-03,2650,INR\n",
    )
    feed = call(
        env,
        "POST",
        "/cogs-feeds",
        json={"name": "SYNTH supplier sheet", "url": "https://feeds.example.test/costs.csv"},
    ).json()
    out = call(env, "POST", f"/cogs-feeds/{feed['id']}/run").json()
    assert out["batches"] == 1
    monkeypatch.setattr(
        feed_fetch,
        "fetch",
        lambda url: (_ for _ in ()).throw(AppError(422, "FEED_UNREACHABLE", "x")),
    )
    r = call(env, "POST", f"/cogs-feeds/{feed['id']}/run")
    assert r.status_code == 422 and code(r) == "FEED_UNREACHABLE"
    listed = call(env, "GET", "/cogs-feeds").json()["items"][0]
    assert listed["last_status"] == "FEED_UNREACHABLE" and listed["last_rows"] is None
    paused = call(
        env,
        "PATCH",
        f"/cogs-feeds/{feed['id']}",
        json={"revision": listed["revision"], "active": False},
    )
    assert (
        paused.status_code == 200
        and call(env, "POST", f"/cogs-feeds/{feed['id']}/run").status_code == 409
    )


@pytest.mark.req("REQ-031")
@pytest.mark.req("REQ-167")
def test_refunds_report_cogs_restoration_and_booking(env):
    report = call(env, "GET", "/profit/refunds-report", params=WINDOW).json()
    assert report["items"] and report["units"]["sold"] > 0
    assert Decimal(report["units"]["pct_refunds"]) == (
        Decimal(report["units"]["returned"]) / report["units"]["sold"]
    ).quantize(Decimal("0.0001"))
    rows = {i["condition"]: i for i in report["items"] if i["unit_cost"]}
    sellable, unsellable = rows["SELLABLE"], rows.get("UNSELLABLE") or rows["PENDING"]
    assert (
        sellable["cogs_restored"]["amount"] != "0.0000"
        and sellable["unsellable_loss"]["amount"] == "0.0000"
    )
    assert (
        unsellable["cogs_restored"]["amount"] == "0.0000"
        and unsellable["unsellable_loss"]["amount"] != "0.0000"
    )  # GV-016
    # the P&L restores exactly what the report says: only_restocked vs zero_for_all differs by the unsellable loss
    stores = call(env, "GET", "/stores").json()["stores"]
    india = next(s for s in stores if s["currency"] == "INR" and s["channel"] == "shopify")
    eu = next(s for s in stores if s["currency"] == "EUR" and s["channel"] == "shopify")
    # from 2 October: the seed's quarterly cost starts on 1 October; EU has unsellable returns; costs are INR, converted
    params = WINDOW | {"store": eu["id"], "from": "2026-10-02", "currency": "EUR"}
    restocked = Decimal(
        call(env, "GET", "/profit/summary", params=params).json()["metrics"]["cogs"]["amount"]
    )
    loss = Decimal(
        next(
            t
            for t in call(env, "GET", "/profit/refunds-report", params=params).json()["totals"]
            if t["currency"] == "EUR"
        )["unsellable_loss"]["amount"]
    )
    r = call(
        env,
        "PUT",
        f"/stores/{eu['id']}/refund-settings",
        json={
            "revision": eu["revision"],
            "refund_booking": "refund_date",
            "refunded_cogs_policy": "zero_for_all",
        },
    )
    assert r.status_code == 200, r.text
    everything = Decimal(
        call(env, "GET", "/profit/summary", params=params).json()["metrics"]["cogs"]["amount"]
    )
    assert (
        abs(restocked - everything - loss) < Decimal("0.01") and loss > 0
    )  # FX applied per cell vs per line: sub-cent
    # CALC-082: booking by order date moves refunds between periods but never changes their total
    whole = WINDOW | {"store": india["id"], "from": "2026-07-01", "to": "2026-12-31"}
    before = {
        t["currency"]: t["refunded"]["amount"]
        for t in call(env, "GET", "/profit/refunds-report", params=whole).json()["totals"]
    }
    call(
        env,
        "PUT",
        f"/stores/{india['id']}/refund-settings",
        json={
            "revision": india["revision"],
            "refund_booking": "order_date",
            "refunded_cogs_policy": "only_restocked",
        },
    )
    moved = call(env, "GET", "/profit/refunds-report", params=whole).json()
    assert {t["currency"]: t["refunded"]["amount"] for t in moved["totals"]} == before
    assert all(
        i["booking"] == "order_date" and i["day"] == i["order_day"]
        for i in moved["items"]
        if i["order_day"]
    )


@pytest.mark.req("REQ-027")
def test_feed_fetch_guards_without_network(monkeypatch):
    """SSRF and download guards of the feed fetcher; the network is replaced (no sockets)."""

    def refused(url, expected):
        with pytest.raises(AppError) as err:
            feed_fetch.check_url(url)
        assert err.value.code == expected

    refused("https://user:pw@feeds.example.test/a.csv", "FEED_URL_INVALID")
    refused("https://feeds.example.test:8443/a.csv", "FEED_URL_INVALID")

    def no_dns(*a, **k):
        raise OSError("no dns")

    monkeypatch.setattr(socket, "getaddrinfo", no_dns)
    refused("https://feeds.example.test/a.csv", "FEED_UNREACHABLE")
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *a, **k: [(None, None, None, None, ("93.184.216.34", 443))]
    )
    assert feed_fetch.check_url("https://feeds.example.test/a.csv")

    class Opener:
        def __init__(self, body=b"", exc=None):
            self.body, self.exc = body, exc

        def open(self, request, timeout):
            if self.exc:
                raise self.exc
            body = self.body

            class Response:
                def __enter__(self):
                    return self

                def __exit__(self, *a):
                    return False

                def read(self, n):
                    return body[:n]

            return Response()

    def fetched(opener):
        monkeypatch.setattr(feed_fetch.urllib.request, "build_opener", lambda *a: opener)
        return feed_fetch.fetch("https://feeds.example.test/a.csv")

    assert fetched(Opener(b"sku\n")) == "sku\n"
    for opener, expected in (
        (Opener(b"x" * (feed_fetch.MAX_BYTES + 1)), "IMPORT_TOO_LARGE"),
        (Opener(b"\xff\xfe"), "FEED_NOT_CSV"),
        (Opener(exc=RuntimeError("provider said secret things")), "FEED_UNREACHABLE"),
        (Opener(exc=AppError(422, "FEED_REDIRECT_REFUSED", "x")), "FEED_REDIRECT_REFUSED"),
    ):
        with pytest.raises(AppError) as err:
            fetched(opener)
        assert err.value.code == expected and "secret" not in err.value.message
    with pytest.raises(AppError) as err:
        feed_fetch._NoRedirect().redirect_request()
    assert err.value.code == "FEED_REDIRECT_REFUSED"


@pytest.mark.req("REQ-026")
def test_cost_import_undoes_the_export_formula_guard_but_still_refuses_formulas(env):
    """An exported cell guarded with a leading apostrophe ('-, '=) round-trips: the apostrophe
    is removed, and a cell that is then a formula is still refused."""
    content = "sku,receipt_date,unit_cost,currency,comment\n'=cmd,2026-10-01,1,INR,\n"
    out = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "validate_only", "file_name": "guard.csv", "content": content},
    ).json()
    assert [e["code"] for e in out["errors"]] == ["FORMULA_REJECTED"]
    guarded = "sku,receipt_date,unit_cost,currency,comment\nSKU-CANDLE-2,2026-10-03,1,INR,'-note\n"
    out = call(
        env,
        "POST",
        "/cost-import",
        json={"mode": "validate_only", "file_name": "guard2.csv", "content": guarded},
    ).json()
    assert out["errors"] == []
