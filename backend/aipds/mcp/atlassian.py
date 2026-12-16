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
from dataclasses import dataclass, field

from aipds.mcp.client import McpError, McpSession

SEARCH_LIMIT = 20
#: Child issues folded into an epic's snapshot (one search call, so the import stays well inside the
#: proxy's 60-second response limit).
MAX_CHILDREN = 50
#: Comments per issue. Older ones beyond this are left out, and the snapshot says so.
MAX_COMMENTS = 50
#: The Jira fields every issue snapshot reads; admin-chosen custom fields are added to these.
_BASE_FIELDS = ("summary", "description", "status", "priority", "labels", "updated")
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


async def fetch(session: McpSession, kind: str, site: Site, item_id: str,
                jira: "JiraOptions | None" = None) -> Snapshot:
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
        return await fetch_jira(session, site, item_id, jira or JiraOptions())
    raise McpError("mcp_kind_unknown", f"unknown document kind: {kind}")


# ---- Jira ----

@dataclass(frozen=True)
class JiraOptions:
    #: (field id, label) pairs the admin added (registry.JiraField).
    fields: tuple[tuple[str, str], ...] = ()
    #: The admin turned on listJiraIssueComments.
    comments: bool = False
    #: The user asked for the epic's child issues.
    children: bool = False


def field_text(value) -> str:
    """A Jira field value as text. Custom fields come in many shapes: plain strings and numbers,
    an option ({"value": ...}), a user or version ({"name"/"displayName": ...}), lists of those,
    or rich text in Atlassian Document Format ({"type": "doc", "content": [...]})."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float, str)):
        return str(value).strip()
    if isinstance(value, list):
        parts = [field_text(v) for v in value]
        return ", ".join(p for p in parts if p)
    if isinstance(value, dict):
        if value.get("type") == "doc" or isinstance(value.get("content"), list):
            return _adf_text(value).strip()
        for key in ("value", "name", "displayName", "key"):
            if isinstance(value.get(key), (str, int, float)):
                return str(value[key]).strip()
        return ""
    return ""


_ADF_BLOCKS = {"paragraph", "heading", "listItem", "blockquote", "codeBlock", "tableRow", "rule"}


def _adf_text(node) -> str:
    if isinstance(node, list):
        return "".join(_adf_text(n) for n in node)
    if not isinstance(node, dict):
        return ""
    if node.get("type") == "text":
        return str(node.get("text", ""))
    if node.get("type") == "hardBreak":
        return "\n"
    inner = _adf_text(node.get("content") or [])
    if node.get("type") == "listItem":
        inner = "- " + inner.strip()
    return inner + ("\n" if node.get("type") in _ADF_BLOCKS else "")


def _field_lines(fields: dict, opts: JiraOptions) -> list[str]:
    """The admin's custom fields that have a value, as markdown. Multi-line values become a block
    under their label so a list or paragraph in them keeps its shape."""
    out = []
    for fid, label in opts.fields:
        text = field_text(fields.get(fid))
        if not text:
            continue
        if "\n" in text:
            out.append(f"**{label}**\n\n{text}\n")
        else:
            out.append(f"- **{label}**: {text}")
    return out


def _name(value) -> str:
    return str(value.get("name", "")) if isinstance(value, dict) else ""


def _comments_from(data: dict) -> list[dict]:
    for key in ("comments", "values", "items"):
        if isinstance(data.get(key), list):
            return [c for c in data[key] if isinstance(c, dict)]
    return []


async def _comments_section(session: McpSession, site: Site, key: str) -> str:
    """The issue's comments, oldest first, with their dates. Author names are left out like the
    issue's assignee and reporter: the snapshot carries what was said, not who said it.

    Only the required arguments are sent: the tool's full schema is not published, and a
    rejected optional argument would cost the whole import. A failure leaves a line saying the
    comments could not be read rather than failing the issue."""
    try:
        data = _data(await session.call_tool("listJiraIssueComments", {
            "cloudId": site.cloud_id, "issueIdOrKey": key}))
    except McpError as exc:
        if exc.code in ("mcp_scope_missing", "mcp_unauthorized"):
            raise
        return "## Comments\n\n_(The comments could not be read.)_\n"
    comments = _comments_from(data)
    if not comments:
        return ""
    lines = ["## Comments", ""]
    for c in comments[:MAX_COMMENTS]:
        when = str(c.get("created") or c.get("updated") or "")[:10]
        body = field_text(c.get("body")) if not isinstance(c.get("body"), str) else c["body"].strip()
        if body:
            lines += [f"### {when or 'Comment'}", "", body, ""]
    if len(comments) > MAX_COMMENTS:
        lines.append(f"_({len(comments) - MAX_COMMENTS} more comments not included.)_")
    return "\n".join(lines).rstrip() + "\n" if len(lines) > 2 else ""


async def _children_section(session: McpSession, site: Site, key: str, opts: JiraOptions) -> str:
    """The epic's child issues from one search, each with its status, description and custom
    fields. `parent = KEY` covers epics in both company-managed and team-managed projects."""
    data = _data(await session.call_tool("searchJiraIssuesUsingJql", {
        "cloudId": site.cloud_id, "jql": f"parent = {key} order by created asc",
        "maxResults": MAX_CHILDREN, "responseContentFormat": "markdown",
        "fields": [*_BASE_FIELDS, *(fid for fid, _ in opts.fields)]}))
    issues = [i for i in data.get("issues", []) if isinstance(i, dict) and i.get("key")]
    if not issues:
        return ""
    lines = ["## Child issues", ""]
    for issue in issues:
        fields = issue.get("fields") or {}
        status = _name(fields.get("status"))
        lines.append(f"### {issue['key']} {fields.get('summary', '')}".rstrip()
                     + (f" ({status})" if status else ""))
        lines.append("")
        description = field_text(fields.get("description")) if not isinstance(
            fields.get("description"), str) else fields["description"].strip()
        if description:
            lines += [description, ""]
        extra = _field_lines(fields, opts)
        if extra:
            lines += [*extra, ""]
    if data.get("isLast") is False or len(issues) >= MAX_CHILDREN:
        lines.append(f"_(Only the first {len(issues)} child issues are included.)_")
    return "\n".join(lines).rstrip() + "\n"


async def fetch_jira(session: McpSession, site: Site, key: str, opts: JiraOptions) -> Snapshot:
    if not _ISSUE_KEY.match(key):
        raise McpError("mcp_item_invalid", "not a Jira issue key")
    args: dict = {"cloudId": site.cloud_id, "issueIdOrKey": key, "responseContentFormat": "markdown"}
    if opts.fields:
        # Named fields replace the default set, so the base fields are listed too.
        args.update(fields=[*_BASE_FIELDS, *(fid for fid, _ in opts.fields)], fieldsByKeys=True)
    data = _data(await session.call_tool("getJiraIssue", args))
    fields = data.get("fields") or {}
    summary = str(fields.get("summary", ""))
    labels = ", ".join(str(x) for x in fields.get("labels") or [])
    url = f"{site.url}/browse/{key}"
    title = f"{key} {summary}".strip()
    head = _front_matter([("source", "Jira"), ("title", title), ("url", url),
                          ("status", _name(fields.get("status"))),
                          ("priority", _name(fields.get("priority"))),
                          ("labels", labels), ("updated", str(fields.get("updated", "")))])
    description = fields.get("description")
    description = description.strip() if isinstance(description, str) else field_text(description)
    parts = [head, "", f"# {title}", ""]
    if description:
        parts += [description, ""]
    extra = _field_lines(fields, opts)
    if extra:
        parts += ["## Fields", "", *extra, ""]
    if opts.comments:
        section = await _comments_section(session, site, key)
        if section:
            parts.append(section)
    if opts.children:
        section = await _children_section(session, site, key, opts)
        if section:
            parts.append(section)
    return Snapshot(filename=_filename(title, key.lower()),
                    markdown="\n".join(parts).rstrip() + "\n", source_url=url)
