# backend/aipds/routes/mcp_admin.py — MCP servers for document import (admin only).
#
# require_admin is attached to the whole router (the same discipline as design.py and
# admin_users.py), so no route can be added without it.
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.responses import Response

from aipds.auth.deps import require_admin
from aipds.auth.models import Principal
from aipds.mcp.adapters import ADAPTERS
from aipds.mcp.registry import JiraField, McpServer, RegistryError, ServerInput

_log = logging.getLogger(__name__)

admin_router = APIRouter(prefix="/admin/mcp", dependencies=[Depends(require_admin)])

_ERROR_STATUS = {"invalid": 400, "missing": 404, "readonly": 503}


def _registry():
    import aipds.app as app_module
    return app_module.mcp_registry()


def _http_error(exc: RegistryError) -> HTTPException:
    return HTTPException(status_code=_ERROR_STATUS.get(exc.code, 500), detail=str(exc))


def admin_view(server: McpServer) -> dict:
    return {"id": server.id, "name": server.name, "kind": server.kind, "url": server.url,
            "tools": server.tools, "scopes": server.scopes(),
            "capabilities": server.capabilities(), "enabled": server.enabled,
            "created_at": server.created_at, "created_by": server.created_by,
            "updated_at": server.updated_at,
            "jira_fields": [{"id": f.id, "label": f.label} for f in server.jira_fields],
            # Whether the backend has registered its OAuth client there yet. The client id
            # itself is not a secret, but the screen has no use for it.
            "client_registered": server.client is not None}


class JiraFieldBody(BaseModel):
    id: str = Field(max_length=40)
    label: str = Field(max_length=200)


class ServerBody(BaseModel):
    name: str = Field(max_length=200)
    kind: str = Field(max_length=40)
    url: str = Field(max_length=2000)
    tools: list[str] = Field(default_factory=list, max_length=50)
    jira_fields: list[JiraFieldBody] = Field(default_factory=list, max_length=50)

    def to_input(self) -> ServerInput:
        return ServerInput(name=self.name, kind=self.kind, url=self.url, tools=self.tools,
                           jira_fields=[JiraField(id=f.id, label=f.label) for f in self.jira_fields])


class EnabledBody(BaseModel):
    enabled: bool


@admin_router.get("/kinds")
async def list_kinds():
    """The server kinds import supports, with the tools an admin can turn on."""
    return {"kinds": [
        {"kind": a.kind, "label": a.label, "default_url": a.default_url,
         "tools": [{"name": t.name, "capability": t.capability, "scopes": list(t.scopes),
                    "optional": t.optional}
                   for t in a.tools]}
        for a in ADAPTERS.values()]}


@admin_router.get("/servers")
async def list_servers():
    return {"servers": [admin_view(s) for s in await _registry().list()]}


@admin_router.post("/servers", status_code=201)
async def create_server(body: ServerBody, me: Principal = Depends(require_admin)):
    try:
        server = await _registry().create(body.to_input(), by=me.username)
    except RegistryError as exc:
        raise _http_error(exc)
    _log.info("MCP server %s (%s) registered by %s", server.id, server.url, me.username)
    return {"server": admin_view(server)}


@admin_router.put("/servers/{server_id}")
async def update_server(server_id: str, body: ServerBody, me: Principal = Depends(require_admin)):
    import aipds.app as app_module
    before = await _registry().get(server_id)
    try:
        server = await _registry().update(server_id, body.to_input())
    except RegistryError as exc:
        raise _http_error(exc)
    if before is not None and before.url != server.url:
        # Users consented for the old server. Their tokens must never reach the new URL -- a
        # changed or mistyped URL would otherwise collect every connected user's token.
        await app_module.mcp_token_store().delete_server(server_id)
    _log.info("MCP server %s updated by %s", server_id, me.username)
    return {"server": admin_view(server)}


@admin_router.put("/servers/{server_id}/enabled")
async def set_enabled(server_id: str, body: EnabledBody, me: Principal = Depends(require_admin)):
    """Off is enforced by the backend, not only hidden on screen: every user route checks
    `enabled` before it touches the server. Users' tokens are kept, so turning a server back
    on needs no new consent. Documents already imported stay in their projects."""
    try:
        server = await _registry().set_enabled(server_id, body.enabled)
    except RegistryError as exc:
        raise _http_error(exc)
    _log.info("MCP server %s %s by %s", server_id,
              "enabled" if body.enabled else "disabled", me.username)
    return {"server": admin_view(server)}


@admin_router.delete("/servers/{server_id}", status_code=204)
async def delete_server(server_id: str, me: Principal = Depends(require_admin)):
    """Delete drops the record and every user's token for it. Imported documents stay."""
    import aipds.app as app_module
    try:
        await _registry().delete(server_id)
    except RegistryError as exc:
        raise _http_error(exc)
    await app_module.mcp_token_store().delete_server(server_id)
    _log.info("MCP server %s deleted by %s", server_id, me.username)
    return Response(status_code=204)
