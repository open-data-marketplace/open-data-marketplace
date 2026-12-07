"""Streaming chat authenticates with a closed session and a plain principal snapshot."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Generator
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal
from unittest.mock import MagicMock
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.agent import admission
from app.agent.schemas import (
    ChatConversation,
    ChatEvent,
    ChatRequest,
    ChatScope,
    ChatTurn,
)
from app.agent.settings import AgentSettings
from app.core.database.session import get_db
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.investigations.contracts import AssistantPageContext
from app.main import app
from app.semantic_index.retrieval import factory
from app.semantic_index.retrieval.settings import RetrievalSettings
from app.users.model import User

if TYPE_CHECKING:
    from app.agent.tools import AgentContext


@pytest.fixture
def streaming_client(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[TestClient, MagicMock, MagicMock], None, None]:
    # Substitute persistence and generation while exercising real cookie authentication.
    session = MagicMock()
    # Authentication tests isolate capacity SQL; admission and cleanup have their own regressions.
    monkeypatch.setattr(admission, "reserve", MagicMock())
    monkeypatch.setattr(admission, "release", MagicMock())
    session.get.return_value = User(id=7, role="admin", session_version=0)
    manager = MagicMock()
    manager.__enter__.return_value = session
    monkeypatch.setattr(factory, "SessionLocal", lambda: manager)
    monkeypatch.setattr(
        factory,
        "configured_settings",
        lambda: RetrievalSettings(
            include_drafts_by_default=True, include_archived_by_default=True
        ),
    )

    def request_session() -> None:
        # A streaming request must never acquire the ordinary request-scoped session.
        pytest.fail("Streaming retained the request-scoped authentication dependency")

    def read(identifier: str, principal: int) -> ChatConversation:
        # Authentication must be released even before conversation ownership checks.
        manager.__exit__.assert_called_once()
        assert principal == 7
        return ChatConversation(
            id=identifier,
            title="Test",
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

    def begin(
        identifier: str, principal: int, body: ChatRequest, _settings: object
    ) -> ChatTurn:
        # Durable message creation receives only the authenticated identity.
        manager.__exit__.assert_called_once()
        assert principal == 7
        return ChatTurn(
            id=str(uuid4()),
            request_id=str(body.request_id),
            prompt=body.message,
            answer="",
            status="running",
            sources=[],
            degraded=False,
            created_at=datetime.now(UTC),
        )

    async def stream(
        state: AgentContext,
        message: ChatTurn,
        _model: object,
        scope: ChatScope,
        page_context: AssistantPageContext | None = None,
    ) -> AsyncIterator[ChatEvent]:
        # No ORM entity or open authentication session survives into the SSE generator.
        assert scope == "marketplace"
        assert page_context is None
        manager.__exit__.assert_called_once()
        assert state.principal.principal_id == 7
        assert state.principal.session_version == 0
        assert "session_version" not in state.principal.model_dump()
        assert state.principal.is_administrator == (
            session.get.return_value.role == "admin"
        )
        assert state.principal.include_drafts is True
        assert state.principal.include_archived is True
        yield ChatEvent(
            type="message_completed",
            conversation_id=state.conversation_id,
            message_id=message.id,
            sequence=1,
            text="Completed",
        )

    monkeypatch.setattr(
        "app.agent.router.agent_settings",
        lambda: AgentSettings(api_key=SecretStr("test-only")),
    )
    monkeypatch.setattr("app.agent.router.conversations.read", read)
    monkeypatch.setattr("app.agent.router.conversations.begin", begin)
    monkeypatch.setattr("app.agent.router.stream_message", stream)
    # Restore the actual state mapping so repeated provider patches cannot leak across tests.
    monkeypatch.setitem(app.state._state, "agent_model", object())
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = request_session
    app.dependency_overrides[factory.get_retrieval_service] = lambda: MagicMock()
    client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
    client.cookies.set(SESSION_COOKIE, create_session_token(7))
    try:
        yield client, session, manager
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


@pytest.mark.parametrize("prefix", ["", "/api"])
@pytest.mark.parametrize("role", ["guest", "admin"])
def test_stream_releases_authentication_before_generation(
    streaming_client, prefix: str, role: Literal["guest", "admin"]
) -> None:
    # Both roles and API aliases use the short session and preserve the SSE contract.
    client, session, manager = streaming_client
    session.get.return_value.role = role
    response = client.post(
        f"{prefix}/agent/conversations/{uuid4()}/messages",
        json={"message": "Find data", "request_id": str(uuid4())},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    assert "event: message_completed" in response.text
    session.get.assert_called_once_with(User, 7)
    manager.__exit__.assert_called_once()


@pytest.mark.parametrize(
    "credential", ["missing", "invalid", "expired", "deleted-user"]
)
def test_stream_rejects_invalid_sessions_and_closes_authentication(
    streaming_client, credential: str
) -> None:
    # Missing, invalid, expired and orphaned sessions remain unauthorized without leaking resources.
    client, session, manager = streaming_client
    client.cookies.clear()
    if credential == "invalid":
        client.cookies.set(SESSION_COOKIE, "invalid")
    elif credential == "expired":
        client.cookies.set(SESSION_COOKIE, create_session_token(7, now=0))
    elif credential == "deleted-user":
        client.cookies.set(SESSION_COOKIE, create_session_token(7))
        session.get.return_value = None
    response = client.post(
        f"/agent/conversations/{uuid4()}/messages",
        json={"message": "Find data", "request_id": str(uuid4())},
    )
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}
    manager.__exit__.assert_called_once()
    if credential != "deleted-user":
        session.get.assert_not_called()


@pytest.mark.parametrize("status", [404, 503])
def test_stream_setup_failures_release_authentication(
    streaming_client, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    # Ownership denial and provider unavailability also leave authentication closed.
    client, _session, manager = streaming_client
    if status == 404:
        monkeypatch.setattr(
            "app.agent.router.conversations.read",
            MagicMock(side_effect=HTTPException(404, "Conversation not found")),
        )
    else:
        monkeypatch.setitem(app.state._state, "agent_model", None)
    response = client.post(
        f"/agent/conversations/{uuid4()}/messages",
        json={"message": "Find data", "request_id": str(uuid4())},
    )
    assert response.status_code == status
    manager.__exit__.assert_called_once()


@pytest.mark.parametrize("outcome", ["completed", "setup-failed", "stream-failed"])
def test_generation_capacity_is_released_for_request_lifetime(
    streaming_client, monkeypatch, outcome
):
    # A slot survives into SSE, and request teardown frees it on all terminal paths.
    client, _session, _manager = streaming_client
    if outcome == "setup-failed":
        monkeypatch.setattr(
            "app.agent.router.conversations.begin",
            MagicMock(side_effect=HTTPException(409, "Already running")),
        )
    elif outcome == "stream-failed":

        async def failed(*_):
            # Fail after response construction, when ordinary route try/finally cleanup is too early.
            admission.reserve.assert_called_once()
            admission.release.assert_not_called()
            raise RuntimeError("Synthetic stream failure")
            yield

        monkeypatch.setattr("app.agent.router.stream_message", failed)
    if outcome == "stream-failed":
        with pytest.raises(RuntimeError, match="Synthetic stream failure"):
            client.post(
                f"/agent/conversations/{uuid4()}/messages",
                json={"message": "Find data", "request_id": str(uuid4())},
            )
    else:
        response = client.post(
            f"/agent/conversations/{uuid4()}/messages",
            json={"message": "Find data", "request_id": str(uuid4())},
        )
        assert response.status_code == (409 if outcome == "setup-failed" else 200)
    admission.reserve.assert_called_once()
    admission.release.assert_called_once_with(admission.reserve.call_args.args[0])


def test_capacity_rejection_precedes_message_creation(streaming_client, monkeypatch):
    # Busy requests create no running conversation turn and never start SDK work.
    client, _, _ = streaming_client
    admission.reserve.side_effect = HTTPException(
        429, "Capacity busy", headers={"Retry-After": "5"}
    )
    begin = MagicMock()
    stream = MagicMock()
    monkeypatch.setattr("app.agent.router.conversations.begin", begin)
    monkeypatch.setattr("app.agent.router.stream_message", stream)
    response = client.post(
        f"/agent/conversations/{uuid4()}/messages",
        json={"message": "Find data", "request_id": str(uuid4())},
    )
    assert response.status_code == 429 and response.headers["Retry-After"] == "5"
    begin.assert_not_called()
    stream.assert_not_called()


def test_disconnect_stops_generation_before_releasing_capacity(
    streaming_client, monkeypatch
):
    async def scenario():
        # A disconnected browser must not free its slot while SDK work is still running.
        started, stopped = asyncio.Event(), asyncio.Event()

        async def stream(*_):
            # Pause after generation starts and record its cleanup before admission teardown.
            try:
                started.set()
                await asyncio.Event().wait()
                yield
            finally:
                stopped.set()

        def released(_identifier):
            # Capacity is reusable only once the active generator has been closed.
            assert stopped.is_set()

        monkeypatch.setattr("app.agent.router.stream_message", stream)
        admission.release.side_effect = released
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-Marketplace-CSRF": "1"},
        ) as client:
            client.cookies.set(SESSION_COOKIE, create_session_token(7))
            task = asyncio.create_task(
                client.post(
                    f"/agent/conversations/{uuid4()}/messages",
                    json={"message": "Find data", "request_id": str(uuid4())},
                )
            )
            await asyncio.wait_for(started.wait(), 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert stopped.is_set()
        admission.release.assert_called_once()

    asyncio.run(scenario())
