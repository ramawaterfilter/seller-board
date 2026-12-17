# ruff: noqa: E501
"""LLD gap tests for B2B posting (WP-31; docs/lld/b2b-post.md section 7 "Gaps") against
PostgreSQL 16: number errors at posting (DC-10), the internal-number skip, fractional stock
deduction and cancellation without stock reversal, credit-note maker != checker, draft
validation codes and concurrent posts on one internal series. Synthetic data only (SYNTH
GSTINs, @example.test users); own workspace, fixtures copied from test_b2b_api.py."""

import os
import threading
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from app.b2b.domain.documents import internal_doc_no
from app.b2b.service import workflow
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

ROOT = Path(__file__).resolve().parents[3]
SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"
PASSWORD = "synthetic-password-for-tests"
DAY = "2026-10-05"
pytestmark = pytest.mark.db
GRANTS = {  # the maker also holds b2b.approve, so the service (not the route) refuses approval
    "maker": ("b2b.read", "b2b.write", "b2b.approve", "tax.master.write", "tax.master.approve"),
    "checker": ("b2b.read", "b2b.approve", "tax.master.write", "tax.master.approve"),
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
            text("INSERT INTO ws.workspace(id,name,demo_mode) VALUES (:id,'SYNTH b2b gaps',false)"),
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
        yield {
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


def line(env, qty="10", price="1000"):
    return {
        "variant_id": env["variant"],
        "warehouse_id": env["warehouse"],
        "hsn": "8421",
        "qty": qty,
        "list_price": price,
    }


def body(env, customer=None, lines=None, **extra):
    return {
        "customer_id": customer or str(env["customers"]["C-001"]),
        "doc_date": DAY,
        "lines": lines or [line(env)],
    } | extra


def draft(env, **kw):
    return call(env, "maker", "POST", "/b2b/invoices", 201, json=body(env, **kw)).json()


def approve(env, kind, doc):
    return call(
        env, "checker", "POST", f"/b2b/{kind}/{doc['id']}/approve", 200, json={"revision": 1}
    ).json()


def post(env, kind, approved, doc_no=None, who="checker"):
    payload = {"revision": approved["revision"]} | ({"doc_no": doc_no} if doc_no else {})
    return call(env, who, "POST", f"/b2b/{kind}/{approved['id']}/post", json=payload)


def credit_note(env, inv_id, reason="sales_return", **extra):
    payload = {"invoice_id": inv_id, "doc_date": DAY, "reason": reason} | extra
    return call(env, "maker", "POST", "/b2b/credit-notes", 201, json=payload).json()


def detail(env, inv_id):
    return call(env, "maker", "GET", f"/b2b/invoices/{inv_id}", 200).json()


def next_invoice_no(env) -> str:
    with env["engine"].connect() as c:
        prefix, pad, n = c.execute(
            text("""SELECT prefix, pad_width, next_no FROM b2b.doc_series WHERE workspace_id = :ws
                    AND legal_entity_id = :e AND fy = '2026-27' AND doc_type = 'invoice'"""),
            {"ws": env["workspace"], "e": env["entity"]},
        ).one()
    return internal_doc_no(prefix, pad, n)


def moves(env, *refs):
    with env["engine"].connect() as c:
        rows = c.execute(
            text("""SELECT kind, qty FROM inv.stock_movement WHERE workspace_id = :ws
                    AND reference = ANY(:refs) ORDER BY kind, qty"""),
            {"ws": env["workspace"], "refs": list(refs)},
        ).all()
    return [tuple(r) for r in rows]


def set_stock_deduction(env, on: bool):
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
            "stock_deduction": on,
            "ecl_matrix": mine["ecl_matrix"],
        },
    )


@pytest.mark.req("REQ-107")
@pytest.mark.req("REQ-108")
def test_number_errors_at_posting_series_missing_invalid_and_duplicate(env):
    """Gap 1: DOC_SERIES_MISSING (422), DOC_NO_INVALID (422) and DOC_NO_DUPLICATE (409) are
    raised at posting by common.py::attach_number; a failed post leaves the document approved
    and consumes no number. The registry is shared by invoices and credit notes per entity x FY."""
    fy_day = "2027-05-10"  # FY 2027-28: the seed has series for 2026-27 only
    first = approve(env, "invoices", draft(env, doc_date=fy_day))
    r = post(env, "invoices", first)
    assert r.status_code == 422 and code(r) == "DOC_SERIES_MISSING"
    assert detail(env, first["id"])["status"] == "approved"
    call(  # an external series (the default mode) for FY 2027-28
        env,
        "maker",
        "POST",
        "/tax/doc-series",
        201,
        json={"legal_entity_id": str(env["entity"]), "fy": "2027-28", "doc_type": "invoice"},
    )
    for bad in ("EXT 27-28 0001", "EXT/27-28/000001X", "EXT_1"):  # space, 17 chars, underscore
        r = post(env, "invoices", first, doc_no=bad)
        assert r.status_code == 422 and code(r) == "DOC_NO_INVALID", bad
    assert post(env, "invoices", first, doc_no="EXT/27-28/0001").status_code == 200
    second = approve(env, "invoices", draft(env, doc_date=fy_day))
    r = post(env, "invoices", second, doc_no="EXT/27-28/0001")
    assert r.status_code == 409 and code(r) == "DOC_NO_DUPLICATE"
    d = detail(env, second["id"])
    assert (d["status"], d["doc_no"]) == ("approved", None)
    assert post(env, "invoices", second, doc_no="EXT/27-28/0002").status_code == 200
    # credit notes: no credit-note series for the FY yet, then the shared registry
    cn = approve(
        env,
        "credit-notes",
        credit_note(env, first["id"], reason="invoice_cancellation", doc_date=fy_day),
    )
    r = post(env, "credit-notes", cn, doc_no="CN-27-0001")
    assert r.status_code == 422 and code(r) == "DOC_SERIES_MISSING"
    call(
        env,
        "maker",
        "POST",
        "/tax/doc-series",
        201,
        json={"legal_entity_id": str(env["entity"]), "fy": "2027-28", "doc_type": "credit_note"},
    )
    r = post(env, "credit-notes", cn, doc_no="CN 27 0001")
    assert r.status_code == 422 and code(r) == "DOC_NO_INVALID"
    r = post(env, "credit-notes", cn, doc_no="EXT/27-28/0001")  # held by the invoice
    assert r.status_code == 409 and code(r) == "DOC_NO_DUPLICATE"
    assert post(env, "credit-notes", cn, doc_no="CN-27-0001").status_code == 200


@pytest.mark.req("REQ-107")
def test_internal_number_skips_a_number_already_registered(env):
    """Gap 2: when another document already holds the next internal invoice number in the
    entity x FY registry (here an external-series credit note posted with that number, the
    same as an imported document would), posting skips to the next free number; the series
    then continues gap-free."""
    held = next_invoice_no(env)
    base = approve(env, "invoices", draft(env))
    base_no = post(env, "invoices", base).json()["doc_no"]
    assert base_no == held
    taken = next_invoice_no(env)
    cn = approve(
        env,
        "credit-notes",
        credit_note(
            env,
            base["id"],
            lines=[{"invoice_line_id": detail(env, base["id"])["lines"][0]["id"], "qty": "1"}],
        ),
    )
    assert post(env, "credit-notes", cn, doc_no=taken).json()["doc_no"] == taken
    first = post(env, "invoices", approve(env, "invoices", draft(env))).json()["doc_no"]
    second = post(env, "invoices", approve(env, "invoices", draft(env))).json()["doc_no"]
    n = int(taken[-4:])
    assert (int(first[-4:]), int(second[-4:])) == (n + 1, n + 2)
    assert first[:-4] == second[:-4] == taken[:-4] == "B2B/26-27/"


@pytest.mark.req("REQ-114")
@pytest.mark.req("REQ-180")
def test_fractional_quantity_dispatch_and_cancel_without_stock_reversal(env):
    """Gap 3 (CALC-096): with stock deduction on, dispatch moves whole units only; a line with a
    fractional quantity moves nothing and is counted in `skipped`. Cancelling a posted invoice
    through its full-value cancellation credit note does NOT reverse the dispatched stock: this
    is the intended rule per docs/lld/b2b-post.md section 5 ("Cancelling a posted invoice": no
    stock reversal; stock returns only through SELLABLE lines of a posted credit note, i.e. a
    credit note with restock)."""
    set_stock_deduction(env, True)
    try:
        inv = approve(env, "invoices", draft(env, lines=[line(env, qty="2.5"), line(env, qty="3")]))
        posted = post(env, "invoices", inv).json()
        assert posted["stock"] == {"moved": 1, "skipped": 1}
        dispatched = f"B2B {posted['doc_no']}"
        assert moves(env, dispatched) == [("removed", 3)]
        cn = approve(
            env, "credit-notes", credit_note(env, inv["id"], reason="invoice_cancellation")
        )
        r = post(env, "credit-notes", cn, doc_no="CN-FRAC-1")
        assert r.status_code == 200 and r.json()["stock"] == {"moved": 0, "skipped": 0}
        head = detail(env, inv["id"])
        call(
            env,
            "checker",
            "POST",
            f"/b2b/invoices/{inv['id']}/cancel",
            200,
            json={
                "revision": head["revision"],
                "reason": "order withdrawn",
                "credit_note_id": cn["id"],
            },
        )
        assert detail(env, inv["id"])["status"] == "cancelled"
        assert moves(env, dispatched, "B2B return CN-FRAC-1") == [("removed", 3)]
    finally:
        set_stock_deduction(env, False)


@pytest.mark.req("REQ-108")
def test_credit_note_maker_cannot_approve_but_may_post(env):
    """Gap 4: the maker of a credit note cannot approve it (403 MAKER_CHECKER_VIOLATION, even
    holding b2b.approve); once a different person approved it, the maker may post it (spec §7.4)."""
    inv = approve(env, "invoices", draft(env))
    post(env, "invoices", inv)
    first_line = detail(env, inv["id"])["lines"][0]["id"]
    cn = credit_note(env, inv["id"], lines=[{"invoice_line_id": first_line, "qty": "1"}])
    r = call(env, "maker", "POST", f"/b2b/credit-notes/{cn['id']}/approve", json={"revision": 1})
    assert r.status_code == 403 and code(r) == "MAKER_CHECKER_VIOLATION"
    approved = approve(env, "credit-notes", cn)
    r = post(env, "credit-notes", approved, doc_no="CN-MAKER-1", who="maker")
    assert r.status_code == 200 and r.json()["doc_no"] == "CN-MAKER-1"
    with env["engine"].connect() as c:
        row = c.execute(
            text(
                "SELECT status, maker_id, checker_id, posted_by FROM b2b.credit_note WHERE id = :id"
            ),
            {"id": cn["id"]},
        ).one()
    users = env["users"]
    assert tuple(row) == ("posted", users["maker"], users["checker"], users["maker"])


@pytest.mark.req("REQ-107")
@pytest.mark.req("REQ-108")
def test_draft_validation_codes(env):
    """Gap 5: the 422 draft codes of service/invoices.py::_context, _lines, _totals and
    credit_notes.py::create. An empty invoice `lines` list is refused earlier by the request
    schema (min_length=1 -> 400 VALIDATION_ERROR), so LINES_REQUIRED is reachable through the
    API only on a credit note."""
    overseas = call(
        env,
        "maker",
        "POST",
        "/b2b/customers",
        201,
        json={
            "legal_entity_id": str(env["entity"]),
            "customer_code": "C-GAP-1",
            "legal_name": "Buyer C-GAP-1",
            "customer_type": "dealer",
            "gst_registration_type": "overseas",
            "country": "US",
        },
    ).json()["id"]
    r = call(env, "maker", "POST", "/b2b/invoices", json=body(env, customer=overseas))
    assert r.status_code == 422 and code(r) == "PLACE_OF_SUPPLY_REQUIRED"
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/invoices",
        json=body(env, customer=overseas, export_mode="export_lut", currency="USD"),
    )
    assert r.status_code == 422 and code(r) == "FX_RATE_REQUIRED"
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/invoices",
        json=body(env, customer=overseas, export_mode="export_lut", currency="USD", fx_rate="0"),
    )
    assert r.status_code == 422 and code(r) == "FX_RATE_REQUIRED"
    r = call(env, "maker", "POST", "/b2b/invoices", json=body(env) | {"lines": []})
    assert r.status_code == 400 and code(r) == "VALIDATION_ERROR"
    r = call(  # 10 x 1000 = 10,000.00 of line value
        env, "maker", "POST", "/b2b/invoices", json=body(env, invoice_discount="10000.0001")
    )
    assert r.status_code == 422 and code(r) == "DISCOUNT_EXCEEDS_VALUE"
    inv = approve(env, "invoices", draft(env))
    post(env, "invoices", inv)
    r = call(
        env,
        "maker",
        "POST",
        "/b2b/credit-notes",
        json={"invoice_id": inv["id"], "doc_date": DAY, "reason": "price_adjustment", "lines": []},
    )
    assert r.status_code == 422 and code(r) == "LINES_REQUIRED"
    with env["engine"].begin() as c:
        c.execute(
            text("UPDATE tax.entity_setting SET state_code = NULL WHERE legal_entity_id = :e"),
            {"e": env["entity"]},
        )
    try:
        r = call(env, "maker", "POST", "/b2b/invoices", json=body(env))
        assert r.status_code == 422 and code(r) == "SUPPLIER_STATE_MISSING"
    finally:
        with env["engine"].begin() as c:
            c.execute(
                text("UPDATE tax.entity_setting SET state_code = '33' WHERE legal_entity_id = :e"),
                {"e": env["entity"]},
            )
    assert set(r.json()["error"]) == {"code", "message", "details", "trace_id"}


@pytest.mark.req("REQ-107")
def test_concurrent_posts_on_one_internal_series_get_consecutive_numbers(env):
    """Gap 6: two posts on the same internal series from two DB connections. The first holds
    the b2b.doc_series row lock (FOR UPDATE) until it commits; the second blocks on it, then
    reads the advanced next_no. Two distinct consecutive numbers, never a duplicate."""
    a = approve(env, "invoices", draft(env))
    b = approve(env, "invoices", draft(env))
    ws, checker, engine = env["workspace"], env["users"]["checker"], env["engine"]
    expected = next_invoice_no(env)

    def scoped(conn):
        conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(ws)})
        conn.execute(text("SET LOCAL lock_timeout = '20s'"))

    out: dict = {}

    def second():
        try:
            with engine.begin() as conn:
                scoped(conn)
                out["b"] = workflow.post(conn, ws, checker, b["id"], b["revision"], None)
        except Exception as exc:  # surfaced by the assertion below
            out["error"] = exc

    with engine.connect() as conn_a:
        tx = conn_a.begin()
        scoped(conn_a)
        first = workflow.post(conn_a, ws, checker, a["id"], a["revision"], None)
        worker = threading.Thread(target=second)
        worker.start()
        worker.join(timeout=1.5)
        assert worker.is_alive(), "the second post did not wait for the series lock"
        tx.commit()
    worker.join(timeout=30)
    assert not worker.is_alive() and "error" not in out, out.get("error")
    numbers = [first["doc_no"], out["b"]["doc_no"]]
    assert numbers[0] == expected
    assert int(numbers[1][-4:]) == int(numbers[0][-4:]) + 1
    with engine.connect() as c:
        stored = (
            c.execute(
                text("SELECT doc_no FROM b2b.invoice WHERE id = ANY(:ids) ORDER BY doc_no"),
                {"ids": [a["id"], b["id"]]},
            )
            .scalars()
            .all()
        )
    assert stored == sorted(numbers) and len(set(stored)) == 2


@pytest.mark.req("REQ-174")
@pytest.mark.req("REQ-107")
def test_posting_into_a_closed_month_is_refused(env):
    """Spec §7.4 posting step 1 / REQ-174: an approved document dated in a closed month of its
    store is not posted (422 PERIOD_CLOSED with the month, store and suggested open month);
    after reopen it posts."""
    approved = approve(env, "invoices", draft(env, doc_date="2026-09-15"))
    with env["engine"].begin() as c:
        store, name = c.execute(
            text("""SELECT s.id, s.name FROM b2b.invoice i JOIN ws.store s ON s.id = i.store_id
                    WHERE i.id = :id"""),
            {"id": approved["id"]},
        ).one()

    def set_closed(closed: bool):
        with env["engine"].begin() as c:
            c.execute(
                text("""INSERT INTO ws.period (workspace_id, store_id, grain, period_key, starts_at,
                          ends_at)
                        VALUES (:ws, :st, 'month', '2026-09', '2026-08-31T18:30:00+00:00',
                                '2026-09-30T18:30:00+00:00')
                        ON CONFLICT ON CONSTRAINT ux_period_key DO NOTHING"""),
                {"ws": env["workspace"], "st": store},
            )
            c.execute(
                text("""UPDATE ws.period SET is_closed = :c,
                          closed_at = CASE WHEN :c THEN now() END,
                          close_hash = CASE WHEN :c THEN 'synthetic-hash' END
                        WHERE workspace_id = :ws AND store_id = :st AND period_key = '2026-09'"""),
                {"ws": env["workspace"], "st": store, "c": closed},
            )

    set_closed(True)
    try:
        r = post(env, "invoices", approved)
        assert r.status_code == 422 and code(r) == "PERIOD_CLOSED", r.text
        assert r.json()["error"]["details"] == {
            "closed_period": "2026-09",
            "suggested_period": "2026-10",
            "store_id": str(store),
            "store_name": name,
        }
        assert detail(env, approved["id"])["status"] == "approved"  # nothing consumed
    finally:
        set_closed(False)
    assert post(env, "invoices", approved).status_code == 200
