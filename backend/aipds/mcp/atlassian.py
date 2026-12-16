"""Search and fetch on the Atlassian Rovo MCP server, shaped for document snapshots.

Response shapes were read off the live server (2026-12-16):
- `getAccessibleAtlassianResources` -> data.resources[{cloudId, url, products}]
- `searchConfluence` -> data.results[{id, type, title, url, spaceKey, spaceName, excerpt, lastModified}]
- `getConfluenceContent(detail=full)` -> data{title, body{value}, metadata{version{number, createdAt}}}.
  Without `detail=full` only a summary comes back.
- `searchJiraIssuesUsingJql` -> data.issues[{key, fields}]. A JQL query with no restriction at
  all is refused ("unbounded"), so an empty search is limited to recently updated issues.
- `getJiraIssue(responseContentFormat=markdown)` -> data{key, fields{summary, description, status,
  priority, updated, labels}}

Neither fetch returns the page's web address, so the source URL is built from the site URL.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

from aipds.mcp.client import McpError, McpSession

SEARCH_LIMIT = 20
MAX_QUERY = 200
_ISSUE_KEY = re.compile(r"^[A-Z][A-Z0-9_]+-\d+$")
_PAGE_URL = re.compile(r"/pages/(\d+)")
_BROWSE_URL = re.compile(r"/browse/([A-Z][A-Z0-9_]+-\d+)")


@dataclass(frozen=True)
class Site:
    cloud_id: str
    url: str


@dataclass(frozen=True)
class Item:
    kind: str  # "confluence" | "jira"
    id: str
    title: str
    detail: str  # space name or issue status, for the result list
    updated: str


@dataclass(frozen=True)
class Snapshot:
    filename: str
    markdown: str
    source_url: str


def _data(text: str) -> dict:
    try:
        body = json.loads(text)
    except ValueError as exc:
        raise McpError("mcp_protocol", "the tool reply is not JSON") from exc
    data = body.get("data", body) if isinstance(body, dict) else None
    if not isinstance(data, dict):
        raise McpError("mcp_protocol", "unexpected tool reply")
    return data


def _quote(value: str) -> str:
    """A CQL/JQL string literal. Both languages escape `"` and `\\` with a backslash."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


async def sites(session: McpSession) -> list[Site]:
    data = _data(await session.call_tool("getAccessibleAtlassianResources", {}))
    out = []
    for r in data.get("resources", []):
        if isinstance(r, dict) and r.get("cloudId") and str(r.get("url", "")).startswith("https://"):
            out.append(Site(cloud_id=r["cloudId"], url=r["url"].rstrip("/")))
    return out


async def search(session: McpSession, kind: str, site: Site, query: str) -> list[Item]:
    query = (query or "").strip()[:MAX_QUERY]
    if kind == "confluence":
        page = _PAGE_URL.search(query)
        if page:
            cql = f"id = {page.group(1)}"
        elif query:
            cql = f"type = page AND text ~ {_quote(query)} order by lastmodified desc"
        else:
            cql = "type = page order by lastmodified desc"
        data = _data(await session.call_tool("searchConfluence", {
            "cloudId": site.cloud_id, "cql": cql, "limit": SEARCH_LIMIT}))
        return [Item(kind="confluence", id=str(r.get("id")), title=str(r.get("title", "")),
                     detail=str(r.get("spaceName") or r.get("spaceKey") or ""),
                     updated=str(r.get("lastModified", "")))
                for r in data.get("results", []) if isinstance(r, dict) and r.get("id")]
    if kind == "jira":
        browse = _BROWSE_URL.search(query)
        key = browse.group(1) if browse else query.upper() if _ISSUE_KEY.match(query.upper()) else None
        if key:
            jql = f"key = {key}"
        elif query:
            jql = f"text ~ {_quote(query)} order by updated desc"
        else:
            jql = "updated >= -90d order by updated desc"
        data = _data(await session.call_tool("searchJiraIssuesUsingJql", {
            "cloudId": site.cloud_id, "jql": jql, "maxResults": SEARCH_LIMIT,
            "fields": ["summary", "status", "updated"]}))
        out = []
        for issue in data.get("issues", []):
            if not isinstance(issue, dict) or not issue.get("key"):
                continue
            fields = issue.get("fields") or {}
            status = fields.get("status")
            out.append(Item(kind="jira", id=str(issue["key"]),
                            title=f"{issue['key']} {fields.get('summary', '')}".strip(),
                            detail=str(status.get("name", "")) if isinstance(status, dict) else "",
                            updated=str(fields.get("updated", ""))))
        return out
    raise McpError("mcp_kind_unknown", f"unknown document kind: {kind}")


def _front_matter(pairs: list[tuple[str, str]]) -> str:
    lines = ["---"]
    for key, value in pairs:
        if value:
            lines.append(f"{key}: {json.dumps(value, ensure_ascii=False)}")
    lines.append("---")
    return "\n".join(lines)


def _filename(title: str, fallback: str) -> str:
    """A file name the upload path accepts: no path separators or control characters."""
    name = re.sub(r"[\\/:*?\"<>|\x00-\x1f]+", " ", title).strip()[:80].strip(" .")
    return f"{name or fallback}.md"


async def fetch(session: McpSession, kind: str, site: Site, item_id: str) -> Snapshot:
    if kind == "confluence":
        if not item_id.isdigit():
            raise McpError("mcp_item_invalid", "a Confluence page id is a number")
        data = _data(await session.call_tool("getConfluenceContent", {
            "cloudId": site.cloud_id, "contentId": item_id, "detail": "full",
            "content_format": "markdown"}))
        title = str(data.get("title", "")) or f"Confluence {item_id}"
        body = (data.get("body") or {}).get("value") or ""
        version = ((data.get("metadata") or {}).get("version") or {})
        url = f"{site.url}/wiki/pages/viewpage.action?pageId={item_id}"
        head = _front_matter([("source", "Confluence"), ("title", title), ("url", url),
                              ("version", str(version.get("number", ""))),
                              ("version_created_at", str(version.get("createdAt", "")))])
        return Snapshot(filename=_filename(title, f"confluence-{item_id}"),
                        markdown=f"{head}\n\n# {title}\n\n{body}\n", source_url=url)
    if kind == "jira":
        if not _ISSUE_KEY.match(item_id):
            raise McpError("mcp_item_invalid", "not a Jira issue key")
        data = _data(await session.call_tool("getJiraIssue", {
            "cloudId": site.cloud_id, "issueIdOrKey": item_id, "responseContentFormat": "markdown"}))
        fields = data.get("fields") or {}
        summary = str(fields.get("summary", ""))
        status = (fields.get("status") or {}).get("name", "") if isinstance(fields.get("status"), dict) else ""
        priority = (fields.get("priority") or {}).get("name", "") if isinstance(fields.get("priority"), dict) else ""
        labels = ", ".join(str(x) for x in fields.get("labels") or [])
        url = f"{site.url}/browse/{item_id}"
        title = f"{item_id} {summary}".strip()
        head = _front_matter([("source", "Jira"), ("title", title), ("url", url),
                              ("status", str(status)), ("priority", str(priority)),
                              ("labels", labels), ("updated", str(fields.get("updated", "")))])
        description = fields.get("description") or ""
        return Snapshot(filename=_filename(title, item_id.lower()),
                        markdown=f"{head}\n\n# {title}\n\n{description}\n", source_url=url)
    raise McpError("mcp_kind_unknown", f"unknown document kind: {kind}")
