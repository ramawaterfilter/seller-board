"""Finance (WP-25): cashflow (SCR-112, CALC-073) and the accounting export (SCR-113, CON-27
file export; nothing is posted to an accounting system)."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.platform.http.deps import database, selected_workspace
from app.platform.http.report_query import Filters
from app.reporting.api.common import FINANCE, READ, download, money
from app.reporting.api.schemas import Accounts, CashEntry
from app.reporting.service import finance as service

router = APIRouter(tags=["reporting"])
CASH_KEYS = (
    "opening",
    "payouts",
    "investments",
    "expenses",
    "goods",
    "dividends",
    "net",
    "closing",
)


@router.get("/finance/cashflow")
async def get_cashflow(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    view = await service.cashflow_view(database(request), workspace, user["id"], f)
    currency, res = view["currency"], view["monthly"]
    return {
        "currency": currency,
        "from": view["from"],
        "to": view["to"],
        "fx_missing": res["fx_missing"],
        "rows": [
            {
                "month": r["month"],
                "complete": r["complete"],
                **{k: money(r[k], currency) for k in CASH_KEYS},
            }
            for r in res["rows"]
        ],
        "forecast_next_net": money(res["forecast_next_net"], currency),
        "forecast_closing": money(res["forecast_closing"], currency),
        "entries": [
            {**dict(e), "amount": money(e["amount"], e["currency"])} for e in view["entries"]
        ],
    }


@router.post("/finance/cashflow/entries", status_code=201)
async def add_cash_entry(
    body: CashEntry, request: Request, workspace=Depends(selected_workspace), user=Depends(FINANCE)
):
    row = await service.add_entry(
        database(request), workspace, user["id"], request.state.trace_id, body
    )
    return {**dict(row), "amount": money(row["amount"], row["currency"])}


@router.delete("/finance/cashflow/entries/{entry_id}", status_code=204)
async def delete_cash_entry(
    entry_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(FINANCE),
):
    await service.delete_entry(
        database(request), workspace, user["id"], request.state.trace_id, entry_id, revision
    )


@router.get("/finance/accounts")
async def get_accounts(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return {"items": await service.accounts(database(request), workspace)}


@router.put("/finance/accounts")
async def put_accounts(
    body: Accounts, request: Request, workspace=Depends(selected_workspace), user=Depends(FINANCE)
):
    await service.map_accounts(
        database(request), workspace, user["id"], request.state.trace_id, body.accounts
    )
    return await get_accounts(request, workspace, user)


@router.get("/finance/accounting-export")
async def accounting_export(
    request: Request,
    f: Annotated[Filters, Depends()],
    format: Literal["csv"] = "csv",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    """Journal CSV per month and store (CON-27 file export). QuickBooks and Tally import
    formats are open (DISC-23); only this documented generic layout is produced."""
    content, name = await service.journal_csv(database(request), workspace, user["id"], f)
    return download(content, "text/csv; charset=utf-8", name)
