"""What each kind of MCP server can be imported from.

MCP has no standard "fetch this document" tool, so importing needs to know a server's tools.
An adapter names the read tools it calls and the OAuth scope each one needs. The admin turns
tools on; the scopes the user is asked for are derived from those tools, never typed in.

**Why derive the scopes.** On the Atlassian Rovo MCP server a tool whose scope is missing is
not refused, it is hidden from `tools/list` -- a consent that dropped `read:confluence` made the
page-body tool disappear (spike, 2026-12-16). An admin hand-editing scopes would hit that with no
error to read.

**Why an allowlist even for a read-only token.** The same server lists `executeWrite` and
`executeDestructive` to a token that holds only read scopes. The backend never calls a tool
that is not both in the adapter and turned on by the admin (mcp/client.py checks again).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AdapterTool:
    name: str
    #: OAuth scopes the tool needs on top of the adapter's base scopes.
    scopes: tuple[str, ...]
    #: Which import capability the tool belongs to ("confluence", "jira"): the screen shows
    #: one search per capability whose required tools are all turned on.
    capability: str
    #: An optional tool adds to an import (Jira comments) but is not needed for it: turning it
    #: off keeps the capability.
    optional: bool = False


@dataclass(frozen=True)
class Adapter:
    kind: str
    label: str
    default_url: str
    base_scopes: tuple[str, ...]
    tools: tuple[AdapterTool, ...] = field(default_factory=tuple)
    #: Extra authorize-request parameters the server's authorization server expects.
    authorize_params: dict[str, str] = field(default_factory=dict)
    #: Read tools every import needs whatever the admin turned on (listing the user's sites).
    #: Their scopes are in `base_scopes`.
    base_tools: tuple[str, ...] = ()

    def allowed_tools(self, tool_names: list[str]) -> set[str]:
        """The only tools the backend will call on a server with these tools turned on."""
        return set(self.base_tools) | {t.name for t in self.tools if t.name in set(tool_names)}

    def tool(self, name: str) -> AdapterTool | None:
        return next((t for t in self.tools if t.name == name), None)

    def scopes_for(self, tool_names: list[str]) -> list[str]:
        """The scopes to request for these tools, base scopes first, without duplicates."""
        out = list(self.base_scopes)
        for name in tool_names:
            tool = self.tool(name)
            if tool is None:
                continue
            for scope in tool.scopes:
                if scope not in out:
                    out.append(scope)
        return out

    def capabilities(self, tool_names: list[str]) -> list[str]:
        """Capabilities whose every required tool is turned on, in adapter order."""
        on = set(tool_names)
        caps: list[str] = []
        for tool in self.tools:
            if tool.capability in caps:
                continue
            if all(t.name in on for t in self.tools
                   if t.capability == tool.capability and not t.optional):
                caps.append(tool.capability)
        return caps


ATLASSIAN = Adapter(
    kind="atlassian",
    label="Atlassian (Jira, Confluence)",
    default_url="https://mcp.atlassian.com/v2/mcp",
    # offline_access: a refresh token, so a user is not sent back to the consent screen every
    # 8 hours. read:me: whose token this is. read:account: getAccessibleAtlassianResources, the
    # sites the user consented to (a token may cover several).
    base_scopes=("offline_access", "read:me", "read:account"),
    base_tools=("getAccessibleAtlassianResources",),
    tools=(
        AdapterTool("searchConfluence", ("search:confluence:agent-interface",), "confluence"),
        AdapterTool("getConfluenceContent", ("read:confluence:agent-interface",), "confluence"),
        AdapterTool("searchJiraIssuesUsingJql", ("search:jira:agent-interface",), "jira"),
        AdapterTool("getJiraIssue", ("read:jira:agent-interface",), "jira"),
        AdapterTool("listJiraIssueComments", ("read:jira:agent-interface",), "jira", optional=True),
    ),
    # Atlassian's authorization server issues tokens for api.atlassian.com only when asked.
    authorize_params={"audience": "api.atlassian.com"},
)

ADAPTERS: dict[str, Adapter] = {ATLASSIAN.kind: ATLASSIAN}


def adapter_for(kind: str) -> Adapter | None:
    return ADAPTERS.get(kind)
