"""A minimal MCP client over Streamable HTTP: initialize, then tools/call.

Only what import needs. It refuses any tool the caller did not allow -- the server's own tool
list is not trusted to be read-only (mcp/adapters.py) -- and checks the server URL again before
connecting, since a host name can resolve differently than when the admin saved it.
"""
from __future__ import annotations

import json
import logging
from typing import Any, Callable

import httpx

from aipds.mcp.bounded import ExchangeFailed, Reply, exchange
from aipds.mcp.urlcheck import Resolver, UrlRejected, check_url

_log = logging.getLogger(__name__)

PROTOCOL_VERSION = "2025-06-18"
_TIMEOUT = httpx.Timeout(60.0, connect=10.0)
#: A Confluence page is capped well below this by the upload path; this only stops a runaway reply.
_MAX_RESPONSE_BYTES = 8 * 1024 * 1024
#: One JSON-RPC exchange, start to finish (a large page body takes a few seconds).
_DEADLINE_SECONDS = 90.0


class McpError(Exception):
    """`code` is stable for the screen."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class Unauthorized(McpError):
    def __init__(self) -> None:
        super().__init__("mcp_unauthorized", "the server refused the token")


class ScopeMissing(McpError):
    """The token lacks a scope this tool needs: the user must connect again to grant it."""

    def __init__(self, message: str) -> None:
        super().__init__("mcp_scope_missing", message)


class ToolFailed(McpError):
    def __init__(self, tool: str, message: str) -> None:
        super().__init__("mcp_tool_failed", f"{tool}: {message}")
        self.tool = tool
        self.detail = message


def default_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False)


def _decode(res: Reply) -> dict:
    text = res.text
    if "text/event-stream" in res.headers.get("content-type", ""):
        # One request, one response: the last `data:` event that parses as JSON-RPC is it.
        payload = None
        for line in text.splitlines():
            if line.startswith("data:"):
                try:
                    payload = json.loads(line[5:].strip())
                except ValueError:
                    continue
        if payload is None:
            raise McpError("mcp_protocol", "no JSON-RPC message in the event stream")
        return payload
    try:
        return res.json()
    except ValueError as exc:
        raise McpError("mcp_protocol", "the reply is not JSON") from exc


class McpSession:
    def __init__(self, url: str, token: str, *, allowed_tools: set[str],
                 http: Callable[[], httpx.AsyncClient] = default_http,
                 resolver: Resolver | None = None) -> None:
        self._url = url
        self._token = token
        self._allowed = allowed_tools
        self._http = http
        self._resolver = resolver
        self._client: httpx.AsyncClient | None = None
        self._session_id: str | None = None
        self._next_id = 1

    async def __aenter__(self) -> "McpSession":
        try:
            self._url = check_url(self._url, resolver=self._resolver)
        except UrlRejected as exc:
            raise McpError("mcp_url_rejected", str(exc)) from exc
        self._client = self._http()
        try:
            await self._rpc("initialize", {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                                           "clientInfo": {"name": "aipds", "version": "1"}})
            await self._notify("notifications/initialized")
        except BaseException:
            await self._client.aclose()
            raise
        return self

    async def __aexit__(self, *exc) -> None:
        if self._client is not None:
            await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        h = {"authorization": f"Bearer {self._token}", "content-type": "application/json",
             "accept": "application/json, text/event-stream", "mcp-protocol-version": PROTOCOL_VERSION}
        if self._session_id:
            h["mcp-session-id"] = self._session_id
        return h

    async def _post(self, message: dict) -> Reply:
        assert self._client is not None
        try:
            res = await exchange(self._client, "POST", self._url, cap=_MAX_RESPONSE_BYTES,
                                 deadline=_DEADLINE_SECONDS, json=message, headers=self._headers())
        except ExchangeFailed as exc:
            raise McpError("mcp_unreachable", str(exc)) from exc
        if res.status == 401:
            raise Unauthorized()
        if res.status == 403:
            header = res.headers.get("www-authenticate", "")
            if "insufficient_scope" in header:
                raise ScopeMissing(header)
            raise McpError("mcp_forbidden", "the server refused the request")
        return res

    async def _notify(self, method: str) -> None:
        await self._post({"jsonrpc": "2.0", "method": method})

    async def _rpc(self, method: str, params: dict) -> Any:
        rid, self._next_id = self._next_id, self._next_id + 1
        res = await self._post({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        if res.status >= 400:
            raise McpError("mcp_http_error", f"{method} -> HTTP {res.status}")
        if method == "initialize":
            self._session_id = res.headers.get("mcp-session-id")
        body = _decode(res)
        if "error" in body:
            message = str((body["error"] or {}).get("message", ""))[:300]
            if "scope" in message.lower():
                raise ScopeMissing(message)
            raise McpError("mcp_rpc_error", f"{method}: {message}")
        return body.get("result")

    async def call_tool(self, name: str, arguments: dict) -> str:
        """The tool's text content. ToolFailed when the tool reports an error."""
        if name not in self._allowed:
            raise McpError("mcp_tool_not_allowed", f"tool {name} is not allowed")
        result = await self._rpc("tools/call", {"name": name, "arguments": arguments}) or {}
        text = "".join(c.get("text", "") for c in result.get("content", [])
                       if isinstance(c, dict) and c.get("type") == "text")
        if result.get("isError"):
            raise ToolFailed(name, text[:300])
        return text
