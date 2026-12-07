from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.domains.steward_assignment import DomainStewardAssignment
from app.main import app
from app.users.model import User

client = TestClient(app)


@pytest.fixture
def domain_steward_context() -> Generator[tuple[User, Domain, MagicMock], None, None]:
    owner = User(
        id=1,
        username="owner",
        password="hashed",
        firstname="Domain",
        lastname="Owner",
        email="owner@example.test",
        role="guest",
    )
    domain = Domain(
        id=10,
        name="Customers",
        description="Customer data",
        functional_owner_id=owner.id,
    )
    session = MagicMock()
    session.get.side_effect = lambda model, identifier: (
        domain
        if model is Domain and identifier == domain.id
        else owner
        if model is User and identifier == owner.id
        else User(
            id=2,
            username="steward",
            password="hashed",
            firstname="Data",
            lastname="Steward",
            email="steward@example.test",
            role="guest",
        )
        if model is User and identifier == 2
        else None
    )
    session.execute.return_value.all.return_value = []
    session.scalar.return_value = None

    def refresh(record: object) -> None:
        assert isinstance(record, User | Domain | DomainStewardAssignment)
        if getattr(record, "id", None) is None:
            record.id = 8

    session.refresh.side_effect = refresh
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: owner
    try:
        yield owner, domain, session
    finally:
        app.dependency_overrides.clear()


def test_list_domain_stewards_includes_owner_and_permission(
    domain_steward_context,
) -> None:
    response = client.get("/domains/10/stewards")

    assert response.status_code == 200
    assert response.json() == {
        "domain_owner": {
            "id": 1,
            "display_name": "Domain Owner",
            "email": "owner@example.test",
        },
        "assignments": [],
        "permissions": {"can_manage_stewards": True},
    }


def test_domain_owner_can_add_steward(domain_steward_context) -> None:
    _owner, _domain, session = domain_steward_context

    response = client.post(
        "/domains/10/stewards",
        json={"user_id": 2, "role": "DATA_STEWARD"},
    )

    assert response.status_code == 201
    assert response.json()["role"] == "DATA_STEWARD"
    assert response.json()["user"] == {
        "id": 2,
        "display_name": "Data Steward",
        "email": "",
    }
    assignment = session.add.call_args.args[0]
    assert assignment.domain_id == 10
    assert assignment.user_id == 2
    assert assignment.created_by_user_id == 1
    session.commit.assert_called_once()


def test_duplicate_domain_steward_returns_conflict(domain_steward_context) -> None:
    _owner, _domain, session = domain_steward_context
    session.scalar.return_value = 4

    response = client.post(
        "/domains/10/stewards",
        json={"user_id": 2, "role": "LEAD_DATA_STEWARD"},
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "This user is already assigned to the domain"
    session.add.assert_not_called()


def test_domain_owner_cannot_be_added_as_steward(domain_steward_context) -> None:
    response = client.post(
        "/domains/10/stewards",
        json={"user_id": 1, "role": "DATA_STEWARD"},
    )

    assert response.status_code == 422


def test_unknown_user_cannot_be_added_as_steward(domain_steward_context) -> None:
    _owner, domain, session = domain_steward_context
    session.get.side_effect = lambda model, identifier: (
        domain
        if model is Domain
        else User(
            id=1,
            username="owner",
            password="hashed",
            firstname="Domain",
            lastname="Owner",
            email="owner@example.test",
            role="guest",
        )
        if model is User and identifier == 1
        else None
    )

    response = client.post(
        "/domains/10/stewards",
        json={"user_id": 999, "role": "DATA_STEWARD"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "User not found"


def test_invalid_steward_role_is_rejected(domain_steward_context) -> None:
    response = client.post(
        "/domains/10/stewards",
        json={"user_id": 2, "role": "DOMAIN_OWNER"},
    )

    assert response.status_code == 422


def test_lead_assignment_can_manage_stewards(domain_steward_context) -> None:
    _owner, _domain, session = domain_steward_context
    lead = User(
        id=3,
        username="lead",
        password="hashed",
        email="lead@example.test",
        role="steward",
    )
    app.dependency_overrides[get_current_user] = lambda: lead
    session.scalar.return_value = 7

    response = client.get("/domains/10/stewards")

    assert response.status_code == 200
    assert response.json()["permissions"]["can_manage_stewards"] is True


def test_global_lead_role_does_not_grant_domain_steward_management(
    domain_steward_context,
) -> None:
    _owner, _domain, session = domain_steward_context
    user = User(
        id=3,
        username="ordinary",
        password="hashed",
        email="ordinary@example.test",
        role="lead_data_steward",
    )
    app.dependency_overrides[get_current_user] = lambda: user
    session.scalar.return_value = None

    response = client.get("/domains/10/stewards/candidates?search=data")

    assert response.status_code == 403
    session.scalars.assert_not_called()


def test_unauthorized_user_cannot_add_stewards(domain_steward_context) -> None:
    _owner, _domain, session = domain_steward_context
    user = User(
        id=3,
        username="ordinary",
        password="hashed",
        email="ordinary@example.test",
        role="steward",
    )
    app.dependency_overrides[get_current_user] = lambda: user
    session.scalar.return_value = None

    response = client.post(
        "/domains/10/stewards",
        json={"user_id": 2, "role": "DATA_STEWARD"},
    )

    assert response.status_code == 403
    session.add.assert_not_called()


def test_assignment_cannot_be_removed_through_another_domain(
    domain_steward_context,
) -> None:
    _owner, _domain, session = domain_steward_context
    session.scalar.side_effect = [None]

    response = client.delete("/domains/10/stewards/999")

    assert response.status_code == 404
    assert response.json()["detail"] == "Steward assignment not found"
    session.delete.assert_not_called()


def test_domain_owner_assignment_cannot_be_removed(domain_steward_context) -> None:
    _owner, _domain, session = domain_steward_context
    session.scalar.return_value = DomainStewardAssignment(
        id=99,
        domain_id=10,
        user_id=1,
        role="DATA_STEWARD",
    )

    response = client.delete("/domains/10/stewards/99")

    assert response.status_code == 409
    assert (
        response.json()["detail"] == "The domain owner cannot be removed as a steward"
    )
    session.delete.assert_not_called()


def test_unknown_domain_stewards_return_not_found(domain_steward_context) -> None:
    _owner, _domain, session = domain_steward_context
    session.get.side_effect = lambda model, identifier: None

    response = client.get("/domains/999/stewards")

    assert response.status_code == 404
