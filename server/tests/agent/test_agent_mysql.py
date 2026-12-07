"""Sequential end-to-end SDK, API and persistence tests on an isolated PostgreSQL 8 database."""
# ruff: noqa: F811

import asyncio
import os
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr, TypeAdapter

from app.agent import conversations
from app.agent.model import AgentMessage
from app.agent.schemas import ChatRequest
from app.agent.service import authorized_history, stream_message
from app.agent.settings import AgentSettings
from app.agent.tools import AgentContext, details, relationships
from app.business_values.model import BusinessValue
from app.business_values.schemas import BusinessValueResponse
from app.core.database.session import SessionLocal, engine
from app.core.security import create_session_token
from app.main import app
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.retrieval.factory import get_retrieval_service
from app.semantic_index.retrieval.fakes import SyntheticEmbedding
from tests.agent_fakes import ScriptedModel
from tests.semantic_index.indexing.test_semantic_worker_mysql import World, world  # noqa: F401
from tests.semantic_index.retrieval.test_retrieval_mysql import configured, reader  # noqa: F401

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test")
    or engine.dialect.name != "postgresql",
    reason="requires migrated isolated PostgreSQL 8 *_test database",
)


def test_sdk_hybrid_followup_and_mysql_persistence(world: World, reader: int):
    async def scenario():
        # Real hybrid retrieval executes against MySQL and synthetic vectors via embed_query.
        retrieval, principal, _ = await configured(world, reader)
        conversation = conversations.create(reader)
        settings = AgentSettings()
        question = ChatRequest(message="Find customer churn data", request_id=uuid4())
        first = conversations.begin(conversation.id, reader, question, settings)
        ctx = AgentContext(
            principal, conversation.id, "mysql-test", retrieval, settings
        )
        answer = f"Customer 360 provides customer information [data_product:{world.product}]."
        model = ScriptedModel(
            [
                (
                    "data_management_search",
                    {
                        "query": "customer churn",
                        "entity_types": ["data_product", "use_case"],
                        "limit": 10,
                        "domain_ids": None,
                    },
                ),
                ("data_product_get", {"entity_id": world.product}),
                ("answer", answer),
            ]
        )
        events = [event async for event in stream_message(ctx, first, model)]
        assert events[-1].type == "message_completed", events
        restored = conversations.read(conversation.id, reader)
        assert len(restored.turns) == 1 and restored.turns[0].answer == answer
        assert restored.turns[0].status == "completed"
        with pytest.raises(HTTPException) as duplicate:
            conversations.begin(conversation.id, reader, question, settings)
        assert duplicate.value.status_code == 409
        followup = conversations.begin(
            conversation.id,
            reader,
            ChatRequest(message="Are there existing use cases?", request_id=uuid4()),
            settings,
        )
        second = AgentContext(
            principal, conversation.id, "followup-test", retrieval, settings
        )
        model = ScriptedModel(
            [
                (
                    "find_related_entities",
                    {
                        "entity_type": "data_product",
                        "entity_id": world.product,
                        "direction": "both",
                        "relationship_types": ["data_product_use_case"],
                    },
                ),
                (
                    "answer",
                    f"Reuse Customer Retention Analysis [use_case:{world.use_case}].",
                ),
            ]
        )
        events = [event async for event in stream_message(second, followup, model)]
        assert events[-1].type == "message_completed", events
        assert "Find customer churn data" in str(model.inputs[0])
        assert any(item.entity_id == world.use_case for item in events[-1].sources)
        assert len(conversations.read(conversation.id, reader).turns) == 2
        assert isinstance(retrieval.vector.embedding, SyntheticEmbedding)
        assert retrieval.vector.embedding.query_calls
        print(
            "MySQL question → Agents SDK → hybrid search → synthetic embed_query → vector/MySQL candidates → authoritative context → detail tool → fake model response → sources → completed stream → MySQL persisted → curated follow-up"
        )

    asyncio.run(scenario())


def test_conversation_isolation_overlap_expiry_and_reauthorization(
    world: World, reader: int
):
    async def scenario():
        # Foreign owners see neither titles nor messages, and crashed claims expire safely.
        retrieval, principal, _ = await configured(world, reader)
        conversation = conversations.create(reader)
        assert not any(
            row.id == conversation.id for row in conversations.listing(world.user)
        )
        with pytest.raises(HTTPException) as denied:
            conversations.read(conversation.id, world.user)
        assert denied.value.status_code == 404
        settings = AgentSettings()
        request = ChatRequest(message="First", request_id=uuid4())
        first = conversations.begin(conversation.id, reader, request, settings)
        with pytest.raises(HTTPException):
            conversations.begin(
                conversation.id,
                reader,
                ChatRequest(message="Overlapping", request_id=uuid4()),
                settings,
            )
        with SessionLocal() as db, db.begin():
            db.get_one(AgentMessage, first.id).expires_at = (
                conversations.now() - timedelta(seconds=1)
            )
        assert (
            conversations.read(conversation.id, reader).turns[0].status == "cancelled"
        )
        second = conversations.begin(
            conversation.id,
            reader,
            ChatRequest(message="Retry", request_id=uuid4()),
            settings,
        )
        conversations.finish(
            conversation.id, reader, second.id, "No matches", [], False, "completed"
        )
        conversations.finish(
            conversation.id,
            reader,
            second.id,
            "Duplicated answer",
            [],
            False,
            "completed",
        )
        assert (
            conversations.read(conversation.id, reader).turns[-1].answer == "No matches"
        )
        # A domain restriction excludes an otherwise valid source at detail and graph boundaries.
        restricted = principal.model_copy(
            update={"authorized_domain_ids": frozenset({2147483647})}
        )
        with pytest.raises(HTTPException):
            details(Entity.DATA_PRODUCT, world.product, restricted)
        with pytest.raises(HTTPException):
            relationships(
                Entity.DATA_PRODUCT, world.product, "both", None, restricted, 10
            )
        original_sources, _ = details(Entity.DATA_PRODUCT, world.product, principal)
        third = conversations.begin(
            conversation.id,
            reader,
            ChatRequest(message="Details", request_id=uuid4()),
            settings,
        )
        conversations.finish(
            conversation.id,
            reader,
            third.id,
            "Secret prose",
            original_sources,
            False,
            "completed",
        )
        history = await authorized_history(
            conversations.read(conversation.id, reader),
            AgentContext(
                restricted, conversation.id, "restricted", retrieval, settings
            ),
        )
        assert "Secret prose" not in history.turns[-1].answer
        assert not history.turns[-1].sources

    asyncio.run(scenario())


def test_chat_api_ownership_validation_stream_and_provider_unavailable(
    world: World, reader: int, monkeypatch
):
    retrieval, _, _ = asyncio.run(configured(world, reader))
    # Authenticate through the real cookie dependency while substituting only the provider model.
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    client.cookies.set("marketplace_session", create_session_token(reader))
    app.dependency_overrides[get_retrieval_service] = lambda: retrieval
    monkeypatch.setattr(
        "app.agent.router.agent_settings",
        lambda: AgentSettings(api_key=SecretStr("test-only")),
    )
    # Restore the actual state mapping after both available and unavailable provider checks.
    monkeypatch.setitem(
        app.state._state,
        "agent_model",
        ScriptedModel([("answer", "No suitable matches were found.")]),
    )
    try:
        response = client.post("/agent/conversations")
        assert response.status_code == 201
        identifier = response.json()["id"]
        assert client.get("/agent/diagnostics").status_code == 403
        invalid = client.post(
            f"/agent/conversations/{identifier}/messages",
            json={"message": "   ", "request_id": str(uuid4())},
        )
        assert invalid.status_code == 422
        response = client.post(
            f"/agent/conversations/{identifier}/messages",
            json={"message": "Find data", "request_id": str(uuid4())},
        )
        assert response.status_code == 200, response.text
        assert (
            "event: message_started" in response.text
            and "event: message_completed" in response.text
        )
        assert (
            client.get(f"/agent/conversations/{identifier}").json()["turns"][0][
                "status"
            ]
            == "completed"
        )
        client.cookies.set("marketplace_session", create_session_token(world.user))
        diagnostic = client.get("/agent/diagnostics")
        assert diagnostic.status_code == 200
        assert "data_management_search" in diagnostic.json()["registered_tools"]
        assert client.get(f"/agent/conversations/{identifier}").status_code == 404
        assert (
            client.post(
                f"/agent/conversations/{identifier}/messages",
                json={"message": "Find data", "request_id": str(uuid4())},
            ).status_code
            == 404
        )
        client.cookies.set("marketplace_session", create_session_token(reader))
        monkeypatch.setitem(app.state._state, "agent_model", None)
        unavailable = client.post(
            f"/agent/conversations/{identifier}/messages",
            json={"message": "Find data", "request_id": str(uuid4())},
        )
        assert unavailable.status_code == 503
        client.cookies.clear()
        assert client.get("/agent/conversations").status_code == 401
    finally:
        app.dependency_overrides.pop(get_retrieval_service, None)
        client.close()


@pytest.mark.skipif(
    os.environ.get("RUN_AGENT_OPENAI_SMOKE") != "1",
    reason="explicit real-provider opt-in required",
)
def test_real_openai_discovery_smoke(world: World, reader: int):
    from app.agent.providers import generation_provider
    from app.agent.settings import agent_settings

    async def scenario():
        # Explicitly enabled only: approved synthetic records are sent to the configured provider.
        settings = agent_settings()
        assert settings.ready and settings.api_key
        retrieval, principal, _ = await configured(world, reader)
        conversation = conversations.create(reader)
        message = conversations.begin(
            conversation.id,
            reader,
            ChatRequest(
                message="Find Customer 360. Use data_management_search and explain the result with a source citation.",
                request_id=uuid4(),
            ),
            settings,
        )
        ctx = AgentContext(
            principal, conversation.id, "openai-smoke", retrieval, settings
        )
        provider = generation_provider(settings)
        async with provider.async_client() as client:
            events = [
                event
                async for event in stream_message(
                    ctx, message, provider.agent_model(client)
                )
            ]
        assert events[-1].type == "message_completed", events[-1].type
        assert events[-1].sources and events[-1].text
        assert any(event.type == "tool_completed" for event in events)
        assert (
            conversations.read(conversation.id, reader).turns[-1].status == "completed"
        )

    asyncio.run(scenario())


def test_detail_tools_expose_only_authoritative_business_context(
    world: World, reader: int
):
    # Every supported detail tool supplies modeled fields without owner contact data.
    with SessionLocal() as db:
        db.add(
            BusinessValue(
                use_case_id=world.use_case,
                name="Improved retention planning",
                value_type="QUALITATIVE",
                category="CUSTOMER_EXPERIENCE",
                frequency="ONE_OFF",
                impact="MEDIUM",
                source="AI_GENERATED",
            )
        )
        db.commit()
    _, principal, _ = asyncio.run(configured(world, reader))
    product_sources, product = details(Entity.DATA_PRODUCT, world.product, principal)
    assert product_sources[0].url == f"#products/{world.product}"
    assert product["update_frequency"] == "daily"
    assert "email" not in str(product)
    use_case_sources, use_case = details(Entity.USE_CASE, world.use_case, principal)
    assert use_case_sources[0].entity_type == Entity.USE_CASE
    assert use_case["business_objective"] == "Behoud klanten."
    benefits = TypeAdapter(list[BusinessValueResponse]).validate_python(
        use_case["business_values"]
    )
    assert benefits[0].name == "Improved retention planning"
    assert benefits[0].estimated_value is None
    assert benefits[0].source == "AI_GENERATED"
    assert use_case["business_values_truncated"] is False
    term_sources, term = details(Entity.BUSINESS_TERM, world.term, principal)
    assert "Draft private definition" not in (term_sources[0].description or "")
    synonyms = term["synonyms"]
    assert isinstance(synonyms, list)
    assert "Verzekeringnemer" in synonyms
    assert term["glossary"] == {"id": world.glossary, "name": "Insurance"}


def test_delete_conversation_checks_ownership_and_cascades_messages(
    world: World, reader: int
):
    from sqlalchemy import func, select

    # Foreign users cannot delete a chat; removing an owned chat erases its running turns too.
    conversation = conversations.create(reader)
    turn = conversations.begin(
        conversation.id,
        reader,
        ChatRequest(message="Remove this verification chat", request_id=uuid4()),
        AgentSettings(),
    )
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    try:
        path = f"/agent/conversations/{conversation.id}"
        assert client.delete(path).status_code == 401
        client.cookies.set("marketplace_session", create_session_token(world.user))
        assert client.delete(path).status_code == 404
        assert conversations.read(conversation.id, reader).turns[0].id == turn.id
        client.cookies.set("marketplace_session", create_session_token(reader))
        response = client.delete(path)
        assert response.status_code == 204 and response.content == b""
        assert client.get(path).status_code == 404
        assert client.delete(path).status_code == 404
        with SessionLocal() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(AgentMessage)
                    .where(AgentMessage.conversation_id == conversation.id)
                )
                == 0
            )
        # A late stream cleanup cannot recreate a deleted conversation or message.
        conversations.finish(
            conversation.id, reader, turn.id, "Late answer", [], False, "completed"
        )
        assert not any(
            item.id == conversation.id for item in conversations.listing(reader)
        )
    finally:
        client.close()


def test_clean_all_conversations_is_owner_scoped_and_cascades(
    world: World, reader: int
):
    # Clear even chats beyond the listing limit without affecting another owner's history.
    from sqlalchemy import func, select

    foreign = conversations.create(world.user)
    chats = [conversations.create(reader) for _ in range(101)]
    turn = conversations.begin(
        chats[0].id,
        reader,
        ChatRequest(message="Clean all verification", request_id=uuid4()),
        AgentSettings(),
    )
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    try:
        assert client.delete("/agent/conversations").status_code == 401
        client.cookies.set("marketplace_session", create_session_token(reader))
        response = client.delete("/agent/conversations")
        assert response.status_code == 204 and response.content == b""
        assert conversations.listing(reader) == []
        assert conversations.read(foreign.id, world.user).id == foreign.id
        with SessionLocal() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(AgentMessage)
                    .where(AgentMessage.id == turn.id)
                )
                == 0
            )
        for chat in chats:
            with pytest.raises(HTTPException):
                conversations.read(chat.id, reader)
        assert client.delete("/agent/conversations").status_code == 204
    finally:
        client.close()
