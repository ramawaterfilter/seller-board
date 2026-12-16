"""Money Back API (WP-16; SCR-070..073). Reads need profit.read; scans, claims and credits
need moneyback.write (CSRF, demo read-only, audit, revisions). Claims are manual records:
nothing is sent to a 3PL, courier or marketplace. Credits are tracked per claim and are not
booked into the P&L (they arrive in the ledger through settlements)."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.moneyback.api.schemas import CandidatePatch, ClaimBody, ClaimPatch, CreditBody
from app.moneyback.service import candidates, claims
from app.moneyback.service import scan as scanner
from app.platform.http.deps import database, require_permission, selected_workspace
from app.platform.http.report_query import Filters

router = APIRouter(prefix="/moneyback", tags=["moneyback"])
READ = require_permission("profit.read", product="*", market="*")
WRITE = require_permission("moneyback.write", product="*", market="*")


@router.post("/scan")
async def run_scan(
    request: Request,
    f: Annotated[Filters, Depends()],
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await scanner.run(database(request), workspace, user["id"], request.state.trace_id, f)


@router.get("/candidates")
async def list_candidates(
    request: Request,
    group: Literal["lost-damaged", "returns", "fee-changes", "all"] = "all",
    status: str = "open",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    return await candidates.list_candidates(database(request), workspace, group, status)


@router.patch("/candidates/{candidate_id}")
async def update_candidate(
    candidate_id: UUID,
    body: CandidatePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    return await candidates.set_status(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        candidate_id,
        body.revision,
        body.status,
    )


@router.post("/candidates/{candidate_id}/claims", status_code=201)
async def file_claim(
    candidate_id: UUID,
    body: ClaimBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """A manual filing record (no provider call): the candidate becomes 'claimed'."""
    return await candidates.file_claim(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        candidate_id,
        body.model_dump(),
    )


@router.get("/claims")
async def list_claims(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    return await claims.list_claims(database(request), workspace)


@router.patch("/claims/{claim_id}")
async def update_claim(
    claim_id: UUID,
    body: ClaimPatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k != "revision"}
    return await claims.update(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        claim_id,
        body.revision,
        changes,
    )


@router.post("/claims/{claim_id}/credits", status_code=201)
async def add_credit(
    claim_id: UUID,
    body: CreditBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    """Record a reimbursement received (CALC-044): the claim becomes partial or realized."""
    return await claims.add_credit(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        claim_id,
        body.model_dump(),
    )
