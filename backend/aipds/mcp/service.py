"""Run one piece of work against an MCP server as a given user.

The access token is fetched (and refreshed when it is about to expire) by the OAuth manager. If
the server still answers 401 -- the token was revoked at the source, or its clock disagrees --
the token is refreshed once and the work runs again; a second 401 forgets the token and the
user connects again.
"""
from __future__ import annotations

from typing import Awaitable, Callable, TypeVar

from aipds.mcp.adapters import adapter_for
from aipds.mcp.client import McpSession, Unauthorized
from aipds.mcp.oauth import NotConnected, OAuthManager
from aipds.mcp.registry import McpServer
from aipds.mcp.tokens import TokenStore

T = TypeVar("T")


async def run_as(server: McpServer, user: str, work: Callable[[McpSession], Awaitable[T]], *,
                 oauth: OAuthManager, tokens: TokenStore, http=None, resolver=None) -> T:
    adapter = adapter_for(server.kind)
    allowed = adapter.allowed_tools(server.tools) if adapter else set()
    extra = {"http": http} if http is not None else {}

    async def attempt(token: str) -> T:
        async with McpSession(server.url, token, allowed_tools=allowed, resolver=resolver,
                              **extra) as session:
            return await work(session)

    try:
        return await attempt(await oauth.access_token(server, user))
    except Unauthorized:
        record = await tokens.get(server.id, user)
        if record is None:
            raise NotConnected()
        fresh = await oauth.refresh(server, user, record)
        try:
            return await attempt(fresh.access_token)
        except Unauthorized:
            await tokens.delete(server.id, user)
            raise NotConnected("the server refused a freshly refreshed token")
