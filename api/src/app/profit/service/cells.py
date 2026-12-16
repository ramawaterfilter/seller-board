"""The book's cell model: one converted Components per store / day / variant (or region /
order detail), and the total over cells."""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import UUID

from app.profit.domain.pnl import Components

ZERO = Decimal("0")
ALLOCATION_QUANTUM = Decimal("0.0001")  # NUMERIC(18,4) storage precision


@dataclass
class Cell:
    store: dict
    day: date
    variant: UUID | None
    c: Components
    product_orders: int = 0
    detail: str | None = None  # region key or order id when the book is built at that grain


@dataclass
class Book:
    """All converted cells for a scope and date range."""

    currency: str
    cells: list[Cell]
    lineage: set[int] = field(default_factory=set)
    labels: dict = field(default_factory=dict)
    configured: set[str] = field(default_factory=set)  # profile kinds that exist (lines shown)
    grain: str = "variant"  # variant | region | order (detail key on order-linked cells)


def region_key(country: str | None, region: str | None) -> str:
    """CALC-111 (GV-149): the key read.region_sql builds, for rows read in Python."""
    if not country:
        return "UNKNOWN"
    return f"{country}-{region}" if region else country


def detail_of(book: "Book", order_id, country, region) -> str | None:
    if book.grain == "order":
        return str(order_id)
    if book.grain == "region":
        return region_key(country, region)
    return None


def total(cells, start: date | None = None, end: date | None = None) -> Components:
    result = Components()
    for cell in cells:
        if (start is None or cell.day >= start) and (end is None or cell.day <= end):
            result = result + cell.c
    return result
