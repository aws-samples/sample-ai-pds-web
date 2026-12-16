"""Connecting a user to an MCP server: OAuth 2.1 with dynamic client registration and PKCE.

The flow the MCP authorization spec describes, verified end to end against the Atlassian Rovo
MCP server on 2026-12-16:

1. Discovery. The server answers an unauthenticated request with 401 and a `resource_metadata`
   URL (RFC 9728); that document names the authorization server, whose metadata (RFC 8414)
   gives the authorize, token and registration endpoints.
2. Registration (RFC 7591), once per server per deployment: a public client whose only
   redirect URI is this app's `/mcp/callback` page. The client id is kept on the server record.
3. Authorization: the user's browser goes to the authorize URL with a PKCE challenge and comes
   back to `/mcp/callback?code&state`; that page posts both to the backend with the user's
   own session, and the backend exchanges the code.

**Every URL a metadata document hands us is checked like an admin-entered one** (urlcheck),
and redirects are never followed: a server is not allowed to point the backend at an internal
address by way of its metadata.

Pending authorizations live in memory for ten minutes. A restart in between costs the user one
more click, which is cheaper than another table.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import logging
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit

import httpx

from aipds.mcp.adapters import adapter_for
from aipds.mcp.registry import McpRegistry, McpServer, OAuthClient
from aipds.mcp.tokens import TokenRecord, TokenStore
from aipds.mcp.urlcheck import Resolver, UrlRejected, check_url

_log = logging.getLogger(__name__)

PENDING_TTL_SECONDS = 600
#: Refresh this long before the access token expires, so a fetch does not start on a token that
#: dies mid-request.
REFRESH_MARGIN_SECONDS = 120
_TIMEOUT = httpx.Timeout(20.0, connect=10.0)
_MAX_METADATA_BYTES = 256 * 1024


class OAuthError(Exception):
    """`code` is stable for the screen; the message is for the log."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class NotConnected(OAuthError):
    def __init__(self, message: str = "not connected") -> None:
        super().__init__("mcp_not_connected", message)


@dataclass(frozen=True)
class AuthServer:
    issuer: str
    authorization_endpoint: str
    token_endpoint: str
    registration_endpoint: str | None


@dataclass
class _Pending:
    server_id: str
    user: str
    verifier: str
    client_id: str
    token_endpoint: str
    redirect_uri: str
    created: float


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


HttpFactory = Callable[[], httpx.AsyncClient]


def default_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=False)


class OAuthManager:
    def __init__(self, registry: McpRegistry, tokens: TokenStore, *, app_origin: str,
                 http: HttpFactory = default_http, resolver: Resolver | None = None,
                 clock: Callable[[], float] = time.time) -> None:
        self._registry = registry
        self._tokens = tokens
        self._origin = app_origin.rstrip("/")
        self._http = http
        self._resolver = resolver
        self._clock = clock
        self._pending: dict[str, _Pending] = {}
        self._register_locks: dict[str, asyncio.Lock] = {}

    @property
    def redirect_uri(self) -> str:
        return f"{self._origin}/mcp/callback"

    # ---- discovery ----

    def _checked(self, url: str) -> str:
        try:
            return check_url(url, resolver=self._resolver)
        except UrlRejected as exc:
            raise OAuthError("mcp_discovery_failed", f"refused metadata URL {url}: {exc}") from exc

    async def _get_json(self, client: httpx.AsyncClient, url: str) -> dict | None:
        res = await client.get(self._checked(url), headers={"accept": "application/json"})
        if res.status_code != 200 or len(res.content) > _MAX_METADATA_BYTES:
            return None
        try:
            body = res.json()
        except ValueError:
            return None
        return body if isinstance(body, dict) else None

    async def _resource_metadata_url(self, client: httpx.AsyncClient, server_url: str) -> str:
        res = await client.post(self._checked(server_url), json={
            "jsonrpc": "2.0", "id": 0, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "aipds", "version": "1"}}},
            headers={"accept": "application/json, text/event-stream"})
        header = res.headers.get("www-authenticate", "")
        marker = 'resource_metadata="'
        if marker in header:
            return header.split(marker, 1)[1].split('"', 1)[0]
        # RFC 9728 default location: the well-known path with the resource path appended.
        parts = urlsplit(server_url)
        return f"https://{parts.netloc}/.well-known/oauth-protected-resource{parts.path.rstrip('/')}"

    async def discover(self, server_url: str) -> AuthServer:
        async with self._http() as client:
            meta = await self._get_json(client, await self._resource_metadata_url(client, server_url))
            issuers = (meta or {}).get("authorization_servers") or []
            if not issuers or not isinstance(issuers[0], str):
                raise OAuthError("mcp_discovery_failed", f"no authorization server for {server_url}")
            issuer = issuers[0].rstrip("/")
            parts = urlsplit(issuer)
            candidates = [f"{issuer}/.well-known/oauth-authorization-server",
                          f"https://{parts.netloc}/.well-known/oauth-authorization-server{parts.path}",
                          f"{issuer}/.well-known/openid-configuration"]
            for url in candidates:
                as_meta = await self._get_json(client, url)
                if as_meta and as_meta.get("authorization_endpoint") and as_meta.get("token_endpoint"):
                    return AuthServer(
                        issuer=issuer,
                        authorization_endpoint=self._checked(as_meta["authorization_endpoint"]),
                        token_endpoint=self._checked(as_meta["token_endpoint"]),
                        registration_endpoint=(self._checked(as_meta["registration_endpoint"])
                                               if as_meta.get("registration_endpoint") else None))
        raise OAuthError("mcp_discovery_failed", f"no authorization server metadata for {issuer}")

    # ---- registration ----

    async def _client_for(self, server: McpServer, auth: AuthServer) -> str:
        if server.client is not None and server.client.redirect_uri == self.redirect_uri:
            return server.client.client_id
        lock = self._register_locks.setdefault(server.id, asyncio.Lock())
        async with lock:
            fresh = await self._registry.get(server.id)
            if fresh and fresh.client and fresh.client.redirect_uri == self.redirect_uri:
                return fresh.client.client_id
            if not auth.registration_endpoint:
                raise OAuthError("mcp_registration_unsupported",
                                 f"{server.url} offers no dynamic client registration")
            async with self._http() as client:
                res = await client.post(auth.registration_endpoint, json={
                    "client_name": "AI-PDS document import",
                    "redirect_uris": [self.redirect_uri],
                    "grant_types": ["authorization_code", "refresh_token"],
                    "response_types": ["code"],
                    "token_endpoint_auth_method": "none"})  # nosec B105 - the OAuth auth-method name for a public client
            if res.status_code not in (200, 201):
                raise OAuthError("mcp_registration_failed",
                                 f"registration at {auth.registration_endpoint} -> {res.status_code}")
            client_id = res.json().get("client_id")
            if not isinstance(client_id, str) or not client_id:
                raise OAuthError("mcp_registration_failed", "registration returned no client_id")
            await self._registry.set_client(server.id, OAuthClient(
                client_id=client_id, redirect_uri=self.redirect_uri, registered_at=_now_iso()))
            _log.info("registered an OAuth client for MCP server %s", server.id)
            return client_id

    # ---- authorization ----

    def _prune(self) -> None:
        cutoff = self._clock() - PENDING_TTL_SECONDS
        for state in [s for s, p in self._pending.items() if p.created < cutoff]:
            del self._pending[state]

    async def start(self, server: McpServer, user: str) -> str:
        """The URL to send the user's browser to."""
        auth = await self.discover(server.url)
        client_id = await self._client_for(server, auth)
        verifier = secrets.token_urlsafe(48)
        state = secrets.token_urlsafe(24)
        self._prune()
        self._pending[state] = _Pending(server_id=server.id, user=user, verifier=verifier,
                                        client_id=client_id, token_endpoint=auth.token_endpoint,
                                        redirect_uri=self.redirect_uri, created=self._clock())
        adapter = adapter_for(server.kind)
        params: dict[str, str] = {
            "response_type": "code", "client_id": client_id, "redirect_uri": self.redirect_uri,
            "scope": " ".join(server.scopes()), "state": state,
            "code_challenge": _b64url(hashlib.sha256(verifier.encode()).digest()),
            "code_challenge_method": "S256", "resource": server.url, "prompt": "consent",
            **(adapter.authorize_params if adapter else {})}
        return f"{auth.authorization_endpoint}?{urlencode(params)}"

    async def finish(self, state: str, code: str, user: str) -> str:
        """Exchange the code; returns the server id. The state is single-use and only the user
        who started the flow can finish it."""
        self._prune()
        pending = self._pending.pop(state, None)
        if pending is None or pending.user != user:
            raise OAuthError("mcp_state_invalid", "unknown or expired authorization state")
        token = await self._token_request(pending.token_endpoint, {
            "grant_type": "authorization_code", "client_id": pending.client_id, "code": code,
            "redirect_uri": pending.redirect_uri, "code_verifier": pending.verifier})
        await self._tokens.put(pending.server_id, user, self._record(
            token, client_id=pending.client_id, token_endpoint=pending.token_endpoint))
        return pending.server_id

    async def _token_request(self, endpoint: str, form: dict[str, str]) -> dict[str, Any]:
        async with self._http() as client:
            res = await client.post(self._checked(endpoint), data=form,
                                    headers={"accept": "application/json"})
        if res.status_code != 200:
            # The body may echo the request; only the status reaches the log.
            raise OAuthError("mcp_token_failed", f"token endpoint -> {res.status_code}")
        body = res.json()
        if not isinstance(body, dict) or not body.get("access_token"):
            raise OAuthError("mcp_token_failed", "token endpoint returned no access_token")
        return body

    def _record(self, token: dict, *, client_id: str, token_endpoint: str,
                previous: TokenRecord | None = None) -> TokenRecord:
        expires_in = token.get("expires_in")
        lifetime = float(expires_in) if isinstance(expires_in, (int, float)) else 3600.0
        return TokenRecord(
            access_token=token["access_token"],
            # Servers that rotate refresh tokens send a new one; others keep the old one valid.
            refresh_token=token.get("refresh_token") or (previous.refresh_token if previous else None),
            expires_at=self._clock() + lifetime,
            scope=token.get("scope") or (previous.scope if previous else ""),
            connected_at=previous.connected_at if previous else _now_iso(),
            client_id=client_id, token_endpoint=token_endpoint)

    # ---- use ----

    async def access_token(self, server: McpServer, user: str) -> str:
        """A live access token, refreshed when it is about to expire. NotConnected when the
        user has none or the refresh is refused (they connect again)."""
        record = await self._tokens.get(server.id, user)
        if record is None:
            raise NotConnected()
        if record.expires_at - REFRESH_MARGIN_SECONDS > self._clock():
            return record.access_token
        return (await self.refresh(server, user, record)).access_token

    async def refresh(self, server: McpServer, user: str, record: TokenRecord) -> TokenRecord:
        if not record.refresh_token or not record.client_id or not record.token_endpoint:
            await self._tokens.delete(server.id, user)
            raise NotConnected("token expired and cannot be refreshed")
        try:
            token = await self._token_request(record.token_endpoint, {
                "grant_type": "refresh_token", "client_id": record.client_id,
                "refresh_token": record.refresh_token})
        except OAuthError as exc:
            _log.info("refresh refused for MCP server %s: %s", server.id, exc)
            await self._tokens.delete(server.id, user)
            raise NotConnected("refresh refused") from exc
        fresh = self._record(token, client_id=record.client_id,
                             token_endpoint=record.token_endpoint, previous=record)
        await self._tokens.put(server.id, user, fresh)
        return fresh
