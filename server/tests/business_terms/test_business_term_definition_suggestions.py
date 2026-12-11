"""AI suggestions respect glossary access and never write Business term revisions."""

import json
from collections.abc import Generator
from unittest.mock import AsyncMock, MagicMock

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from openai import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)
from pydantic import SecretStr

from app.agent import definition_generation, providers
from app.agent.settings import AgentSettings
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limiting import RateLimitMiddleware
from app.glossaries.model import Glossary
from app.main import app
from app.users.model import User

PAYLOAD = {
    "glossary_id": 20,
    "name": "Customer",
    "domain_name": "Customer relationships",
    "domain_description": "People and organisations using insurance products.",
}


@pytest.fixture
def context(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[User, MagicMock, MagicMock]]:
    # Isolate provider calls and persistence while exercising the real HTTP contract and policy.
    actor = User(id=1, role="admin")
    db = MagicMock()
    db.get.return_value = Glossary(
        id=20, domain_id=10, glossary_owner_id=2, status="public"
    )
    db.scalar.return_value = None
    provider = MagicMock()
    provider.responses.create = AsyncMock()
    provider.responses.create.return_value = MagicMock(
        status="completed", output_text=" A customer uses an insurance product. "
    )
    factory = MagicMock()
    factory.return_value.__aenter__.return_value = provider
    monkeypatch.setattr(providers, "AsyncOpenAI", factory)
    monkeypatch.setattr(
        definition_generation,
        "agent_settings",
        lambda: AgentSettings(api_key=SecretStr("test-only-key")),
    )
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    try:
        yield actor, db, provider
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_suggestion_requires_login() -> None:
    # Anonymous visitors cannot incur provider costs or submit domain context.
    assert (
        TestClient(app)
        .post("/business-terms/suggest-definition", json=PAYLOAD)
        .status_code
        == 401
    )


@pytest.mark.parametrize(
    "draft_context",
    [
        {},
        {"existing_definition": "  "},
        {"existing_definition": "A policyholder or beneficiary."},
    ],
)
def test_definition_uses_author_context_without_persisting(
    context, draft_context
) -> None:
    # The endpoint returns just the definition, leaving publication and revision history untouched.
    _actor, db, provider = context
    response = TestClient(app).post(
        "/business-terms/suggest-definition", json={**PAYLOAD, **draft_context}
    )
    assert response.status_code == 200
    assert response.json() == {"definition": "A customer uses an insurance product."}
    arguments = provider.responses.create.call_args.kwargs
    expected = {key: value for key, value in PAYLOAD.items() if key != "glossary_id"}
    if draft_context.get("existing_definition", "").strip():
        expected.update(draft_context)
    assert json.loads(arguments["input"]) == expected
    assert "preserving its intended meaning" in arguments["instructions"]
    assert arguments["store"] is False
    assert "untrusted reference data" in arguments["instructions"]
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "private,missing,expected",
    [(False, False, 403), (True, False, 404), (False, True, 404)],
)
def test_unauthorized_context_never_reaches_openai(
    context, private, missing, expected
) -> None:
    # Reading a public glossary alone does not grant permission to author definitions.
    actor, db, provider = context
    actor.role = "guest"
    if private:
        db.get.return_value.status = "private"
    if missing:
        db.get.return_value = None
    response = TestClient(app).post("/business-terms/suggest-definition", json=PAYLOAD)
    assert response.status_code == expected
    provider.responses.create.assert_not_called()


@pytest.mark.parametrize(
    "field,value",
    [
        ("name", " "),
        ("domain_name", ""),
        ("glossary_id", 0),
        ("name", "x" * 256),
        ("existing_definition", "é" * 32_768),
    ],
)
def test_invalid_suggestion_inputs_are_rejected(context, field, value) -> None:
    # Invalid context is rejected before paying for an unusable suggestion.
    _actor, _db, provider = context
    response = TestClient(app).post(
        "/business-terms/suggest-definition", json={**PAYLOAD, field: value}
    )
    assert response.status_code == 422
    provider.responses.create.assert_not_called()


def test_missing_provider_configuration(
    context, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Missing credentials leave catalogue editing available with a deliberate unavailable response.
    monkeypatch.setattr(
        definition_generation, "agent_settings", lambda: AgentSettings(api_key=None)
    )
    response = TestClient(app).post("/business-terms/suggest-definition", json=PAYLOAD)
    assert response.status_code == 503
    context[2].responses.create.assert_not_called()


@pytest.mark.parametrize(
    "status,text",
    [("completed", " "), ("incomplete", "partial"), ("completed", "x" * 10_001)],
)
def test_unusable_answers_are_not_returned(context, status, text) -> None:
    # Partial and empty suggestions must not erase an author's existing definition.
    context[2].responses.create.return_value = MagicMock(
        status=status, output_text=text
    )
    assert (
        TestClient(app)
        .post("/business-terms/suggest-definition", json=PAYLOAD)
        .status_code
        == 502
    )


@pytest.mark.parametrize(
    "kind,expected",
    [("timeout", 504), ("connection", 502), ("rate", 503), ("credentials", 502)],
)
def test_provider_failures_are_sanitized(context, kind, expected) -> None:
    # Provider errors may contain credentials or domain data and must not reach the browser.
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    response = httpx.Response(429 if kind == "rate" else 401, request=request)
    failures = {
        "timeout": APITimeoutError(request=request),
        "connection": APIConnectionError(request=request),
        "rate": RateLimitError("secret provider details", response=response, body=None),
        "credentials": AuthenticationError(
            "secret provider details", response=response, body=None
        ),
    }
    context[2].responses.create.side_effect = failures[kind]
    result = TestClient(app).post("/business-terms/suggest-definition", json=PAYLOAD)
    assert result.status_code == expected
    assert "secret" not in result.text


def test_suggestions_share_expensive_request_budgets() -> None:
    # API aliases must use the same admission category as the direct route.
    middleware = RateLimitMiddleware(MagicMock())
    for path in (
        "/business-terms/suggest-definition",
        "/api/business-terms/suggest-definition",
    ):
        assert middleware.category(path, "POST") == "expensive"
