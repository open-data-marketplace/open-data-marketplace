"""An independently issued agent connects through real Streamable HTTP and current authority."""

import asyncio
import json
import socket
from contextlib import asynccontextmanager
from threading import Thread
from time import monotonic, sleep

import httpx2
import pytest
import uvicorn
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from mcp.shared.exceptions import MCPError
from sqlalchemy import select

from app import main
from app.core.database.session import engine, get_db
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.external_agents.model import AgentInvocation, ExternalAgent
from app.mcp.http import McpOriginProtection
from app.users.model import User
from tests.mcp.test_search_pool_postgresql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL *_test database",
)


@pytest.fixture
def live_marketplace(monkeypatch, world):
    # Run the production HTTP middleware and MCP lifespan on loopback; unrelated background workers stay off.
    origin = "http://marketplace.example"
    for middleware in main.app.user_middleware:
        if middleware.cls is McpOriginProtection:
            monkeypatch.setattr(
                middleware,
                "kwargs",
                {
                    "mcp_path": "/mcp/",
                    "allowed_hosts": ("marketplace.example",),
                    "allowed_origins": (origin,),
                },
            )
    monkeypatch.setattr(main.app, "middleware_stack", None)

    @asynccontextmanager
    async def transport_lifespan(app):
        # The real MCP session manager owns connection startup and shutdown on the server's event loop.
        async with main.mcp_app.lifespan(app):
            yield

    def isolated_db():
        # Administration and credential authentication share the same disposable PostgreSQL catalogue.
        with world.sessions() as db:
            yield db

    monkeypatch.setattr(main.app.router, "lifespan_context", transport_lifespan)
    previous = main.app.dependency_overrides.copy()
    main.app.dependency_overrides[get_db] = isolated_db
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(main.app, log_config=None, access_log=False))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 10
        while not server.started and thread.is_alive() and monotonic() < deadline:
            sleep(0.01)
        assert server.started, "Isolated MCP HTTP server failed to start"
        yield (
            f"http://127.0.0.1:{port}",
            {"Host": "marketplace.example", "Origin": origin},
        )
    finally:
        # Do not let a failed assertion leave a listener, worker or dependency override behind.
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(previous)
        assert not thread.is_alive(), "Isolated MCP HTTP server failed to stop"


@pytest.mark.parametrize("mode", ["legacy", "2026-07-28"])
def test_registered_external_agent_connects_and_reauthorizes(
    live_marketplace, world, mode
):
    # Registration, one-time issuance and a standard SDK connection use actual HTTP and real digest authentication.
    base, headers = live_marketplace
    with world.sessions.begin() as db:
        db.get_one(User, world.human_id).role = "admin"
        domain_id = db.get_one(ExternalAgent, world.agent_id).domain_id

    async def scenario():
        # A browser cookie manages credentials; the independent MCP client has only its bearer token.
        async with httpx2.AsyncClient(
            base_url=base,
            headers=headers,
            cookies={
                SESSION_COOKIE: create_session_token(world.human_id),
            },
            timeout=10,
        ) as admin:
            configuration = {
                "name": "Protocol connection agent",
                "description": "SDK integration regression",
                "domain_id": domain_id,
                "domain_role": "reader",
                "enabled": True,
                "permissions": ["use_case_get"],
            }
            registered = await admin.post("/admin/external-agents", json=configuration)
            assert registered.status_code == 201
            identity = registered.json()["id"]
            assert registered.json()["tokens"] == []
            issued = await admin.post(
                f"/admin/external-agents/{identity}/tokens", json={}
            )
            assert issued.status_code == 201
            credential = issued.json()
            inventory = await admin.get("/admin/external-agents")
            assert (
                credential["token"] not in inventory.text
                and "token_hash" not in inventory.text
            )

            def connection(secret):
                # No cookie or issuer identity is sent to MCP, and no LLM or external service is involved.
                return Client(
                    StreamableHttpTransport(
                        base + "/mcp/",
                        headers={
                            **headers,
                            "Authorization": "Bearer " + secret,
                        },
                    ),
                    timeout=10,
                    mode=mode,
                    cache=False,
                )

            async with connection(credential["token"]) as client:
                assert client.protocol_version == (
                    "2025-11-25" if mode == "legacy" else mode
                )
                assert [tool.name for tool in await client.list_tools()] == [
                    "use_case_get"
                ]
                result = await client.call_tool_mcp(
                    "use_case_get", {"input": {"use_case_id": world.item_id}}
                )
                assert (
                    not result.is_error
                    and result.structured_content["id"] == world.item_id
                )
                malformed = await client.call_tool_mcp(
                    "use_case_get", {"input": {"use_case_id": "SECRET"}}
                )
                assert (
                    malformed.is_error and "SECRET" not in malformed.model_dump_json()
                )
                for name in ("data_asset_get", "SECRET-UNKNOWN"):
                    with pytest.raises(MCPError) as error:
                        await client.call_tool_mcp(name, {"SECRET": "SECRET"})
                    assert error.value.code == -32602
                    assert error.value.message == "Tool not found or not available."
                # Existing sessions must observe permission changes without reconnecting.
                updated = await admin.put(
                    f"/admin/external-agents/{identity}",
                    json={**configuration, "permissions": []},
                )
                assert updated.status_code == 200
                assert await client.list_tools() == []
                with pytest.raises(MCPError) as error:
                    await client.call_tool_mcp(
                        "use_case_get", {"input": {"use_case_id": world.item_id}}
                    )
                assert error.value.code == -32602
                await admin.put(
                    f"/admin/external-agents/{identity}", json=configuration
                )
                rotated = await admin.post(
                    f"/admin/external-agent-tokens/{credential['id']}/rotate"
                )
                assert rotated.status_code == 201 or rotated.status_code == 200
                replacement = rotated.json()
                assert replacement["agent_id"] == identity
                rejected = await client.call_tool_mcp(
                    "use_case_get", {"input": {"use_case_id": world.item_id}}
                )
                assert rejected.is_error
                assert rejected.content[0].type == "text"
                assert (
                    json.loads(rejected.content[0].text)["code"]
                    == "authentication_required"
                )

            async with connection(replacement["token"]) as client:
                assert not (
                    await client.call_tool_mcp(
                        "use_case_get", {"input": {"use_case_id": world.item_id}}
                    )
                ).is_error
                revoked = await admin.delete(
                    f"/admin/external-agent-tokens/{replacement['id']}"
                )
                assert revoked.status_code == 204
                with pytest.raises(MCPError) as error:
                    await client.list_tools()
                assert error.value.code == -32600
                assert (
                    await client.call_tool_mcp(
                        "use_case_get", {"input": {"use_case_id": world.item_id}}
                    )
                ).is_error
            return identity, credential["id"], replacement["id"]

    identity, original, replacement = asyncio.run(scenario())
    with world.sessions() as db:
        receipts = list(
            db.scalars(select(AgentInvocation).order_by(AgentInvocation.id))
        )
        assert [(row.tool_name, row.status_code) for row in receipts] == [
            ("use_case_get", 200),
            ("data_asset_get", 403),
            ("unknown", 404),
            ("use_case_get", 403),
            ("use_case_get", 200),
        ]
        assert all(
            row.agent_id == identity
            and row.caller_kind == "agent"
            and row.username is None
            for row in receipts
        )
        assert [row.credential_id for row in receipts] == [original] * 4 + [replacement]
        assert "SECRET" not in str([row.tool_name for row in receipts])
