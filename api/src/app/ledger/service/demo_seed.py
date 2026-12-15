"""Deterministic synthetic demo dataset (F-A07 safe demo mode; replica M2).

Four Shopify stores (India INR, UK GBP, US USD, EU EUR) under four legal entities, four
products, COGS batches in INR, orders with repeat customers, refunds, gateway fees, an
unknown fee code (stays Unclassified in totals), spend-only ad days flagged as CSV
estimates, and monthly manual FX rates for consolidation. Everything goes through the
raw-first ledger writer, so the ledger is replayable from ing.raw_payload.

Amounts are built from integer minor units with a seeded random.Random: no floats touch
money. Synthetic identifiers only (SYNTH names, *.myshopify.com test domains, no e-mails).
"""

import random
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo

from app.ledger.domain.facts import Fee, Order, OrderLine, Refund, SpendDay
from app.ledger.service.writer import StoreRef, WriteResult, ingest
from sqlalchemy import bindparam, text
from sqlalchemy.dialects.postgresql import JSONB

NS = UUID("0c4b8a52-6f1e-4d3a-9b7c-1e2f3a4b5c6d")
CENT = Decimal("0.01")


@dataclass(frozen=True)
class Market:
    key: str
    entity: str
    country: str  # ISO 3166-1 alpha-2
    store: str
    currency: str
    timezone: str
    tax_rate: Decimal  # fraction (§3.1)
    tax_inclusive: bool
    orders_per_day: int  # upper bound of a uniform daily draw
    fee_pct: Decimal
    fee_fixed: Decimal
    free_shipping_from: Decimal
    shipping: Decimal
    spend: tuple[int, int]  # daily ad spend range in minor units
    regions: tuple[str, ...]
    fx_to_inr: Decimal | None


MARKETS = (
    Market(
        "IN",
        "Rama Pure Water India (SYNTH)",
        "IN",
        "Shopify India (SYNTH)",
        "INR",
        "Asia/Kolkata",
        Decimal("0.18"),
        True,
        4,
        Decimal("0.02"),
        Decimal("0"),
        Decimal("999"),
        Decimal("99"),
        (80000, 160000),
        ("MH", "KA", "TN", "DL", "TG", "GJ", "WB", "KL"),
        None,
    ),
    Market(
        "UK",
        "Phoenix Water UK (SYNTH)",
        "GB",
        "Shopify UK (SYNTH)",
        "GBP",
        "Europe/London",
        Decimal("0.20"),
        True,
        2,
        Decimal("0.019"),
        Decimal("0.20"),
        Decimal("50"),
        Decimal("4.99"),
        (1000, 2500),
        ("ENG", "SCT", "WLS", "NIR"),
        Decimal("106.50"),
    ),
    Market(
        "US",
        "Phoenix Water US (SYNTH)",
        "US",
        "Shopify US (SYNTH)",
        "USD",
        "America/New_York",
        Decimal("0.07"),
        False,
        3,
        Decimal("0.029"),
        Decimal("0.30"),
        Decimal("60"),
        Decimal("6.99"),
        (1500, 3500),
        ("CA", "TX", "NY", "FL", "WA", "IL"),
        Decimal("84.20"),
    ),
    Market(
        "EU",
        "Phoenix Water EU (SYNTH)",
        "DE",
        "Shopify EU (SYNTH)",
        "EUR",
        "Europe/Berlin",
        Decimal("0.19"),
        True,
        2,
        Decimal("0.019"),
        Decimal("0.25"),
        Decimal("50"),
        Decimal("4.99"),
        (800, 2000),
        ("DE", "FR", "NL", "IT", "AT"),
        Decimal("91.80"),
    ),
)

# internal SKU -> (title, unit COGS in INR, list price per currency as the market charges it:
# tax-inclusive in IN/UK/EU, tax-exclusive in US)
PRODUCTS = {
    "SKU-GF-17L": (
        "Gravity Filter · 17 L",
        Decimal("2600"),
        {"INR": "5999", "GBP": "69", "USD": "79", "EUR": "75"},
    ),
    "SKU-GF-22L": (
        "Gravity Filter · 22 L",
        Decimal("3400"),
        {"INR": "7999", "GBP": "89", "USD": "99", "EUR": "95"},
    ),
    "SKU-CARBON-4": (
        "Carbon Cartridge · 4 Pack",
        Decimal("950"),
        {"INR": "2299", "GBP": "24", "USD": "29", "EUR": "27"},
    ),
    "SKU-CANDLE-2": (
        "Ceramic Candle · Twin Pack",
        Decimal("560"),
        {"INR": "1499", "GBP": "16", "USD": "19", "EUR": "18"},
    ),
}
FEE_TAXONOMY = {"ShopifyPaymentsFee": "payment_fee", "CODRemittanceFee": "payment_fee"}
UNKNOWN_FEE = "PlatformAdjustmentFee"  # deliberately unmapped: Unclassified, never dropped


def _q(value: Decimal) -> Decimal:
    """Simulated provider amounts carry the currency minor unit (2 dp)."""
    return value.quantize(CENT, rounding=ROUND_HALF_EVEN)


def _months(start: date, end: date):
    day = start.replace(day=1)
    while day <= end:
        yield day
        day = (day.replace(day=28) + timedelta(days=4)).replace(day=1)


def _setup(conn, workspace: UUID) -> dict[str, StoreRef]:
    """Entities, stores, synthetic disconnected connectors, products, maps, COGS, taxonomy."""
    stores: dict[str, StoreRef] = {}
    for m in MARKETS:
        entity = uuid5(NS, f"{workspace}:entity:{m.key}")
        conn.execute(
            text("""
            INSERT INTO ws.legal_entity(id,workspace_id,name,country)
            VALUES (:id,:ws,:name,:country)
            ON CONFLICT DO NOTHING"""),
            {"id": entity, "ws": workspace, "name": m.entity, "country": m.country},
        )
        store = uuid5(NS, f"{workspace}:store:{m.key}")
        conn.execute(
            text("""
            INSERT INTO ws.store(id,workspace_id,name,channel,market,currency,timezone,
              legal_entity_id,tax_basis)
            VALUES (:id,:ws,:name,'shopify',:market,:currency,:tz,:entity,:basis)
            ON CONFLICT DO NOTHING"""),
            {
                "id": store,
                "ws": workspace,
                "name": m.store,
                "market": m.key,
                "currency": m.currency,
                "tz": m.timezone,
                "entity": entity,
                "basis": "inclusive" if m.tax_inclusive else "exclusive",
            },
        )
        conn.execute(
            text("UPDATE ws.store SET tax_basis=:basis WHERE id=:id AND workspace_id=:ws"),
            {
                "id": store,
                "ws": workspace,
                "basis": "inclusive" if m.tax_inclusive else "exclusive",
            },
        )
        connector = uuid5(NS, f"{workspace}:connector:{m.key}")
        conn.execute(
            text("""
            INSERT INTO ing.connector(id,workspace_id,store_id,connector_code,mode,status,
              api_version,config,credential_ref)
            VALUES (:id,:ws,:store,'CON-05','read','disconnected','2026-07',:config,:ref)
            ON CONFLICT DO NOTHING""").bindparams(bindparam("config", type_=JSONB)),
            {
                "id": connector,
                "ws": workspace,
                "store": store,
                "ref": f"synthetic:demo/{connector}",
                "config": {
                    "shop_domain": f"synth-{m.key.lower()}.myshopify.com",
                    "country": m.country,
                    "auth_mode": "offline_token",
                    "synthetic": True,
                },
            },
        )
        conn.execute(
            text("""
            INSERT INTO ads.ad_account(workspace_id,connector_id,platform,spend_source,
              external_account_id,legal_entity_id,currency,timezone)
            VALUES (:ws,:connector,'meta_ads','connector',:ext,:entity,:currency,:tz)
            ON CONFLICT DO NOTHING"""),
            {
                "ws": workspace,
                "connector": connector,
                "ext": f"SYNTH-ADS-{m.key}",
                "entity": entity,
                "currency": m.currency,
                "tz": m.timezone,
            },
        )
        for code, line in FEE_TAXONOMY.items():
            conn.execute(
                text("""
                INSERT INTO ledger.fee_taxonomy(workspace_id,channel,fee_code,pnl_line,
                  classified_at)
                VALUES (:ws,'shopify',:code,:line,now()) ON CONFLICT DO NOTHING"""),
                {"ws": workspace, "code": code, "line": line},
            )
        stores[m.key] = StoreRef(store, workspace, "shopify", entity, connector)
    return stores


def _catalogue(conn, workspace: UUID, stores: dict[str, StoreRef], start: date, end: date) -> None:
    for sku, (title, cogs, _) in PRODUCTS.items():
        product = uuid5(NS, f"{workspace}:product:{sku}")
        variant = uuid5(NS, f"{workspace}:variant:{sku}")
        conn.execute(
            text("""
            INSERT INTO cost.product(id,workspace_id,internal_sku,title,tags) VALUES
            (:id,:ws,:sku,:title,:tags) ON CONFLICT DO NOTHING"""),
            {
                "id": product,
                "ws": workspace,
                "sku": sku,
                "title": title,
                "tags": ["synthetic", "filters" if "GF" in sku else "consumables"],
            },
        )
        conn.execute(
            text("""
            INSERT INTO cost.product_variant(id,workspace_id,product_id,variant_sku) VALUES
            (:id,:ws,:product,:sku) ON CONFLICT DO NOTHING"""),
            {"id": variant, "ws": workspace, "product": product, "sku": sku},
        )
        for ref in stores.values():
            conn.execute(
                text("""
                INSERT INTO cost.sku_map(workspace_id,store_id,variant_id,channel_sku,matched_by)
                VALUES (:ws,:store,:variant,:sku,'sku') ON CONFLICT DO NOTHING"""),
                {"ws": workspace, "store": ref.id, "variant": variant, "sku": sku},
            )
        # Quarterly multi-channel batches in INR; candle COGS starts 90 days late so the
        # early candle sales stay cogs_missing (GV-018), never zero.
        first = start + timedelta(days=90) if sku == "SKU-CANDLE-2" else start
        for i, quarter in enumerate(
            m for m in _months(first, end) if m.month in (1, 4, 7, 10) or m == first.replace(day=1)
        ):
            batch = uuid5(NS, f"{workspace}:batch:{sku}:{quarter}")
            conn.execute(
                text("""
                INSERT INTO cost.cost_batch(id,workspace_id,variant_id,method,receipt_date,
                  unit_cost,currency,source,comment)
                VALUES (:id,:ws,:variant,'period',:day,:cost,'INR','manual','SYNTH quarterly batch')
                ON CONFLICT DO NOTHING"""),
                {
                    "id": batch,
                    "ws": workspace,
                    "variant": variant,
                    "day": max(quarter, first),
                    "cost": cogs + Decimal(i * 20),
                },
            )


def _fx(conn, workspace: UUID, start: date, end: date) -> None:
    for m in MARKETS:
        if m.fx_to_inr is None:
            continue
        for month in _months(start, end):
            drift = Decimal((month.month % 5) - 2) * Decimal("0.35")
            conn.execute(
                text("""
                INSERT INTO ws.currency_rate(workspace_id,base,quote,rate_date,rate,source)
                VALUES (:ws,:base,'INR',:day,:rate,'manual') ON CONFLICT DO NOTHING"""),
                {"ws": workspace, "base": m.currency, "day": month, "rate": m.fx_to_inr + drift},
            )


def _facts(m: Market, seed: int, start: date, end: date):
    """Facts per store and day. The generator is keyed by (seed, store, day), so a later
    top-up reproduces earlier days byte for byte and the raw receipts dedupe them."""
    tz = ZoneInfo(m.timezone)
    skus = list(PRODUCTS)
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        rng = random.Random(f"{seed}:{m.key}:{day.isoformat()}")
        for serial in range(1, rng.randint(0, m.orders_per_day) + 1):
            order_id = f"SYNTH-{m.key}-{day:%Y%m%d}-{serial:02d}"
            ts = datetime.combine(day, time(rng.randint(7, 22), rng.randint(0, 59)), tz)
            lines, total = [], Decimal("0")
            discount = rng.random() < 0.15
            for n, sku in enumerate(rng.sample(skus, rng.choice((1, 1, 1, 2)))):
                qty = rng.choice((1, 1, 1, 2, 3))
                gross = Decimal(PRODUCTS[sku][2][m.currency]) * qty
                promo = _q(gross * Decimal("0.10")) if discount else Decimal("0")
                charged = gross - promo
                tax = (
                    _q(charged * m.tax_rate / (1 + m.tax_rate))
                    if m.tax_inclusive
                    else _q(charged * m.tax_rate)
                )
                lines.append(OrderLine(f"{order_id}-L{n + 1}", sku, qty, gross, tax, promo))
                total += charged + (Decimal("0") if m.tax_inclusive else tax)
            if total < m.free_shipping_from:
                first = lines[0]
                ship_tax = (
                    _q(m.shipping * m.tax_rate / (1 + m.tax_rate))
                    if m.tax_inclusive
                    else Decimal("0")
                )
                lines[0] = OrderLine(
                    first.external_line_id,
                    first.channel_sku,
                    first.qty,
                    first.item_price,
                    first.item_tax,
                    first.promo_discount,
                    m.shipping,
                    ship_tax,
                )
                total += m.shipping
            cod = m.key == "IN" and rng.random() < 0.2
            customer = rng.randint(
                1, 400 if m.key == "IN" else 160
            )  # repeat buyers for LTV/cohorts
            order = Order(
                order_id,
                "fulfilled",
                ts.astimezone(UTC),
                m.currency,
                tuple(lines),
                total,
                "cod" if cod else "prepaid",
                "online_store",
                str(uuid5(NS, f"customer:{m.key}:{customer}")),
                m.country if m.key != "EU" else rng.choice(("DE", "FR", "NL", "IT", "AT")),
                # EU orders carry the country only; the draw stays so other figures don't move.
                (None, rng.choice(m.regions))[m.key != "EU"],  # always draw
                _cod_tags(order_id) if cod else (),
            )
            yield order
            fee_ts = (ts + timedelta(hours=1)).astimezone(UTC)
            fee_code, pct, fixed = (
                ("CODRemittanceFee", Decimal("0.015"), Decimal("0"))
                if cod
                else ("ShopifyPaymentsFee", m.fee_pct, m.fee_fixed)
            )
            yield Fee(
                f"{order_id}-FEE",
                order_id,
                fee_code,
                fee_code,
                fee_ts,
                -_q(total * pct + fixed),
                m.currency,
            )
            if rng.random() < 0.04:
                refunded_line = lines[0]
                posted = ts + timedelta(days=rng.randint(5, 20))
                if posted.date() <= end:
                    yield Refund(
                        f"{order_id}-R1",
                        order_id,
                        refunded_line.external_line_id,
                        posted.astimezone(UTC),
                        refunded_line.qty,
                        refunded_line.item_price - refunded_line.promo_discount,
                        m.currency,
                        refunded_line.item_tax,
                        Decimal("0"),
                        "Customer return",
                        _returned("SELLABLE" if rng.random() < 0.7 else "UNSELLABLE", order_id),
                    )
        yield SpendDay(
            "meta_ads",
            f"SYNTH-ADS-{m.key}",
            day,
            Decimal(rng.randint(*m.spend)) / 100,
            m.currency,
            "csv_upload",
        )
        if day.day == 15:
            yield Fee(
                f"SYNTH-{m.key}-ADJ-{day.isoformat()}",
                None,
                "Adjustment",
                UNKNOWN_FEE,
                datetime.combine(day, time(12), tz).astimezone(UTC),
                -Decimal(rng.randint(500, 5000)) / 100,
                m.currency,
            )


def _returned(condition: str, order_id: str) -> str:
    """A quarter of synthetic refunds are still waiting for the item to come back (PENDING):
    Money Back's refund-without-return check (CALC-070) needs them. Separate generator, so
    the main random stream is unchanged."""
    return "PENDING" if random.Random(f"return:{order_id}").random() < 0.25 else condition


def _cod_tags(order_id: str) -> tuple[str, ...]:
    """Some synthetic India COD orders come back (RTO) or are cancelled at the door; a
    separate generator keeps the main random stream (and every other figure) unchanged."""
    roll = random.Random(f"tags:{order_id}").random()
    return ("RTO",) if roll < 0.06 else ("COD_CANCELLED",) if roll < 0.10 else ()


def _not_after(facts, cutoff: datetime | None):
    """Drop facts stamped after `cutoff` (no synthetic events in the future); a later
    top-up adds them once their time has passed."""
    for fact in facts:
        stamp = getattr(fact, "order_ts", None) or getattr(fact, "posted_ts", None)
        if cutoff is None or stamp is None or stamp <= cutoff:
            yield fact


def seed_demo(
    conn,
    workspace: UUID,
    as_of: date,
    days: int = 365,
    seed: int = 20261214,
    not_after: datetime | None = None,
) -> WriteResult:
    """Seed (or top up, idempotently) the demo workspace up to `as_of` inclusive."""
    conn.execute(text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace)})
    start = as_of - timedelta(days=days - 1)
    stores = _setup(conn, workspace)
    _catalogue(conn, workspace, stores, start, as_of)
    _fx(conn, workspace, start, as_of)
    result = WriteResult()
    for m in MARKETS:
        facts = _not_after(_facts(m, seed, start, as_of), not_after)
        ingest(conn, stores[m.key], facts, cause="backfill", result=result)
    return result
