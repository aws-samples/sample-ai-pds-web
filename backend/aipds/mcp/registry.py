"""The MCP servers an admin has registered (bucket-root `mcp/servers.json`).

One small JSON document, like the design profile: a deployment registers a handful of servers
and admins edit them rarely, so read-modify-write of one object is enough. Two admins saving in
the same second can lose one edit; the screen reloads after every save, so it shows.

A server record holds no secret. The OAuth client the backend registered for it (dynamic client
registration hands out a public client) is kept on the record because it is per deployment, not
per user; users' tokens live elsewhere (mcp/tokens.py).
"""
from __future__ import annotations

import json
import logging
import re
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from aipds.mcp.adapters import adapter_for
from aipds.mcp.urlcheck import Resolver, UrlRejected, check_url

_log = logging.getLogger(__name__)

SERVERS_KEY = "mcp/servers.json"
MAX_NAME = 60
MAX_SERVERS = 20
#: Jira custom fields an admin may add to imports (acceptance criteria, story points, ...).
MAX_JIRA_FIELDS = 10
_JIRA_FIELD_ID = re.compile(r"^customfield_\d{1,10}$")


class RegistryError(Exception):
    """`code` maps to an HTTP status in the route; the message is shown to the admin."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass
class OAuthClient:
    client_id: str
    redirect_uri: str
    registered_at: str


@dataclass
class JiraField:
    """A Jira custom field to include in imported issues, under the label the admin chose.

    Field ids are per Jira site (customfield_10010 is "Acceptance criteria" in one and something
    else in another), so the admin names the ones their teams use."""
    id: str
    label: str


@dataclass
class McpServer:
    id: str
    name: str
    kind: str
    url: str
    tools: list[str]
    enabled: bool
    created_at: str
    created_by: str
    updated_at: str
    client: OAuthClient | None = None
    jira_fields: list[JiraField] = field(default_factory=list)

    def scopes(self) -> list[str]:
        adapter = adapter_for(self.kind)
        return adapter.scopes_for(self.tools) if adapter else []

    def capabilities(self) -> list[str]:
        adapter = adapter_for(self.kind)
        return adapter.capabilities(self.tools) if adapter else []


@dataclass
class ServerInput:
    name: str
    kind: str
    url: str
    tools: list[str] = field(default_factory=list)
    jira_fields: list[JiraField] = field(default_factory=list)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _from_dict(d: dict) -> McpServer:
    client = d.get("client")
    return McpServer(
        id=d["id"], name=d["name"], kind=d["kind"], url=d["url"],
        tools=list(d.get("tools") or []), enabled=bool(d.get("enabled")),
        created_at=d.get("created_at", ""), created_by=d.get("created_by", ""),
        updated_at=d.get("updated_at", ""),
        client=OAuthClient(**client) if client else None,
        jira_fields=[JiraField(**f) for f in d.get("jira_fields") or []])


class McpRegistry:
    """`s3` is None without a bucket: reads return nothing and writes raise `readonly`."""

    def __init__(self, s3, *, resolver: Resolver | None = None) -> None:
        self._s3 = s3
        self._resolver = resolver

    async def list(self) -> list[McpServer]:
        if self._s3 is None:
            return []
        try:
            body = await self._s3.get(SERVERS_KEY)
        except FileNotFoundError:
            return []
        try:
            return [_from_dict(d) for d in json.loads(body).get("servers", [])]
        except Exception:
            # A corrupt registry must not take the admin page down; the next save rewrites it.
            _log.exception("corrupt MCP registry at %s; treating as empty", SERVERS_KEY)
            return []

    async def get(self, server_id: str) -> McpServer | None:
        return next((s for s in await self.list() if s.id == server_id), None)

    async def _save(self, servers: list[McpServer]) -> None:
        if self._s3 is None:
            raise RegistryError("readonly", "MCP servers are read-only without AIPDS_S3_BUCKET")
        await self._s3.put(SERVERS_KEY, json.dumps(
            {"servers": [asdict(s) for s in servers]}, ensure_ascii=False))

    def _validated(self, data: ServerInput) -> ServerInput:
        name = (data.name or "").strip()
        if not name or len(name) > MAX_NAME:
            raise RegistryError("invalid", f"the name must be 1-{MAX_NAME} characters")
        adapter = adapter_for(data.kind)
        if adapter is None:
            raise RegistryError("invalid", f"unknown server kind: {data.kind}")
        try:
            url = check_url(data.url, resolver=self._resolver)
        except UrlRejected as exc:
            raise RegistryError("invalid", str(exc)) from exc
        unknown = [t for t in data.tools if adapter.tool(t) is None]
        if unknown:
            raise RegistryError("invalid", f"not a read tool of this server kind: {', '.join(unknown)}")
        # Adapter order, no duplicates: the stored list reads the same however it was posted.
        tools = [t.name for t in adapter.tools if t.name in set(data.tools)]
        if not tools:
            raise RegistryError("invalid", "turn on at least one tool")
        fields: list[JiraField] = []
        for f in data.jira_fields:
            fid, label = (f.id or "").strip(), (f.label or "").strip()
            if not _JIRA_FIELD_ID.match(fid):
                raise RegistryError("invalid", f"a Jira field id looks like customfield_10010 (got {fid!r})")
            if not label or len(label) > MAX_NAME:
                raise RegistryError("invalid", f"the label of {fid} must be 1-{MAX_NAME} characters")
            if any(x.id == fid for x in fields):
                raise RegistryError("invalid", f"{fid} is listed twice")
            fields.append(JiraField(id=fid, label=label))
        if len(fields) > MAX_JIRA_FIELDS:
            raise RegistryError("invalid", f"at most {MAX_JIRA_FIELDS} Jira fields can be added")
        return ServerInput(name=name, kind=data.kind, url=url, tools=tools, jira_fields=fields)

    async def create(self, data: ServerInput, *, by: str) -> McpServer:
        clean = self._validated(data)
        servers = await self.list()
        if len(servers) >= MAX_SERVERS:
            raise RegistryError("invalid", f"at most {MAX_SERVERS} servers can be registered")
        now = _now()
        # New servers start off: an admin turns one on after checking it, not by saving it.
        server = McpServer(id=uuid.uuid4().hex[:12], name=clean.name, kind=clean.kind,
                           url=clean.url, tools=clean.tools, enabled=False,
                           created_at=now, created_by=by, updated_at=now,
                           jira_fields=clean.jira_fields)
        await self._save([*servers, server])
        return server

    async def update(self, server_id: str, data: ServerInput) -> McpServer:
        clean = self._validated(data)
        servers = await self.list()
        server = next((s for s in servers if s.id == server_id), None)
        if server is None:
            raise RegistryError("missing", "no such MCP server")
        if clean.kind != server.kind:
            raise RegistryError("invalid", "the server kind cannot be changed; register a new server")
        if clean.url != server.url:
            # The OAuth client was registered with the old server, so the next connection
            # registers again. Users' tokens for the old URL are dropped by the route
            # (mcp_admin.update_server), and a token is never sent to a URL it was not granted
            # for anyway (oauth.usable_record).
            server.client = None
        server.name, server.url, server.tools = clean.name, clean.url, clean.tools
        server.jira_fields = clean.jira_fields
        server.updated_at = _now()
        await self._save(servers)
        return server

    async def set_enabled(self, server_id: str, enabled: bool) -> McpServer:
        servers = await self.list()
        server = next((s for s in servers if s.id == server_id), None)
        if server is None:
            raise RegistryError("missing", "no such MCP server")
        server.enabled = enabled
        server.updated_at = _now()
        await self._save(servers)
        return server

    async def set_client(self, server_id: str, client: OAuthClient | None) -> None:
        servers = await self.list()
        server = next((s for s in servers if s.id == server_id), None)
        if server is None:
            raise RegistryError("missing", "no such MCP server")
        server.client = client
        await self._save(servers)

    async def delete(self, server_id: str) -> McpServer:
        servers = await self.list()
        server = next((s for s in servers if s.id == server_id), None)
        if server is None:
            raise RegistryError("missing", "no such MCP server")
        await self._save([s for s in servers if s.id != server_id])
        return server
