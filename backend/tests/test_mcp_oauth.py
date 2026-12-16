# backend/tests/test_mcp_oauth.py — DCR + PKCE connection flow against a fake MCP/OAuth server.
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

import aipds.app as app_module
from aipds.auth.deps import require_user
from aipds.auth.models import Principal
from aipds.mcp.adapters import ATLASSIAN
from aipds.mcp.oauth import NotConnected, OAuthError, OAuthManager
from aipds.mcp.registry import McpRegistry, ServerInput
from aipds.mcp.tokens import TokenRecord, TokenStore
from tests.fakes.in_memory_s3 import FakeS3Store
from tests.test_mcp_registry import FakeCipher

MCP_URL = "https://mcp.example.com/v2/mcp"
AS = "https://auth.example.com/tenant"
PUBLIC = lambda h, p: ["8.8.8.8"]  # noqa: E731
ORIGIN = "https://app.example.com"


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


class FakeAuthServer:
    """Answers the requests the flow makes, and records them."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.registrations = 0
        self.codes: dict[str, str] = {}  # code -> code_challenge
        self.refresh_ok = True
        self.as_metadata_override: dict | None = None
        self.tokens_issued = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url)
        if url == MCP_URL:
            return httpx.Response(401, headers={"www-authenticate": 'Bearer resource_metadata='
                                                '"https://mcp.example.com/.well-known/oauth-protected-resource/v2/mcp"'})
        if url == "https://mcp.example.com/.well-known/oauth-protected-resource/v2/mcp":
            return httpx.Response(200, json={"resource": MCP_URL, "authorization_servers": [AS]})
        if url == f"{AS}/.well-known/oauth-authorization-server":
            return httpx.Response(200, json=self.as_metadata_override or {
                "issuer": AS, "authorization_endpoint": "https://auth.example.com/authorize",
                "token_endpoint": "https://auth.example.com/oauth/token",  # nosec B105 - a fake endpoint URL
                "registration_endpoint": f"{AS}/dcr/register"})
        if url == f"{AS}/dcr/register":
            self.registrations += 1
            body = json.loads(request.content)
            assert body["token_endpoint_auth_method"] == "none"
            return httpx.Response(201, json={"client_id": f"client-{self.registrations}"})
        if url == "https://auth.example.com/oauth/token":
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                challenge = self.codes.pop(form["code"][0], None)
                verifier = form["code_verifier"][0]
                expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
                if challenge != expected:
                    return httpx.Response(400, json={"error": "invalid_grant"})
            elif form["grant_type"] == ["refresh_token"] and not self.refresh_ok:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.tokens_issued += 1
            return httpx.Response(200, json={
                "access_token": f"access-{self.tokens_issued}", "refresh_token": f"refresh-{self.tokens_issued}",
                "expires_in": 28800, "scope": "read:jira:agent-interface"})
        return httpx.Response(404)

    def consent(self, authorize_url: str) -> tuple[str, str]:
        """The browser leg: the user consents and comes back with (state, code)."""
        q = {k: v[0] for k, v in parse_qs(urlsplit(authorize_url).query).items()}
        code = f"code-{len(self.codes) + 1}"
        self.codes[code] = q["code_challenge"]
        return q["state"], code


@pytest.fixture()
def env():
    s3 = FakeS3Store()
    reg = McpRegistry(s3, resolver=PUBLIC)
    tokens = TokenStore(s3, FakeCipher())
    fake = FakeAuthServer()
    clock = [1000.0]
    mgr = OAuthManager(reg, tokens, app_origin=ORIGIN, resolver=PUBLIC, clock=lambda: clock[0],
                       http=lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: fake.handler(r))))
    server = run(reg.create(ServerInput(name="A", kind="atlassian", url=MCP_URL,
                                        tools=[t.name for t in ATLASSIAN.tools]), by="admin"))
    run(reg.set_enabled(server.id, True))
    server = run(reg.get(server.id))
    return {"reg": reg, "tokens": tokens, "fake": fake, "mgr": mgr, "server": server, "clock": clock}


def test_connect_registers_once_and_builds_a_pkce_authorize_url(env):
    url = run(env["mgr"].start(env["server"], "pm@example.com"))
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert url.startswith("https://auth.example.com/authorize?")
    assert q["client_id"] == "client-1" and q["code_challenge_method"] == "S256"
    assert q["redirect_uri"] == f"{ORIGIN}/mcp/callback"
    assert q["resource"] == MCP_URL and q["audience"] == "api.atlassian.com"
    assert "read:confluence:agent-interface" in q["scope"].split()
    # The client is kept on the server record, so the next user does not register again.
    server = run(env["reg"].get(env["server"].id))
    assert server.client.client_id == "client-1"
    run(env["mgr"].start(server, "other@example.com"))
    assert env["fake"].registrations == 1


def test_callback_exchanges_the_code_and_stores_the_token(env):
    url = run(env["mgr"].start(env["server"], "pm@example.com"))
    state, code = env["fake"].consent(url)
    assert run(env["mgr"].finish(state, code, "pm@example.com")) == env["server"].id
    record = run(env["tokens"].get(env["server"].id, "pm@example.com"))
    assert record.access_token == "access-1" and record.refresh_token == "refresh-1"  # nosec B105 - fake tokens for a test
    assert record.client_id == "client-1"
    assert run(env["mgr"].access_token(env["server"], "pm@example.com")) == "access-1"


def test_a_state_is_single_use_and_bound_to_its_user(env):
    url = run(env["mgr"].start(env["server"], "pm@example.com"))
    state, code = env["fake"].consent(url)
    with pytest.raises(OAuthError) as exc:
        run(env["mgr"].finish(state, code, "someone-else@example.com"))
    assert exc.value.code == "mcp_state_invalid"
    # The failed attempt consumed it: the rightful user cannot replay it either.
    with pytest.raises(OAuthError):
        run(env["mgr"].finish(state, code, "pm@example.com"))


def test_a_state_expires(env):
    url = run(env["mgr"].start(env["server"], "pm@example.com"))
    state, code = env["fake"].consent(url)
    env["clock"][0] += 601
    with pytest.raises(OAuthError):
        run(env["mgr"].finish(state, code, "pm@example.com"))


def test_metadata_pointing_inward_is_refused(env):
    """A server must not steer the backend to an internal address through its metadata."""
    env["fake"].as_metadata_override = {
        "authorization_endpoint": "https://auth.example.com/authorize",
        "token_endpoint": "https://internal.example.com/token"}  # nosec B105 - a fake endpoint URL
    mgr = OAuthManager(env["reg"], env["tokens"], app_origin=ORIGIN, clock=lambda: 0,
                       resolver=lambda h, p: ["10.0.0.7"] if h == "internal.example.com" else ["8.8.8.8"],
                       http=lambda: httpx.AsyncClient(transport=httpx.MockTransport(env["fake"].handler)))
    with pytest.raises(OAuthError) as exc:
        run(mgr.start(env["server"], "pm@example.com"))
    assert exc.value.code == "mcp_discovery_failed"


def test_an_expiring_token_is_refreshed(env):
    url = run(env["mgr"].start(env["server"], "pm@example.com"))
    run(env["mgr"].finish(*env["fake"].consent(url), "pm@example.com"))
    env["clock"][0] += 28800 - 60
    assert run(env["mgr"].access_token(env["server"], "pm@example.com")) == "access-2"
    record = run(env["tokens"].get(env["server"].id, "pm@example.com"))
    assert record.refresh_token == "refresh-2"  # nosec B105 - a fake token for a test


def test_a_refresh_that_fails_for_another_reason_keeps_the_token(env):
    """A network blip or a 5xx at the authorization server must not cost the user the connection."""
    url = run(env["mgr"].start(env["server"], "pm@example.com"))
    run(env["mgr"].finish(*env["fake"].consent(url), "pm@example.com"))
    env["clock"][0] += 28800
    real = env["fake"].handler

    def broken(request):
        if request.url.path == "/oauth/token":
            return httpx.Response(503)
        return real(request)
    env["fake"].handler = broken
    with pytest.raises(OAuthError) as exc:
        run(env["mgr"].access_token(env["server"], "pm@example.com"))
    assert exc.value.code == "mcp_token_failed" and not isinstance(exc.value, NotConnected)
    assert run(env["tokens"].get(env["server"].id, "pm@example.com")) is not None


def test_pending_authorizations_per_user_are_capped(env):
    from aipds.mcp.oauth import MAX_PENDING_PER_USER
    for _ in range(MAX_PENDING_PER_USER + 3):
        run(env["mgr"].start(env["server"], "pm@example.com"))
    run(env["mgr"].start(env["server"], "other@example.com"))
    mine = [p for p in env["mgr"]._pending.values() if p.user == "pm@example.com"]
    assert len(mine) == MAX_PENDING_PER_USER
    assert len(env["mgr"]._pending) == MAX_PENDING_PER_USER + 1


def test_the_token_is_bound_to_the_server_url_and_the_account(env):
    url = run(env["mgr"].start(env["server"], "pm@example.com", "s-pm"))
    run(env["mgr"].finish(*env["fake"].consent(url), "pm@example.com"))
    record = run(env["tokens"].get(env["server"].id, "pm@example.com"))
    assert record.resource == MCP_URL and record.user_sub == "s-pm"
    with pytest.raises(NotConnected):
        run(env["mgr"].access_token(env["server"], "pm@example.com", "s-other"))


def test_a_refused_refresh_disconnects(env):
    url = run(env["mgr"].start(env["server"], "pm@example.com"))
    run(env["mgr"].finish(*env["fake"].consent(url), "pm@example.com"))
    env["clock"][0] += 28800
    env["fake"].refresh_ok = False
    with pytest.raises(NotConnected):
        run(env["mgr"].access_token(env["server"], "pm@example.com"))
    assert run(env["tokens"].get(env["server"].id, "pm@example.com")) is None


# ---- routes ----

@pytest.fixture()
def routes(env, monkeypatch):
    monkeypatch.setattr(app_module, "mcp_registry", lambda: env["reg"])
    monkeypatch.setattr(app_module, "mcp_token_store", lambda: env["tokens"])
    monkeypatch.setattr(app_module, "mcp_oauth", lambda: env["mgr"])
    who = {"me": Principal(username="pm@example.com", sub="s-pm", role="pm")}
    app_module.app.dependency_overrides[require_user] = lambda: who["me"]
    yield {**env, "client": TestClient(app_module.app), "who": who}
    app_module.app.dependency_overrides.clear()


def test_route_flow_connect_callback_list_disconnect(routes):
    c, sid = routes["client"], routes["server"].id
    listed = c.get("/mcp/servers").json()
    assert listed["available"] is True
    assert listed["servers"][0]["connected"] is False
    assert listed["servers"][0]["capabilities"] == ["confluence", "jira"]

    url = c.post(f"/mcp/servers/{sid}/connect").json()["authorize_url"]
    state, code = routes["fake"].consent(url)
    assert c.post("/mcp/oauth/callback", json={"state": state, "code": code}).json() == {"server_id": sid}
    assert c.get("/mcp/servers").json()["servers"][0]["connected"] is True

    assert c.delete(f"/mcp/servers/{sid}/connection").status_code == 204
    assert c.get("/mcp/servers").json()["servers"][0]["connected"] is False


def test_a_turned_off_server_is_invisible_and_refuses_connect(routes):
    run(routes["reg"].set_enabled(routes["server"].id, False))
    c = routes["client"]
    assert c.get("/mcp/servers").json()["servers"] == []
    res = c.post(f"/mcp/servers/{routes['server'].id}/connect")
    assert res.status_code == 404 and res.json()["detail"] == "mcp_server_unavailable"


def test_viewers_cannot_connect(routes):
    """The viewer account is shared; a token on it would serve every participant."""
    routes["who"]["me"] = Principal(username="viewer@example.com", sub="s-v", role="viewer")
    assert routes["client"].post(f"/mcp/servers/{routes['server'].id}/connect").status_code == 403


def test_without_kms_connect_says_so(routes, monkeypatch):
    monkeypatch.setattr(app_module, "mcp_token_store", lambda: TokenStore(FakeS3Store(), None))
    c = routes["client"]
    assert c.get("/mcp/servers").json()["available"] is False
    res = c.post(f"/mcp/servers/{routes['server'].id}/connect")
    assert res.status_code == 503 and res.json()["detail"] == "mcp_tokens_unavailable"


def test_a_bad_state_is_400(routes):
    res = routes["client"].post("/mcp/oauth/callback", json={"state": "nope", "code": "x"})
    assert res.status_code == 400 and res.json()["detail"] == "mcp_state_invalid"


def test_token_record_round_trips_the_new_fields():
    rec = TokenRecord(access_token="a", refresh_token=None, expires_at=1.0, scope="",  # nosec B106 - fake token
                      connected_at="t", client_id="c", token_endpoint="https://x.example.com/t")
    store = TokenStore(FakeS3Store(), FakeCipher())
    run(store.put("s", "u", rec))
    assert run(store.get("s", "u")) == rec
