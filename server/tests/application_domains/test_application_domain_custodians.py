"""Custodian assignment contracts and exact application-domain authority."""

from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import UserApplicationDomainResponsibility
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User

client = TestClient(app)
BASE = "/application-domains/10/custodians"


@pytest.fixture
def custody() -> Generator[tuple[User, User, ApplicationDomain, MagicMock], None, None]:
    # Keep real service and HTTP rules while isolating expected persistence outcomes.
    owner = User(
        id=1,
        username="owner",
        firstname="Application",
        lastname="Owner",
        email="owner@example.test",
        role="guest",
    )
    candidate = User(
        id=2,
        username="custodian",
        firstname="Technical",
        lastname="Custodian",
        email="technical@example.test",
        role="guest",
    )
    domain = ApplicationDomain(
        id=10,
        name="Insurance",
        description="Insurance applications",
        application_domain_owner_id=owner.id,
    )
    db = MagicMock()
    db.info = {}
    db.get.side_effect = lambda model, identifier, **_kwargs: (
        domain
        if model is ApplicationDomain and identifier == 10
        else owner
        if model is User and identifier == 1
        else candidate
        if model is User and identifier == 2
        else None
    )
    db.execute.return_value.all.return_value = []
    db.scalar.return_value = None
    db.scalars.return_value = [candidate]

    def refresh(assignment: UserApplicationDomainResponsibility) -> None:
        # Simulate the stable assignment identity generated during a successful save.
        assignment.id = 42

    db.refresh.side_effect = refresh
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: owner
    try:
        yield owner, candidate, domain, db
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", BASE),
        ("GET", f"{BASE}/candidates"),
        ("POST", BASE),
        ("DELETE", f"{BASE}/42"),
    ],
)
def test_login_required(method: str, path: str) -> None:
    # Responsibility contacts and assignment operations all require an authenticated person.
    assert client.request(method, path, json={"user_id": 2}).status_code == 401


def test_read_contacts_and_manage_permission(custody) -> None:
    # The canonical owner is always visible separately from technical assignments.
    owner, candidate, _, db = custody
    assignment = UserApplicationDomainResponsibility(
        id=42, user_id=2, application_domain_id=10, role="data_custodian"
    )
    db.execute.return_value.all.return_value = [(assignment, candidate)]
    response = client.get(BASE)
    assert response.status_code == 200
    assert response.json()["application_domain_owner"]["id"] == owner.id
    assert response.json()["assignments"][0]["user"]["id"] == candidate.id
    assert response.json()["permissions"] == {"can_manage_custodians": True}
    owner.id = 3
    assert client.get(BASE).json()["permissions"] == {"can_manage_custodians": False}


@pytest.mark.parametrize("role", ["guest", "admin"])
@pytest.mark.parametrize("responsibility", ["data_custodian", "data_engineer"])
def test_owner_or_admin_can_assign(custody, role: str, responsibility: str) -> None:
    # Owners delegate technical custody without requiring administrator or data-steward status.
    actor, _, domain, db = custody
    actor.role = role
    if role == "admin":
        actor.id = 3
    response = client.post(BASE, json={"user_id": 2, "role": responsibility})
    assert response.status_code == 201
    assert response.json()["role"] == responsibility
    assignment = db.add.call_args.args[0]
    assert assignment.application_domain_id == domain.id
    assert assignment.user_id == 2
    assert assignment.created_by_user_id == actor.id
    db.commit.assert_called_once()
    assert db.get.call_args_list[0].kwargs == {
        "with_for_update": True,
        "populate_existing": True,
    }


@pytest.mark.parametrize(
    "method,path",
    [("GET", f"{BASE}/candidates"), ("POST", BASE), ("DELETE", f"{BASE}/42")],
)
def test_unrelated_user_has_no_management_authority(
    custody, method: str, path: str
) -> None:
    # Being another domain's owner, a data steward or a custodian never grants this authority.
    actor, _, _, db = custody
    actor.id = 3
    assert client.request(method, path, json={"user_id": 2}).status_code == 403
    db.add.assert_not_called()
    db.delete.assert_not_called()
    db.commit.assert_not_called()


def test_candidate_search_is_enabled_bounded_and_excludes_existing_custodians(
    custody,
) -> None:
    # Search returns eligible people without offering an existing exact-domain assignment twice.
    _, _, _, db = custody
    response = client.get(f"{BASE}/candidates?search=Technical")
    assert response.status_code == 200
    assert response.json()[0]["display_name"] == "Technical Custodian"
    sql = str(
        db.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "NOT (EXISTS" in sql
    assert "is_disabled IS false" in sql
    assert "LIMIT 20" in sql
    assert "data_custodian" in sql


@pytest.mark.parametrize(
    "payload",
    [
        {"user_id": 0},
        {"user_id": -1},
        {"user_id": 2, "role": "application_domain_owner"},
        {"user_id": 2, "application_domain_id": 20},
    ],
)
def test_invalid_assignment_contract(custody, payload: dict[str, object]) -> None:
    # Assigning a custodian cannot inject ownership or change the route's domain.
    assert client.post(BASE, json=payload).status_code == 422


def test_missing_and_disabled_people(custody) -> None:
    # New technical custody must identify an enabled existing user.
    _, candidate, _, db = custody
    assert client.post(BASE, json={"user_id": 99}).status_code == 404
    candidate.is_disabled = True
    assert client.post(BASE, json={"user_id": 2}).status_code == 422
    db.commit.assert_not_called()


def test_duplicate_assignment_conflicts(custody) -> None:
    # A user can hold custody only once in an exact application domain.
    _, _, _, db = custody
    db.scalar.return_value = 42
    assert client.post(BASE, json={"user_id": 2}).status_code == 409
    db.add.assert_not_called()


def test_remove_is_domain_and_role_scoped(custody) -> None:
    # Removal cannot target another domain's assignment or its protected owner responsibility.
    _, _, _, db = custody
    assignment = UserApplicationDomainResponsibility(
        id=42, user_id=2, application_domain_id=10, role="data_custodian"
    )
    db.scalar.return_value = assignment
    assert client.delete(f"{BASE}/42").status_code == 204
    statement = str(
        db.scalar.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "application_domain_id = 10" in statement
    assert "role = 'data_custodian'" in statement.replace("`", "")
    db.delete.assert_called_once_with(assignment)


@pytest.mark.parametrize("method,path", [("POST", BASE), ("DELETE", f"{BASE}/42")])
def test_integrity_conflicts_roll_back_and_hide_internal_details(
    custody, method: str, path: str
) -> None:
    # Foreign-key races must leave neither an assignment nor a partial audit record behind.
    _, _, _, db = custody
    if method == "DELETE":
        db.scalar.return_value = UserApplicationDomainResponsibility(
            id=42, user_id=2, application_domain_id=10, role="data_custodian"
        )
    db.commit.side_effect = IntegrityError(
        "write", {}, Exception("private database details")
    )
    response = client.request(method, path, json={"user_id": 2})
    assert response.status_code == 409
    assert "private database details" not in response.text
    db.rollback.assert_called_once()


def test_missing_domain_and_assignment(custody) -> None:
    # Missing records have deliberate errors rather than silently accepting a no-op.
    assert client.get("/application-domains/99/custodians").status_code == 404
    assert (
        client.post(
            "/application-domains/99/custodians", json={"user_id": 2}
        ).status_code
        == 404
    )
    assert client.delete(f"{BASE}/99").status_code == 404


def test_reusable_removal_service_cannot_remove_ownership(custody) -> None:
    # Runtime protection complements HTTP validation for internal callers of the shared service.
    from fastapi import HTTPException

    from app.application_domains.custodian_service import remove_custodian

    actor, _, _, db = custody
    with pytest.raises(HTTPException) as error:
        remove_custodian(10, 42, db, actor, "application_domain_owner")  # type: ignore[arg-type]
    assert error.value.status_code == 422
    db.delete.assert_not_called()
