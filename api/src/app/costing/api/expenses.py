"""Indirect and variable expenses (WP-10, SCR-030 / SCR-031; F-D07, F-D08)."""

from uuid import UUID

from app.costing.api.common import READ, WRITE, money, rate
from app.costing.api.schemas import ExpenseBody, ExpensePatch
from app.costing.service import expenses as service
from app.platform.http.deps import database, selected_workspace
from fastapi import APIRouter, Depends, Query, Request

router = APIRouter(tags=["costing"])


def expense_out(row) -> dict:
    out = {
        k: row[k]
        for k in (
            "id",
            "store_id",
            "kind",
            "name",
            "category",
            "frequency",
            "calc_basis",
            "show_under_advertising",
            "starts_on",
            "ends_on",
            "revision",
            "updated_at",
        )
    }
    out["amount"] = money(row["amount"], row["currency"])
    out["rate"] = None if row["rate"] is None else rate(row["rate"])
    return out


@router.get("/expenses")
async def list_expenses(
    request: Request,
    kind: str | None = None,
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    rows = await service.list_expenses(database(request), workspace, kind)
    return {
        "items": [expense_out(r) for r in rows],
        "frequencies": list(service.FREQUENCIES),
        "bases": list(service.BASES),
    }


@router.post("/expenses", status_code=201)
async def create_expense(
    body: ExpenseBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    row = await service.create(
        database(request), workspace, user["id"], request.state.trace_id, body.model_dump()
    )
    return expense_out(row)


@router.patch("/expenses/{expense_id}")
async def update_expense(
    expense_id: UUID,
    body: ExpensePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    row = await service.update(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        expense_id,
        body.model_dump(exclude_unset=True),
    )
    return expense_out(row)


@router.delete("/expenses/{expense_id}", status_code=204)
async def delete_expense(
    expense_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    await service.delete(
        database(request), workspace, user["id"], request.state.trace_id, expense_id, revision
    )
