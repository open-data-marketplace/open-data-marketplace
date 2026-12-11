"""Context drafting is author-only, bounded, and separate from Use Case persistence."""

import json
from unittest.mock import AsyncMock, MagicMock

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from openai import APIConnectionError, APITimeoutError, RateLimitError
from pydantic import SecretStr

from app.agent import providers
from app.agent.settings import AgentSettings
from app.authorization.capabilities import _permission_capabilities
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limiting import RateLimitMiddleware
from app.domains.model import Domain
from app.main import app
from app.use_cases import context_suggestions as suggestions
from app.use_cases.schemas import UseCaseContextDraft
from app.users.model import User

PATH = "/use-cases/validate-context"
DRAFT = {
    "name": "Customer retention",
    "description": "Understand why customers leave.",
    "business_objective": "Prioritise retention actions.",
    "strategic_importance": None,
    "strategic_drivers": [],
    "strategic_justification": None,
}


@pytest.fixture
def context(monkeypatch):
    # Exercise the real HTTP contract while isolating provider costs and database writes.
    # The fake database isolates generation contracts and ordinary author roles; PostgreSQL tests cover eligible domains.
    monkeypatch.setattr(suggestions, "effective_capabilities", _permission_capabilities)
    actor = User(id=7, role="admin")
    db = MagicMock()
    db.scalar.return_value = None
    provider = MagicMock()
    provider.responses.parse = AsyncMock()
    provider.responses.parse.return_value = MagicMock(
        status="completed", output_parsed=UseCaseContextDraft(**DRAFT)
    )
    factory = MagicMock()
    factory.return_value.__aenter__.return_value = provider
    monkeypatch.setattr(providers, "AsyncOpenAI", factory)
    monkeypatch.setattr(
        suggestions,
        "agent_settings",
        lambda: AgentSettings(api_key=SecretStr("test-key")),
    )
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    yield actor, db, provider
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)


def test_requires_login():
    # Anonymous users cannot submit context or incur generation costs.
    assert TestClient(app).post(PATH, json={"context": "Retention"}).status_code == 401


def test_context_draft_is_structured_and_never_saved(context):
    # The validated response suggests editable fields without assigning ownership or recording an assessment.
    actor, db, provider = context
    result = TestClient(app).post(PATH, json={"context": "  Retention meeting notes  "})
    assert result.status_code == 200
    assert result.json() == DRAFT
    arguments = provider.responses.parse.call_args.kwargs
    assert json.loads(arguments["input"]) == {"context": "Retention meeting notes"}
    assert arguments["text_format"] is UseCaseContextDraft
    assert arguments["store"] is False
    assert "untrusted" in arguments["instructions"]
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("permission", ["none", "steward", "functional-owner"])
def test_creation_permission_applies_before_provider_call(context, permission):
    # Ordinary readers cannot generate; existing Use Case authors retain their normal authority.
    actor, db, provider = context
    actor.role = "guest"
    db.scalar.side_effect = (
        [None, None]
        if permission == "none"
        else [1]
        if permission == "steward"
        else [None, 10]
    )
    response = TestClient(app).post(PATH, json={"context": "Retention meeting"})
    assert response.status_code == (403 if permission == "none" else 200)
    if permission == "none":
        provider.responses.parse.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {"context": " "},
        {"context": "x" * 20001},
        {"context": "notes", "domain_id": 0},
        {"context": "notes", "domain_id": -1},
        {"context": "notes", "domain_name": "Customer"},
        {},
    ],
)
def test_invalid_inputs_do_not_reach_provider(context, payload):
    # Reject blank, excessive, and unexpected content before generating.
    assert TestClient(app).post(PATH, json=payload).status_code == 422
    context[2].responses.parse.assert_not_called()


@pytest.mark.parametrize(
    "status,answer",
    [
        ("incomplete", None),
        ("completed", None),
        ("completed", {**DRAFT, "name": " "}),
        ("completed", {**DRAFT, "description": "x" * 10001}),
    ],
)
def test_refused_partial_or_invalid_answers_do_not_reach_form(context, status, answer):
    # An unusable answer cannot partially replace an author's unsaved draft.
    context[2].responses.parse.return_value = MagicMock(
        status=status, output_parsed=answer
    )
    assert (
        TestClient(app).post(PATH, json={"context": "Retention meeting"}).status_code
        == 502
    )


def test_unconfigured_generation_returns_unavailable(context, monkeypatch):
    # Missing configuration leaves ordinary authoring available.
    monkeypatch.setattr(
        suggestions, "agent_settings", lambda: AgentSettings(api_key=None)
    )
    assert (
        TestClient(app).post(PATH, json={"context": "Retention meeting"}).status_code
        == 503
    )
    context[2].responses.parse.assert_not_called()


@pytest.mark.parametrize(
    "kind,status",
    [("timeout", 504), ("connection", 502), ("rate", 503), ("invalid", 502)],
)
def test_provider_failures_are_sanitized(context, kind, status):
    # Never return provider errors containing business context or credentials.
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    failures = {
        "timeout": APITimeoutError(request=request),
        "connection": APIConnectionError(request=request),
        "rate": RateLimitError(
            "private details", response=httpx.Response(429, request=request), body=None
        ),
        "invalid": ValueError("private details"),
    }
    context[2].responses.parse.side_effect = failures[kind]
    result = TestClient(app).post(PATH, json={"context": "Retention meeting"})
    assert result.status_code == status
    assert "private" not in result.text


def test_context_validation_shares_expensive_request_budget():
    # Direct and /api aliases must share the expensive-request throttle.
    middleware = RateLimitMiddleware(MagicMock())
    for path in (PATH, f"/api{PATH}"):
        assert middleware.category(path, "POST") == "expensive"


def test_selected_domain_enriches_context_without_changing_output(context):
    # Use the current catalogue meaning as background while preserving author-controlled governance fields.
    _, db, provider = context
    db.get.return_value = Domain(
        id=10, name="Customer", description="Customer relationships."
    )
    response = TestClient(app).post(
        PATH, json={"context": "Retention meeting", "domain_id": 10}
    )
    assert response.status_code == 200
    assert response.json() == DRAFT
    db.get.assert_called_once_with(Domain, 10)
    arguments = provider.responses.parse.call_args.kwargs
    assert json.loads(arguments["input"]) == {
        "context": "Retention meeting",
        "domain_name": "Customer",
        "domain_description": "Customer relationships.",
    }
    assert "Data Domain" in arguments["instructions"]
    assert "untrusted" in arguments["instructions"]
    db.add.assert_not_called()
    db.commit.assert_not_called()


def test_unknown_domain_does_not_reach_provider(context):
    # A deleted or invalid domain cannot silently ground a draft in the wrong business context.
    context[1].get.return_value = None
    response = TestClient(app).post(
        PATH, json={"context": "Retention meeting", "domain_id": 10}
    )
    assert response.status_code == 404
    context[2].responses.parse.assert_not_called()


@pytest.mark.parametrize("importance", ["high", "critical"])
def test_strategy_suggestions_are_validated_and_never_assessed(context, importance):
    # A supported suggestion carries justification but creates no formal assessment or database row.
    _, db, provider = context
    answer = {
        **DRAFT,
        "strategic_importance": importance,
        "strategic_drivers": ["risk_management"],
        "strategic_justification": "The notes identify material enterprise risk.",
    }
    provider.responses.parse.return_value = MagicMock(
        status="completed", output_parsed=answer
    )
    response = TestClient(app).post(PATH, json={"context": "Risk mitigation notes"})
    assert response.status_code == 200
    assert response.json() == answer
    instructions = provider.responses.parse.call_args.kwargs["instructions"]
    assert "Never infer importance from financial value" in instructions
    assert "risk_management" in instructions
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "extra",
    [
        {"strategic_importance": "high", "strategic_justification": " "},
        {"strategic_importance": "critical"},
        {"strategic_importance": "urgent"},
        {"strategic_drivers": ["invented"]},
        {"strategic_drivers": ["risk_management", "risk_management"]},
        {"strategic_assessed_by_user_id": 42},
        {"strategic_assessed_at": "2026-11-02T10:00:00Z"},
    ],
)
def test_invalid_or_forged_strategy_does_not_reach_form(context, extra):
    # Malformed strategic advice rejects the entire draft rather than partially filling an invalid form.
    context[2].responses.parse.return_value = MagicMock(
        status="completed", output_parsed={**DRAFT, **extra}
    )
    response = TestClient(app).post(PATH, json={"context": "Meeting notes"})
    assert response.status_code == 502
    context[1].commit.assert_not_called()
