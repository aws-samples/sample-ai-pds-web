# backend/aipds/routes/mcp.py — a user's own connections to the MCP servers an admin turned on.
#
# Connections are per user, not per project: the token is the user's own consent at Jira or
# Confluence, so it reaches exactly what that user can read there. Importing into a project is a
# project route (routes/mcp_import.py) and needs project write access on top.
from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from starlette.responses import Response

from aipds import error_codes as ec
from aipds.auth.deps import require_user, require_writer
from aipds.auth.models import Principal
from aipds.mcp import atlassian
from aipds.mcp.client import McpError, ScopeMissing
from aipds.mcp.oauth import OAuthError
from aipds.mcp.registry import McpServer
from aipds.mcp.service import run_as
from aipds.mcp.tokens import TokenStoreUnavailable

_log = logging.getLogger(__name__)

router = APIRouter(prefix="/mcp")


async def enabled_server(server_id: str) -> McpServer:
    """The server, if it exists and is turned on. Off is enforced here, for every user route."""
    import aipds.app as app_module
    server = await app_module.mcp_registry().get(server_id)
    if server is None or not server.enabled:
        raise HTTPException(status_code=404, detail=ec.MCP_SERVER_UNAVAILABLE)
    return server


def oauth_http_error(exc: OAuthError) -> HTTPException:
    status = 409 if exc.code == "mcp_not_connected" else 400 if exc.code == "mcp_state_invalid" else 502
    if status == 502:
        _log.warning("MCP OAuth failed (%s): %s", exc.code, exc)
    return HTTPException(status_code=status, detail=exc.code)


def mcp_http_error(exc: McpError) -> HTTPException:
    """The server answered, but not with what import needs. A missing scope asks the user to
    connect again (the screen offers it); anything else is the server's problem (502)."""
    if isinstance(exc, ScopeMissing):
        return HTTPException(status_code=409, detail=ec.MCP_SCOPE_MISSING)
    if exc.code in ("mcp_item_invalid", "mcp_kind_unknown"):
        return HTTPException(status_code=400, detail=exc.code)
    _log.warning("MCP call failed (%s): %s", exc.code, exc)
    return HTTPException(status_code=502, detail=ec.MCP_CALL_FAILED)


async def as_user(server: McpServer, user: Principal, work):
    """Run `work(session)` on the server as this user, with errors as HTTP responses."""
    import aipds.app as app_module
    try:
        return await run_as(server, user.username, work, oauth=app_module.mcp_oauth(),
                            tokens=app_module.mcp_token_store(), sub=user.sub,
                            http=app_module.mcp_http_factory())
    except OAuthError as exc:
        raise oauth_http_error(exc)
    except McpError as exc:
        raise mcp_http_error(exc)


async def site_of(session, site_id: str) -> atlassian.Site:
    """The site, looked up from the user's own token -- a client-sent URL is never used."""
    for site in await atlassian.sites(session):
        if site.cloud_id == site_id:
            return site
    raise HTTPException(status_code=404, detail=ec.MCP_SITE_UNKNOWN)


@router.get("/servers")
async def list_servers(me: Principal = Depends(require_user)):
    """Turned-on servers and whether this user is connected to each. `available` is false when
    the deployment cannot store tokens (no KMS key): the screen then says so instead of offering
    a connect button that would fail."""
    import aipds.app as app_module
    tokens = app_module.mcp_token_store()
    out = []
    for server in await app_module.mcp_registry().list():
        if not server.enabled:
            continue
        record = await tokens.get(server.id, me.username)
        out.append({"id": server.id, "name": server.name, "kind": server.kind,
                    "capabilities": server.capabilities(),
                    "connected": record is not None,
                    "connected_at": record.connected_at if record else None})
    return {"available": tokens.available, "servers": out}


@router.post("/servers/{server_id}/connect")
async def connect(server_id: str, me: Principal = Depends(require_writer)):
    """The authorize URL for this user's browser. Viewers cannot connect: the viewer account is
    shared, so one participant's Jira token would serve everyone signed in as viewer."""
    import aipds.app as app_module
    server = await enabled_server(server_id)
    if not app_module.mcp_token_store().available:
        raise HTTPException(status_code=503, detail=ec.MCP_TOKENS_UNAVAILABLE)
    try:
        url = await app_module.mcp_oauth().start(server, me.username, me.sub)
    except OAuthError as exc:
        raise oauth_http_error(exc)
    return {"authorize_url": url}


class CallbackBody(BaseModel):
    state: str = Field(min_length=1, max_length=512)
    code: str = Field(min_length=1, max_length=8192)


@router.post("/oauth/callback")
async def oauth_callback(body: CallbackBody, me: Principal = Depends(require_writer)):
    import aipds.app as app_module
    try:
        server_id = await app_module.mcp_oauth().finish(body.state, body.code, me.username)
    except OAuthError as exc:
        raise oauth_http_error(exc)
    except TokenStoreUnavailable:
        raise HTTPException(status_code=503, detail=ec.MCP_TOKENS_UNAVAILABLE)
    _log.info("%s connected to MCP server %s", me.username, server_id)
    return {"server_id": server_id}


@router.delete("/servers/{server_id}/connection", status_code=204)
async def disconnect(server_id: str, me: Principal = Depends(require_user)):
    """Forget this user's token. Allowed even when the server is turned off or gone: a user
    must always be able to take their consent back."""
    import aipds.app as app_module
    await app_module.mcp_token_store().delete(server_id, me.username)
    return Response(status_code=204)


@router.get("/servers/{server_id}/sites")
async def list_sites(server_id: str, me: Principal = Depends(require_writer)):
    """The sites this user's consent covers. The host name is the label: it is what users
    recognise, and the id is what the other routes take."""
    server = await enabled_server(server_id)
    found = await as_user(server, me, atlassian.sites)
    return {"sites": [{"id": s.cloud_id, "url": s.url, "name": s.url.split("//", 1)[-1]}
                      for s in found]}


class SearchBody(BaseModel):
    kind: str = Field(max_length=20)
    site_id: str = Field(min_length=1, max_length=100)
    query: str = Field(default="", max_length=atlassian.MAX_QUERY)


@router.post("/servers/{server_id}/search")
async def search(server_id: str, body: SearchBody, me: Principal = Depends(require_writer)):
    server = await enabled_server(server_id)
    if body.kind not in server.capabilities():
        raise HTTPException(status_code=400, detail=ec.MCP_KIND_NOT_ENABLED)

    async def work(session):
        return await atlassian.search(session, body.kind, await site_of(session, body.site_id),
                                      body.query)

    items = await as_user(server, me, work)
    return {"items": [{"kind": i.kind, "id": i.id, "title": i.title, "detail": i.detail,
                       "updated": i.updated} for i in items]}
