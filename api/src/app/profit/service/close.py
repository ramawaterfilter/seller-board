"""Period close support for the workspace context (REQ-174; CALC-024, GV-025; spec §4.3): a
month's per-store totals (hashed at close, recomputed for drift) and the late postings."""

from dataclasses import asdict
from datetime import date
from decimal import Decimal

from app.profit.repo import close as repo
from app.profit.service.book import Lookups, build_book
from app.profit.service.cells import total

Q4 = Decimal("0.0001")


def _wire(value):
    if isinstance(value, Decimal):
        return str(value.quantize(Q4))
    if isinstance(value, set):
        return sorted(value)
    return value


def month_totals(conn, workspace, start: date, end: date, store=None) -> dict:
    """The store's (None: every active store's) book total for [start, end] in its own currency
    (no reporting-currency FX, so a new rate for another currency is not drift); 4 dp strings,
    flags sorted."""
    out = {}
    look = Lookups(conn, workspace)  # one read for every store's book
    for row in repo.active_stores(conn, workspace, store):
        book = build_book(conn, workspace, [row], start, end, row["currency"], lookups=look)
        out[str(row["id"])] = {k: _wire(v) for k, v in asdict(total(book.cells)).items()}
    return out


def late_postings(conn, workspace, since, store=None) -> list[dict]:
    return [] if since is None else repo.late_postings(conn, workspace, since, store)
