import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from uuid import uuid4

from app.errors import AppError
from app.ingestion.connectors.shopify import queries
from app.ingestion.connectors.shopify.client import ShopifyClient
from app.ingestion.domain import sync_retry
from app.ingestion.repo import connectors, raw_payloads, sync_jobs
from app.ingestion.service.credentials import load_credentials
from app.platform.audit import append_audit
from app.workspace.service.rbac import permitted

FIELDS = {
    "product": ("id", "title", "status", "updatedAt"),
    "variant": ("id", "sku", "barcode", "title", "updatedAt"),
    "inventory_item": ("id", "sku", "tracked", "updatedAt"),
    "inventory_level": ("id",),
    "order": (
        "id",
        "name",  # Shopify order name (#1001): an order number, not customer data
        "createdAt",
        "updatedAt",
        "processedAt",
        "cancelledAt",
        "displayFinancialStatus",
        "displayFulfillmentStatus",
        "currencyCode",
        "presentmentCurrencyCode",
    ),
    "order_line": ("id", "sku", "quantity"),
    # CON-06: fees only; no card, payer or bank details are requested
    "balance_transaction": ("id", "type", "test", "transactionDate", "sourceType"),
}
# Scopes that open ShopifyPaymentsAccount.balanceTransactions (Admin API 2026-07 access scopes).
PAYMENT_SCOPES = {
    "read_shopify_payments",
    "read_shopify_payments_accounts",
    "read_shopify_payments_payouts",
}
PAYMENTS_WINDOW_DAYS = 120  # ponytail: rolling window each sync; a stored cursor if it grows
MONEY_FIELDS = (
    "currentTotalPriceSet",
    "totalRefundedSet",
    "originalUnitPriceSet",
    "discountedTotalSet",
    "totalPriceSet",
    "subtotalPriceSet",
    "totalTaxSet",
    "currentTotalDiscountsSet",
    "totalShippingPriceSet",
)


def _money(value) -> dict:
    """A MoneyBag reduced to shop money with a 4-dp string amount (never a float)."""
    try:
        money = value["shopMoney"]
        amount = Decimal(money["amount"])
        if (
            not amount.is_finite()
            or amount.as_tuple().exponent < -4
            or abs(amount) >= Decimal("1e14")
        ):
            raise ValueError("unsupported precision")
        currency = money["currencyCode"]
        if not isinstance(currency, str) or len(currency) != 3 or not currency.isalpha():
            raise ValueError("invalid currency")
        return {"shopMoney": {"amount": format(amount, ".4f"), "currencyCode": currency}}
    except (InvalidOperation, ValueError, TypeError, KeyError):
        raise AppError(
            502, "SHOPIFY_MONEY_INVALID", "Shopify returned an invalid amount or currency."
        ) from None


def _text(value, limit=120):
    return value[:limit] if isinstance(value, str) else None


def safe_record(kind: str, node: dict, parent_id: str | None = None, salt: str = "") -> dict:
    """Explicit allow-list at raw-write; never persist an unexpected provider field. Customer
    identity (Level 1 only) is kept as a salted hash, never the provider id; no name, e-mail,
    phone or address is requested (Level 2)."""
    result = {key: node.get(key) for key in FIELDS[kind]}
    if not isinstance(result["id"], str):
        raise AppError(502, "SHOPIFY_RESPONSE_INVALID", "A Shopify record has no identifier.")
    for field in ("product", "inventoryItem", "variant"):
        if field in node and node[field] is not None:
            result[field] = {"id": node[field]["id"]}
    for field in MONEY_FIELDS:
        if node.get(field) is not None:
            result[field] = _money(node[field])
    if kind == "order":
        result["tags"] = [_text(t, 60) for t in node.get("tags") or [] if isinstance(t, str)][:50]
        customer = (node.get("customer") or {}).get("id")
        result["customerHash"] = (
            hashlib.sha256(f"{salt}:{customer}".encode()).hexdigest() if customer else None
        )
        result["taxLines"] = [
            {
                "title": _text(t.get("title"), 40),
                "rate": t.get("rate"),
                "priceSet": _money(t["priceSet"]),
            }
            for t in node.get("taxLines") or []
        ]
        result["transactions"] = [
            {
                "id": t["id"],
                "kind": t.get("kind"),
                "status": t.get("status"),
                "gateway": _text(t.get("gateway"), 80),
                "processedAt": t.get("processedAt"),
                "amountSet": _money(t["amountSet"]),
            }
            for t in node.get("transactions") or []
        ]
        result["refunds"] = []
        for r in node.get("refunds") or []:
            items = r.get("refundLineItems") or {}
            result["refunds"].append(
                {
                    "id": r["id"],
                    "createdAt": r.get("createdAt"),
                    "totalRefundedSet": _money(r["totalRefundedSet"])
                    if r.get("totalRefundedSet")
                    else None,
                    "truncated": bool((items.get("pageInfo") or {}).get("hasNextPage")),
                    "refundLineItems": [
                        {
                            "quantity": li.get("quantity"),
                            "restockType": li.get("restockType"),
                            "lineItem": {"id": (li.get("lineItem") or {}).get("id")},
                            "subtotalSet": _money(li["subtotalSet"])
                            if li.get("subtotalSet")
                            else None,
                            "totalTaxSet": _money(li["totalTaxSet"])
                            if li.get("totalTaxSet")
                            else None,
                        }
                        for li in items.get("nodes") or []
                    ],
                }
            )
    if kind == "balance_transaction":
        for field in ("amount", "fee", "net"):
            result[field] = _money({"shopMoney": node[field]})
        order = node.get("associatedOrder") or {}
        payout = node.get("associatedPayout") or {}
        result["associatedOrder"] = {"id": order["id"]} if order.get("id") else None
        result["associatedPayout"] = {"id": payout.get("id"), "status": payout.get("status")}
    if kind == "order_line":
        result["taxLines"] = [
            {"priceSet": _money(t["priceSet"])} for t in node.get("taxLines") or []
        ]
    if kind == "inventory_level":
        result["location"] = {"id": node["location"]["id"], "name": node["location"]["name"]}
        result["quantities"] = [
            {"name": q["name"], "quantity": q["quantity"]} for q in node["quantities"]
        ]
    if parent_id:
        result["parent_id"] = parent_id
    return result


async def authorize(session, workspace, user, country, *, write=False):
    if not await permitted(
        session, user, workspace, "connectors.manage", "*", f"country:{country}"
    ):
        raise AppError(404, "NOT_FOUND", "Connection was not found.")
    if write:
        if await connectors.demo_mode(session, workspace):
            raise AppError(
                403,
                "DEMO_READ_ONLY",
                "Demo workspaces are read only. Use a local integration workspace.",
            )


async def connection(session, workspace, user, connector_id, *, write=False, lock=False):
    row = await connectors.get(session, workspace, connector_id, lock=lock)
    if row is None:
        raise AppError(404, "NOT_FOUND", "Connection was not found.")
    await authorize(session, workspace, user, row["config"]["country"], write=write)
    return dict(row)


def public_connection(row, settings=None):
    config = row["config"]
    runner = settings.sync_runner if settings else "inline"
    next_sync_at = None  # inline: only manual syncs; never synced: after the first manual sync
    if runner == "worker" and row["status"] == "connected" and not row.get("kill_switch"):
        if row.get("sync_due"):
            next_sync_at = datetime.now(UTC)
        elif row["last_success_at"] is not None:
            next_sync_at = row["last_success_at"] + timedelta(
                minutes=settings.sync_interval_minutes
            )
    return {
        "sync_runner": runner,
        "next_sync_at": next_sync_at,
        "sync_interval_hours": settings.sync_interval_minutes / 60 if runner == "worker" else None,
        "id": row["id"],
        "shop_domain": config["shop_domain"],
        "country": config["country"],
        "auth_mode": config["auth_mode"],
        "status": row["status"],
        "api_version": row["api_version"],
        "shop_name": config.get("shop_name"),
        "currency": config.get("currency"),
        "timezone": config.get("timezone"),
        "scopes": config.get("scopes", []),
        "payment_fees": config.get("payment_fees"),  # CON-06 sync status
        "last_success_at": row["last_success_at"],
        "last_error": row["last_error"],
        "revision": row["revision"],
        "store_id": row.get("store_id"),
        "sync_due": row.get("sync_due", False),
        "sync_cursor": row.get("sync_cursor"),
        "normalized_at": row.get("normalized_at"),
    }


async def probe(settings, connector):
    client = ShopifyClient(
        connector["config"]["shop_domain"],
        load_credentials(settings, connector),
        connector["api_version"],
    )
    shop, scopes = await client.probe()
    # Store identity/region is verified before any records are imported.
    if shop["billingAddress"]["countryCodeV2"] != connector["config"]["country"]:
        raise AppError(
            403,
            "SHOPIFY_COUNTRY_MISMATCH",
            "Store country does not match this connection's permission scope.",
        )
    return client, {
        "shop_name": shop["name"],
        "currency": shop["currencyCode"],
        "timezone": shop["ianaTimezone"],
        "scopes": scopes,
    }


async def update_config(session, workspace, connector_id, config):
    await connectors.update_config(session, workspace, connector_id, config)


async def record_page(
    database,
    workspace,
    user,
    connector_id,
    kind,
    nodes,
    job_id,
    parent_id=None,
    source_version=None,
):
    async with database.transaction(workspace) as session:
        row = await connection(session, workspace, user, connector_id, write=True)
        if row["status"] != "connected" or row["kill_switch"]:
            raise AppError(409, "CONNECTOR_PAUSED", "Connection is not active.")
        inserted = 0
        for node in nodes:
            body = safe_record(kind, node, parent_id, salt=str(connector_id))
            content = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            digest = hashlib.sha256(content.encode()).hexdigest()
            version = (
                source_version
                or body.get("updatedAt")
                or body.get("createdAt")
                or body.get("transactionDate")
            )
            idem = hashlib.sha256(
                f"{connector_id}:{kind}:{body['id']}:{version}:{digest}".encode()
            ).hexdigest()
            raw_id, now = uuid4(), datetime.now(UTC)
            claimed = await raw_payloads.claim_receipt(
                session,
                {
                    "ws": workspace,
                    "connector": connector_id,
                    "idem": idem,
                    "raw": raw_id,
                    "now": now,
                },
            )
            if claimed is None:
                continue
            stamp = body.get("updatedAt") or body.get("createdAt") or body.get("transactionDate")
            source_ts = datetime.fromisoformat(stamp.replace("Z", "+00:00")) if stamp else None
            if source_ts and source_ts.utcoffset() is None:
                raise AppError(
                    502, "SHOPIFY_RESPONSE_INVALID", "Shopify timestamp has no timezone."
                )
            await raw_payloads.insert(
                session,
                {
                    "raw": raw_id,
                    "ws": workspace,
                    "connector": connector_id,
                    "kind": kind,
                    "external": body["id"],
                    "version": version,
                    "idem": idem,
                    "now": now,
                    "stamp": source_ts,
                    "hash": digest,
                    "body": body,
                },
            )
            inserted += 1
        await sync_jobs.add_produced(session, workspace, job_id, inserted, kind)


async def pages(client, operation, root, variables=None, parent=None):
    after = None
    for _ in range(2000):
        result = await client.query(operation, {**(variables or {}), "after": after})
        page = result[parent][root] if parent else result[root]
        yield page["nodes"]
        info = page["pageInfo"]
        if not info["hasNextPage"]:
            return
        if not info["endCursor"] or info["endCursor"] == after:
            raise AppError(502, "SHOPIFY_CURSOR_INVALID", "Shopify pagination did not advance.")
        after = info["endCursor"]
    raise AppError(
        409,
        "SHOPIFY_SYNC_LIMIT",
        "Store exceeded the manual sync limit. Use the future bulk worker.",
    )


async def sync_balance_transactions(client, database, workspace, user, connector_id, job_id) -> str:
    """CON-06: Shopify Payments balance transactions of the last PAYMENTS_WINDOW_DAYS (fees per
    order, actual replaces estimate, CALC-022). A store without Shopify Payments, or a token that
    lacks the scope, skips this step; orders still sync. -> status kept on the connection:
    synced | scope_missing (read_shopify_payments_accounts) | not_activated."""
    since = (datetime.now(UTC) - timedelta(days=PAYMENTS_WINDOW_DAYS)).date().isoformat()
    try:
        first = await client.query(
            queries.BALANCE_TRANSACTIONS, {"query": f"processed_at:>={since}", "after": None}
        )
    except AppError as exc:
        if exc.code == "SHOPIFY_SCOPE_MISSING":
            return "scope_missing"
        raise
    if not first.get("shopifyPaymentsAccount"):
        return "not_activated"  # no Shopify Payments account for this store (DISC-11)
    async for nodes in pages(
        client,
        queries.BALANCE_TRANSACTIONS,
        "balanceTransactions",
        {"query": f"processed_at:>={since}"},
        "shopifyPaymentsAccount",
    ):
        await record_page(
            database, workspace, user, connector_id, "balance_transaction", nodes, job_id
        )
    return "synced"


async def run_sync(database, settings, workspace, user, connector_id, job_id, trace):
    error, newest, summary = None, None, None
    try:
        async with asyncio.timeout(settings.sync_timeout_seconds):
            async with database.transaction(workspace) as session:
                row = await connection(session, workspace, user, connector_id, write=True)
                await sync_jobs.mark_running(session, job_id)
            client, metadata = await probe(settings, row)
            async with database.transaction(workspace) as session:
                current = await connection(
                    session, workspace, user, connector_id, write=True, lock=True
                )
                # Anything but connected stops the run: a revoke (uninstall webhook) or pause
                # between the probe and this write must not be overwritten by update_config.
                if current["status"] != "connected":
                    raise AppError(409, "CONNECTOR_PAUSED", "Connection is not active.")
                await update_config(
                    session, workspace, connector_id, {**current["config"], **metadata}
                )
            for kind, operation, root in [
                ("product", queries.PRODUCTS, "products"),
                ("variant", queries.VARIANTS, "productVariants"),
                ("inventory_item", queries.INVENTORY, "inventoryItems"),
            ]:
                async for nodes in pages(client, operation, root):
                    await record_page(database, workspace, user, connector_id, kind, nodes, job_id)
                    if kind == "inventory_item":
                        for node in nodes:
                            async for levels in pages(
                                client,
                                queries.LEVELS,
                                "inventoryLevels",
                                {"id": node["id"]},
                                "inventoryItem",
                            ):
                                await record_page(
                                    database,
                                    workspace,
                                    user,
                                    connector_id,
                                    "inventory_level",
                                    levels,
                                    job_id,
                                    node["id"],
                                    source_version=str(job_id),
                                )
            # Incremental by updated_at after the first run; the first run is bounded to the 60
            # days read_orders allows (read_all_orders approval: DISC-10, BACKFILL_LIMIT).
            cursor = row.get("sync_cursor")
            if cursor:
                search = f"updated_at:>='{cursor.astimezone(UTC).isoformat()}'"
            else:
                search = (
                    f"created_at:>={(datetime.now(UTC) - timedelta(days=60)).date().isoformat()}"
                )
            async for nodes in pages(client, queries.ORDERS, "orders", {"query": search}):
                await record_page(database, workspace, user, connector_id, "order", nodes, job_id)
                for node in nodes:
                    stamp = datetime.fromisoformat(node["updatedAt"].replace("Z", "+00:00"))
                    newest = stamp if newest is None or stamp > newest else newest
                    async for lines in pages(
                        client, queries.LINES, "lineItems", {"id": node["id"]}, "order"
                    ):
                        await record_page(
                            database,
                            workspace,
                            user,
                            connector_id,
                            "order_line",
                            lines,
                            job_id,
                            node["id"],
                            source_version=node["updatedAt"],
                        )
        payments = "scope_missing"
        if PAYMENT_SCOPES & set(metadata["scopes"]):
            payments = await sync_balance_transactions(
                client, database, workspace, user, connector_id, job_id
            )
        async with database.transaction(workspace) as session:
            latest = await connection(session, workspace, user, connector_id, write=True)
            await update_config(
                session, workspace, connector_id, {**latest["config"], "payment_fees": payments}
            )
            await connectors.advance_cursor(
                session, workspace, connector_id, newest or datetime.now(UTC) - timedelta(days=60)
            )
        summary = await normalize_after_sync(database, workspace, connector_id)
    except AppError as exc:
        error = exc.code
    except (TimeoutError, asyncio.CancelledError):
        error = "SYNC_INTERRUPTED"
    except Exception:
        # Provider bodies/errors may contain sensitive values; never persist or log them.
        error = "SHOPIFY_SYNC_FAILED"
    retry_at = None
    async with database.transaction(workspace) as session:
        outcome, used, delay = "failed", 0, 0
        if error and settings.sync_runner == "worker":  # inline runs have no worker to retry
            attempt = await sync_jobs.attempt_of(session, workspace, job_id)
            outcome, used, delay = sync_retry.plan(error, attempt)
        if outcome == "retry":
            await sync_jobs.schedule_retry(session, workspace, job_id, error, used, delay)
            retry_at = (datetime.now(UTC) + timedelta(seconds=delay)).isoformat()
        elif outcome == "dead":
            await sync_jobs.mark_dead(session, workspace, job_id, error, used)
        else:
            await sync_jobs.finish(
                session, workspace, job_id, "failed" if error else "succeeded", error
            )
        if error:
            await connectors.record_sync_error(session, workspace, connector_id, error)
        else:
            await connectors.record_sync_success(session, workspace, connector_id)
        await append_audit(
            session,
            workspace_id=workspace,
            actor_user_id=user,
            action="shopify.sync_failed" if error else "shopify.sync_succeeded",
            trace_id=trace,
            entity_type="connector",
            entity_id=str(connector_id),
            after={
                "job_id": str(job_id),
                "error_code": error,
                "normalized": summary is not None,
                "retry_at": retry_at,
                "dead": outcome == "dead",
            },
        )


async def normalize_after_sync(database, workspace, connector_id):
    """Raw -> ledger for a linked connection; an unlinked one keeps its raw for later."""
    from app.ingestion.service.shopify_normalize import normalize

    try:
        async with database.transaction(workspace) as session:
            return await session.run_sync(lambda conn: normalize(conn, workspace, connector_id))
    except AppError as exc:
        if exc.code in {"CONNECTOR_NOT_LINKED", "STORE_ENTITY_MISSING", "STORE_CHANNEL_MISMATCH"}:
            return None
        raise
