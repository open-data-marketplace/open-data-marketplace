"""Documented Business layer graph contracts without database setup."""

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.business_terms.explorer import read_business_linkage
from app.business_terms.linkage_schemas import (
    BUSINESS_LINKAGE_EXAMPLES,
    BusinessLinkageErrorResponse,
    BusinessLinkageResponse,
)
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User


def test_both_documented_paths_validate_against_openapi():
    # Examples are checked graph contracts, never invented client-only fields or layout coordinates.
    schema = app.openapi()
    endpoint = schema["paths"]["/business-terms/{term_id}/linkage"]["get"]
    examples = endpoint["responses"]["200"]["content"]["application/json"]["examples"]
    assert set(examples) == {"object", "attribute"}
    for key, example in examples.items():
        assert BusinessLinkageResponse.model_validate(
            example["value"]
        ) == BusinessLinkageResponse.model_validate(
            BUSINESS_LINKAGE_EXAMPLES[key]["value"]
        )
    for example in examples.values():
        graph = BusinessLinkageResponse.model_validate(example["value"])
        assert graph.schema_version == "1.0"
        assert graph.summary.nodes == 3
        assert graph.summary.edges == 2
        assert graph.completeness.complete
        assert {n.lane for n in graph.nodes} == {"business", "logical", "physical"}
        assert all(
            edge.source in {n.id for n in graph.nodes}
            and edge.target in {n.id for n in graph.nodes}
            for edge in graph.edges
        )
        assert not {"x", "y", "position", "viewport", "elk"} & set(example["value"])
    for code in ("401", "404", "422"):
        assert code in endpoint["responses"]


def test_anonymous_reader_cannot_inspect_logical_or_physical_context():
    # Logical catalogue browsing retains its existing sign-in gate even on public installations.
    with TestClient(app) as client:
        response = client.get("/business-terms/1/linkage")
    assert response.status_code == 401
    assert response.json() == {"detail": "Not authenticated"}


@pytest.mark.parametrize("reason", ["Business term not found", "Glossary not found"])
def test_missing_and_private_roots_have_the_same_opaque_error(monkeypatch, reason):
    # A checked-service failure must not reveal whether a root belongs to a private Collection.
    def absent(*_args, **_kwargs):
        # Both canonical visibility outcomes are projected to the same public error contract.
        raise HTTPException(404, reason)

    monkeypatch.setattr("app.business_terms.explorer._read_business_graph", absent)
    user = User(username="reader", password="unused", email="reader@example.test")
    with Session() as session, pytest.raises(HTTPException) as caught:
        read_business_linkage(session, user, 1)
    assert caught.value.status_code == 404
    assert caught.value.detail == "Business concept not found"


def test_invalid_business_identity_matches_the_documented_validation_error():
    # Invalid path values use the application's sanitized validation shape, without echoing submitted input.
    user = User(username="reader", password="unused", email="reader@example.test")
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        with TestClient(app) as client:
            response = client.get("/business-terms/not-an-id/linkage")
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
    assert response.status_code == 422
    error = BusinessLinkageErrorResponse.model_validate(response.json())
    assert isinstance(error.detail, list)
    assert error.detail[0].loc == ["path", "term_id"]
    assert "input" not in response.json()["detail"][0]
