"""Issue context drafting uses catalogue background without creating an issue."""

import json
from unittest.mock import MagicMock

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient
from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    RateLimitError,
)
from pydantic import SecretStr, ValidationError

from app.agent.providers import IncompleteGenerationError
from app.agent.settings import AgentSettings
from app.assets.model import Asset, AssetType
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limiting import RateLimitMiddleware
from app.data_issues import context_suggestions
from app.data_issues.schemas import AssignmentCandidate, IssueContextSuggestion
from app.data_products.model import DataProduct
from app.data_quality.model import DataQualityCheck
from app.domains.feature_scope import FeatureScopeValues
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.use_cases.model import UseCase
from app.users.model import User

PATH = "/data-issues/validate-context"
SUBJECT = {"subject_type": "data_product", "subject_id": 30, "role": "PRIMARY"}
REQUEST = {"context": "notes", "subject": SUBJECT, "data_domain_id": 10}
DRAFT = {
    "title": "Missing renewal data",
    "description": "Renewal records are absent.",
    "expected_state": "Renewal records are available.",
    "business_impact": None,
    "category": "COVERAGE",
    "suggested_assignee_id": 12,
    "evidence_url": "https://example.test/renewal",
}


@pytest.fixture
def context(monkeypatch):
    # Replace only external generation and persistence while exercising the HTTP contract.
    db = MagicMock()
    db.execute.return_value.mappings.return_value = [
        {"id": 10, **FeatureScopeValues().model_dump()}
    ]
    db.get.side_effect = lambda model, identity: (
        DataProduct(
            id=30, name="Customer Insights", definition="Renewal insights", domain_id=10
        )
        if model is DataProduct
        else Domain(id=10, name="Customer", description="Customer relationships")
        if model is Domain
        else None
    )
    actor = User(id=7, role="admin", is_disabled=False)
    provider = MagicMock()
    provider.generate_structured_with_timeout.return_value = IssueContextSuggestion(
        **DRAFT
    )
    monkeypatch.setattr(
        context_suggestions, "generation_provider", lambda settings: provider
    )
    monkeypatch.setattr(
        context_suggestions,
        "assignment_candidates",
        lambda *args: [
            AssignmentCandidate(
                id=12,
                name="Alex Example",
                role="Product owner",
                domain_kind="data_product",
            )
        ],
    )
    monkeypatch.setattr(
        context_suggestions,
        "agent_settings",
        lambda: AgentSettings(api_key=SecretStr("test-key")),
    )
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: actor
    yield actor, db, provider
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)


def test_issue_context_uses_current_catalogue_and_option_values(context):
    # Reporter text never controls product or domain identity in the generation prompt.
    _, db, provider = context
    response = TestClient(app).post(
        PATH, json={**REQUEST, "context": "  Renewal notes  "}
    )
    assert response.status_code == 200
    assert response.json() == {**DRAFT, "suggested_assignee_name": "Alex Example"}
    arguments = provider.generate_structured_with_timeout.call_args.kwargs
    assert json.loads(arguments["input"]) == {
        "context": "Renewal notes",
        "data_domain": {"name": "Customer", "description": "Customer relationships"},
        "subject": {
            "type": "data_product",
            "name": "Customer Insights",
            "description": "Renewal insights",
        },
        "selected_issue_type": None,
        "issue_type_options": context_suggestions.ISSUE_TYPE_OPTIONS,
        "assignee_options": [
            {"value": 12, "label": "Alex Example", "role": "Product owner"}
        ],
    }
    assert arguments["text_format"] is IssueContextSuggestion
    assert "untrusted" in arguments["instructions"]
    assert "Data Product" in arguments["instructions"]
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "payload",
    [
        {**REQUEST, "context": " "},
        {**REQUEST, "subject": {**SUBJECT, "subject_id": 0}},
        {**REQUEST, "domain_name": "forged"},
    ],
)
def test_invalid_context_cannot_reach_provider(context, payload):
    assert TestClient(app).post(PATH, json=payload).status_code == 422
    context[2].generate_structured_with_timeout.assert_not_called()


def test_disabled_quality_contributions_cannot_generate_issue_drafts(context):
    # A direct assistant request honors the same domain switch as the report button.
    _actor, db, provider = context
    db.execute.return_value.mappings.return_value = [
        {"id": 10, **FeatureScopeValues(quality_remediation_enabled=False).model_dump()}
    ]
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == 403
    assert response.json()["detail"]["code"] == "DOMAIN_CONTRIBUTION_DISABLED"
    provider.generate_structured_with_timeout.assert_not_called()


def test_disabled_reporter_cannot_generate(context):
    context[0].is_disabled = True
    assert TestClient(app).post(PATH, json=REQUEST).status_code == 403
    context[2].generate_structured_with_timeout.assert_not_called()


def test_generated_assignee_must_be_on_current_product_roster(context):
    # A model-supplied identity cannot become a suggestion unless the server offered it.
    context[2].generate_structured_with_timeout.return_value = IssueContextSuggestion(
        **{**DRAFT, "suggested_assignee_id": 999}
    )
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == 502
    assert response.json()["detail"] == (
        "AI returned an unsupported assignee suggestion. Please try again."
    )


@pytest.mark.parametrize(
    ("kind", "status", "detail"),
    [
        ("timeout", 504, "Context validation timed out. Please try again."),
        ("rate", 503, "Context validation is busy. Please try again later."),
        ("connection", 502, "Could not connect to the AI service. Please try again."),
        (
            "incomplete",
            502,
            "AI did not return a complete issue draft. Please try again.",
        ),
        ("invalid", 502, "AI returned an invalid issue draft. Please try again."),
        ("schema", 502, "AI returned an invalid issue draft. Please try again."),
        (
            "api",
            502,
            "The AI service could not process the request. Please try again.",
        ),
    ],
)
def test_generation_failures_explain_the_reason_without_private_details(
    context, kind, status, detail
):
    # Reporters can distinguish retryable service failures from unusable AI drafts.
    request = httpx.Request("POST", "https://ai.example.test")
    failures = {
        "timeout": APITimeoutError(request=request),
        "rate": RateLimitError(
            "private details", response=httpx.Response(429, request=request), body=None
        ),
        "connection": APIConnectionError(message="private details", request=request),
        "incomplete": IncompleteGenerationError("private details"),
        "invalid": ValueError("private details"),
        "schema": ValidationError.from_exception_data("private details", []),
        "api": APIError("private details", request=request, body=None),
    }
    context[2].generate_structured_with_timeout.side_effect = failures[kind]
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == status
    assert response.json()["detail"] == detail
    assert "private details" not in response.text
    context[1].commit.assert_not_called()


@pytest.mark.parametrize(
    ("provider_status", "code", "detail"),
    [
        (
            400,
            "context_length_exceeded",
            "The context is too long for the AI service. Shorten it and try again.",
        ),
        (
            413,
            None,
            "The context is too long for the AI service. Shorten it and try again.",
        ),
        (
            500,
            None,
            "The AI service encountered a server error. Please try again later.",
        ),
        (
            503,
            None,
            "The AI service encountered a server error. Please try again later.",
        ),
        (
            401,
            None,
            "The AI service denied access. Please contact an administrator.",
        ),
        (
            403,
            None,
            "The AI service denied access. Please contact an administrator.",
        ),
        (
            400,
            "private-code",
            "The AI service rejected the request (HTTP 400). "
            "Please try again or contact an administrator.",
        ),
    ],
)
def test_provider_rejections_have_safe_actionable_reasons(
    context, provider_status, code, detail
):
    # Only known error codes and HTTP statuses inform the message, never provider text.
    request = httpx.Request("POST", "https://ai.example.test")
    context[2].generate_structured_with_timeout.side_effect = APIStatusError(
        "private details",
        response=httpx.Response(provider_status, request=request),
        body={"code": code, "message": "private details"},
    )
    response = TestClient(app).post(PATH, json=REQUEST)
    assert response.status_code == 502
    assert response.json()["detail"] == detail
    assert "private" not in response.text
    context[1].commit.assert_not_called()


@pytest.mark.parametrize(
    ("kind", "identity", "expected_field", "expected_value", "guidance"),
    [
        ("asset", 40, "asset_type", "Table", "physical Data Asset"),
        (
            "business_term",
            41,
            "glossary",
            {"name": "Customer terms", "description": "Shared meanings"},
            "Business Term",
        ),
        ("glossary", 42, "description", "Shared meanings", "Glossary"),
        ("use_case", 43, "business_objective", "Improve retention", "Use Case"),
    ],
)
def test_subject_metadata_and_guidance_are_specific(
    context, monkeypatch, kind, identity, expected_field, expected_value, guidance
):
    # Each report uses the selected catalogue subject rather than a Product-only prompt.
    glossary = Glossary(
        id=42, name="Customer terms", description="Shared meanings", domain_id=10
    )
    objects = {
        "asset": Asset(
            id=40, name="renewals", description="Renewal table", asset_type_id=2
        ),
        "business_term": BusinessTerm(
            id=41, name="Renewal", definition="Policy continuation", glossary_id=42
        ),
        "glossary": glossary,
        "use_case": UseCase(
            id=43,
            name="Retention",
            description="Understand cancellations",
            business_objective="Improve retention",
            domain_id=10,
        ),
    }
    monkeypatch.setattr(
        context_suggestions,
        "target",
        lambda db, actor, subject_type, subject_id: objects[subject_type],
    )
    context[1].get.side_effect = lambda model, identifier: (
        Domain(id=10, name="Customer", description="Customer relationships")
        if model is Domain
        else AssetType(id=2, name="Table")
        if model is AssetType
        else None
    )
    response = TestClient(app).post(
        PATH,
        json={
            **REQUEST,
            "subject": {
                "subject_type": kind,
                "subject_id": identity,
                "role": "PRIMARY",
            },
        },
    )
    assert response.status_code == 200
    arguments = context[2].generate_structured_with_timeout.call_args.kwargs
    prompt = json.loads(arguments["input"])
    assert prompt["subject"]["type"] == kind
    assert prompt["subject"][expected_field] == expected_value
    assert guidance in arguments["instructions"]


def test_quality_category_adds_asset_checks_and_preserves_reporter_choice(
    context, monkeypatch
):
    # Quality reports get observed check definitions without treating a configured check as a failure.
    asset = Asset(id=40, name="renewals", description="Renewal table", asset_type_id=2)
    monkeypatch.setattr(
        context_suggestions, "target", lambda db, actor, kind, identity: asset
    )
    context[1].get.side_effect = lambda model, identifier: (
        Domain(id=10, name="Customer", description="Customer relationships")
        if model is Domain
        else AssetType(id=2, name="Table")
        if model is AssetType
        else None
    )
    context[1].scalars.return_value = [
        DataQualityCheck(
            id=6,
            asset_id=40,
            name="Renewal completeness",
            description="Required renewal records",
            definition="non-null renewal ID",
        )
    ]
    response = TestClient(app).post(
        PATH,
        json={
            **REQUEST,
            "subject": {"subject_type": "asset", "subject_id": 40},
            "category": "QUALITY",
        },
    )
    assert response.status_code == 200
    assert response.json()["category"] == "QUALITY"
    arguments = context[2].generate_structured_with_timeout.call_args.kwargs
    prompt = json.loads(arguments["input"])
    assert prompt["selected_issue_type"] == "QUALITY"
    assert prompt["subject"]["quality_checks"] == [
        {
            "name": "Renewal completeness",
            "description": "Required renewal records",
            "definition": "non-null renewal ID",
        }
    ]
    assert "For Data Quality" in arguments["instructions"]


def test_wrong_domain_and_unsupported_subject_do_not_generate(context):
    # Context cannot be routed to another Domain or generated for an unsupported subject family.
    client = TestClient(app)
    assert client.post(PATH, json={**REQUEST, "data_domain_id": 11}).status_code == 422
    assert (
        client.post(
            PATH,
            json={
                **REQUEST,
                "subject": {"subject_type": "source_system", "subject_id": 3},
            },
        ).status_code
        == 422
    )
    context[2].generate_structured_with_timeout.assert_not_called()


def test_asset_requires_a_responsible_domain_before_generation(context, monkeypatch):
    # Physical Assets without an agreed routing Domain cannot ground an issue draft.
    asset = Asset(id=40, name="renewals", asset_type_id=2)
    monkeypatch.setattr(
        context_suggestions, "target", lambda db, actor, kind, identity: asset
    )
    response = TestClient(app).post(
        PATH,
        json={
            "context": "missing renewal IDs",
            "subject": {"subject_type": "asset", "subject_id": 40},
        },
    )
    assert response.status_code == 422
    context[2].generate_structured_with_timeout.assert_not_called()


def test_issue_context_uses_expensive_request_budget():
    middleware = RateLimitMiddleware(MagicMock())
    for path in (PATH, f"/api{PATH}"):
        assert middleware.category(path, "POST") == "expensive"
