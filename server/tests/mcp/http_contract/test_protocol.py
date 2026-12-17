"""Exercise the mounted SDK's Streamable HTTP lifecycle on real sockets."""

import asyncio
import json

import httpx
import pytest
from mcp.shared.exceptions import MCPError

from app.core.rate_limiting import request_throttle
from tests.external_applications.http_contract.conftest import register
from tests.external_applications.http_contract.support import Credential, status

LEGACY_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")


def rpc(response):
    # Streamable HTTP permits a JSON response or a request-scoped SSE result.
    if response.headers["content-type"].startswith("application/json"):
        return response.json()
    return json.loads(
        next(
            line[6:] for line in response.text.splitlines() if line.startswith("data: ")
        )
    )


@pytest.mark.parametrize("version", (*LEGACY_VERSIONS, "1900-01-01"))
def test_legacy_negotiation_and_session_authentication(marketplace, version):
    # Each request must supply its own identity even when using a negotiated session ID.
    with httpx.Client(
        base_url=marketplace.url,
        trust_env=False,
        timeout=15,
        headers={"Host": "127.0.0.1", "Accept": "application/json, text/event-stream"},
    ) as client:
        endpoint = "/mcp/"
        credential = {"Authorization": f"Bearer {marketplace.profiles['narrow'].token}"}
        reply = client.post(
            endpoint,
            headers=credential,
            json={
                "jsonrpc": "2.0",
                "id": "init",
                "method": "initialize",
                "params": {
                    "protocolVersion": version,
                    "capabilities": {},
                    "clientInfo": {"name": "acceptance", "version": "1"},
                },
            },
        )
        status(reply, 200)
        data = rpc(reply)
        assert data["id"] == "init" and data["jsonrpc"] == "2.0"
        assert "tools" in data["result"]["capabilities"]
        negotiated = data["result"]["protocolVersion"]
        assert negotiated == (version if version in LEGACY_VERSIONS else "2025-11-25")
        client.headers.update(
            {
                "MCP-Protocol-Version": negotiated,
                "Mcp-Session-Id": reply.headers["Mcp-Session-Id"],
            }
        )
        announced = client.post(
            endpoint,
            headers=credential,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        status(announced, 202)
        assert not announced.content

        def request(method, **params):
            # Use named request IDs so assertion failures identify the protocol operation.
            return {"jsonrpc": "2.0", "id": method, "method": method, "params": params}

        for method, result_name in (
            ("resources/list", "resources"),
            ("resources/templates/list", "resourceTemplates"),
            ("prompts/list", "prompts"),
        ):
            response = client.post(endpoint, headers=credential, json=request(method))
            status(response, 200)
            body = rpc(response)
            assert body["id"] == method and body["result"][result_name] == []
            assert not body["result"].get("nextCursor")
        for method, parameters in (
            ("resources/read", {"uri": "odm-test://example.test/unregistered"}),
            ("prompts/get", {"name": "unregistered"}),
            ("marketplace/unavailable", {}),
        ):
            response = client.post(
                endpoint, headers=credential, json=request(method, **parameters)
            )
            status(response, 200)
            body = rpc(response)
            assert body["id"] == method and isinstance(body["error"]["code"], int)

        discovered = client.post(
            endpoint, headers=credential, json=request("tools/list")
        )
        assert [tool["name"] for tool in rpc(discovered)["result"]["tools"]] == [
            "use_case_get"
        ]
        other = {"Authorization": f"Bearer {marketplace.profiles['none'].token}"}
        assert (
            rpc(client.post(endpoint, headers=other, json=request("tools/list")))[
                "result"
            ]["tools"]
            == []
        )
        call = request(
            "tools/call", name="use_case_get", arguments={"input": {"use_case_id": 1}}
        )
        assert (
            rpc(client.post(endpoint, headers=other, json=call))["error"]["code"]
            == -32602
        )
        assert rpc(client.post(endpoint, json=call))["result"]["isError"]
        malformed = client.post(
            endpoint,
            headers={**credential, "Content-Type": "application/json"},
            content="{",
        )
        status(malformed, 400)
        assert rpc(malformed)["error"]["code"] == -32700

        status(client.delete(endpoint, headers=credential), 200)
        expired = client.post(endpoint, headers=credential, json=request("tools/list"))
        status(expired, 404)


def test_stateless_clients_and_protected_http_boundaries(marketplace):
    # Two concurrent SDK connections see their own live permissions and empty resource/prompt catalogues.
    async def verify():
        async with (
            marketplace.connect("narrow", mode="2026-07-28") as discovery,
            marketplace.connect("none", mode="2026-07-28", prefix="/api") as empty,
        ):
            assert discovery.protocol_version == empty.protocol_version == "2026-07-28"
            names, denied = await asyncio.gather(
                discovery.list_tools(), empty.list_tools()
            )
            assert [tool.name for tool in names] == ["use_case_get"]
            assert not denied
            assert await discovery.list_resources() == []
            assert await discovery.list_resource_templates() == []
            assert await discovery.list_prompts() == []
            with pytest.raises(MCPError) as error:
                await empty.call_tool_mcp("use_case_get", {"input": {"use_case_id": 1}})
            assert error.value.code == -32602

    asyncio.run(verify())
    with httpx.Client(base_url=marketplace.url, trust_env=False) as client:
        for route in ("/mcp/", "/api/mcp/"):
            status(
                client.post(
                    route,
                    headers={"Host": "127.0.0.1", "Origin": "https://example.test"},
                ),
                403,
            )
            status(client.post(route, headers={"Host": "example.test"}), 421)


def test_token_types_and_administration_stay_separate(marketplace, api_owner):
    # An Application API token and an agent token each remain in their own caller boundary.
    _, _, domain, _ = api_owner
    external = register(marketplace.admin, domain.id, {"asset_read"})
    marketplace.profiles["application"] = Credential(
        external.application_id, external.token_id, external.token
    )

    async def verify():
        async with marketplace.connect("application") as client:
            with pytest.raises(MCPError) as error:
                await client.list_tools()
            assert error.value.code == -32600

    asyncio.run(verify())
    agent = marketplace.profiles["all"]
    with httpx.Client(
        base_url=marketplace.url,
        trust_env=False,
        headers={"Authorization": f"Bearer {agent.token}"},
    ) as client:
        for endpoint in (
            "/admin/external-agents",
            "/admin/external-agent-tokens",
            "/admin/external-applications",
            "/application/assets",
        ):
            status(client.get(endpoint), 401)


def test_direct_and_proxy_mounts_share_a_bounded_rate_limit(marketplace, monkeypatch):
    # Keep the production limiter on and exhaust a deliberately small test quota.
    monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "2")
    request_throttle.cache_clear()
    with httpx.Client(
        base_url=marketplace.url,
        trust_env=False,
        headers={
            "Host": "127.0.0.1",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {marketplace.profiles['narrow'].token}",
        },
    ) as client:
        payload = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "acceptance", "version": "1"},
            },
        }
        status(client.post("/mcp/", json=payload), 200)
        status(client.post("/api/mcp/", json=payload), 200)
        blocked = client.post("/mcp/", json=payload)
        status(blocked, 429)
        assert 1 <= int(blocked.headers["retry-after"]) <= 60
