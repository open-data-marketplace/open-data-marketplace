"""Source-name and Application-owner searches use real MySQL catalogue metadata."""

import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import delete

from app.agent import service as agent_service
from app.agent import tools as agent_tools
from app.core.database.session import SessionLocal, engine
from app.mcp import service
from app.mcp.schemas import SearchSourceSystemsInput
from app.semantic_index.retrieval.schemas import RetrievalContext
from app.source_systems.model import SourceSystem
from app.users.model import User
from tests.agent.test_agent import message, setup_run, state
from tests.agent_fakes import ScriptedModel

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def world():
    # Separate committed sessions exercise the same boundary used by native tools and MCP.
    with SessionLocal() as db:
        key = uuid4().hex
        owner = User(
            username=f"source-owner-{key}",
            firstname="Ada",
            lastname=f"Lovelace{key}",
            password="unused",
            email="owner@example.test",
        )
        other = User(
            username=f"source-other-{key}",
            firstname="Ada",
            lastname=f"Lovelace{key}",
            password="unused",
            email="other@example.test",
        )
        db.add_all([owner, other])
        db.flush()
        systems = [
            SourceSystem(
                code=f"source-{key}-{i}",
                name=f"Source {key} {i}%_CRM",
                source_type="test",
                description=f"Catalogue {i}",
                application_owner_id=owner.id
                if i == 0
                else other.id
                if i == 1
                else None,
                is_active=i != 1,
            )
            for i in range(3)
        ]
        db.add_all(systems)
        db.commit()
        try:
            yield db, owner, other, systems, key
        finally:
            db.rollback()
            db.execute(
                delete(SourceSystem).where(SourceSystem.id.in_([s.id for s in systems]))
            )
            db.delete(other)
            db.delete(owner)
            db.commit()


def test_search_source_name_owner_combinations_and_pagination(world):
    # Duplicate owner names return both systems, while login names identify an assigned owner.
    db, owner, other, systems, key = world

    def search(**filters):
        # All results remain inside this fixture's unique Source system namespace.
        return service.search_source_systems(
            SearchSourceSystemsInput(**filters), db, owner
        )

    result = search(application_owner_name=f"Ada Lovelace{key}")
    assert {item.id for item in result.items} == {s.id for s in systems[:2]}
    assert [item.is_active for item in result.items] == [True, False]
    assert result.items[0].application_owner is not None
    assert result.items[0].application_owner.user_id == owner.id
    assert result.items[1].application_owner is not None
    assert result.items[1].application_owner.user_id == other.id
    assert search(application_owner_name=owner.username).items[0].id == systems[0].id
    assert len(search(application_owner_name=f"Lovelace{key}").items) == 2
    assert not search(
        source_system_name=systems[2].name, application_owner_name=owner.username
    ).items
    assert not search(source_system_name=f"unknown-{key}").items
    pages = [search(source_system_name=key, limit=1, offset=i) for i in range(4)]
    assert [p.items[0].id for p in pages[:3]] == [s.id for s in systems]
    assert [p.pagination.has_more for p in pages] == [True, True, False, False]
    assert pages[2].items[0].application_owner is None
    assert pages[0].items[0].asset_count == 0
    assert pages[0].items[0].url.endswith(f"#source-systems/{systems[0].id}")
    assert not pages[3].items and pages[3].pagination.total == 3
    assert len(search(source_system_name=f"{key} 0%_").items) == 1
    assert not search(source_system_name=f"{key} %x_").items
    assert not (
        {"connection", "password", "email", "external_url"}
        & pages[0].items[0].model_dump().keys()
    )


def test_native_source_search_and_current_history_sources(world):
    # Native search rechecks identities and disappearing systems cannot survive as historical citations.
    db, owner, _other, systems, key = world
    principal = RetrievalContext(principal_id=owner.id)
    sources, response = agent_tools.source_system_search(
        SearchSourceSystemsInput(source_system_name=key), principal
    )
    assert [s.entity_id for s in sources] == [s.id for s in systems]
    assert [s.status for s in sources] == ["active", "inactive", "active"]
    assert response.items[0].description == sources[0].description
    db.delete(systems[0])
    db.commit()
    assert not agent_tools.load_sources([("source_system", systems[0].id)], principal)


def test_sdk_source_search_emits_valid_citations(world, monkeypatch):
    # Execute the real registered SDK tool and final citation revalidation against MySQL.
    _db, owner, _other, systems, key = world
    ctx, turn = state(), message()
    ctx.principal = RetrievalContext(principal_id=owner.id)
    setup_run(monkeypatch, ctx, turn)
    monkeypatch.setattr(agent_service, "load_sources", agent_tools.load_sources)
    model = ScriptedModel(
        [
            (
                "source_system_search",
                {"input": {"application_owner_name": owner.username}},
            ),
            (
                "answer",
                f"The recorded source is {systems[0].name} [source_system:{systems[0].id}].",
            ),
        ]
    )

    async def scenario():
        # Streaming must deliver a clickable current Source system after the tool completes.
        return [
            event
            async for event in agent_service.stream_message(ctx, turn, model=model)
        ]

    events = asyncio.run(scenario())
    assert events[-1].type == "message_completed", events
    assert events[-1].sources[0].entity_type == "source_system"
    assert events[-1].sources[0].entity_id == systems[0].id


def test_mcp_http_source_search_requires_auth_and_returns_safe_metadata(world):
    # Use the actual Streamable HTTP protocol to verify authentication and serialized tool results.
    import json

    from fastapi.testclient import TestClient

    from app.core.security import create_session_token
    from app.mcp.tools import mcp

    _db, owner, _other, systems, _key = world

    def body(response):
        # Streamable HTTP may return either a JSON envelope or a server-sent event.
        assert response.status_code == 200, response.text
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return json.loads(
            next(
                line[6:]
                for line in response.text.splitlines()
                if line.startswith("data: ")
            )
        )

    with TestClient(mcp.http_app(path="/"), base_url="http://localhost") as client:
        headers = {"Accept": "application/json, text/event-stream"}
        initialized = client.post(
            "/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "source-search-test", "version": "1"},
                },
            },
        )
        body(initialized)
        headers["Mcp-Session-Id"] = initialized.headers["Mcp-Session-Id"]
        client.post(
            "/",
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        arguments = {"input": {"application_owner_name": owner.username}}
        request = {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "source_system_search", "arguments": arguments},
        }
        assert body(client.post("/", headers=headers, json=request))["result"][
            "isError"
        ]
        client.cookies.set(
            "marketplace_session",
            create_session_token(owner.id, session_version=owner.session_version),
        )
        request["id"] = 3
        result = body(client.post("/", headers=headers, json=request))["result"]
        assert not result.get("isError"), result
        metadata = result["structuredContent"]
        assert metadata["pagination"]["total"] == 1
        item = metadata["items"][0]
        assert item["id"] == systems[0].id
        assert item["application_owner"]["user_id"] == owner.id
        assert item["url"].endswith(f"#source-systems/{systems[0].id}")
        assert "password" not in json.dumps(metadata) and "email" not in json.dumps(
            metadata
        )
