"""GET /explain/{metric}: calculation lineage drawer (SCR-129, F-B14, REQ-081, WP-34).

Same filters, scope and money wire format as /profit/pnl; read-only.
"""

from typing import Annotated, Literal

from app.errors import AppError
from app.platform.http.deps import current_user, selected_workspace
from app.platform.http.report_query import Filters, money, ratio
from app.profit.api.routes import _context, _envelope, _range, _run
from app.profit.domain import pnl
from app.profit.service import explain, report
from fastapi import APIRouter, Depends, Request

router = APIRouter(tags=["lineage"])


@router.get("/explain/{metric}")
async def explain_metric(
    request: Request,
    metric: str,
    f: Annotated[Filters, Depends()],
    basis: Literal["compat", "cm"] = "compat",
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    if metric not in explain.METRICS:
        raise AppError(404, "NOT_FOUND", "Unknown metric.")

    def build(conn):
        stores, currency, today = _context(conn, workspace, user, f)
        start, end = _range(conn, workspace, stores, f, today)
        book = report.build_book(conn, workspace, stores, start, end, currency) if stores else None
        c = report.total(book.cells) if book else pnl.Components()
        scope = sorted(c.flags)  # money nulls on FX_MISSING exactly as /profit/pnl totals do
        kind = explain.kind(metric)
        value = explain.values(c, basis)[metric]
        flags = explain.flags_of(metric, basis, set(pnl.metrics(c)["flags"]))
        exact = pnl.compat_lines(c)["net_profit"], pnl.cm_lines(c)["net_profit"]
        np_compat, np_cm = (money(v, currency, scope) for v in exact)
        head = _envelope(conn, workspace, stores, currency, start, end, book)
        return {
            "metric": metric,
            "label": explain.LABELS[metric],
            "basis": basis,
            "kind": kind,
            "value": money(value, currency, scope) if kind == "money" else None,
            "ratio": ratio(value) if kind == "ratio" else None,
            "count": value if kind == "count" else None,
            "currency": currency,
            "from": start,
            "to": end,
            "calc": explain.calc(metric, basis),
            "note": explain.NOTES[basis],
            "inputs": [
                i | {"value": money(i["value"], currency, scope)}
                for i in explain.inputs(c, metric, basis, book.configured if book else set())
            ],
            "flags": flags,
            "status": explain.status(flags),
            "reconciliation": {
                "np_compat": np_compat,
                "np_cm": np_cm,
                "equal": None if np_compat is None or np_cm is None else explain.same(*exact),
            },
            "sources": explain.sources(conn, workspace, stores, start, end),
            "fx_rate_ids": head["fx_rate_ids"],
            "data_as_of": head["data_as_of"],
        }

    return await _run(request, workspace, build)
