"""Stock feed CSV rules (WP-15). Columns sku, location, on_hand, as_of (headers case-insensitive,
as_of optional). Pure: no database, no framework. The content is untrusted data."""

import csv
import io
import re
from datetime import date, datetime

REQUIRED = ("sku", "location", "on_hand")
MAX_ROWS = 20_000
WHOLE = re.compile(r"^\d{1,9}$")


def problem(row: int, field: str, message: str) -> dict:
    return {"row": row, "field": field, "message": message}


def _day(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        pass
    try:  # an instant keeps its own calendar day (the sheet's local date)
        return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def parse(content: str, default_day: date) -> tuple[list[dict], list[dict]]:
    """-> (rows, problems). Row numbers count the header as row 1, like a spreadsheet."""
    reader = csv.reader(io.StringIO(content.lstrip("\ufeff")))
    header = [h.strip().casefold().replace(" ", "_") for h in next(reader, [])]
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        return [], [problem(1, ",".join(missing), "Missing column(s): " + ", ".join(missing))]
    col = {name: header.index(name) for name in (*REQUIRED, "as_of") if name in header}
    rows, problems, seen = [], [], set()
    for number, cells in enumerate(reader, start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(rows) + len(problems) >= MAX_ROWS:
            problems.append(problem(number, "", f"Feeds up to {MAX_ROWS} rows are accepted."))
            break

        def cell(name: str) -> str:
            i = col.get(name)
            return cells[i].strip() if i is not None and i < len(cells) else ""

        sku, location, qty, as_of = cell("sku"), cell("location"), cell("on_hand"), cell("as_of")
        bad = len(problems)
        if not sku or len(sku) > 120:
            problems.append(problem(number, "sku", "SKU is empty or longer than 120 characters."))
        if not location or len(location) > 120:
            problems.append(problem(number, "location", "Location is empty or too long."))
        if not WHOLE.match(qty):
            problems.append(problem(number, "on_hand", "Use a whole number, 0 or more."))
        day = _day(as_of) if as_of else default_day
        if day is None:
            problems.append(problem(number, "as_of", "Use a date like 2026-12-16."))
        if (sku, location, day) in seen:
            problems.append(problem(number, "sku", "Same SKU and location appear twice."))
        if len(problems) == bad:
            seen.add((sku, location, day))
            rows.append(
                {"row": number, "sku": sku, "location": location, "qty": int(qty), "day": day}
            )
    return rows, problems
