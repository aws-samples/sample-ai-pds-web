# backend/tests/test_mcp_registry.py — MCP server registry, URL check, token store, admin routes.
from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

import aipds.app as app_module
from aipds.auth.deps import require_admin, require_user
from aipds.auth.models import Principal
from aipds.mcp.adapters import ATLASSIAN
from aipds.mcp.registry import SERVERS_KEY, McpRegistry, OAuthClient, RegistryError, ServerInput
from aipds.mcp.tokens import TOKENS_PREFIX, TokenRecord, TokenStore, TokenStoreUnavailable
from aipds.mcp.urlcheck import UrlRejected, check_url
from tests.fakes.in_memory_s3 import FakeS3Store

PUBLIC = lambda host, port: ["8.8.8.8"]  # noqa: E731 -- any public address; no lookup happens
ALL_TOOLS = [t.name for t in ATLASSIAN.tools]


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


class FakeCipher:
    """Reversible stand-in for KmsCipher that still enforces the encryption context."""

    def seal(self, plaintext: bytes, context: dict) -> dict:
        return {"ctx": context, "ct": plaintext[::-1].hex()}

    def open(self, sealed: dict, context: dict) -> bytes:
        if sealed["ctx"] != context:
            raise ValueError("context mismatch")
        return bytes.fromhex(sealed["ct"])[::-1]


# ---- URL check ----

@pytest.mark.parametrize("url", [
    "http://mcp.example.com/v2/mcp",
    "https://user:pw@mcp.example.com/",
    "https://10.0.0.5/mcp",
    "https://mcp.example.com/#frag",
    "ftp://mcp.example.com/",
    "",
])
def test_bad_urls_are_rejected(url):
    with pytest.raises(UrlRejected):
        check_url(url, resolver=PUBLIC)


@pytest.mark.parametrize("address", ["127.0.0.1", "169.254.169.254", "10.1.2.3", "192.168.0.1", "100.64.0.1",
                                     "::1", "fd00::1", "::ffff:169.254.169.254"])
def test_a_host_resolving_inward_is_rejected(address):
    """The admin screen must not become a way to reach the metadata service or a loopback port."""
    with pytest.raises(UrlRejected):
        check_url("https://mcp.example.com/v2/mcp", resolver=lambda h, p: [address])


def test_one_private_address_among_public_ones_is_enough_to_reject():
    with pytest.raises(UrlRejected):
        check_url("https://mcp.example.com/", resolver=lambda h, p: ["8.8.8.8", "10.0.0.1"])


def test_a_good_url_is_normalized():
    assert check_url(" https://MCP.example.com:443/v2/mcp ", resolver=PUBLIC) == \
        "https://mcp.example.com/v2/mcp"
    assert check_url("https://mcp.example.com:8443", resolver=PUBLIC) == "https://mcp.example.com:8443/"


# ---- Adapter ----

def test_scopes_are_derived_from_the_tools_turned_on():
    assert ATLASSIAN.scopes_for(["searchJiraIssuesUsingJql", "getJiraIssue"]) == [
        "offline_access", "read:me", "read:account", "search:jira:agent-interface", "read:jira:agent-interface"]


def test_a_capability_needs_all_of_its_tools():
    """Search without the page-body tool cannot import a page, so it is not offered."""
    assert ATLASSIAN.capabilities(["searchConfluence", "searchJiraIssuesUsingJql", "getJiraIssue"]) == ["jira"]
    assert ATLASSIAN.capabilities(ALL_TOOLS) == ["confluence", "jira"]


# ---- Registry ----

def _registry(s3=None):
    return McpRegistry(s3 if s3 is not None else FakeS3Store(), resolver=PUBLIC)


def _input(**kw):
    base = dict(name="Atlassian", kind="atlassian", url="https://mcp.example.com/v2/mcp", tools=ALL_TOOLS)
    base.update(kw)
    return ServerInput(**base)


def test_a_new_server_starts_off_and_round_trips():
    s3 = FakeS3Store()
    reg = _registry(s3)
    server = run(reg.create(_input(), by="admin@example.com"))
    assert server.enabled is False
    again = run(McpRegistry(s3).get(server.id))
    assert again is not None and again.url == "https://mcp.example.com/v2/mcp"
    assert again.tools == ALL_TOOLS and again.created_by == "admin@example.com"


def test_tools_outside_the_adapter_are_refused():
    """A write tool cannot be turned on: it is not in the adapter at all."""
    with pytest.raises(RegistryError) as exc:
        run(_registry().create(_input(tools=["getJiraIssue", "executeWrite"]), by="a"))
    assert exc.value.code == "invalid" and "executeWrite" in str(exc.value)


def test_tools_are_stored_in_adapter_order_without_duplicates():
    server = run(_registry().create(_input(tools=["getJiraIssue", "searchJiraIssuesUsingJql", "getJiraIssue"]), by="a"))
    assert server.tools == ["searchJiraIssuesUsingJql", "getJiraIssue"]


@pytest.mark.parametrize("bad", [dict(tools=[]), dict(kind="notion"), dict(name=" "),
                                 dict(url="https://10.0.0.1/")])
def test_invalid_input_is_refused(bad):
    with pytest.raises(RegistryError):
        run(_registry().create(_input(**bad), by="a"))


def test_changing_the_url_forgets_the_registered_client():
    reg = _registry()
    server = run(reg.create(_input(), by="a"))
    run(reg.set_client(server.id, OAuthClient("cid", "https://app.example.com/mcp/callback", "t")))
    assert run(reg.get(server.id)).client is not None
    run(reg.update(server.id, _input(name="Renamed")))
    assert run(reg.get(server.id)).client is not None
    run(reg.update(server.id, _input(url="https://other.example.com/mcp")))
    assert run(reg.get(server.id)).client is None


def test_a_corrupt_registry_reads_as_empty():
    s3 = FakeS3Store()
    s3.blobs[SERVERS_KEY] = "{not json"
    assert run(McpRegistry(s3).list()) == []


def test_without_a_bucket_reads_are_empty_and_writes_readonly():
    reg = McpRegistry(None)
    assert run(reg.list()) == []
    with pytest.raises(RegistryError) as exc:
        run(McpRegistry(None, resolver=PUBLIC).create(_input(), by="a"))
    assert exc.value.code == "readonly"


# ---- Token store ----

def _record(**kw):
    base = dict(access_token="at", refresh_token="rt", expires_at=1.0, scope="s", connected_at="t")  # nosec B106 - fake token for a test, not a secret
    base.update(kw)
    return TokenRecord(**base)


def test_tokens_are_never_stored_in_the_clear():
    s3 = FakeS3Store()
    store = TokenStore(s3, FakeCipher())
    run(store.put("srv1", "sub-a", _record(access_token="secret-access", refresh_token="secret-refresh")))  # nosec B106 - fake token for a test, not a secret
    keys = [k for k in s3.blobs if k.startswith(TOKENS_PREFIX)]
    assert len(keys) == 1 and "sub-a" not in keys[0]
    assert "secret" not in s3.blobs[keys[0]]
    assert run(store.get("srv1", "sub-a")).refresh_token == "secret-refresh"  # nosec B105 - fake token for a test, not a secret


def test_a_record_moved_to_another_user_does_not_open():
    s3 = FakeS3Store()
    store = TokenStore(s3, FakeCipher())
    run(store.put("srv1", "sub-a", _record()))
    src = next(k for k in s3.blobs if k.startswith(TOKENS_PREFIX))
    dst = TokenStore._key("srv1", "sub-b")
    s3.blobs[dst] = s3.blobs[src]
    assert run(store.get("srv1", "sub-b")) is None


def test_without_kms_users_cannot_connect():
    store = TokenStore(FakeS3Store(), None)
    assert store.available is False
    with pytest.raises(TokenStoreUnavailable):
        run(store.put("srv1", "sub-a", _record()))
    assert run(store.get("srv1", "sub-a")) is None


def test_deleting_a_server_drops_only_its_tokens():
    s3 = FakeS3Store()
    store = TokenStore(s3, FakeCipher())
    run(store.put("srv1", "sub-a", _record()))
    run(store.put("srv1", "sub-b", _record()))
    run(store.put("srv2", "sub-a", _record()))
    run(store.delete_server("srv1"))
    assert run(store.get("srv1", "sub-a")) is None and run(store.get("srv1", "sub-b")) is None
    assert run(store.get("srv2", "sub-a")) is not None


# ---- Admin routes ----

@pytest.fixture()
def admin(monkeypatch):
    s3 = FakeS3Store()
    reg = McpRegistry(s3, resolver=PUBLIC)
    tokens = TokenStore(s3, FakeCipher())
    monkeypatch.setattr(app_module, "mcp_registry", lambda: reg)
    monkeypatch.setattr(app_module, "mcp_token_store", lambda: tokens)
    me = Principal(username="admin@example.com", sub="s-admin", role="admin")
    app_module.app.dependency_overrides[require_admin] = lambda: me
    app_module.app.dependency_overrides[require_user] = lambda: me
    yield {"s3": s3, "reg": reg, "tokens": tokens, "client": TestClient(app_module.app)}
    app_module.app.dependency_overrides.clear()


def _body(**kw):
    base = dict(name="Atlassian", kind="atlassian", url="https://mcp.example.com/v2/mcp", tools=ALL_TOOLS)
    base.update(kw)
    return base


def test_admin_lists_kinds_with_their_tools(admin):
    kinds = admin["client"].get("/admin/mcp/kinds").json()["kinds"]
    assert kinds[0]["kind"] == "atlassian"
    assert [t["name"] for t in kinds[0]["tools"]] == ALL_TOOLS


def test_admin_create_enable_disable_delete(admin):
    c = admin["client"]
    created = c.post("/admin/mcp/servers", json=_body())
    assert created.status_code == 201
    server = created.json()["server"]
    assert server["enabled"] is False and server["client_registered"] is False
    assert server["capabilities"] == ["confluence", "jira"]
    assert "read:confluence:agent-interface" in server["scopes"]

    on = c.put(f"/admin/mcp/servers/{server['id']}/enabled", json={"enabled": True})
    assert on.json()["server"]["enabled"] is True

    run(admin["tokens"].put(server["id"], "sub-a", _record()))
    assert c.delete(f"/admin/mcp/servers/{server['id']}").status_code == 204
    assert c.get("/admin/mcp/servers").json() == {"servers": []}
    # Delete drops every user's token for that server.
    assert run(admin["tokens"].get(server["id"], "sub-a")) is None


def test_admin_errors_map_to_statuses(admin):
    c = admin["client"]
    assert c.post("/admin/mcp/servers", json=_body(url="http://x.example.com")).status_code == 400
    assert c.put("/admin/mcp/servers/nope/enabled", json={"enabled": True}).status_code == 404
    assert c.delete("/admin/mcp/servers/nope").status_code == 404


def test_admin_routes_need_admin(monkeypatch):
    pm = Principal(username="pm@example.com", sub="s-pm", role="pm")
    app_module.app.dependency_overrides[require_user] = lambda: pm
    try:
        res = TestClient(app_module.app).get("/admin/mcp/servers")
        assert res.status_code == 403
    finally:
        app_module.app.dependency_overrides.clear()


def test_the_comment_tool_is_optional_for_jira():
    assert ATLASSIAN.capabilities(["searchJiraIssuesUsingJql", "getJiraIssue"]) == ["jira"]


@pytest.mark.parametrize("fields,message", [
    ([("field_1", "x")], "customfield_10010"),
    ([("customfield_1", " ")], "label"),
    ([("customfield_1", "a"), ("customfield_1", "b")], "twice"),
    ([(f"customfield_{i}", "x") for i in range(11)], "at most"),
])
def test_jira_fields_are_validated(fields, message):
    from aipds.mcp.registry import JiraField
    with pytest.raises(RegistryError) as exc:
        run(_registry().create(_input(jira_fields=[JiraField(id=i, label=l) for i, l in fields]), by="a"))
    assert message in str(exc.value)


def test_jira_fields_round_trip_through_the_admin_routes(admin):
    c = admin["client"]
    body = _body(jira_fields=[{"id": "customfield_10010", "label": "Acceptance criteria"}])
    server = c.post("/admin/mcp/servers", json=body).json()["server"]
    assert server["jira_fields"] == [{"id": "customfield_10010", "label": "Acceptance criteria"}]
    listed = c.get("/admin/mcp/servers").json()["servers"][0]
    assert listed["jira_fields"] == server["jira_fields"]
    kinds = c.get("/admin/mcp/kinds").json()["kinds"][0]["tools"]
    assert next(t for t in kinds if t["name"] == "listJiraIssueComments")["optional"] is True
