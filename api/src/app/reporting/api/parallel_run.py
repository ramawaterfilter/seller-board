"""Parallel run API (WP-34, F-B16, REQ-083; SCR-114 Parallel run tab). profit.read reads;
costing.write uploads, compares, explains and signs off (CSRF, demo read-only, audit). Sign-off
needs a second person (403 SECOND_PERSON_REQUIRED) and met exit criteria (422)."""

from decimal import Decimal
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request

from app.platform.http.deps import database, require_permission, selected_workspace
from app.reporting.api.schemas import ExplainBody, ImportBody, SignOff, ToleranceBody
from app.reporting.api.schemas import ParallelRunBody as RunBody
from app.reporting.service import parallel_run as svc

router = APIRouter(tags=["parallel run"])
READ = require_permission("profit.read", product="*", market="*")
WRITE = require_permission("costing.write", product="*", market="*")
Q4, Q6 = Decimal("0.0001"), Decimal("0.000001")
# The spec stores sellerboard_mirror; the wire uses a neutral name (no vendor name in the UI).
PROFILE = {"mirror": "sellerboard_mirror", "as_configured": "as_configured"}
WIRE_PROFILE = {v: k for k, v in PROFILE.items()}


def _amount(value, q=Q4):
    return None if value is None else format(Decimal(value).quantize(q), "f")


def _run_out(run: dict) -> dict:
    hidden = {"created_by", "timezone", "exit_criteria"}
    out = {k: v for k, v in run.items() if k not in hidden}
    out["settings_profile"] = WIRE_PROFILE[run["settings_profile"]]
    if "exit_criteria" in run and "imports" in run:  # detail view: live evaluation
        out["exit_criteria"] = run["exit_criteria"]
    return out


def _result_out(r: dict) -> dict:
    return r | {
        "ours": _amount(r["ours"]),
        "theirs": _amount(r["theirs"]),
        "diff": _amount(r["diff"]),
        "diff_pct": _amount(r["diff_pct"], Q6),
    }


def _tolerance_out(t: dict) -> dict:
    return {
        "metric_code": t["metric_code"],
        "grain": t["grain"],
        "abs_tolerance": _amount(t["abs_tolerance"]),
        "pct_tolerance": _amount(t["pct_tolerance"], Q6),
        "currency": t["currency"],
        "source": t["source"],
    }


async def _read(request, workspace, fn):
    return await svc.read(database(request), workspace, fn)


async def _write(request, workspace, user, fn, action, entity_id, after=None):
    return await svc.write(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        fn,
        action,
        entity_id,
        after,
    )


@router.get("/parallel-runs")
async def list_runs(request: Request, workspace=Depends(selected_workspace), user=Depends(READ)):
    runs = await _read(request, workspace, lambda c: svc.list_runs(c, workspace))
    return {"items": [_run_out(r) for r in runs]}


@router.post("/parallel-runs", status_code=201)
async def create_run(
    body: RunBody, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    data = body.model_dump()
    data["settings_profile"] = PROFILE[body.settings_profile]
    run_id = await _write(
        request,
        workspace,
        user,
        lambda c: svc.create_run(c, workspace, user["id"], data),
        "parallel_run.created",
        None,
        after=data,
    )
    run = await _read(request, workspace, lambda c: svc.get_run(c, workspace, run_id))
    return _run_out(run)


@router.get("/parallel-runs/{run_id}")
async def get_run(
    run_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    return _run_out(await _read(request, workspace, lambda c: svc.get_run(c, workspace, run_id)))


@router.post("/parallel-runs/{run_id}/imports")
async def import_export(
    run_id: UUID,
    body: ImportBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump()

    def go(c):
        return svc.import_export(c, workspace, user["id"], run_id, data)

    if body.validate_only:  # writes nothing, so no audit row
        return await _read(request, workspace, go)
    return await _write(
        request,
        workspace,
        user,
        go,
        "parallel_run.export_imported",
        run_id,
        after={"file_name": body.file_name, "export_kind": body.export_kind},
    )


@router.post("/parallel-runs/{run_id}/compare")
async def compare(
    run_id: UUID, request: Request, workspace=Depends(selected_workspace), user=Depends(WRITE)
):
    n = await _write(
        request,
        workspace,
        user,
        lambda c: svc.compare_run(c, workspace, user["id"], run_id),
        "parallel_run.compared",
        run_id,
    )
    return {"results": n}


@router.get("/parallel-runs/{run_id}/results")
async def results(
    run_id: UUID,
    request: Request,
    grain: Literal["day", "month"] = "month",
    status: Literal["all", "out", "unexplained"] = "all",
    workspace=Depends(selected_workspace),
    user=Depends(READ),
):
    def go(c):
        run = svc.get_run(c, workspace, run_id)
        return run["currency"], svc.results(c, workspace, run_id, grain, status)

    currency, items = await _read(request, workspace, go)
    return {"currency": currency, "items": [_result_out(r) for r in items]}


@router.patch("/parallel-runs/{run_id}/results/{result_id}")
async def explain(
    run_id: UUID,
    result_id: int,
    body: ExplainBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump()
    out = await _write(
        request,
        workspace,
        user,
        lambda c: svc.explain(c, workspace, user["id"], run_id, result_id, data),
        "parallel_run.result_explained",
        run_id,
        after={"result_id": result_id} | data,
    )
    return _result_out(out)


@router.post("/parallel-runs/{run_id}/sign-off")
async def sign_off(
    run_id: UUID,
    body: SignOff,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    await _write(
        request,
        workspace,
        user,
        lambda c: svc.sign_off(c, workspace, user["id"], run_id, body.revision),
        "parallel_run.signed_off",
        run_id,
    )
    return _run_out(await _read(request, workspace, lambda c: svc.get_run(c, workspace, run_id)))


@router.get("/parallel-run-tolerances")
async def get_tolerances(
    request: Request, workspace=Depends(selected_workspace), user=Depends(READ)
):
    items = await _read(request, workspace, lambda c: svc.tolerances(c, workspace))
    return {"items": [_tolerance_out(t) for t in items]}


@router.put("/parallel-run-tolerances")
async def put_tolerance(
    body: ToleranceBody,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(WRITE),
):
    data = body.model_dump()
    out = await _write(
        request,
        workspace,
        user,
        lambda c: svc.set_tolerance(c, workspace, user["id"], data),
        "parallel_run.tolerance_set",
        f"{body.metric_code}:{body.grain}",
        after=data,
    )
    return _tolerance_out(out)
