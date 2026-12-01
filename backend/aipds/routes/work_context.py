# backend/aipds/routes/work_context.py — the project's work context (aipds/work_context.py).
#
# GET returns the saved values and the Markdown the screen uploads through the ordinary
# upload route when the PM chooses "put into Discovery as material". The upload is left to
# the screen on purpose: that route is the one path files take into Discovery, and the
# attachment chip it produces is what tells the agent to read the file.
from __future__ import annotations

from fastapi import APIRouter, HTTPException

from aipds import work_context
from aipds.work_context import WorkContext

router = APIRouter()


def _require_registered(pid: str) -> None:
    import aipds.app as app_module
    if not app_module.registry.is_registered(pid):
        raise HTTPException(status_code=404, detail="unknown project")


def _view(ctx: WorkContext | None, language: str) -> dict:
    if ctx is None:
        return {"context": None, "markdown": None, "upload_name": work_context.UPLOAD_NAME}
    return {"context": ctx.model_dump(),
            "markdown": None if ctx.is_empty() else work_context.to_markdown(ctx, language),
            "upload_name": work_context.UPLOAD_NAME}


@router.get("/projects/{pid}/work-context")
async def get_work_context(pid: str):
    import aipds.app as app_module
    _require_registered(pid)
    ctx = await work_context.load(app_module.s3_store_factory(pid))
    return _view(ctx, app_module.project_language(pid))


@router.put("/projects/{pid}/work-context")
async def put_work_context(pid: str, body: WorkContext):
    import aipds.app as app_module
    _require_registered(pid)
    saved = await work_context.save(app_module.s3_store_factory(pid), body)
    return _view(saved, app_module.project_language(pid))
