"""Concurrent chat streams leave a one-connection MySQL pool available for SQL work."""

import asyncio
from collections.abc import AsyncIterator, Generator
from dataclasses import dataclass
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, delete, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.agent import admission, conversations
from app.agent.schemas import AssistantPageContext, ChatEvent, ChatScope, ChatTurn
from app.agent.settings import AgentSettings
from app.agent.tools import AgentContext
from app.core.database.session import engine, get_db
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.main import app
from app.semantic_index.retrieval import factory
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test")
    or engine.dialect.name != "postgresql",
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@dataclass(frozen=True)
class StreamingPool:
    engine: Engine
    sessions: sessionmaker[Session]
    conversations: tuple[str, ...]
    owner_id: int


@pytest.fixture
def streaming_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[StreamingPool, None, None]:
    # Bound the pool to one connection so a retained authentication checkout is observable.
    isolated = create_engine(engine.url, pool_size=1, max_overflow=0, pool_timeout=1)
    sessions = sessionmaker(bind=isolated, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(factory, "SessionLocal", sessions)
    monkeypatch.setattr(conversations, "SessionLocal", sessions)
    monkeypatch.setattr(admission, "SessionLocal", sessions)
    monkeypatch.setattr(
        "app.agent.router.agent_settings",
        lambda: AgentSettings(api_key=SecretStr("test-only")),
    )
    monkeypatch.setitem(app.state._state, "agent_model", object())
    previous = app.dependency_overrides.copy()

    def request_session() -> None:
        # Streaming authentication owns its short session instead of requesting this dependency.
        pytest.fail("Streaming opened a request-scoped authentication session")

    app.dependency_overrides[get_db] = request_session
    app.dependency_overrides[factory.get_retrieval_service] = lambda: MagicMock()
    with sessions() as db:
        owner = User(
            username=f"stream-auth-{uuid4().hex}",
            password="unused",
            email="",
            role="guest",
        )
        db.add(owner)
        db.commit()
        owner_id = owner.id
    try:
        identifiers = tuple(conversations.create(owner_id).id for _ in range(2))
        yield StreamingPool(isolated, sessions, identifiers, owner_id)
    finally:
        # Remove only the test account; its conversations and messages cascade on deletion.
        try:
            with sessions() as db, db.begin():
                db.execute(delete(User).where(User.id == owner_id))
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(previous)
            isolated.dispose()


def test_two_streams_release_the_only_authentication_connection(
    streaming_pool: StreamingPool, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two active responses must leave the single pool connection available to other queries.
    pool = streaming_pool.engine.pool
    assert isinstance(pool, QueuePool)

    async def exercise() -> None:
        # Pause both generators after authentication and durable conversation setup finish.
        active = 0
        started, release = asyncio.Event(), asyncio.Event()

        async def stream(
            state: AgentContext,
            message: ChatTurn,
            _model: object,
            scope: ChatScope,
            page_context: AssistantPageContext | None,
        ) -> AsyncIterator[ChatEvent]:
            # Only the plain principal snapshot enters each long-running generator.
            nonlocal active
            assert scope == "marketplace"
            assert page_context is None
            assert state.principal.principal_id == streaming_pool.owner_id
            active += 1
            if active == 2:
                started.set()
            await release.wait()
            yield ChatEvent(
                type="message_completed",
                conversation_id=state.conversation_id,
                message_id=message.id,
                sequence=1,
                text="Completed",
            )

        def query_while_streaming() -> None:
            # A fresh transaction can check out the same connection while both streams wait.
            with streaming_pool.sessions() as db:
                assert db.scalar(text("SELECT 1")) == 1

        monkeypatch.setattr("app.agent.router.stream_message", stream)
        async with httpx.AsyncClient(
            headers={"X-Marketplace-CSRF": "1"},
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            client.cookies.set(
                SESSION_COOKIE, create_session_token(streaming_pool.owner_id)
            )
            requests = [
                asyncio.create_task(
                    client.post(
                        f"/agent/conversations/{identifier}/messages",
                        json={"message": "Find data", "request_id": str(uuid4())},
                    )
                )
                for identifier in streaming_pool.conversations
            ]
            try:
                await asyncio.wait_for(started.wait(), timeout=5)
                assert pool.checkedout() == 0
                await asyncio.to_thread(query_while_streaming)
            finally:
                release.set()
                responses = await asyncio.gather(*requests)
            assert all(response.status_code == 200 for response in responses)
            assert all(
                "event: message_completed" in response.text for response in responses
            )
            assert pool.checkedout() == 0

    asyncio.run(exercise())
