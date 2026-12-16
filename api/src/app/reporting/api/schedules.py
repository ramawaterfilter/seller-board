"""Report schedules (WP-11 / WP-25; SCR-111). E-mail destinations are stored but not sent until
a sender is configured; a signed link is shown once (stored hashed)."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request

from app.platform.http.deps import database, selected_workspace
from app.reporting.api.common import READ, SCHEDULE
from app.reporting.api.schemas import Params, Revision, ScheduleBody, SchedulePatch
from app.reporting.service import schedules as service

router = APIRouter(tags=["reporting"])


def schedule_out(r) -> dict:
    out = dict(r)
    out["delivery"] = (
        "signed link"
        if r["destination"] == "signed_link"
        else "e-mail (not sent: no sender configured)"
    )
    return out


@router.get("/report-schedules")
async def list_schedules(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    rows = await service.list_schedules(database(request), workspace)
    return {"items": [schedule_out(r) for r in rows]}


@router.post("/report-schedules", status_code=201)
async def create_schedule(
    body: ScheduleBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    row, token = await service.create(
        database(request), workspace, user["id"], request.state.trace_id, body
    )
    out = schedule_out(row)
    if token:
        out["link"] = f"/api/v1/exports/shared/{token}"  # shown once; stored hashed
    return out


@router.patch("/report-schedules/{schedule_id}")
async def update_schedule(
    schedule_id: UUID,
    body: SchedulePatch,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    out = await service.update(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        schedule_id,
        body.model_dump(exclude_unset=True),
    )
    return schedule_out(out)


@router.delete("/report-schedules/{schedule_id}", status_code=204)
async def delete_schedule(
    schedule_id: UUID,
    request: Request,
    revision: int = Query(...),
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    await service.delete(
        database(request), workspace, user["id"], request.state.trace_id, schedule_id, revision
    )


@router.post("/report-schedules/{schedule_id}/renew-link")
async def renew_link(
    schedule_id: UUID,
    body: Revision,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(SCHEDULE),
):
    """A new token replaces the old one (the old link stops working at once)."""
    out, token = await service.renew_link(
        database(request), workspace, user["id"], request.state.trace_id, schedule_id, body.revision
    )
    return {**schedule_out(out), "link": f"/api/v1/exports/shared/{token}"}


@router.post("/report-schedules/run-due")
async def run_due(request: Request, workspace=Depends(selected_workspace), user=Depends(SCHEDULE)):
    """Run every enabled schedule whose time has come (the worker does this from M9)."""
    ran = await service.run_due(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        lambda params: Params.model_validate(params).filters(),
    )
    return {"ran": ran}
