from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.business_terms import service as business_term_service
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.glossaries import service as glossary_service
from app.glossaries.model import Glossary
from app.main import app
from app.users.model import User

client = TestClient(app)


def test_delete_glossary_reports_reference_conflict(glossary_context) -> None:
    _user, _glossary, session = glossary_context
    session.commit.side_effect = IntegrityError(
        "delete", {}, Exception("private details")
    )
    response = client.delete("/glossaries/20")
    assert response.status_code == 409
    assert "still referenced" in response.json()["detail"]
    assert "private details" not in response.text
    session.rollback.assert_called_once()


payload = {
    "name": "Customer glossary",
    "description": "Customer vocabulary",
    "domain_id": 10,
    "glossary_owner_id": 1,
}


stored_fields = {
    "is_collection": False,
    "status": "public",
    "glossary_parent_id": None,
    "allow_incoming_cross_glossary_relationships": False,
    "allow_outgoing_cross_glossary_relationships": False,
}


@pytest.fixture
def glossary_context(
    monkeypatch,
) -> Generator[tuple[User, Glossary, MagicMock], None, None]:
    # This fake session isolates legacy glossary authority; real PostgreSQL tests exercise contribution scopes.
    monkeypatch.setattr(
        glossary_service, "require_resource_contribution", lambda *args, **kwargs: None
    )
    monkeypatch.setattr(
        glossary_service, "require_contribution", lambda *args, **kwargs: None
    )
    user = User(id=1, role="guest")
    glossary = Glossary(id=20, **payload, **stored_fields)
    domain = Domain(id=10, name="Customers", description="", functional_owner_id=1)
    session = MagicMock()
    records = {
        (Glossary, 20): glossary,
        (Domain, 10): domain,
        (Domain, 11): Domain(id=11),
        (User, 1): user,
        (User, 2): User(id=2, role="guest"),
    }
    session.get.side_effect = lambda model, identifier, **_kwargs: records.get(
        (model, identifier)
    )

    def refresh(record: Glossary) -> None:
        if record.id is None:
            record.id = 21

    session.refresh.side_effect = refresh

    def scalar(statement):
        if "user_domain_responsibility" in str(statement):
            params = statement.compile().params
            return (
                1
                if params.get("user_id_1") == 1
                and params.get("domain_id_1") == 10
                and "lead_data_steward" in params.get("role_1", [])
                else None
            )
        return 0

    session.scalar.side_effect = scalar
    session.scalars.return_value.all.return_value = [glossary]
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield user, glossary, session
    finally:
        app.dependency_overrides.clear()


def test_relationship_target_routes_accept_repeated_glossary_ids(
    glossary_context, monkeypatch
) -> None:
    captured: list[list[int]] = []
    monkeypatch.setattr(
        business_term_service,
        "search_relationship_target_terms",
        lambda _db, _term, ids, *_args: captured.append(ids) or [],
    )
    response = client.get(
        "/business-terms/relationship-targets",
        params=[
            ("source_term_id", "4"),
            ("target_glossary_id", "20"),
            ("target_glossary_id", "21"),
        ],
    )
    assert response.status_code == 200
    assert response.json() == []
    assert captured == [[20, 21]]


def test_relationship_target_glossary_route_forwards_excluded_ids(
    glossary_context, monkeypatch
) -> None:
    captured: list[list[int]] = []
    monkeypatch.setattr(
        glossary_service,
        "list_relationship_target_glossaries",
        lambda _db, _source, _user, _query, _offset, _limit, excluded: (
            captured.append(excluded) or []
        ),
    )
    response = client.get(
        "/glossaries/relationship-targets",
        params=[
            ("source_glossary_id", "20"),
            ("exclude_ids", "20"),
            ("exclude_ids", "21"),
        ],
    )
    assert response.status_code == 200
    assert response.json() == []
    assert captured == [[20, 21]]


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/glossaries"),
        ("GET", "/glossaries"),
        ("GET", "/glossaries/20"),
        ("PUT", "/glossaries/20"),
        ("DELETE", "/glossaries/20"),
    ],
)
def test_glossary_routes_require_login(method: str, path: str) -> None:
    assert client.request(method, path, json=payload).status_code == 401


def test_create_glossary(glossary_context) -> None:
    _user, _glossary, session = glossary_context
    response = client.post("/glossaries", json=payload)
    assert response.status_code == 201
    assert response.json() == {"id": 21, **payload, **stored_fields}
    session.add.assert_called_once()
    session.commit.assert_called_once()


def test_unassigned_guest_cannot_create_self_owned_glossary(
    glossary_context,
) -> None:
    _user, _glossary, session = glossary_context
    session.scalar.side_effect = lambda statement: (
        None if "user_domain_responsibility" in str(statement) else 0
    )

    response = client.post("/glossaries", json=payload)

    assert response.status_code == 403
    session.commit.assert_not_called()


def test_list_glossaries_filtered_by_domain_with_pagination(glossary_context) -> None:
    _user, _glossary, session = glossary_context
    response = client.get("/glossaries?domain_id=10&offset=2&limit=5")
    assert response.status_code == 200
    assert response.json() == [{"id": 20, **payload, **stored_fields}]
    statement = session.scalars.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "glossary.domain_id = 10" in sql
    assert "ORDER BY glossary.id" in sql
    assert "LIMIT 5 OFFSET 2" in sql


def test_list_glossaries_without_domain_filter(glossary_context) -> None:
    _user, _glossary, session = glossary_context
    assert client.get("/glossaries").status_code == 200
    statement = session.scalars.call_args.args[0]
    assert "glossary.domain_id =" not in str(statement)


def test_empty_glossary_list(glossary_context) -> None:
    _user, _glossary, session = glossary_context
    session.scalars.return_value.all.return_value = []
    assert client.get("/glossaries").json() == []


def test_read_glossary(glossary_context) -> None:
    response = client.get("/glossaries/20")
    assert response.status_code == 200
    assert response.json() == {"id": 20, **payload, **stored_fields}


def test_update_glossary(glossary_context) -> None:
    _user, glossary, session = glossary_context
    response = client.put(
        "/glossaries/20",
        json={**payload, "name": "Updated", "description": "", "domain_id": 10},
    )
    assert response.status_code == 200
    assert glossary.name == "Updated"
    assert glossary.description == ""
    assert glossary.domain_id == 10
    session.commit.assert_called_once()


def test_update_glossary_cross_glossary_settings(glossary_context) -> None:
    _user, glossary, _session = glossary_context
    response = client.put(
        "/glossaries/20",
        json={
            **payload,
            **stored_fields,
            "allow_incoming_cross_glossary_relationships": True,
            "allow_outgoing_cross_glossary_relationships": True,
        },
    )

    assert response.status_code == 200
    assert glossary.allow_incoming_cross_glossary_relationships is True
    assert glossary.allow_outgoing_cross_glossary_relationships is True
    assert response.json()["allow_incoming_cross_glossary_relationships"] is True
    assert response.json()["allow_outgoing_cross_glossary_relationships"] is True


def test_update_omitted_cross_glossary_settings_preserves_existing_values(
    glossary_context,
) -> None:
    _user, glossary, _session = glossary_context
    glossary.allow_incoming_cross_glossary_relationships = True
    glossary.allow_outgoing_cross_glossary_relationships = True

    response = client.put("/glossaries/20", json=payload)

    assert response.status_code == 200
    assert response.json()["allow_incoming_cross_glossary_relationships"] is True
    assert response.json()["allow_outgoing_cross_glossary_relationships"] is True


def test_glossary_cannot_move_to_unmanaged_domain(glossary_context) -> None:
    _user, _glossary, session = glossary_context

    response = client.put(
        "/glossaries/20",
        json={**payload, "domain_id": 11},
    )

    assert response.status_code == 403
    session.commit.assert_not_called()


def test_delete_glossary(glossary_context) -> None:
    _user, glossary, session = glossary_context
    response = client.delete("/glossaries/20")
    assert response.status_code == 204
    assert response.content == b""
    session.delete.assert_called_once_with(glossary)
    session.commit.assert_called_once()


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
def test_missing_glossary(glossary_context, method: str) -> None:
    assert client.request(method, "/glossaries/999", json=payload).status_code == 404


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_non_owner_cannot_manage_glossary(glossary_context, method: str) -> None:
    user, _glossary, session = glossary_context
    user.id = 2
    assert client.request(method, "/glossaries/20", json=payload).status_code == 403
    session.commit.assert_not_called()


def test_unassigned_guest_cannot_manage_own_glossary(glossary_context) -> None:
    user, glossary, session = glossary_context
    user.id = glossary.glossary_owner_id
    session.scalar.side_effect = lambda statement: (
        None if "user_domain_responsibility" in str(statement) else 0
    )

    response = client.put("/glossaries/20", json=payload)

    assert response.status_code == 403
    session.commit.assert_not_called()


def test_guest_cannot_create_glossary_for_another_user(glossary_context) -> None:
    _user, _glossary, session = glossary_context
    assert (
        client.post("/glossaries", json={**payload, "glossary_owner_id": 2}).status_code
        == 403
    )
    session.add.assert_not_called()


def test_owner_cannot_transfer_ownership(glossary_context) -> None:
    _user, glossary, session = glossary_context
    assert (
        client.put(
            "/glossaries/20", json={**payload, "glossary_owner_id": 2}
        ).status_code
        == 403
    )
    assert glossary.glossary_owner_id == 1
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "method,path", [("POST", "/glossaries"), ("PUT", "/glossaries/20")]
)
def test_admin_can_assign_owner(glossary_context, method: str, path: str) -> None:
    user, _glossary, session = glossary_context
    user.role = "admin"
    response = client.request(method, path, json={**payload, "glossary_owner_id": 2})
    assert response.status_code in (200, 201)
    assert response.json()["glossary_owner_id"] == 2
    session.commit.assert_called_once()


def test_admin_can_delete_another_owners_glossary(glossary_context) -> None:
    user, _glossary, session = glossary_context
    user.id = 2
    user.role = "admin"
    assert client.delete("/glossaries/20").status_code == 204
    session.commit.assert_called_once()


@pytest.mark.parametrize(
    "method,path", [("POST", "/glossaries"), ("PUT", "/glossaries/20")]
)
@pytest.mark.parametrize("field", ["domain_id", "glossary_owner_id"])
def test_rejects_nonexistent_references(
    glossary_context, method: str, path: str, field: str
) -> None:
    user, _glossary, session = glossary_context
    user.role = "admin"
    assert client.request(method, path, json={**payload, field: 999}).status_code == 422
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"name": ""},
        {"name": "x" * 256},
        {"domain_id": 0},
        {"glossary_owner_id": -1},
        {"description": None},
        {"unexpected": "value"},
    ],
)
def test_invalid_glossary_input(glossary_context, changes: dict[str, object]) -> None:
    _user, _glossary, session = glossary_context
    assert client.post("/glossaries", json={**payload, **changes}).status_code == 422
    session.commit.assert_not_called()


@pytest.mark.parametrize("query", ["limit=0", "limit=1001", "offset=-1", "domain_id=0"])
def test_invalid_list_query(glossary_context, query: str) -> None:
    assert client.get(f"/glossaries?{query}").status_code == 422


@pytest.mark.parametrize(
    "method,path", [("POST", "/glossaries"), ("PUT", "/glossaries/20")]
)
def test_integrity_error_rolls_back(glossary_context, method: str, path: str) -> None:
    _user, _glossary, session = glossary_context
    session.commit.side_effect = IntegrityError(
        "write", {}, Exception("private details")
    )
    response = client.request(method, path, json=payload)
    assert response.status_code == 409
    assert "private details" not in response.text
    session.rollback.assert_called_once()
