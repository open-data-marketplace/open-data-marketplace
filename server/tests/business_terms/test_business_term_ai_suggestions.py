"""Glossary AI suggestions use trusted context and create terms atomically."""

import json
from collections.abc import Generator
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.agent.settings import AgentSettings
from app.business_terms import ai_suggestions
from app.business_terms.ai_suggestions import (
    AiBusinessLayerCandidate,
    AiBusinessLayerCandidateBatch,
    AiBusinessTermCandidate,
    AiBusinessTermCandidateBatch,
    AiBusinessTermsRequest,
    BulkBusinessTermsRequest,
    normalize_term_name,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.core.rate_limiting import RateLimitMiddleware
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.main import app
from app.users.model import User

client = TestClient(app)
GLOSSARY_ID = 20
DOMAIN_ID = 10
SOURCE_TEXT = "Customers use a digital channel to manage their insurance policy."


def _result(items):
    return SimpleNamespace(all=lambda: items)


@pytest.fixture
def ai_context(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[tuple[User, MagicMock, MagicMock]]:
    actor = User(id=1, role="admin")
    glossary = Glossary(
        id=GLOSSARY_ID,
        name="Customer glossary",
        description="Terms for customer services.",
        domain_id=DOMAIN_ID,
        glossary_owner_id=1,
        status="public",
    )
    domain = Domain(
        id=DOMAIN_ID,
        name="Customer services",
        description="Products and services for customers.",
        functional_owner_id=1,
    )
    db = MagicMock()
    db.get.side_effect = lambda model, identifier: (
        {
            Glossary: glossary,
            Domain: domain,
        }.get(model)
        if identifier in {GLOSSARY_ID, DOMAIN_ID}
        else None
    )
    terms: list[BusinessTerm] = []
    names: list[str] = []

    def scalar(statement):
        sql = str(statement)
        if "count(" in sql.lower():
            return len(terms)
        if "glossary" in sql.lower():
            return glossary
        if "user_domain_responsibility" in sql:
            return None
        return None

    def scalars(statement):
        if len(statement.selected_columns) == 1:
            return _result(names)
        return _result(terms)

    db.scalar.side_effect = scalar
    db.scalars.side_effect = scalars
    provider = MagicMock()
    provider.generate_structured_with_timeout.return_value = (
        AiBusinessTermCandidateBatch(
            suggestions=[
                AiBusinessTermCandidate(
                    term="Digital Channel",
                    definition="A channel used to access customer services.",
                    source_excerpt="Customers use a digital channel",
                )
            ]
        )
    )
    monkeypatch.setattr(
        ai_suggestions, "generation_provider", lambda _settings: provider
    )
    monkeypatch.setattr(
        ai_suggestions,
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


def _set_existing_terms(db: MagicMock, count: int) -> list[BusinessTerm]:
    terms = [
        BusinessTerm(
            id=index + 1,
            glossary_id=GLOSSARY_ID,
            name=f"Business Concept {index + 1}",
            definition=f"Definition {index + 1}",
            business_term_owner_id=1,
        )
        for index in range(count)
    ]
    names = [term.name for term in terms]

    def scalar(statement):
        sql = str(statement)
        if "count(" in sql.lower():
            return count
        if "glossary" in sql.lower():
            return Glossary(
                id=GLOSSARY_ID,
                name="Customer glossary",
                description="Terms for customer services.",
                domain_id=DOMAIN_ID,
                glossary_owner_id=1,
                status="public",
            )
        if "user_domain_responsibility" in sql:
            return None
        return None

    db.scalar.side_effect = scalar
    db.scalars.side_effect = lambda statement: (
        _result(names) if len(statement.selected_columns) == 1 else _result(terms)
    )
    return terms


@pytest.mark.parametrize(
    ("term_count", "expected_context_count"),
    [(0, 0), (1, 1), (100, 100), (101, None)],
)
def test_existing_term_context_boundary(
    ai_context, term_count: int, expected_context_count: int
) -> None:
    _actor, db, provider = ai_context
    _set_existing_terms(db, term_count)

    response = client.post(
        f"/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
        json={"source_text": SOURCE_TEXT},
    )

    assert response.status_code == 200
    context = json.loads(
        provider.generate_structured_with_timeout.call_args.kwargs["input"]
    )
    assert context["domain_name"] == "Customer services"
    assert context["domain_description"] == "Products and services for customers."
    assert context["glossary_name"] == "Customer glossary"
    assert context["glossary_description"] == "Terms for customer services."
    assert context["source_text"] == SOURCE_TEXT
    if expected_context_count is None:
        assert isinstance(context["existing_business_terms"], str)
        assert "more than 100" in context["existing_business_terms"]
        assert "Business Concept 101" not in json.dumps(context)
    else:
        assert len(context["existing_business_terms"]) == expected_context_count
        if term_count:
            assert context["existing_business_terms"][0] == {
                "term": "Business Concept 1",
                "definition": "Definition 1",
            }


def test_suggestions_remove_normalized_duplicates_and_mark_existing_terms(
    ai_context,
) -> None:
    _actor, db, provider = ai_context
    _set_existing_terms(db, 1)
    terms = [
        BusinessTerm(
            id=1,
            glossary_id=GLOSSARY_ID,
            name="Digital Channel",
            definition="A route to customer services.",
            business_term_owner_id=1,
        )
    ]
    db.scalar.side_effect = lambda statement: (
        1 if "count(" in str(statement).lower() else None
    )
    db.scalars.side_effect = lambda _statement: _result(terms)
    provider.generate_structured_with_timeout.return_value = SimpleNamespace(
        suggestions=[
            AiBusinessTermCandidate(term="digital channel", definition="A route."),
            AiBusinessTermCandidate(
                term="  DIGITAL   CHANNEL ", definition="A duplicate."
            ),
        ]
    )

    response = client.post(
        f"/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
        json={"source_text": SOURCE_TEXT},
    )

    assert response.status_code == 200
    assert response.json()["total_suggestions"] == 1
    assert response.json()["suggestions"][0]["duplicate_status"] == "possible_duplicate"


def test_service_caps_provider_results_at_25(ai_context) -> None:
    _actor, _db, provider = ai_context
    provider.generate_structured_with_timeout.return_value = SimpleNamespace(
        suggestions=[
            AiBusinessTermCandidate(term=f"Term {index}", definition="A concept.")
            for index in range(30)
        ]
    )

    response = client.post(
        f"/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
        json={"source_text": SOURCE_TEXT},
    )

    assert response.status_code == 200
    assert response.json()["total_suggestions"] == 25
    assert len(response.json()["suggestions"]) == 25


def test_business_layer_suggestions_use_typed_collection_context(ai_context) -> None:
    _actor, db, provider = ai_context
    terms = _set_existing_terms(db, 1)
    terms[0].kind = "business_object"
    provider.generate_structured_with_timeout.return_value = (
        AiBusinessLayerCandidateBatch(
            suggestions=[
                AiBusinessLayerCandidate(
                    term="Insurance Policy",
                    definition="An agreement defining insurance coverage.",
                    kind="business_object",
                ),
                AiBusinessLayerCandidate(
                    term="Policy effective date",
                    definition="The date on which coverage under a policy starts.",
                    kind="business_attribute",
                ),
            ]
        )
    )

    response = client.post(
        f"/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
        json={"source_text": SOURCE_TEXT, "scope": "business_layer"},
    )

    assert response.status_code == 200
    assert [item["kind"] for item in response.json()["suggestions"]] == [
        "business_object",
        "business_attribute",
    ]
    call = provider.generate_structured_with_timeout.call_args.kwargs
    assert call["text_format"] is AiBusinessLayerCandidateBatch
    assert "real-world business entity" in call["instructions"]
    assert "quality, trait or characteristic" in call["instructions"]
    assert json.loads(call["input"])["existing_business_terms"][0]["kind"] == (
        "business_object"
    )


@pytest.mark.parametrize("kind", [None, "business_term", "table"])
def test_business_layer_generation_requires_object_or_attribute(kind) -> None:
    with pytest.raises(ValidationError):
        AiBusinessLayerCandidateBatch.model_validate(
            {
                "suggestions": [
                    {"term": "Policy", "definition": "Coverage.", "kind": kind}
                ]
            }
        )


def test_malformed_provider_results_are_sanitized(ai_context) -> None:
    _actor, _db, provider = ai_context
    with pytest.raises(ValidationError) as malformed:
        AiBusinessTermCandidateBatch.model_validate(
            {"suggestions": [{"term": "", "definition": "A definition."}]}
        )
    provider.generate_structured_with_timeout.side_effect = malformed.value

    response = client.post(
        f"/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
        json={"source_text": SOURCE_TEXT},
    )

    assert response.status_code == 502
    assert "valid Business Term suggestions" in response.json()["detail"]


@pytest.mark.parametrize("source_text", [" ", "x" * 50_001])
def test_invalid_source_text_is_rejected(ai_context, source_text: str) -> None:
    _actor, _db, provider = ai_context
    response = client.post(
        f"/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
        json={"source_text": source_text},
    )

    assert response.status_code == 422
    provider.generate_structured_with_timeout.assert_not_called()


@pytest.mark.parametrize("scope", ["glossary", "business_layer"])
def test_analysis_requires_term_creation_authority(ai_context, scope: str) -> None:
    actor, _db, provider = ai_context
    actor.role = "guest"

    response = client.post(
        f"/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
        json={"source_text": SOURCE_TEXT, "scope": scope},
    )

    assert response.status_code == 403
    provider.generate_structured_with_timeout.assert_not_called()


@pytest.mark.parametrize(
    ("path", "payload"),
    [
        (
            f"/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
            {"source_text": SOURCE_TEXT},
        ),
        (
            f"/glossaries/{GLOSSARY_ID}/business-terms/bulk",
            {"terms": [{"name": "Customer Journey", "definition": "An experience."}]},
        ),
    ],
)
def test_ai_glossary_endpoints_require_login(path: str, payload: dict) -> None:
    assert client.post(path, json=payload).status_code == 401


def test_bulk_create_rejects_more_than_25_terms(ai_context) -> None:
    _actor, _db, _provider = ai_context
    response = client.post(
        f"/glossaries/{GLOSSARY_ID}/business-terms/bulk",
        json={
            "terms": [
                {"name": f"Term {index}", "definition": "A concept."}
                for index in range(26)
            ]
        },
    )

    assert response.status_code == 422


def test_bulk_create_requires_term_creation_authority(ai_context) -> None:
    actor, db, _provider = ai_context
    actor.role = "guest"
    db.scalar.side_effect = lambda statement: (
        Glossary(
            id=GLOSSARY_ID,
            name="Customer glossary",
            description="Terms for customer services.",
            domain_id=DOMAIN_ID,
            glossary_owner_id=1,
            status="public",
        )
        if "glossary" in str(statement).lower()
        else None
    )

    response = client.post(
        f"/glossaries/{GLOSSARY_ID}/business-terms/bulk",
        json={"terms": [{"name": "Customer Journey", "definition": "An experience."}]},
    )

    assert response.status_code == 403
    db.commit.assert_not_called()


def test_bulk_create_rechecks_normalized_duplicates_before_writing(ai_context) -> None:
    actor, db, _provider = ai_context
    db.scalar.side_effect = lambda statement: (
        Glossary(
            id=GLOSSARY_ID,
            name="Customer glossary",
            description="Terms for customer services.",
            domain_id=DOMAIN_ID,
            glossary_owner_id=1,
            status="public",
        )
        if "glossary" in str(statement).lower()
        else None
    )
    db.scalars.side_effect = lambda _statement: _result(["Customer Journey"])

    with pytest.raises(HTTPException) as failure:
        ai_suggestions.create_suggested_business_terms(
            db,
            GLOSSARY_ID,
            BulkBusinessTermsRequest.model_validate(
                {
                    "terms": [
                        {"name": " customer   journey ", "definition": "An experience."}
                    ]
                }
            ),
            actor,
        )

    assert getattr(failure.value, "status_code", None) == 409
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize(
    "kind", ["business_term", "business_object", "business_attribute"]
)
def test_bulk_create_uses_existing_creation_service_and_commits_once(
    ai_context, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    actor, db, _provider = ai_context
    db.scalar.side_effect = lambda statement: (
        Glossary(
            id=GLOSSARY_ID,
            name="Customer glossary",
            description="Terms for customer services.",
            domain_id=DOMAIN_ID,
            glossary_owner_id=1,
            status="public",
        )
        if "glossary" in str(statement).lower()
        else None
    )
    db.scalars.side_effect = lambda _statement: _result([])
    created = BusinessTerm(
        id=41,
        glossary_id=GLOSSARY_ID,
        name="Customer Journey",
        definition="An experience.",
        business_term_owner_id=actor.id,
    )
    create = MagicMock(return_value=created)
    monkeypatch.setattr(ai_suggestions, "create_term", create)

    result = ai_suggestions.create_suggested_business_terms(
        db,
        GLOSSARY_ID,
        BulkBusinessTermsRequest.model_validate(
            {
                "terms": [
                    {
                        "name": "Customer Journey",
                        "definition": "An experience.",
                        "kind": kind,
                    }
                ]
            }
        ),
        actor,
    )

    assert result == [created]
    assert create.call_args.kwargs["commit"] is False
    assert create.call_args.args[1].business_term_owner_id == actor.id
    assert create.call_args.args[1].kind == kind
    assert create.call_args.args[1].status == "draft"
    db.commit.assert_called_once()
    db.refresh.assert_called_once_with(created)


def test_bulk_create_rolls_back_when_any_term_cannot_be_created(
    ai_context, monkeypatch: pytest.MonkeyPatch
) -> None:
    actor, db, _provider = ai_context
    db.scalar.side_effect = lambda statement: (
        Glossary(
            id=GLOSSARY_ID,
            name="Customer glossary",
            description="Terms for customer services.",
            domain_id=DOMAIN_ID,
            glossary_owner_id=1,
            status="public",
        )
        if "glossary" in str(statement).lower()
        else None
    )
    db.scalars.side_effect = lambda _statement: _result([])
    monkeypatch.setattr(
        ai_suggestions,
        "create_term",
        MagicMock(
            side_effect=[
                BusinessTerm(
                    id=41,
                    glossary_id=GLOSSARY_ID,
                    name="Customer Journey",
                    definition="An experience.",
                    business_term_owner_id=actor.id,
                ),
                HTTPException(status_code=422, detail="Invalid term"),
            ]
        ),
    )

    with pytest.raises(HTTPException, match="Invalid term"):
        ai_suggestions.create_suggested_business_terms(
            db,
            GLOSSARY_ID,
            BulkBusinessTermsRequest.model_validate(
                {
                    "terms": [
                        {"name": "Customer Journey", "definition": "An experience."},
                        {"name": "Digital Channel", "definition": "A route."},
                    ]
                }
            ),
            actor,
        )

    db.rollback.assert_called_once()
    db.commit.assert_not_called()


def test_normalized_name_handles_unicode_case_and_spaces() -> None:
    assert normalize_term_name("Straße   Journey") == normalize_term_name(
        "STRASSE Journey"
    )


def test_ai_request_schema_rejects_extra_client_context() -> None:
    with pytest.raises(ValidationError):
        AiBusinessTermsRequest.model_validate(
            {"source_text": SOURCE_TEXT, "domain_name": "untrusted"}
        )


def test_ai_suggestions_share_expensive_request_budgets() -> None:
    middleware = RateLimitMiddleware(MagicMock())
    for path in (
        f"/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
        f"/api/glossaries/{GLOSSARY_ID}/business-terms/ai-suggestions",
    ):
        assert middleware.category(path, "POST") == "expensive"
