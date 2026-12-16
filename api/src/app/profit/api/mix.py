"""SCR-121 channel & entity mix API (WP-36, REQ-112 / REQ-181). Read-only.

Filters' entity / channel / store are ignored: the matrix always shows every entity whose
stores the caller may read (profit.read market scope), then the intercompany elimination and
the consolidated row. Money: {"amount": "<4 dp>", "currency"} or null; shares 4 dp or null.
"""

from typing import Annotated, Literal

from app.platform.http.deps import current_user, selected_workspace
from app.platform.http.report_query import Filters, money, ratio
from app.profit.api.common import run
from app.profit.service import mix, report
from app.profit.service.views import period_range
from fastapi import APIRouter, Depends, Request

router = APIRouter(tags=["mix"])


@router.get("/profit/mix")
async def profit_mix(
    request: Request,
    f: Annotated[Filters, Depends()],
    basis: Literal["compat", "cm"] = "compat",
    fx: Literal["ledger", "period_end"] = "ledger",
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    def build(conn):
        stores, currency, today = report.context(
            conn, workspace, user["id"], "consolidated", "", "", f.currency
        )
        start, end = period_range(conn, workspace, stores, f, today)
        body = mix.mix(conn, workspace, stores, start, end, currency, basis, fx)
        for row in body["rows"]:
            row["cells"] = {
                key: {
                    "entity": money(cell["entity"], row["entity_currency"], []),
                    "reporting": money(cell["reporting"], currency, []),
                }
                for key, cell in row["cells"].items()
            }
            row["shares"] = {key: ratio(v) for key, v in row["shares"].items()}
        for item in (*body["eliminations"], *body["unmatched"]):
            item["amount"] = money(item["amount"], currency, [])
        for rate in body["fx_rates"]:
            rate["rate"] = format(rate["rate"], "f")  # NUMERIC(20,10) as stored
        return {"currency": currency, "from": start, "to": end, "basis": basis, "fx": fx, **body}

    return await run(request, workspace, build)
