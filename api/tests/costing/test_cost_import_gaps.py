# ruff: noqa: E501
"""Cost import gaps from docs/lld/cost-import.md section 7 (WP-09, REQ-026 / REQ-025) against
PostgreSQL 16: AMBIGUOUS_MATCH, INVALID_CURRENCY, IMPORT_COLUMNS, upload limits, the 200-error cap,
channel SKU / Shopify variant gid matching, validate_only writing nothing (no audit), the imported
batch reaching profit COGS from its receipt_date, and bundle refresh after an import. Synthetic
data only."""

import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.costing.service import feed_fetch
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
            text(
                "INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH cost import gaps',false)"
            ),
            {"id": ws},
        )
        c.execute(
            text(
                "INSERT INTO ws.\"user\"(id,email,display_name,password_hash) VALUES (:id,:e,'SYNTH',:h)"
            ),
            {"id": user, "e": f"costgap-{user}@example.test", "h": PASSWORDS.hash(PASSWORD)},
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
            json={"email": f"costgap-{user}@example.test", "password": PASSWORD, "method": "totp"},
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


HEAD = "sku,receipt_date,unit_cost,currency,comment\n"


def imp(env, content, mode="validate_only", name="gaps.csv"):
    return call(
        env, "POST", "/cost-import", json={"mode": mode, "file_name": name, "content": content}
    )


def map_sku(env, variant, channel_sku, gid=None, valid_from="1970-01-01", ean=None, upc=None):
    with env["engine"].begin() as c:
        store = c.execute(
            text("SELECT id FROM ws.store WHERE workspace_id = :ws ORDER BY id LIMIT 1"),
            {"ws": env["ws"]},
        ).scalar_one()
        c.execute(
            text("""INSERT INTO cost.sku_map(workspace_id,store_id,variant_id,channel_sku,shopify_variant_gid,ean,upc,matched_by,valid_from)
                    VALUES (:ws,:s,:v,:sku,:gid,:ean,:upc,'manual',:vf)"""),
            {
                "ws": env["ws"],
                "s": store,
                "v": variant,
                "sku": channel_sku,
                "gid": gid,
                "ean": ean,
                "upc": upc,
                "vf": valid_from,
            },
        )


def counts(env):
    """(live cost batches, audit rows, cost_import.committed audit rows) of the workspace."""
    with env["engine"].connect() as c:
        return c.execute(
            text("""SELECT (SELECT count(*) FROM cost.cost_batch WHERE workspace_id = :ws AND deleted_at IS NULL),
                           (SELECT count(*) FROM platform.audit_log WHERE workspace_id = :ws),
                           (SELECT count(*) FROM platform.audit_log WHERE workspace_id = :ws
                              AND action = 'cost_import.committed')"""),
            {"ws": env["ws"]},
        ).one()


def batch_on(env, variant, day):
    items = call(env, "GET", f"/variants/{variant}/cost-batches").json()["items"]
    return [b for b in items if b["receipt_date"] == day]


@pytest.mark.req("REQ-026")
def test_ambiguous_identifier_is_a_row_error_never_applied(env):
    """CALC-087: a key shared by two products matches neither."""
    map_sku(env, env["variants"]["SKU-GF-17L"], "SYNTH-AMBIG-1")
    map_sku(env, env["variants"]["SKU-CARBON-4"], "SYNTH-AMBIG-1", valid_from="2026-01-01")
    content = HEAD + "SYNTH-AMBIG-1,2027-02-01,10,INR,\n"
    out = imp(env, content).json()
    assert [(e["row"], e["field"], e["code"]) for e in out["errors"]] == [
        (2, "sku", "AMBIGUOUS_MATCH")
    ]
    assert out["valid_rows"] == 0
    r = imp(env, content, "commit")
    assert r.status_code == 422 and code(r) == "IMPORT_HAS_ERRORS"


@pytest.mark.req("REQ-026")
def test_invalid_currency_is_a_row_error(env):
    content = HEAD + (
        "SKU-GF-17L,2027-02-02,10,inr,\n"
        "SKU-GF-17L,2027-02-03,10,IN,\n"
        "SKU-GF-17L,2027-02-04,10,IN1,\n"
        "SKU-GF-17L,2027-02-05,10,INR,\n"
    )
    out = imp(env, content).json()
    assert [(e["row"], e["field"], e["code"]) for e in out["errors"]] == [
        (2, "currency", "INVALID_CURRENCY"),
        (3, "currency", "INVALID_CURRENCY"),
        (4, "currency", "INVALID_CURRENCY"),
    ]
    assert out["rows"] == 4


@pytest.mark.req("REQ-026")
def test_missing_required_column_is_refused(env):
    r = imp(env, "sku,receipt_date,unit_cost,comment\nSKU-GF-17L,2027-02-06,10,\n")
    assert r.status_code == 422 and code(r) == "IMPORT_COLUMNS"


@pytest.mark.req("REQ-026")
def test_upload_limits(env):
    rows = "".join(f"NOPE-{i},2027-01-01,1,INR,\n" for i in range(5001))
    r = imp(env, HEAD + rows)
    assert r.status_code == 422 and code(r) == "IMPORT_TOO_LARGE"  # 5,001 rows
    big = HEAD + "SKU-GF-17L,2027-02-07,1,INR," + "é" * 500_000 + "\n"  # < 1M chars, > 1 MB UTF-8
    assert len(big) <= 1_000_000 < len(big.encode())
    r = imp(env, big)
    assert r.status_code == 422 and code(r) == "IMPORT_TOO_LARGE"
    r = imp(env, "x" * 1_000_001)  # the body schema caps characters before the service
    assert r.status_code == 400 and code(r) == "VALIDATION_ERROR"


@pytest.mark.req("REQ-026")
def test_error_list_capped_at_200_while_rows_counts_all(env):
    rows = "".join(f"NOPE-{i},2027-01-01,1,INR,\n" for i in range(5000))  # 5,000 is allowed
    r = imp(env, HEAD + rows)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["rows"] == 5000 and len(out["errors"]) == 200
    assert [e["row"] for e in out["errors"]] == list(range(2, 202))


@pytest.mark.req("REQ-026")
def test_matches_channel_sku_and_shopify_variant_gid(env):
    carbon = env["variants"]["SKU-CARBON-4"]
    gid = "gid://shopify/ProductVariant/9000000001"
    map_sku(env, carbon, "SYNTH-CH-CARBON", gid=gid)
    content = HEAD + f"SYNTH-CH-CARBON,2027-02-10,11.5,INR,\n{gid},2027-02-11,12.25,INR,\n"
    out = imp(env, content, "commit").json()
    assert out["errors"] == [] and out["batches"] == 2
    for day, cost in (("2027-02-10", "11.5000"), ("2027-02-11", "12.2500")):
        assert [b["unit_cost"] for b in batch_on(env, carbon, day)] == [
            {"amount": cost, "currency": "INR"}
        ]


@pytest.mark.req("REQ-026")
def test_validate_only_writes_nothing_commit_writes_one_audit_row(env):
    content = HEAD + "SKU-GF-17L,2027-04-04,50,INR,SYNTH audit\n"
    before = counts(env)
    out = imp(env, content).json()
    assert out["errors"] == [] and out["valid_rows"] == 1
    assert counts(env) == before  # no batch, no audit row of any kind
    assert imp(env, content, "commit").json()["batches"] == 1
    after = counts(env)
    assert (after[0] - before[0], after[2] - before[2]) == (1, 1)


@pytest.mark.req("REQ-026")
def test_imported_batch_reaches_profit_cogs_from_its_receipt_date(env):
    """CALC-005: a sale on or after receipt_date uses the imported cost; an earlier one does not."""
    variant, start, end = env["variants"]["SKU-GF-22L"], date(2026, 8, 1), date(2026, 10, 20)

    def lines():
        with env["engine"].connect() as c:
            stores = read.active_store_ids(c, env["ws"])
            rows = read.line_aggregates(c, env["ws"], stores, start, end)
        return sorted(
            (
                (r["store_id"], r["day"], r["units"], r["cogs"])
                for r in rows
                if r["variant_id"] == variant
            ),
            key=str,
        )

    before = lines()
    with env["engine"].connect() as c:
        batch_days = set(
            c.execute(
                text("SELECT receipt_date FROM cost.cost_batch WHERE variant_id = :v"),
                {"v": variant},
            ).scalars()
        )
    sale_days = sorted({d for _, d, _, cogs in before if cogs is not None})
    receipt = next(d for d in sale_days[1:] if d not in batch_days)
    cost = Decimal("4321.1234")
    out = imp(
        env, HEAD + f"SKU-GF-22L,{receipt.isoformat()},{cost},INR,SYNTH profit\n", "commit"
    ).json()
    assert out["batches"] == 1
    after = lines()
    on_day = [(units, cogs) for _, d, units, cogs in after if d == receipt]
    assert on_day and all(cogs == units * cost for units, cogs in on_day)
    earlier = [r for r in after if r[1] < receipt]
    assert earlier and earlier == [r for r in before if r[1] < receipt]
    assert all(cogs != units * cost for _, _, units, cogs in earlier)


@pytest.mark.req("REQ-025")
def test_import_refreshes_derived_bundle_cost(env):
    gf, carbon, bundle = (
        env["variants"]["SKU-GF-17L"],
        env["variants"]["SKU-CARBON-4"],
        env["bundle"],
    )
    r = call(
        env,
        "PUT",
        f"/bundles/{bundle}",
        json={
            "components": [
                {"variant_id": str(gf), "units": "1"},
                {"variant_id": str(carbon), "units": "2"},
            ]
        },
    )
    assert r.status_code == 200, r.text
    assert batch_on(env, bundle, "2027-05-05") == []
    content = HEAD + "SKU-GF-17L,2027-05-05,100,INR,\nSKU-CARBON-4,2027-05-05,7.5,INR,\n"
    assert imp(env, content, "commit").json()["batches"] == 2
    derived = batch_on(env, bundle, "2027-05-05")
    assert [(b["source"], b["unit_cost"]) for b in derived] == [
        ("bundle", {"amount": "115.0000", "currency": "INR"})
    ]


@pytest.mark.req("REQ-026")
def test_matches_ean_and_upc_without_a_sku_column(env):
    """CALC-087 / spec §3.6: a row may name its product by EAN or UPC instead of SKU."""
    gf22, carbon = env["variants"]["SKU-GF-22L"], env["variants"]["SKU-CARBON-4"]
    map_sku(env, gf22, "SYNTH-CH-EAN", ean="0000000000017")
    map_sku(env, carbon, "SYNTH-CH-UPC", upc="000000000024")
    content = (
        "ean,upc,receipt_date,unit_cost,currency\n"
        "0000000000017,,2027-06-01,21.5,INR\n,000000000024,2027-06-02,3.25,INR\n"
    )
    out = imp(env, content, "commit").json()
    assert out["errors"] == [] and out["batches"] == 2
    assert [b["unit_cost"]["amount"] for b in batch_on(env, gf22, "2027-06-01")] == ["21.5000"]
    assert [b["unit_cost"]["amount"] for b in batch_on(env, carbon, "2027-06-02")] == ["3.2500"]
    assert batch_on(env, carbon, "2027-06-01") == batch_on(env, gf22, "2027-06-02") == []


@pytest.mark.req("REQ-026")
def test_barcode_shared_by_two_products_or_disagreeing_keys_are_ambiguous(env):
    """CALC-087: more than one master sharing any identifier -> AMBIGUOUS_MATCH, never applied."""
    gf17, carbon = env["variants"]["SKU-GF-17L"], env["variants"]["SKU-CARBON-4"]
    map_sku(env, gf17, "SYNTH-CH-EAN-A", ean="0000000000031")
    map_sku(env, carbon, "SYNTH-CH-EAN-B", ean="0000000000031")
    map_sku(env, carbon, "SYNTH-CH-EAN-C", ean="0000000000048")
    content = (
        "sku,ean,receipt_date,unit_cost,currency\n"
        ",0000000000031,2027-06-03,10,INR\n"
        "SKU-GF-17L,0000000000048,2027-06-04,10,INR\n"  # SKU says one product, EAN another
        "SKU-GF-17L,0000000000999,2027-06-05,10,INR\n"  # unknown EAN, SKU still matches
    )
    out = imp(env, content).json()
    assert [(e["row"], e["field"], e["code"]) for e in out["errors"]] == [
        (2, "ean", "AMBIGUOUS_MATCH"),
        (3, "sku", "AMBIGUOUS_MATCH"),
    ]
    assert out["valid_rows"] == 1
    r = imp(env, content, "commit")
    assert r.status_code == 422 and code(r) == "IMPORT_HAS_ERRORS"
    assert r.json()["error"]["details"]["fields"] == out["errors"]
    assert batch_on(env, gf17, "2027-06-05") == []


@pytest.mark.req("REQ-026")
def test_sku_only_file_matches_skus_never_barcodes(env):
    """A sku-only file behaves as before: the sku cell is not compared with EAN / UPC values."""
    map_sku(env, env["variants"]["SKU-GF-22L"], "SYNTH-CH-EAN-D", ean="0000000000055")
    out = imp(env, HEAD + "0000000000055,2027-06-06,1,INR,\nSKU-GF-22L,2027-06-06,1,INR,\n").json()
    assert [(e["row"], e["field"], e["code"]) for e in out["errors"]] == [
        (2, "sku", "UNMATCHED_IDENTIFIER")
    ]
    assert out["valid_rows"] == 1


@pytest.mark.req("REQ-027")
def test_feed_run_persists_and_returns_its_row_errors(env, monkeypatch):
    """F-C07: a failed run keeps its row errors (first 200; no cell values) on the feed."""
    monkeypatch.setattr(feed_fetch, "check_url", lambda url: url)
    bad = HEAD + "SYNTH-NO-SUCH-PRODUCT,2027-06-07,1,INR,\nSKU-GF-17L,2027-06-07,-1,INR,\n"
    monkeypatch.setattr(feed_fetch, "fetch", lambda url: bad)
    feed = call(
        env,
        "POST",
        "/cogs-feeds",
        json={"name": "SYNTH errors sheet", "url": "https://feeds.example.test/errors.csv"},
    ).json()
    r = call(env, "POST", f"/cogs-feeds/{feed['id']}/run")
    assert r.status_code == 422 and code(r) == "IMPORT_HAS_ERRORS"
    expected = [
        (2, "sku", "UNMATCHED_IDENTIFIER"),
        (3, "unit_cost", "INVALID_AMOUNT"),
    ]
    run_errors = r.json()["error"]["details"]["fields"]
    assert [(e["row"], e["field"], e["code"]) for e in run_errors] == expected

    def listed():
        items = call(env, "GET", "/cogs-feeds").json()["items"]
        return next(f for f in items if f["id"] == feed["id"])

    stored = listed()
    assert stored["last_status"] == "IMPORT_HAS_ERRORS" and stored["last_errors"] == run_errors
    assert all(set(e) == {"row", "field", "code", "message"} for e in stored["last_errors"])
    assert "SYNTH-NO-SUCH-PRODUCT" not in str(stored["last_errors"])  # no cell values kept
    many = HEAD + "".join(f"NOPE-{i},2027-01-01,1,INR,\n" for i in range(250))
    monkeypatch.setattr(feed_fetch, "fetch", lambda url: many)
    assert call(env, "POST", f"/cogs-feeds/{feed['id']}/run").status_code == 422
    assert len(listed()["last_errors"]) == 200
    monkeypatch.setattr(feed_fetch, "fetch", lambda url: HEAD + "SKU-GF-17L,2027-06-08,1,INR,\n")
    assert call(env, "POST", f"/cogs-feeds/{feed['id']}/run").json()["batches"] == 1
    cleared = listed()
    assert cleared["last_status"] == "ok" and cleared["last_errors"] == []


@pytest.mark.req("REQ-026")
@pytest.mark.parametrize(
    ("barcode", "keys"),
    [
        ("0000000000017", ("0000000000017", None)),  # EAN-13
        ("000000000024", (None, "000000000024")),  # UPC-A
        ("12345670", ("12345670", None)),  # EAN-8
        ("00012345600012", ("00012345600012", None)),  # GTIN-14
        ("ABC-123", (None, None)),  # not a GTIN: not stored
        ("", (None, None)),
        (None, (None, None)),
    ],
)
def test_shopify_barcode_maps_to_ean_or_upc_by_length(barcode, keys):
    from app.costing.domain.rules import barcode_keys

    assert barcode_keys(barcode) == keys


@pytest.mark.req("REQ-174")
def test_closed_month_keeps_derived_bundle_batches_and_accepts_unchanged_feed_rows(env):
    """C1 / C3: after a month is closed, a component cost change still refreshes the bundle
    (derived batches dated in the closed month stay), and a recurring feed that re-sends its
    closed-month rows unchanged is not an IMPORT_HAS_ERRORS run."""
    bundle = env["bundle"]
    r = imp(env, HEAD + "SKU-GF-17L,2026-08-01,100,INR,\nSKU-CARBON-4,2026-08-01,5,INR,\n", "commit")
    assert r.status_code == 200, r.text
    assert [b["unit_cost"]["amount"] for b in batch_on(env, bundle, "2026-08-01")] == ["110.0000"]
    with env["engine"].begin() as c:
        store, user = c.execute(
            text("""SELECT (SELECT id FROM ws.store WHERE workspace_id = :ws LIMIT 1),
                           (SELECT id FROM ws."user" WHERE email LIKE 'costgap-%' LIMIT 1)"""),
            {"ws": env["ws"]},
        ).one()
        c.execute(
            text("""INSERT INTO ws.period(workspace_id, store_id, grain, period_key, starts_at, ends_at,
                      is_closed, closed_at, closed_by, close_hash)
                    VALUES (:ws, :s, 'month', '2026-08', '2026-08-01T00:00:00Z', '2026-09-01T00:00:00Z',
                      true, now(), :u, 'synth')"""),
            {"ws": env["ws"], "s": store, "u": user},
        )
    # C1: a later component cost refreshes the bundle; the closed month's derived batch stays
    # (both components: earlier tests left a GF batch at 1 before this day)
    r = imp(env, HEAD + "SKU-GF-17L,2027-07-01,100,INR,\nSKU-CARBON-4,2027-07-01,9,INR,\n", "commit")
    assert r.status_code == 200, r.text
    assert r.json()["batches"] == 2
    assert [b["unit_cost"]["amount"] for b in batch_on(env, bundle, "2026-08-01")] == ["110.0000"]
    assert [b["unit_cost"]["amount"] for b in batch_on(env, bundle, "2027-07-01")] == ["118.0000"]
    # C3: the feed's history row repeats the closed month's batch: unchanged, not PERIOD_CLOSED
    r = imp(env, HEAD + "SKU-GF-17L,2026-08-01,100,INR,\nSKU-GF-17L,2027-07-02,101,INR,\n", "commit")
    assert r.status_code == 200, r.text
    assert (r.json()["batches"], r.json()["unchanged"]) == (1, 1)
    # a different cost in the closed month is still refused
    r = imp(env, HEAD + "SKU-GF-17L,2026-08-01,999,INR,\n", "validate_only")
    assert [e["code"] for e in r.json()["errors"]] == ["PERIOD_CLOSED"]
