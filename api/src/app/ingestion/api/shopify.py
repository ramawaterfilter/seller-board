"""Shopify connections (CON-05, WP-12): thin router over `service/connections.py`. Handler names
are the OpenAPI operationIds: do not rename them."""

from uuid import UUID

from app.ingestion.api.schemas import ConnectionState, CreateConnection, Handled, StoreLink
from app.ingestion.service import connections as service
from app.platform.http.deps import csrf_protected, current_user, database, selected_workspace
from fastapi import APIRouter, BackgroundTasks, Depends, Request

router = APIRouter(prefix="/connectors/shopify", tags=["Shopify connections"])


@router.get("")
async def list_connections(
    request: Request, workspace=Depends(selected_workspace), user=Depends(current_user)
):
    return await service.list_all(
        database(request), request.app.state.settings, workspace, user["id"]
    )


@router.post("", status_code=201)
async def create_connection(
    body: CreateConnection,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(csrf_protected),
):
    return await service.create(
        database(request),
        request.app.state.settings,
        workspace,
        user["id"],
        request.state.trace_id,
        body.model_dump(),
    )


@router.post("/{connector_id}/check")
async def check_connection(
    connector_id: UUID,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(csrf_protected),
):
    return await service.check(
        database(request),
        request.app.state.settings,
        workspace,
        user["id"],
        request.state.trace_id,
        connector_id,
    )


@router.post("/{connector_id}/sync", status_code=202)
async def start_sync(
    connector_id: UUID,
    request: Request,
    background: BackgroundTasks,
    full: bool = False,
    workspace=Depends(selected_workspace),
    user=Depends(csrf_protected),
):
    """`full=true` re-reads the 60-day order window instead of changes since the last sync."""
    return await service.start_sync(
        database(request),
        request.app.state.settings,
        workspace,
        user["id"],
        request.state.trace_id,
        connector_id,
        background.add_task,
        full,
    )


@router.get("/{connector_id}/jobs")
async def jobs(
    connector_id: UUID,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    return await service.jobs(database(request), workspace, user["id"], connector_id)


@router.post("/{connector_id}/state")
async def change_state(
    connector_id: UUID,
    body: ConnectionState,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(csrf_protected),
):
    return await service.change_state(
        database(request),
        request.app.state.settings,
        workspace,
        user["id"],
        request.state.trace_id,
        connector_id,
        body.status,
        body.revision,
    )


# --- M9: store link, normalisation, reconciliation, GDPR requests --------------------------
@router.post("/{connector_id}/store")
async def link_store(
    connector_id: UUID,
    body: StoreLink,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(csrf_protected),
):
    """Orders normalise into one Shopify store (its legal entity, currency and timezone)."""
    return await service.link_store(
        database(request),
        request.app.state.settings,
        workspace,
        user["id"],
        request.state.trace_id,
        connector_id,
        body.store_id,
        body.revision,
    )


@router.post("/{connector_id}/normalize")
async def normalize_now(
    connector_id: UUID,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(csrf_protected),
):
    """Replay the latest raw into the ledger (idempotent; nothing is fetched from Shopify)."""
    return await service.normalize_now(
        database(request), workspace, user["id"], request.state.trace_id, connector_id
    )


@router.get("/{connector_id}/reconciliation")
async def reconciliation(
    connector_id: UUID,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    return await service.reconciliation(database(request), workspace, user["id"], connector_id)


@router.get("/{connector_id}/gdpr")
async def gdpr_requests(
    connector_id: UUID,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(current_user),
):
    return await service.gdpr_requests(database(request), workspace, user["id"], connector_id)


@router.post("/{connector_id}/gdpr/{request_id}/handled")
async def gdpr_handled(
    connector_id: UUID,
    request_id: UUID,
    body: Handled,
    request: Request,
    workspace=Depends(selected_workspace),
    user=Depends(csrf_protected),
):
    """Records that a GDPR request was answered (customer data is only ever stored as a hash)."""
    return await service.gdpr_handled(
        database(request),
        workspace,
        user["id"],
        request.state.trace_id,
        connector_id,
        request_id,
        body.notes,
    )
