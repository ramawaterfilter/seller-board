"""Detail views of the profit report: ship-to regions (SCR-014, CALC-111) and orders with their
own P&L (SCR-017). Store-level costs are allocated by sales share (CALC-023) so rows sum back
to the P&L; what cannot be allocated is the 'unallocated' row."""

from decimal import Decimal

from app.platform.http.report_query import Filters
from app.profit.domain import pnl
from app.profit.service import report
from app.profit.service.projections import order_headers
from app.profit.service.refunds import order_label
from app.profit.service.views import context_of, envelope, metrics_out, period_range


def detail_rows(rows: list[dict]) -> tuple[list[dict], dict | None]:
    items = [r for r in rows if r["key"] != "unallocated"]
    rest = next((r for r in rows if r["key"] == "unallocated"), None)
    return items, rest


def region_rows(conn, workspace, user, f: Filters) -> dict:
    stores, currency, today = context_of(conn, workspace, user, f)
    start, end = period_range(conn, workspace, stores, f, today)
    book = (
        report.build_book(conn, workspace, stores, start, end, currency, "region")
        if stores
        else None
    )
    body = envelope(conn, workspace, stores, currency, start, end, book)
    items, rest = detail_rows(report.products(book, "region") if book else [])

    def row(r):
        country, _, region = r["key"].partition("-")
        return {
            "key": r["key"],
            "country": None if r["key"] in ("UNKNOWN", "EXPORT") else country,
            "region": region or None,
            "detail": {"UNKNOWN": "unknown", "EXPORT": "export"}.get(
                r["key"], "region" if region else "country"
            ),
            "orders": r["orders"],
            "metrics": metrics_out(r["components"], currency),
        }

    body["items"] = [row(r) for r in items]
    body["unallocated"] = metrics_out(rest["components"], currency) if rest else None
    body["totals"] = metrics_out(report.total(book.cells) if book else pnl.Components(), currency)
    return body


def order_items(conn, workspace, user, f: Filters, q, region, sort, offset, limit) -> dict:
    stores, currency, today = context_of(conn, workspace, user, f)
    start, end = period_range(conn, workspace, stores, f, today)
    book = (
        report.build_book(conn, workspace, stores, start, end, currency, "order")
        if stores
        else None
    )
    body = envelope(conn, workspace, stores, currency, start, end, book)
    items, rest = detail_rows(report.products(book, "order") if book else [])
    heads = order_headers(conn, workspace, [r["key"] for r in items])
    names = {s["id"]: s["name"] for s in stores}
    needle = q.strip().upper()
    rows = []
    for r in items:
        h = heads.get(r["key"])
        if h is None:  # defensive: every order row should have a header
            h = {
                "external_order_id": None,
                "order_name": None,
                "order_ts": None,
                "skus": [],
                "variants": [],
            }
        if region and report.region_key(h.get("ship_country"), h.get("ship_region")) != region:
            continue
        if needle and not (
            needle in (h["external_order_id"] or "").upper()
            or needle in (h.get("order_name") or "").upper()
            or any(needle in (s or "").upper() for s in h["skus"])
        ):
            continue
        rows.append((r, h))
    key = {
        "date": lambda x: (x[1]["order_ts"] is not None, x[1]["order_ts"] or 0),
        "sales": lambda x: pnl.sales(x[0]["components"]),
        "net_profit": lambda x: pnl.compat_lines(x[0]["components"])["net_profit"]
        or Decimal("-1e30"),
    }[sort]
    rows.sort(key=key, reverse=True)

    def out(r, h):
        c = r["components"]
        placed = h["order_ts"]
        refunded = c.refunded > 0
        full = refunded and c.refunded >= c.gross - c.promo + c.shipping_charged
        labels = [book.labels.get(v, {}).get("title") for v in h["variants"]]
        return {
            "order_id": r["key"],
            "order_ref": order_label(h.get("order_name"), h["external_order_id"]),
            "placed_at": None
            if placed is None
            else placed.astimezone(report.ZoneInfo(h["timezone"])).isoformat(),
            "store": names.get(h.get("store_id")),
            "timezone": h.get("timezone"),
            "channel": h.get("channel"),
            "sales_channel": h.get("sales_channel_detail"),
            "payment_method": h.get("payment_method"),
            "region": report.region_key(h.get("ship_country"), h.get("ship_region"))
            if placed
            else None,
            "products": sorted(x for x in labels if x),
            "skus": sorted(s for s in h["skus"] if s),
            "status": h.get("status"),
            "refund_state": "full" if full else "partial" if refunded else "none",
            "metrics": metrics_out(c, currency),
        }

    body.update(
        {
            "total": len(rows),
            "offset": offset,
            "limit": limit,
            "items": [out(r, h) for r, h in rows[offset : offset + limit]],
            "unallocated": metrics_out(rest["components"], currency) if rest else None,
            "totals": metrics_out(report.total(book.cells) if book else pnl.Components(), currency),
        }
    )
    return body
