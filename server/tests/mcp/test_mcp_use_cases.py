"""Use Case creation shares catalogue policy without impersonating credential issuers."""

from dataclasses import replace
from datetime import datetime
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.authorization.contribution_catalogue import ContributionGroup
from app.authorization.principal import AgentPrincipal
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.mcp import service
from app.use_cases.model import UseCase
from app.use_cases.schemas import UseCaseWrite
from app.users.model import User


@pytest.fixture
def creation():
    # Existing human ownership is separate from the identity performing the write.
    owner = User(id=7, role="guest")
    db = MagicMock()
    db.info = {}
    db.get.side_effect = lambda model, identifier: {
        (Domain, 2): Domain(id=2, functional_owner_id=7),
        (User, 7): owner,
    }.get((model, identifier))
    db.scalar.return_value = None
    # An existing Data Domain without explicit switches enables its contribution groups.
    db.execute.return_value.mappings.return_value = [
        {"id": 2, **{f"{group.value}_enabled": None for group in ContributionGroup}}
    ]

    def refresh(case: UseCase) -> None:
        case.id = 11
        case.created_at = case.updated_at = datetime(2026, 10, 26, 12)

    db.refresh.side_effect = refresh
    data = UseCaseWrite(
        name="Customer retention",
        description="Identify customers at risk of leaving.",
        business_objective="Improve retention.",
        type="offensive",
        domain_id=2,
        use_case_owner_id=7,
    )
    agent = AgentPrincipal(
        3, 4, "Customer steward", 2, "steward", frozenset({"use_case_create"})
    )
    return db, data, agent, owner


@pytest.mark.parametrize("role", ["steward", "lead_data_steward"])
def test_agent_creates_use_case_with_human_owner(creation, role):
    # Both stewardship roles can create, and neither becomes the accountable human owner.
    db, data, agent, _owner = creation
    agent = replace(agent, domain_role=role)
    result = service.create_use_case(data, db, agent)
    assert result.id == 11 and result.status == "proposed"
    assert result.use_case_owner_id == 7 and result.domain_id == 2
    assert result.url.endswith("#use-cases/11")
    assert db.info["audit_actor"] is agent
    db.commit.assert_called_once()


@pytest.mark.parametrize(
    "change",
    [
        {"domain_role": "reader"},
        {"domain_id": 3},
        {"permissions": frozenset()},
        {"permissions": frozenset({"use_case_get"})},
    ],
)
def test_agent_creation_fails_closed_even_at_shared_service(creation, change):
    # Alternate service entry points cannot bypass role, exact-domain or explicit-grant checks.
    db, data, agent, _owner = creation
    with pytest.raises(HTTPException) as error:
        service.create_use_case(data, db, replace(agent, **change))
    assert error.value.status_code == 403
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("field", ["domain_id", "use_case_owner_id"])
def test_creation_rejects_missing_references(creation, field):
    # Invalid catalogue references cannot create a partial Use Case.
    db, data, _agent, owner = creation
    owner.role = "admin"
    with pytest.raises(HTTPException) as error:
        service.create_use_case(data.model_copy(update={field: 999}), db, owner)
    assert error.value.status_code == 422
    db.commit.assert_not_called()


def test_human_mcp_creation_preserves_self_ownership_rule(creation):
    # A domain's functional owner still cannot assign another human through MCP.
    db, data, _agent, owner = creation
    result = service.create_use_case(data, db, owner)
    assert result.use_case_owner_id == owner.id
    db.reset_mock()
    other = User(id=8, role="guest")
    db.get.side_effect = lambda model, identifier: {
        (Domain, 2): Domain(id=2, functional_owner_id=7),
        (User, 8): other,
    }.get((model, identifier))
    with pytest.raises(HTTPException) as error:
        service.create_use_case(
            data.model_copy(update={"use_case_owner_id": 8}), db, owner
        )
    assert error.value.status_code == 403
    db.commit.assert_not_called()


def test_agent_settings_catalogue_exposes_separate_creation_grant():
    # The settings UI receives the server-owned write option without enabling it by default.
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[get_current_user] = lambda: User(id=1, role="admin")
    try:
        response = TestClient(app).get("/admin/external-agent-tokens/tools")
        assert response.status_code == 200
        option = next(
            item for item in response.json() if item["name"] == "use_case_create"
        )
        assert option["available"] and option["label"] == "Create use case"
        assert (
            "Steward" in option["description"]
            and "human owner" in option["description"]
        )
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
