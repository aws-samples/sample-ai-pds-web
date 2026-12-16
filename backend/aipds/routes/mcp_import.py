# backend/aipds/routes/mcp_import.py — import documents from an MCP server into a project.
#
# Mounted with the project dependencies (require_project_access), so only members who may write
# to the project can import into it; viewers are read-only there. The fetch runs with the
# requesting user's own token, so a document reaches the project only if that user can read it
# at the source.
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from aipds import error_codes as ec
from aipds.auth.deps import require_writer
from aipds.auth.models import Principal
from aipds.mcp import atlassian
from aipds.mcp.client import McpError
from aipds.parsers.uploads import prepare
from aipds.routes.deps import ensure_workspace
from aipds.routes.mcp import as_user, enabled_server, site_of
from aipds.routes.uploads import store_upload

_log = logging.getLogger(__name__)

router = APIRouter()

#: One request imports at most this many documents: each is a tool call and a write, and the
#: screen imports a hand-picked handful, not a space.
MAX_ITEMS = 10


class ImportBody(BaseModel):
    server_id: str = Field(min_length=1, max_length=40)
    kind: str = Field(max_length=20)
    site_id: str = Field(min_length=1, max_length=100)
    #: A page id or an issue key; anything longer is not one, and the id reaches the log.
    ids: list[Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]] = Field(
        min_length=1, max_length=MAX_ITEMS)
    #: Jira only: fold each picked epic's child issues into its snapshot.
    include_children: bool = False


@router.post("/projects/{pid}/mcp/import")
async def import_documents(pid: str, body: ImportBody, me: Principal = Depends(require_writer)):
    """Fetch each document and store it as an upload. One failing document does not stop the
    rest: each result says what happened to that id."""
    server = await enabled_server(body.server_id)
    if body.kind not in server.capabilities():
        raise HTTPException(status_code=400, detail=ec.MCP_KIND_NOT_ENABLED)
    ws = await ensure_workspace(pid)
    jira = atlassian.JiraOptions(
        fields=tuple((f.id, f.label) for f in server.jira_fields),
        comments="listJiraIssueComments" in server.tools,
        children=body.include_children)

    async def work(session):
        site = await site_of(session, body.site_id)
        results = []
        for item_id in dict.fromkeys(i.strip() for i in body.ids):
            try:
                snap = await atlassian.fetch(session, body.kind, site, item_id, jira)
            except McpError as exc:
                if exc.code in ("mcp_scope_missing", "mcp_unauthorized"):
                    raise
                _log.info("MCP import of %s %r failed: %s", body.kind, item_id, exc)
                results.append({"id": item_id, "ok": False, "error": ec.MCP_CALL_FAILED
                                if exc.code not in ("mcp_item_invalid",) else exc.code})
                continue
            upload = await asyncio.to_thread(prepare, snap.filename, snap.markdown.encode("utf-8"))
            stored = await store_upload(ws.runner, upload)
            results.append({"id": item_id, "ok": True, "source_url": snap.source_url, **stored})
        return results

    results = await as_user(server, me, work)
    _log.info("%s imported %d/%d %s documents from MCP server %s into %s", me.username,
              sum(r["ok"] for r in results), len(results), body.kind, server.id, pid)
    return {"results": results}
