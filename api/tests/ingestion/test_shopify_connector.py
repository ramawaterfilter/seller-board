"""CON-05 Shopify connector unit tests (REQ-123, F-K05). No network: the HTTP opener is faked."""

import asyncio
import io
import json
from email.message import Message
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from uuid import uuid4

import pytest
from app.errors import AppError
from app.ingestion.connectors.shopify import client as client_mod
from app.ingestion.connectors.shopify.client import API_VERSION, ShopifyClient, shop_domain
from app.ingestion.service import credentials as cred_mod
from app.ingestion.service import shopify as svc
from cryptography.fernet import Fernet

pytestmark = pytest.mark.req("REQ-123")
DOMAIN = "synth-store.myshopify.com"
OFFLINE = {"auth_mode": "offline_token", "access_token": "synthetic-not-a-token"}
CLIENT = {"auth_mode": "client_credentials", "client_id": "synth-id", "client_secret": "synth"}


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def instant(_):
        return None

    monkeypatch.setattr(client_mod.asyncio, "sleep", instant)


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, version=API_VERSION):
        super().__init__(body)
        self.headers = {"X-Shopify-API-Version": version}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_opener(monkeypatch, outcome):
    """outcome: bytes/FakeResponse to return, or an exception to raise from open()."""
    seen = []

    class Opener:
        def open(self, request, timeout):
            seen.append(request)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome if isinstance(outcome, FakeResponse) else FakeResponse(outcome)

    monkeypatch.setattr(client_mod, "build_opener", lambda *handlers: Opener())
    return seen


def http_error(code, retry_after=None):
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return HTTPError("https://x", code, "err", headers, None)


def code_of(call):
    with pytest.raises(AppError) as exc:
        call()
    return exc.value.code


# --- domain and client construction -------------------------------------------------------


@pytest.mark.parametrize("value", [" Synth-Store.myshopify.com ", "a.myshopify.com"])
def test_shop_domain_normalises_valid_domains(value):
    assert shop_domain(value) == value.strip().lower()


@pytest.mark.parametrize(
    "value",
    [
        "https://synth.myshopify.com",
        "synth.myshopify.com/admin",
        "synth.example.test",
        "-x.myshopify.com",
    ],
)
def test_shop_domain_rejects_urls_paths_and_other_hosts(value):
    with pytest.raises(ValueError):
        shop_domain(value)


def test_unverified_api_version_is_rejected():
    assert code_of(lambda: ShopifyClient(DOMAIN, OFFLINE, "2020-01")) == "API_VERSION_UNVERIFIED"


# --- HTTP layer: revocation, throttling, size and version guards --------------------------


def test_request_returns_json_over_https_post(monkeypatch):
    seen = fake_opener(monkeypatch, b'{"data": {"ok": true}}')
    body = ShopifyClient(DOMAIN, OFFLINE)._request(
        f"/admin/api/{API_VERSION}/graphql.json", b"{}", {}
    )
    assert body == {"data": {"ok": True}}
    assert seen[0].full_url.startswith(f"https://{DOMAIN}/") and seen[0].get_method() == "POST"


def test_request_rejects_changed_api_version(monkeypatch):
    fake_opener(monkeypatch, FakeResponse(b"{}", version="2025-01"))
    client = ShopifyClient(DOMAIN, OFFLINE)
    assert (
        code_of(lambda: client._request("/admin/api/x/graphql.json", b"", {}))
        == "API_VERSION_CHANGED"
    )


def test_request_rejects_oversized_response(monkeypatch):
    fake_opener(monkeypatch, b" " * (8 * 1024 * 1024 + 1))
    client = ShopifyClient(DOMAIN, OFFLINE)
    assert (
        code_of(lambda: client._request("/admin/oauth/access_token", b"", {}))
        == "SHOPIFY_RESPONSE_TOO_LARGE"
    )


@pytest.mark.parametrize("status", [401, 403])
def test_revoked_access_maps_to_connector_revoked(monkeypatch, status):
    fake_opener(monkeypatch, http_error(status))
    client = ShopifyClient(DOMAIN, OFFLINE)
    assert code_of(lambda: client._request("/p", b"", {})) == "CONNECTOR_REVOKED"


@pytest.mark.parametrize(
    ("body", "suffix"),
    [
        (
            b'{"error": "invalid_client", "error_description": "SYNTH provider text"}',
            "(invalid_client)",
        ),
        (
            b"Oauth error shop_not_permitted: Client credentials cannot be performed",
            "(shop_not_permitted)",
        ),
        (b"<html>not json</html>", "credentials. Check"),
        (b'{"error": "Not A Code!"}', "credentials. Check"),
    ],
)
def test_refused_token_exchange_is_credentials_rejected(monkeypatch, body, suffix):
    error = HTTPError("https://x", 400, "err", Message(), io.BytesIO(body))
    fake_opener(monkeypatch, error)
    client = ShopifyClient(DOMAIN, OFFLINE)
    with pytest.raises(AppError) as exc:
        client._request("/admin/oauth/access_token", b"", {})
    assert exc.value.code == "SHOPIFY_CREDENTIALS_REJECTED" and exc.value.status == 403
    assert suffix in exc.value.message and "SYNTH provider text" not in exc.value.message


@pytest.mark.parametrize(("header", "expected"), [("7", 7), ("999", 60), ("soon", 2), (None, 2)])
def test_http_429_carries_bounded_retry_after(monkeypatch, header, expected):
    fake_opener(monkeypatch, http_error(429, header))
    with pytest.raises(AppError) as exc:
        ShopifyClient(DOMAIN, OFFLINE)._request("/p", b"", {})
    assert exc.value.code == "SHOPIFY_THROTTLED" and exc.value.retry_after == expected


@pytest.mark.parametrize("error", [http_error(500), URLError("down"), TimeoutError()])
def test_other_failures_are_generic_unavailable(monkeypatch, error):
    fake_opener(monkeypatch, error)
    client = ShopifyClient(DOMAIN, OFFLINE)
    assert code_of(lambda: client._request("/p", b"", {})) == "SHOPIFY_UNAVAILABLE"


def test_invalid_json_is_unavailable_not_a_crash(monkeypatch):
    fake_opener(monkeypatch, b"<html>")
    client = ShopifyClient(DOMAIN, OFFLINE)
    assert code_of(lambda: client._request("/p", b"", {})) == "SHOPIFY_UNAVAILABLE"


# --- tokens -----------------------------------------------------------------------------


def test_offline_token_is_used_as_is():
    assert asyncio.run(ShopifyClient(DOMAIN, OFFLINE).access_token()) == OFFLINE["access_token"]


def test_client_credentials_token_is_fetched_once_and_cached(monkeypatch):
    calls = []
    client = ShopifyClient(DOMAIN, CLIENT)
    monkeypatch.setattr(
        client, "_request", lambda *a: calls.append(a) or {"access_token": "t", "expires_in": 3600}
    )
    assert asyncio.run(client.access_token()) == "t"
    assert asyncio.run(client.access_token()) == "t"
    assert len(calls) == 1 and b"grant_type=client_credentials" in calls[0][1]


def test_invalid_token_response_is_rejected(monkeypatch):
    client = ShopifyClient(DOMAIN, CLIENT)
    monkeypatch.setattr(client, "_request", lambda *a: {"access_token": 5})
    assert code_of(lambda: asyncio.run(client.access_token())) == "SHOPIFY_AUTH_INVALID"


# --- GraphQL query loop ------------------------------------------------------------------


def scripted(monkeypatch, client, results):
    """Each _request call pops the next item; AppError items are raised."""
    queue = list(results)

    def fake(*_):
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    monkeypatch.setattr(client, "_request", fake)
    return queue


THROTTLED = {"errors": [{"extensions": {"code": "THROTTLED"}}]}
OK = {
    "data": {"x": 1},
    "extensions": {"cost": {"throttleStatus": {"currentlyAvailable": 900, "restoreRate": 50}}},
}


def test_query_retries_graphql_throttling_then_succeeds(monkeypatch):
    client = ShopifyClient(DOMAIN, OFFLINE)
    left = scripted(monkeypatch, client, [THROTTLED, THROTTLED, OK])
    assert asyncio.run(client.query("{x}")) == {"x": 1} and left == []


def test_query_retries_http_throttling(monkeypatch):
    client = ShopifyClient(DOMAIN, OFFLINE)
    scripted(monkeypatch, client, [AppError(429, "SHOPIFY_THROTTLED", "t"), OK])
    assert asyncio.run(client.query("{x}")) == {"x": 1}


def test_query_gives_up_after_four_throttled_attempts(monkeypatch):
    client = ShopifyClient(DOMAIN, OFFLINE)
    scripted(monkeypatch, client, [THROTTLED] * 4)
    assert code_of(lambda: asyncio.run(client.query("{x}"))) == "SHOPIFY_THROTTLED"


@pytest.mark.parametrize(
    ("result", "code"),
    [
        ({"errors": [{"extensions": {"code": "ACCESS_DENIED"}}]}, "SHOPIFY_SCOPE_MISSING"),
        ({"errors": [{"message": "boom"}]}, "SHOPIFY_QUERY_FAILED"),
        ({"data": None}, "SHOPIFY_RESPONSE_INVALID"),
    ],
)
def test_query_error_mapping(monkeypatch, result, code):
    client = ShopifyClient(DOMAIN, OFFLINE)
    scripted(monkeypatch, client, [result])
    assert code_of(lambda: asyncio.run(client.query("{x}"))) == code


def test_query_retries_a_transient_network_failure(monkeypatch):
    """One timeout / 5xx among ~1,700 sync requests must not abort the whole sync."""
    client = ShopifyClient(DOMAIN, OFFLINE)
    blip = AppError(502, "SHOPIFY_UNAVAILABLE", "u")
    left = scripted(monkeypatch, client, [blip, blip, OK])
    assert asyncio.run(client.query("{x}")) == {"x": 1} and left == []


def test_query_gives_up_after_four_unavailable_attempts(monkeypatch):
    client = ShopifyClient(DOMAIN, OFFLINE)
    scripted(monkeypatch, client, [AppError(502, "SHOPIFY_UNAVAILABLE", "u")] * 4)
    assert code_of(lambda: asyncio.run(client.query("{x}"))) == "SHOPIFY_UNAVAILABLE"


def test_query_does_not_retry_revocation(monkeypatch):
    client = ShopifyClient(DOMAIN, OFFLINE)
    scripted(monkeypatch, client, [AppError(403, "CONNECTOR_REVOKED", "r"), OK])
    assert code_of(lambda: asyncio.run(client.query("{x}"))) == "CONNECTOR_REVOKED"


# --- probe: read-only scopes and store identity ------------------------------------------


def probe_result(scopes, domain=DOMAIN):
    return {
        "currentAppInstallation": {"accessScopes": [{"handle": s} for s in scopes]},
        "shop": {"myshopifyDomain": domain, "name": "SYNTH"},
    }


READ = ["read_orders", "read_products", "read_inventory", "read_locations"]


@pytest.mark.parametrize(
    ("scopes", "domain", "code"),
    [
        (READ + ["write_products"], DOMAIN, "SHOPIFY_WRITE_SCOPE_REJECTED"),
        (READ[:2], DOMAIN, "SHOPIFY_SCOPE_MISSING"),
        (READ, "other.myshopify.com", "SHOPIFY_STORE_MISMATCH"),
    ],
)
def test_probe_rejects_write_scopes_missing_scopes_and_other_stores(
    monkeypatch, scopes, domain, code
):
    client = ShopifyClient(DOMAIN, OFFLINE)

    async def fake_query(*_):
        return probe_result(scopes, domain)

    monkeypatch.setattr(client, "query", fake_query)
    assert code_of(lambda: asyncio.run(client.probe())) == code


def test_write_scope_message_names_the_granted_write_scopes(monkeypatch):
    client = ShopifyClient(DOMAIN, OFFLINE)

    async def fake_query(*_):
        return probe_result(READ + ["write_products", "write_inventory"], DOMAIN)

    monkeypatch.setattr(client, "query", fake_query)
    with pytest.raises(AppError) as exc:
        asyncio.run(client.probe())
    assert "(write_inventory, write_products)" in exc.value.message


def test_probe_returns_shop_and_sorted_scopes(monkeypatch):
    client = ShopifyClient(DOMAIN, OFFLINE)

    async def fake_query(*_):
        return probe_result(list(reversed(READ)))

    monkeypatch.setattr(client, "query", fake_query)
    shop, scopes = asyncio.run(client.probe())
    assert shop["name"] == "SYNTH" and scopes == sorted(READ)


# --- local devfile credentials (vault reference model) ------------------------------------

LOCAL = SimpleNamespace(env="local", secrets_backend="devfile")


def stored_connector(tmp_path, monkeypatch, secret: dict, **overrides):
    monkeypatch.chdir(tmp_path)
    connector_id, workspace = uuid4(), uuid4()
    root, key, path = cred_mod.credential_paths(connector_id)
    root.mkdir(parents=True)
    key.write_bytes(Fernet.generate_key())
    body = {"workspace_id": str(workspace), "shop_domain": DOMAIN, **secret}
    path.write_bytes(Fernet(key.read_bytes()).encrypt(json.dumps(body).encode()))
    connector = {
        "id": connector_id,
        "workspace_id": workspace,
        "credential_ref": f"devfile:shopify/{connector_id}",
        "config": {"shop_domain": DOMAIN, "auth_mode": secret["auth_mode"]},
    }
    connector.update(overrides)
    return connector, path


def test_credentials_load_when_bound_to_workspace_and_store(tmp_path, monkeypatch):
    connector, _ = stored_connector(tmp_path, monkeypatch, CLIENT)
    assert cred_mod.load_credentials(LOCAL, connector)["client_id"] == "synth-id"


@pytest.mark.parametrize(
    "change",
    [
        {"workspace_id": "other"},
        {"config": {"shop_domain": "other.myshopify.com", "auth_mode": "client_credentials"}},
        {"credential_ref": "aws:somewhere"},
    ],
)
def test_credentials_fail_closed_on_binding_mismatch(tmp_path, monkeypatch, change):
    connector, _ = stored_connector(tmp_path, monkeypatch, CLIENT, **change)
    assert (
        code_of(lambda: cred_mod.load_credentials(LOCAL, connector))
        == "CONNECTOR_SECRETS_UNAVAILABLE"
    )


def test_credentials_fail_closed_when_secret_fields_missing(tmp_path, monkeypatch):
    connector, _ = stored_connector(
        tmp_path, monkeypatch, {"auth_mode": "offline_token", "access_token": ""}
    )
    assert (
        code_of(lambda: cred_mod.load_credentials(LOCAL, connector))
        == "CONNECTOR_SECRETS_UNAVAILABLE"
    )


@pytest.mark.parametrize(
    "settings",
    [
        SimpleNamespace(env="dev", secrets_backend="devfile"),
        SimpleNamespace(env="local", secrets_backend="aws_sm"),
    ],
)
def test_devfile_adapter_is_local_only(settings):
    connector = {"id": uuid4()}
    assert (
        code_of(lambda: cred_mod.load_credentials(settings, connector))
        == "CONNECTOR_SECRETS_UNAVAILABLE"
    )
    assert (
        code_of(lambda: cred_mod.remove_credentials(settings, uuid4()))
        == "CONNECTOR_SECRETS_UNAVAILABLE"
    )


def test_remove_credentials_deletes_the_envelope(tmp_path, monkeypatch):
    connector, path = stored_connector(tmp_path, monkeypatch, OFFLINE)
    cred_mod.remove_credentials(LOCAL, connector["id"])
    assert not path.exists()
    cred_mod.remove_credentials(LOCAL, connector["id"])  # idempotent


# --- raw-write allow-list (PII stripped, money as 4-dp strings) ---------------------------


def money(amount, currency="INR"):
    return {"shopMoney": {"amount": amount, "currencyCode": currency}}


def test_safe_record_keeps_only_allow_listed_fields_and_normalises_money():
    node = {
        "id": "gid://shopify/Order/1",
        "createdAt": "2026-10-01T10:00:00+05:30",
        "updatedAt": "2026-10-01T10:00:00+05:30",
        "cancelledAt": None,
        "displayFinancialStatus": "PAID",
        "displayFulfillmentStatus": "FULFILLED",
        "email": "buyer@example.test",
        "customer": {"firstName": "Synth"},
        "shippingAddress": {"city": "X"},
        "currentTotalPriceSet": money("1234.5"),
        "totalRefundedSet": money("0"),
    }
    record = svc.safe_record("order", node)
    assert not {"email", "customer", "shippingAddress"} & record.keys()
    assert record["currentTotalPriceSet"] == money("1234.5000")
    assert record["totalRefundedSet"]["shopMoney"]["amount"] == "0.0000"


@pytest.mark.parametrize(
    "bad",
    [
        money("1.23456"),
        money("NaN"),
        money("1e15"),
        money("1", "RUPEE"),
        money("x"),
        {"shopMoney": {}},
    ],
)
def test_safe_record_rejects_invalid_money(bad):
    node = {"id": "gid://shopify/LineItem/1", "originalUnitPriceSet": bad}
    assert code_of(lambda: svc.safe_record("order_line", node)) == "SHOPIFY_MONEY_INVALID"


def test_safe_record_requires_an_identifier():
    assert code_of(lambda: svc.safe_record("product", {"title": "x"})) == "SHOPIFY_RESPONSE_INVALID"


def test_safe_record_inventory_level_references_and_parent():
    node = {
        "id": "gid://shopify/InventoryLevel/1",
        "item": "dropped",
        "location": {"id": "gid://shopify/Location/1", "name": "Synth WH", "address": "dropped"},
        "quantities": [{"name": "available", "quantity": 4, "updatedAt": "dropped"}],
        "variant": {"id": "gid://shopify/ProductVariant/9", "price": "dropped"},
    }
    record = svc.safe_record("inventory_level", node, parent_id="gid://shopify/InventoryItem/2")
    assert record == {
        "id": node["id"],
        "variant": {"id": "gid://shopify/ProductVariant/9"},
        "location": {"id": "gid://shopify/Location/1", "name": "Synth WH"},
        "quantities": [{"name": "available", "quantity": 4}],
        "parent_id": "gid://shopify/InventoryItem/2",
    }


def test_public_connection_exposes_metadata_only():
    row = {
        "id": uuid4(),
        "status": "connected",
        "api_version": API_VERSION,
        "last_success_at": None,
        "last_error": None,
        "revision": 3,
        "credential_ref": "devfile:shopify/x",
        "config": {
            "shop_domain": DOMAIN,
            "country": "IN",
            "auth_mode": "offline_token",
            "currency": "INR",
        },
    }
    public = svc.public_connection(row)
    assert "credential_ref" not in public and public["currency"] == "INR" and public["scopes"] == []


def test_probe_rejects_store_in_another_country(monkeypatch):
    shop = {
        "billingAddress": {"countryCodeV2": "US"},
        "name": "S",
        "currencyCode": "USD",
        "ianaTimezone": "UTC",
    }

    async def fake_probe(self):
        return shop, READ

    monkeypatch.setattr(svc, "load_credentials", lambda *_: OFFLINE)
    monkeypatch.setattr(ShopifyClient, "probe", fake_probe)
    connector = {"config": {"shop_domain": DOMAIN, "country": "IN"}, "api_version": API_VERSION}
    assert code_of(lambda: asyncio.run(svc.probe(LOCAL, connector))) == "SHOPIFY_COUNTRY_MISMATCH"
    connector["config"]["country"] = "US"
    _, config = asyncio.run(svc.probe(LOCAL, connector))
    assert config == {"shop_name": "S", "currency": "USD", "timezone": "UTC", "scopes": READ}


def test_pages_follow_cursors_and_reject_stuck_pagination():
    class Pager:
        def __init__(self, pages):
            self.pages = pages

        async def query(self, operation, variables):
            return {"products": self.pages.pop(0)}

    async def collect(pager):
        return [nodes async for nodes in svc.pages(pager, "q", "products")]

    two = [
        {"nodes": [1], "pageInfo": {"hasNextPage": True, "endCursor": "c1"}},
        {"nodes": [2], "pageInfo": {"hasNextPage": False, "endCursor": None}},
    ]
    assert asyncio.run(collect(Pager(two))) == [[1], [2]]
    stuck = [{"nodes": [1], "pageInfo": {"hasNextPage": True, "endCursor": None}}]
    assert code_of(lambda: asyncio.run(collect(Pager(stuck)))) == "SHOPIFY_CURSOR_INVALID"


def test_pages_reject_a_repeated_cursor():
    calls = []

    class SameCursor:
        async def query(self, operation, variables):
            calls.append(variables["after"])
            return {
                "products": {"nodes": [1], "pageInfo": {"hasNextPage": True, "endCursor": "c1"}}
            }

    async def collect():
        return [nodes async for nodes in svc.pages(SameCursor(), "q", "products")]

    assert code_of(lambda: asyncio.run(collect())) == "SHOPIFY_CURSOR_INVALID"
    assert calls == [None, "c1"]  # the second page returned the cursor it was asked with


def test_pages_stop_at_the_manual_sync_limit():
    class Endless:
        calls = 0

        async def query(self, operation, variables):
            self.calls += 1
            info = {"hasNextPage": True, "endCursor": f"c{self.calls}"}
            return {"products": {"nodes": [self.calls], "pageInfo": info}}

    endless, got = Endless(), []

    async def collect():
        async for nodes in svc.pages(endless, "q", "products"):
            got.extend(nodes)

    assert code_of(lambda: asyncio.run(collect())) == "SHOPIFY_SYNC_LIMIT"
    assert endless.calls == 2000 and got == list(range(1, 2001))  # every page before the stop
