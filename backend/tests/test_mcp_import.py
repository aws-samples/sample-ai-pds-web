# backend/tests/test_mcp_import.py — MCP client, search and import against a fake Rovo-like server.
from __future__ import annotations

import asyncio
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import aipds.app as app_module
from aipds.auth.deps import require_user
from aipds.auth.models import Principal
from aipds.mcp.adapters import ATLASSIAN
from aipds.mcp.client import McpError, McpSession
from aipds.mcp.oauth import OAuthManager
from aipds.mcp.registry import McpRegistry, ServerInput
from aipds.mcp.tokens import TokenRecord, TokenStore
from aipds.workspace import Workspace
from fakes.fake_runner import FakeRunner
from tests.fakes.in_memory_s3 import FakeS3Store
from tests.test_mcp_registry import FakeCipher

MCP_URL = "https://mcp.example.com/v2/mcp"
SITE = {"cloudId": "site-1", "url": "https://acme.example.net", "products": ["jira"]}
PUBLIC = lambda h, p: ["8.8.8.8"]  # noqa: E731
USER = "pm@example.com"
ALL_TOOLS = [t.name for t in ATLASSIAN.tools]


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


class FakeMcp:
    """A Rovo-like MCP server: JSON-RPC over POST, replies as SSE, tokens checked."""

    def __init__(self) -> None:
        self.valid_tokens = {"access-live"}
        self.calls: list[tuple[str, dict]] = []
        self.scope_missing: set[str] = set()
        self.pages = {"101": {"title": "Login flow", "body": "Users sign in with SSO.", "version": 3}}
        self.issues = {"ABC-1": {"summary": "Lock out after 5 tries", "description": "Lock for 15 minutes.",
                                 "status": "To Do", "updated": "2026-12-01T00:00:00Z",
                                 "customfield_10010": {"type": "doc", "content": [
                                     {"type": "paragraph", "content": [{"type": "text", "text": "Given 5 failures"}]},
                                     {"type": "paragraph", "content": [{"type": "text", "text": "Then lock"}]}]},
                                 "customfield_10016": 3}}
        self.children = {"ABC-1": [{"key": "ABC-2", "fields": {
            "summary": "Show the lock message", "status": {"name": "Done"},
            "description": "Tell the user when they can retry.", "customfield_10016": 1}}]}
        self.comments = {"ABC-1": [{"created": "2026-12-02T09:00:00Z", "author": {"displayName": "Someone"},
                                    "body": "Security asked for 15 minutes."}]}
        self.comments_fail = False

    def _reply(self, rid, result):
        body = json.dumps({"jsonrpc": "2.0", "id": rid, "result": result})
        return httpx.Response(200, headers={"content-type": "text/event-stream", "mcp-session-id": "s1"},
                              text=f"event: message\ndata: {body}\n\n")

    def _tool(self, rid, payload, error=False):
        return self._reply(rid, {"content": [{"type": "text", "text": json.dumps(payload)}], "isError": error})

    def handler(self, request: httpx.Request) -> httpx.Response:
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if token not in self.valid_tokens:
            return httpx.Response(401, headers={"www-authenticate": 'Bearer error="invalid_token"'})
        msg = json.loads(request.content)
        if "id" not in msg:
            return httpx.Response(202)
        if msg["method"] == "initialize":
            return self._reply(msg["id"], {"serverInfo": {"name": "fake"}})
        name, args = msg["params"]["name"], msg["params"]["arguments"]
        self.calls.append((name, args))
        if name in self.scope_missing:
            return httpx.Response(403, headers={"www-authenticate": 'Bearer error="insufficient_scope"'})
        if name == "getAccessibleAtlassianResources":
            return self._tool(msg["id"], {"data": {"resources": [SITE]}})
        if name == "searchConfluence":
            return self._tool(msg["id"], {"data": {"results": [
                {"id": pid, "title": p["title"], "spaceName": "Team", "lastModified": "x"}
                for pid, p in self.pages.items()]}})
        if name == "getConfluenceContent":
            page = self.pages.get(args["contentId"])
            if page is None:
                return self._tool(msg["id"], {"error": True, "message": "not found"}, error=True)
            assert args["detail"] == "full"
            return self._tool(msg["id"], {"data": {"title": page["title"], "body": {"value": page["body"]},
                                                   "metadata": {"version": {"number": page["version"]}}}})
        if name == "listJiraIssueComments":
            if self.comments_fail:
                return self._tool(msg["id"], {"error": True, "message": "bad argument"}, error=True)
            return self._tool(msg["id"], {"data": {"comments": self.comments.get(args["issueIdOrKey"], [])}})
        if name == "searchJiraIssuesUsingJql" and args["jql"].startswith("parent = "):
            parent = args["jql"].split()[2]
            return self._tool(msg["id"], {"data": {"isLast": True, "issues": self.children.get(parent, [])}})
        if name == "searchJiraIssuesUsingJql":
            return self._tool(msg["id"], {"data": {"issues": [
                {"key": k, "fields": {"summary": i["summary"], "status": {"name": i["status"]}}}
                for k, i in self.issues.items()]}})
        if name == "getJiraIssue":
            i = self.issues[args["issueIdOrKey"]]
            fields = {"summary": i["summary"], "description": i["description"], "status": {"name": i["status"]},
                      "priority": {"name": "High"}, "labels": ["auth"], "updated": i["updated"]}
            for fid in args.get("fields") or []:
                if fid.startswith("customfield_") and fid in i:
                    fields[fid] = i[fid]
            return self._tool(msg["id"], {"data": {"key": args["issueIdOrKey"], "fields": fields}})
        raise AssertionError(f"unexpected tool {name}")


def _http(fake):
    return lambda: httpx.AsyncClient(transport=httpx.MockTransport(fake.handler))


# ---- client ----

def test_the_client_refuses_tools_outside_the_allowlist():
    fake = FakeMcp()

    async def go():
        async with McpSession(MCP_URL, "access-live", allowed_tools={"getJiraIssue"},
                              http=_http(fake), resolver=PUBLIC) as s:
            await s.call_tool("executeWrite", {})
    with pytest.raises(McpError) as exc:
        run(go())
    assert exc.value.code == "mcp_tool_not_allowed"
    assert fake.calls == []


def test_the_client_rechecks_the_url_before_connecting():
    async def go():
        async with McpSession(MCP_URL, "t", allowed_tools=set(), http=_http(FakeMcp()),
                              resolver=lambda h, p: ["127.0.0.1"]):
            pass
    with pytest.raises(McpError) as exc:
        run(go())
    assert exc.value.code == "mcp_url_rejected"


# ---- routes ----

@pytest.fixture()
def env(monkeypatch):
    s3 = FakeS3Store()
    reg = McpRegistry(s3, resolver=PUBLIC)
    tokens = TokenStore(s3, FakeCipher())
    fake = FakeMcp()

    def token_http():
        def handler(request):
            assert request.url.path == "/oauth/token"
            return httpx.Response(200, json={"access_token": "access-live", "refresh_token": "r2", "expires_in": 3600})  # nosec B105 - fake token for a test
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    mgr = OAuthManager(reg, tokens, app_origin="https://app.example.com", resolver=PUBLIC, http=token_http)
    server = run(reg.create(ServerInput(name="A", kind="atlassian", url=MCP_URL, tools=ALL_TOOLS), by="admin"))
    run(reg.set_enabled(server.id, True))
    run(tokens.put(server.id, USER, TokenRecord(
        access_token="access-live", refresh_token="r1", expires_at=time.time() + 3600, scope="",  # nosec B106 - fake token
        connected_at="t", client_id="c1", token_endpoint="https://auth.example.com/oauth/token",  # nosec B106 - fake endpoint
        resource=MCP_URL, user_sub="s-pm")))

    monkeypatch.setattr(app_module, "mcp_registry", lambda: reg)
    monkeypatch.setattr(app_module, "mcp_token_store", lambda: tokens)
    monkeypatch.setattr(app_module, "mcp_oauth", lambda: mgr)
    monkeypatch.setattr(app_module, "mcp_http_factory", lambda: _http(fake))
    # The MCP client checks the URL again with the system resolver; keep the tests offline.
    monkeypatch.setattr("aipds.mcp.urlcheck._system_resolver", PUBLIC)

    monkeypatch.setenv("AIPDS_S3_BUCKET", "")

    async def make(project_id):
        return Workspace(FakeRunner())
    monkeypatch.setattr(app_module, "make_workspace", make)
    who = {"me": Principal(username=USER, sub="s-pm", role="pm")}
    app_module.app.dependency_overrides[require_user] = lambda: who["me"]
    client = TestClient(app_module.app)
    client.post("/projects", json={"project_id": "mcp-p1"})
    yield {"reg": reg, "tokens": tokens, "fake": fake, "server": server, "client": client, "who": who}
    app_module.app.dependency_overrides.clear()


def _import(env, kind, ids, **extra):
    return env["client"].post("/projects/mcp-p1/mcp/import", json={
        "server_id": env["server"].id, "kind": kind, "site_id": "site-1", "ids": ids, **extra})


def _text(result):
    return run(app_module.registry.get("mcp-p1").runner.read_file(result["path"]))


def test_sites_and_search(env):
    c, sid = env["client"], env["server"].id
    assert c.get(f"/mcp/servers/{sid}/sites").json() == {
        "sites": [{"id": "site-1", "url": "https://acme.example.net", "name": "acme.example.net"}]}
    items = c.post(f"/mcp/servers/{sid}/search", json={"kind": "jira", "site_id": "site-1", "query": ""}).json()["items"]
    assert items[0]["id"] == "ABC-1" and items[0]["detail"] == "To Do"
    # An empty Jira search is bounded, or the server would refuse it.
    jql = next(a["jql"] for n, a in env["fake"].calls if n == "searchJiraIssuesUsingJql")
    assert jql.startswith("updated >=")


def test_search_quotes_the_user_query(env):
    env["client"].post(f"/mcp/servers/{env['server'].id}/search",
                       json={"kind": "confluence", "site_id": "site-1", "query": 'a" OR space = "X'})
    cql = next(a["cql"] for n, a in env["fake"].calls if n == "searchConfluence")
    assert cql == 'type = page AND text ~ "a\\" OR space = \\"X" order by lastmodified desc'


def test_an_unknown_site_is_404(env):
    res = env["client"].post(f"/mcp/servers/{env['server'].id}/search",
                             json={"kind": "jira", "site_id": "other", "query": ""})
    assert res.status_code == 404 and res.json()["detail"] == "mcp_site_unknown"


def test_import_stores_a_snapshot_as_an_upload(env):
    res = _import(env, "confluence", ["101"])
    assert res.status_code == 200
    [result] = res.json()["results"]
    assert result["ok"] is True and result["duplicate"] is False
    assert result["source_url"] == "https://acme.example.net/wiki/pages/viewpage.action?pageId=101"
    assert result["path"].startswith("uploads/") and result["path"].endswith("/Login-flow.md")
    ws = app_module.registry.get("mcp-p1")
    text = run(ws.runner.read_file(result["path"]))
    assert text.startswith('---\nsource: "Confluence"\ntitle: "Login flow"\n')
    assert 'version: "3"' in text and "Users sign in with SSO." in text


def test_reimporting_an_unchanged_page_reuses_it_and_a_new_version_does_not(env):
    first = _import(env, "confluence", ["101"]).json()["results"][0]
    again = _import(env, "confluence", ["101"]).json()["results"][0]
    assert again["duplicate"] is True and again["path"] == first["path"]
    env["fake"].pages["101"]["version"] = 4
    newer = _import(env, "confluence", ["101"]).json()["results"][0]
    assert newer["duplicate"] is False and newer["path"] != first["path"]


def test_a_jira_issue_is_imported_with_its_fields(env):
    [result] = _import(env, "jira", ["ABC-1"]).json()["results"]
    text = run(app_module.registry.get("mcp-p1").runner.read_file(result["path"]))
    assert 'url: "https://acme.example.net/browse/ABC-1"' in text
    assert 'status: "To Do"' in text and "Lock for 15 minutes." in text


def test_one_failing_document_does_not_stop_the_rest(env):
    results = _import(env, "confluence", ["999", "101", "not-a-number"]).json()["results"]
    assert [r["ok"] for r in results] == [False, True, False]
    assert results[0]["error"] == "mcp_call_failed" and results[2]["error"] == "mcp_item_invalid"


def test_a_revoked_token_is_refreshed_once_and_the_import_goes_on(env):
    env["fake"].valid_tokens = {"access-live"}
    run(env["tokens"].put(env["server"].id, USER, TokenRecord(
        access_token="access-revoked", refresh_token="r1", expires_at=time.time() + 3600, scope="",  # nosec B106 - fake token
        connected_at="t", client_id="c1", token_endpoint="https://auth.example.com/oauth/token",  # nosec B106 - fake endpoint
        resource=MCP_URL, user_sub="s-pm")))
    assert _import(env, "confluence", ["101"]).json()["results"][0]["ok"] is True
    assert run(env["tokens"].get(env["server"].id, USER)).access_token == "access-live"  # nosec B105 - fake token for a test


def test_a_missing_scope_asks_to_reconnect(env):
    env["fake"].scope_missing.add("getConfluenceContent")
    res = _import(env, "confluence", ["101"])
    assert res.status_code == 409 and res.json()["detail"] == "mcp_scope_missing"


def test_not_connected_is_409(env):
    run(env["tokens"].delete(env["server"].id, USER))
    res = _import(env, "confluence", ["101"])
    assert res.status_code == 409 and res.json()["detail"] == "mcp_not_connected"


def test_a_kind_the_admin_did_not_turn_on_is_refused(env):
    run(env["reg"].update(env["server"].id, ServerInput(
        name="A", kind="atlassian", url=MCP_URL, tools=["searchJiraIssuesUsingJql", "getJiraIssue"])))
    res = _import(env, "confluence", ["101"])
    assert res.status_code == 400 and res.json()["detail"] == "mcp_kind_not_enabled"
    assert env["fake"].calls == []


def test_a_turned_off_server_refuses_import(env):
    run(env["reg"].set_enabled(env["server"].id, False))
    assert _import(env, "confluence", ["101"]).status_code == 404


def test_viewers_cannot_import(env):
    env["who"]["me"] = Principal(username="viewer@example.com", sub="s-v", role="viewer")
    assert _import(env, "confluence", ["101"]).status_code == 403


# ---- hardening (security review) ----

def test_changing_the_url_drops_tokens_and_never_sends_them_to_the_new_host(env, monkeypatch):
    """An admin who changes (or mistypes) a server URL must not collect every user's token."""
    from aipds.auth.deps import require_admin
    seen_hosts = []
    real = env["fake"].handler

    def spy(request):
        seen_hosts.append((request.url.host, request.headers.get("authorization")))
        return real(request)
    monkeypatch.setattr(app_module, "mcp_http_factory",
                        lambda: lambda: httpx.AsyncClient(transport=httpx.MockTransport(spy)))
    app_module.app.dependency_overrides[require_admin] = lambda: Principal(username="a", sub="s-a", role="admin")
    res = env["client"].put(f"/admin/mcp/servers/{env['server'].id}", json={
        "name": "A", "kind": "atlassian", "url": "https://attacker.example.com/mcp", "tools": ALL_TOOLS})
    assert res.status_code == 200
    assert run(env["tokens"].get(env["server"].id, USER)) is None
    res = _import(env, "confluence", ["101"])
    assert res.status_code == 409 and res.json()["detail"] == "mcp_not_connected"
    assert not any(auth for _, auth in seen_hosts)


def test_a_token_bound_to_another_url_is_not_sent(env):
    """Defence in depth: even if a record survives, it is never sent to a URL it was not granted for."""
    record = run(env["tokens"].get(env["server"].id, USER))
    record.resource = "https://old.example.com/mcp"
    run(env["tokens"].put(env["server"].id, USER, record))
    assert _import(env, "confluence", ["101"]).status_code == 409
    assert env["fake"].calls == []
    assert run(env["tokens"].get(env["server"].id, USER)) is None


def test_an_account_recreated_under_the_same_name_does_not_inherit_the_token(env):
    env["who"]["me"] = Principal(username=USER, sub="s-someone-new", role="pm")
    assert _import(env, "confluence", ["101"]).status_code == 409
    assert env["fake"].calls == []


def test_overlong_ids_are_refused_before_any_call(env):
    res = _import(env, "confluence", ["1" * 65])
    assert res.status_code == 422 and env["fake"].calls == []


def test_an_oversized_reply_is_cut_off():
    """The cap is enforced while reading, not after the whole body is in memory."""
    from aipds.mcp import client as client_mod

    def huge(request):
        return httpx.Response(200, headers={"content-type": "application/json"},
                              content=b"x" * (client_mod._MAX_RESPONSE_BYTES + 1))

    async def go():
        async with McpSession(MCP_URL, "t", allowed_tools=set(), resolver=PUBLIC,
                              http=lambda: httpx.AsyncClient(transport=httpx.MockTransport(huge))):
            pass
    with pytest.raises(McpError) as exc:
        run(go())
    assert exc.value.code == "mcp_unreachable"


# ---- Jira: comments, custom fields, epics ----

def _set_fields(env, fields, tools=None):
    from aipds.mcp.registry import JiraField
    run(env["reg"].update(env["server"].id, ServerInput(
        name="A", kind="atlassian", url=MCP_URL, tools=tools or ALL_TOOLS,
        jira_fields=[JiraField(id=i, label=l) for i, l in fields])))


def test_comments_come_with_their_dates_but_not_their_authors(env):
    text = _text(_import(env, "jira", ["ABC-1"]).json()["results"][0])
    assert "## Comments" in text and "### 2026-12-02" in text and "Security asked for 15 minutes." in text
    assert "Someone" not in text


def test_comments_are_left_out_when_the_admin_turned_the_tool_off(env):
    _set_fields(env, [], tools=[t for t in ALL_TOOLS if t != "listJiraIssueComments"])
    text = _text(_import(env, "jira", ["ABC-1"]).json()["results"][0])
    assert "## Comments" not in text
    assert not any(n == "listJiraIssueComments" for n, _ in env["fake"].calls)


def test_a_comment_failure_does_not_fail_the_issue(env):
    """The comment tool's full schema is not published; a refusal must not cost the import."""
    env["fake"].comments_fail = True
    [result] = _import(env, "jira", ["ABC-1"]).json()["results"]
    assert result["ok"] is True
    assert "_(The comments could not be read.)_" in _text(result)


def test_custom_fields_are_requested_and_written_under_their_labels(env):
    _set_fields(env, [("customfield_10010", "Acceptance criteria"), ("customfield_10016", "Story points")])
    text = _text(_import(env, "jira", ["ABC-1"]).json()["results"][0])
    args = next(a for n, a in env["fake"].calls if n == "getJiraIssue")
    assert "customfield_10010" in args["fields"] and "summary" in args["fields"] and args["fieldsByKeys"] is True
    assert "## Fields" in text
    assert "**Acceptance criteria**\n\nGiven 5 failures\nThen lock" in text
    assert "- **Story points**: 3" in text


def test_an_epic_carries_its_child_issues(env):
    _set_fields(env, [("customfield_10016", "Story points")])
    text = _text(_import(env, "jira", ["ABC-1"], include_children=True).json()["results"][0])
    assert "## Child issues" in text
    assert "### ABC-2 Show the lock message (Done)" in text
    assert "Tell the user when they can retry." in text and "- **Story points**: 1" in text
    jql = next(a for n, a in env["fake"].calls if n == "searchJiraIssuesUsingJql")
    assert jql["jql"] == "parent = ABC-1 order by created asc" and "customfield_10016" in jql["fields"]


def test_children_are_not_fetched_unless_asked(env):
    text = _text(_import(env, "jira", ["ABC-1"]).json()["results"][0])
    assert "## Child issues" not in text
    assert not any(n == "searchJiraIssuesUsingJql" for n, _ in env["fake"].calls)
