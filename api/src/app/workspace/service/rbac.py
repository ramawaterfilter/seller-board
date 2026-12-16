from uuid import UUID

# Lookups behind the shared HTTP guards (app.platform.http.deps); SQL lives in repo/.
from app.workspace.repo import access
from app.workspace.repo.access import demo_mode as demo_mode
from app.workspace.repo.access import is_member as is_member
from sqlalchemy.ext.asyncio import AsyncSession


async def permitted(
    session: AsyncSession,
    user_id: UUID,
    workspace_id: UUID,
    function: str,
    product: str,
    market: str,
) -> bool:
    """Require all dimensions on the same unexpired grant, with an active identity."""
    return await access.has_grant(session, user_id, workspace_id, function, product, market)
