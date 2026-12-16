"""Read transaction shared by the profit routers: the view runs synchronously inside it."""

from app.platform.http.deps import database


async def run(request, workspace, fn):
    async with database(request).transaction(workspace) as session:
        return await session.run_sync(fn)
