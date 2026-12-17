"""Verify Origin checks at the actual Marketplace MCP mount, before its session manager."""

import json
from contextlib import asynccontextmanager
from datetime import datetime
from typing import cast
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from fastmcp.server.http import FastMCPStreamableHTTPSessionManager
from starlette.responses import Response
from starlette.types import ASGIApp
from uvicorn._types import ASGI3Application
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app import main
from app.core.security import create_session_token
from app.external_agents.model import ExternalAgent, ExternalAgentToken
from app.mcp import service
from app.mcp.config import load_mcp_settings
from app.mcp.http import McpOriginProtection
from app.mcp.schemas import SourceSystemSearchItem
from app.users.model import User

ORIGIN = "https://marketplace.example"
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "origin-regression", "version": "1"},
    },
}


@pytest.fixture
def mounted_client(monkeypatch):
    # Keep the real HTTP stack and MCP lifespan; unrelated workers/databases are not needed.
    monkeypatch.setenv(
        "MCP_ALLOWED_HOSTS", '["marketplace.example","internal.example:8000"]'
    )
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", json.dumps([ORIGIN]))
    settings = load_mcp_settings()
    for middleware in main.app.user_middleware:
        if middleware.cls is McpOriginProtection:
            monkeypatch.setattr(
                middleware,
                "kwargs",
                {
                    "mcp_path": settings.path,
                    "allowed_hosts": settings.allowed_hosts,
                    "allowed_origins": settings.allowed_origins,
                },
            )
    monkeypatch.setattr(main.app, "middleware_stack", None)

    @asynccontextmanager
    async def transport_lifespan(app):
        async with main.mcp_app.lifespan(app):
            yield

    monkeypatch.setattr(main.app.router, "lifespan_context", transport_lifespan)
    with TestClient(main.app, base_url=ORIGIN) as client:
        client.headers["Accept"] = "application/json, text/event-stream"
        yield client


def initialize(client, path="/mcp/"):
    # Obtain a real live transport session rather than treating an invented ID as valid.
    response = client.post(path, json=INITIALIZE, headers={"Origin": ORIGIN})
    assert response.status_code == 200
    return response.headers["mcp-session-id"]


@pytest.fixture
def protocol_spy(monkeypatch):
    # Observe the actual session manager boundary without starting an indefinitely open GET stream.
    protocol = AsyncMock()

    async def handle(self, scope, receive, send):
        await protocol()
        await Response(status_code=204)(scope, receive, send)

    monkeypatch.setattr(FastMCPStreamableHTTPSessionManager, "handle_request", handle)
    return protocol


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("session", ["missing", "unknown", "valid"])
def test_invalid_origin_rejected_before_get_session_processing(
    mounted_client, monkeypatch, method, session
):
    # A protocol/session error must never mask invalid-Origin rejection, even for a live session.
    session_id = initialize(mounted_client)
    protocol = AsyncMock()
    monkeypatch.setattr(FastMCPStreamableHTTPSessionManager, "handle_request", protocol)
    headers = {"Origin": "https://evil.example"}
    if session != "missing":
        headers["Mcp-Session-Id"] = session_id if session == "valid" else "unknown"
    response = mounted_client.request(method, "/mcp/", headers=headers)
    assert response.status_code == 403
    protocol.assert_not_called()


@pytest.mark.parametrize(
    "method", ["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"]
)
@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "null",
        "",
        "not-an-origin",
        "http://[",
        "https://marketplace.example/",
        "https://marketplace.example/path",
        "https://marketplace.example?",
        "https://marketplace.example#",
        "https://marketplace.example@evil.example",
        "https://marketplace.example.evil.example",
        "https://marketplace.example https://evil.example",
        "ftp://localhost",
        "http://localhost/illegal/path",
    ],
)
def test_all_methods_reject_unapproved_or_malformed_origins(
    mounted_client, protocol_spy, method, origin
):
    # Safe methods, unsupported verbs and malformed values share the same pre-protocol boundary.
    response = mounted_client.request(method, "/mcp/", headers={"Origin": origin})
    assert response.status_code == 403
    protocol_spy.assert_not_called()


@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize("origin", [None, ORIGIN])
def test_approved_and_nonbrowser_ingress_reaches_transport(
    mounted_client, protocol_spy, method, origin
):
    # HTTP normalization does not create an Origin requirement for non-browser clients.
    headers = {"Origin": origin} if origin is not None else {}
    assert mounted_client.request(method, "/mcp/", headers=headers).status_code == 204
    protocol_spy.assert_awaited_once()


def test_origin_normalization_does_not_relax_existing_csrf(
    mounted_client, protocol_spy
):
    # MCP recognizes equivalent Origins on reads, while the unchanged write CSRF policy remains exact.
    headers = {"Origin": "https://MARKETPLACE.EXAMPLE:443"}
    assert mounted_client.get("/mcp/", headers=headers).status_code == 204
    assert mounted_client.post("/mcp/", headers=headers).status_code == 403
    protocol_spy.assert_awaited_once()


@pytest.mark.parametrize(
    "path", ["/mcp", "/mcp/", "/api/mcp", "/api/mcp/", "/mcp/nested"]
)
def test_invalid_origin_precedes_aliases_and_redirects(
    mounted_client, protocol_spy, path
):
    # Neither a slash redirect nor the API alias can bypass the same ingress boundary.
    assert (
        mounted_client.get(
            path, headers={"Origin": "https://evil.example"}, follow_redirects=False
        ).status_code
        == 403
    )
    protocol_spy.assert_not_called()


@pytest.mark.parametrize(
    "host", ["evil.example", "localhost", "marketplace.example:9999", "", "http://["]
)
def test_host_and_forwarded_headers_cannot_expand_trust(
    mounted_client, protocol_spy, host
):
    # Neither a reflected Host nor proxy-looking headers may manufacture approval.
    headers = {
        "Host": host,
        "Origin": ORIGIN,
        "Forwarded": "host=marketplace.example;proto=https",
        "X-Forwarded-Host": "marketplace.example",
        "X-Forwarded-Proto": "https",
    }
    assert mounted_client.get("/mcp/", headers=headers).status_code == 421
    headers["Origin"] = "http://" + host
    assert mounted_client.get("/mcp/", headers=headers).status_code == 403
    protocol_spy.assert_not_called()


def test_proxy_internal_host_requires_its_own_explicit_entry(
    mounted_client, protocol_spy
):
    # TLS-terminating proxies may preserve the public Host or send an explicitly configured internal one.
    response = mounted_client.get(
        "/mcp/",
        headers={
            "Host": "internal.example:8000",
            "Origin": ORIGIN,
            "X-Forwarded-Host": "evil.example",
            "X-Forwarded-Proto": "http",
        },
    )
    assert response.status_code == 204
    protocol_spy.assert_awaited_once()


def test_proxy_root_path_cannot_bypass_ingress(mounted_client, protocol_spy):
    # Match the routing-relative path when a process manager supplies an external URL prefix.
    client = TestClient(main.app, base_url=ORIGIN, root_path="/gateway")
    response = client.get("/gateway/mcp/", headers={"Origin": "https://evil.example"})
    assert response.status_code == 403
    protocol_spy.assert_not_called()
    client.close()


@pytest.mark.parametrize(
    "peer,trusted", [("trusted-proxy", True), ("untrusted", False)]
)
def test_proxy_scheme_trust_keeps_csrf_policy(
    mounted_client, protocol_spy, peer, trusted
):
    # Uvicorn may resolve HTTPS only for configured proxy peers; MCP still trusts neither forwarded Host nor Origin.
    # Uvicorn and Starlette describe the same ASGI protocol with incompatible mapping types.
    proxy_app = ProxyHeadersMiddleware(
        cast(ASGI3Application, main.app), trusted_hosts=["trusted-proxy"]
    )
    client = TestClient(
        cast(ASGIApp, proxy_app),
        base_url="http://marketplace.example",
        client=(peer, 1234),
    )
    headers = {
        "Origin": ORIGIN,
        "X-Forwarded-Proto": "https",
        "X-Forwarded-Host": "evil.example",
    }
    assert client.post("/mcp/", headers=headers).status_code == (
        204 if trusted else 403
    )
    headers["Origin"] = "https://evil.example"
    assert client.get("/mcp/", headers=headers).status_code == 403
    assert protocol_spy.await_count == int(trusted)
    client.close()


@pytest.mark.parametrize("header", ["origin", "host"])
def test_duplicate_security_headers_fail_closed(mounted_client, protocol_spy, header):
    # Multiple values must not let different HTTP layers choose different security identities.
    headers = [(header, ORIGIN if header == "origin" else "marketplace.example")] * 2
    response = mounted_client.get("/mcp/", headers=headers)
    assert response.status_code == (403 if header == "origin" else 421)
    protocol_spy.assert_not_called()


def test_no_origin_cookie_keeps_csrf_contract(mounted_client, protocol_spy):
    # Origin protection is additive; a cookie still needs the existing non-browser CSRF opt-in.
    mounted_client.cookies.set("marketplace_session", create_session_token(7))
    assert mounted_client.post("/mcp/").status_code == 403
    assert (
        mounted_client.post("/mcp/", headers={"X-Marketplace-CSRF": "1"}).status_code
        == 204
    )
    assert (
        mounted_client.post(
            "/mcp/", headers={"Origin": ORIGIN, "Sec-Fetch-Site": "cross-site"}
        ).status_code
        == 403
    )
    protocol_spy.assert_awaited_once()


@pytest.fixture
def authenticated_store(monkeypatch):
    # Keep real credential validation and grants; replace persistence and the existing invocation sink only.
    db = MagicMock()
    user = User(id=7, role="guest", is_disabled=False, session_version=0)
    agent = ExternalAgent(
        id=8,
        name="Independent reader",
        description="Read Source metadata",
        domain_id=3,
        domain_role="reader",
        enabled=True,
        permissions=["source_system_get"],
    )
    token = ExternalAgentToken(
        id=9, created_by_id=7, revoked_at=None, expires_at=None, agent=agent
    )
    db.get.return_value = user
    db.scalar.return_value = token
    sessions = MagicMock()
    sessions.return_value.__enter__.return_value = db
    monkeypatch.setattr(service, "SessionLocal", sessions)
    from contextlib import nullcontext

    monkeypatch.setattr(
        service, "invocation_log", lambda *args, **kwargs: nullcontext()
    )
    operation = MagicMock(
        return_value=SourceSystemSearchItem(
            id=3,
            code="source",
            name="Source",
            source_type="postgresql",
            description=None,
            environment=None,
            is_active=True,
            application_owner=None,
            asset_count=0,
            created_at=datetime(2026, 1, 1),
            updated_at=datetime(2026, 1, 1),
            url="/#source-systems/3",
        )
    )
    monkeypatch.setattr(service, "get_source_system", operation)
    return user, agent, token, operation


def tool_call(client, session, headers, path="/mcp/", *, envelope=False):
    # This calls a registered tool through the real mounted protocol, not the Origin helper directly.
    from tests.mcp.test_mcp_contract_audit import response_body

    response = client.post(
        path,
        headers={"Mcp-Session-Id": session, **headers},
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "source_system_get",
                "arguments": {"input": {"source_system_id": 3}},
            },
        },
    )
    body = response_body(response)
    return body if envelope else body["result"]


@pytest.mark.parametrize("kind", ["human", "agent"])
@pytest.mark.parametrize("origin", [None, ORIGIN])
@pytest.mark.parametrize("path", ["/mcp/", "/api/mcp/"])
def test_human_and_independent_agent_flow(
    mounted_client, authenticated_store, kind, origin, path
):
    # Browser and independent identities retain their established credential precedence and permissions.
    session = initialize(mounted_client, path)
    headers = {}
    if origin is not None:
        headers["Origin"] = origin
    if kind == "human":
        mounted_client.cookies.set("marketplace_session", create_session_token(7))
        headers["X-Marketplace-CSRF"] = "1"
    else:
        headers["Authorization"] = "Bearer mkt_" + "a" * 43
    result = tool_call(mounted_client, session, headers, path)
    assert not result.get("isError")
    assert result["structuredContent"]["id"] == 3
    authenticated_store[3].assert_called_once()


@pytest.mark.parametrize(
    "denial",
    [
        "anonymous",
        "disabled-user",
        "revoked-user",
        "disabled-agent",
        "revoked-token",
        "missing-grant",
        "object-denial",
        "bad-bearer-with-cookie",
    ],
)
def test_origin_approval_never_replaces_authorization(
    mounted_client, authenticated_store, denial
):
    # An approved Origin grants no principal identity, tool permission or object access.
    user, agent, token, operation = authenticated_store
    session = initialize(mounted_client)
    headers = {"Origin": ORIGIN}
    if denial in {"disabled-user", "revoked-user"}:
        mounted_client.cookies.set("marketplace_session", create_session_token(7))
        user.is_disabled = denial == "disabled-user"
        user.session_version = int(denial == "revoked-user")
    elif denial != "anonymous":
        headers["Authorization"] = "Bearer mkt_" + "a" * 43
        if denial == "disabled-agent":
            agent.enabled = False
        elif denial == "revoked-token":
            token.revoked_at = datetime(2026, 1, 1)
        elif denial == "missing-grant":
            agent.permissions = []
        elif denial == "object-denial":
            operation.side_effect = HTTPException(403, "Private object detail")
        else:
            headers["Authorization"] = "Bearer invalid"
            mounted_client.cookies.set("marketplace_session", create_session_token(7))
    result = tool_call(
        mounted_client, session, headers, envelope=denial == "missing-grant"
    )
    if denial == "missing-grant":
        assert result["error"] == {
            "code": -32602,
            "message": "Tool not found or not available.",
        }
        assert "result" not in result
    else:
        assert result["isError"] is True
    assert "Private object detail" not in json.dumps(result)
    if denial != "object-denial":
        operation.assert_not_called()


def test_non_mcp_routes_are_not_subject_to_mcp_allowlists(mounted_client):
    # Health and ordinary auth entry points do not inherit MCP-only Host/Origin restrictions.
    assert (
        mounted_client.get(
            "/health",
            headers={"Origin": "https://evil.example", "Host": "other.example"},
        ).status_code
        == 200
    )
    headers = {"Origin": "https://evil.example", "Host": "other.example"}
    assert mounted_client.get("/auth/providers", headers=headers).status_code == 200
    for path in ("/auth/oidc/login", "/auth/oidc/callback"):
        expected = mounted_client.get(path, follow_redirects=False).status_code
        assert expected not in {403, 421}
        assert (
            mounted_client.get(
                path, headers=headers, follow_redirects=False
            ).status_code
            == expected
        )


@pytest.mark.parametrize(
    "name,value",
    [
        ("MCP_ALLOWED_ORIGINS", '["*"]'),
        ("MCP_ALLOWED_ORIGINS", '["null"]'),
        ("MCP_ALLOWED_ORIGINS", '["https://example.test/"]'),
        ("MCP_ALLOWED_ORIGINS", '["https://example.test?"]'),
        ("MCP_ALLOWED_ORIGINS", '["http://[::1]junk"]'),
        ("MCP_ALLOWED_ORIGINS", '["https://example.test:99999"]'),
        ("MCP_ALLOWED_HOSTS", '["*.example.test"]'),
        ("MCP_ALLOWED_HOSTS", '["http://example.test"]'),
        ("MCP_ALLOWED_HOSTS", '["example.test:"]'),
        ("MCP_ALLOWED_HOSTS", '["example.test@evil.example"]'),
        ("MCP_ALLOWED_HOSTS", "[]"),
        ("MCP_ALLOWED_HOSTS", '"example.test"'),
        ("MCP_ALLOWED_HOSTS", "not-json"),
    ],
)
def test_invalid_http_configuration_fails_safely(monkeypatch, name, value):
    # Configuration errors must be actionable without reflecting a credential-bearing URL.
    monkeypatch.setenv(name, value)
    with pytest.raises(
        RuntimeError, match="Invalid Marketplace MCP configuration"
    ) as error:
        load_mcp_settings()
    assert value not in str(error.value)


def test_production_requires_explicit_http_allowlists(monkeypatch):
    # A production process cannot silently inherit the development loopback policy.
    monkeypatch.setenv("ENV", "PRODUCTION")
    for name in ("MCP_ALLOWED_HOSTS", "MCP_ALLOWED_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="Production requires both"):
        load_mcp_settings()
    monkeypatch.setenv("MCP_ALLOWED_HOSTS", '["marketplace.example"]')
    with pytest.raises(RuntimeError, match="Production requires both"):
        load_mcp_settings()
    monkeypatch.setenv("MCP_ALLOWED_ORIGINS", json.dumps([ORIGIN]))
    assert load_mcp_settings().allowed_origins == (ORIGIN,)
