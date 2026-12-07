from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User

client = TestClient(app)


def test_delete_domain_rolls_back_conflicts(domain_context) -> None:
    _user, _domain, session = domain_context
    session.commit.side_effect = IntegrityError(
        "delete", {}, Exception("private details")
    )
    response = client.delete("/domains/10")
    assert response.status_code == 409
    assert response.json()["detail"] == "Domain could not be deleted"
    assert "private details" not in response.text
    session.rollback.assert_called_once()


def test_delete_domain_rolls_back_cleanup_failures(domain_context) -> None:
    _user, _domain, session = domain_context
    session.execute.side_effect = IntegrityError(
        "delete", {}, Exception("private details")
    )
    response = client.delete("/domains/10")
    assert response.status_code == 409
    assert response.json()["detail"] == "Domain could not be deleted"
    session.rollback.assert_called_once()
    session.commit.assert_not_called()
    session.delete.assert_not_called()


payload = {
    "name": "Customers",
    "description": "Customer data",
    "functional_owner_id": 1,
    "icon": "users",
    "parent_domain_id": None,
}


@pytest.fixture
def domain_context() -> Generator[tuple[User, Domain, MagicMock], None, None]:
    user = User(id=1, role="guest")
    domain = Domain(id=10, **payload)
    session = MagicMock()
    session.get.side_effect = lambda model, identifier: (
        domain
        if model is Domain and identifier == 10
        else user
        if model is User and identifier in (1, 2)
        else None
    )

    def refresh(record: Domain) -> None:
        if record.id is None:
            record.id = 11

    session.refresh.side_effect = refresh
    session.scalars.return_value.all.return_value = [domain]
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield user, domain, session
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/domains"),
        ("GET", "/domains"),
        ("GET", "/admin/domains"),
        ("GET", "/domains/10"),
        ("PUT", "/domains/10"),
        ("DELETE", "/domains/10"),
    ],
)
def test_domain_routes_require_login(method: str, path: str) -> None:
    assert client.request(method, path, json=payload).status_code == 401


def test_create_domain(domain_context) -> None:
    user, _domain, session = domain_context
    user.role = "admin"
    response = client.post("/domains", json=payload)
    assert response.status_code == 201
    assert response.json() == {"id": 11, **payload}
    assert session.add.call_count == 2
    assert session.add.call_args_list[0].args[0].name == payload["name"]
    assert session.add.call_args_list[1].args[0].role == "data_domain_owner"
    session.commit.assert_called_once()


def test_unassigned_guest_cannot_create_domain(domain_context) -> None:
    user, _domain, session = domain_context

    response = client.post("/domains", json=payload)

    assert response.status_code == 403
    session.commit.assert_not_called()


def test_create_domain_defaults_missing_icon(domain_context) -> None:
    user, _domain, session = domain_context
    user.role = "admin"
    legacy_payload = {key: value for key, value in payload.items() if key != "icon"}
    response = client.post("/domains", json=legacy_payload)

    assert response.status_code == 201
    assert response.json()["icon"] == "layers-3"
    assert session.add.call_args_list[0].args[0].icon == "layers-3"


@pytest.mark.parametrize("root_only", [False, True])
def test_list_domains_with_pagination(domain_context, root_only: bool) -> None:
    _user, _domain, session = domain_context
    response = client.get(
        f"/domains?offset=2&limit=5&root_only={str(root_only).lower()}"
    )
    assert response.status_code == 200
    assert response.json() == [{"id": 10, **payload}]
    statement = session.scalars.call_args.args[0]
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "ORDER BY domain.id" in sql
    assert "LIMIT 5 OFFSET 2" in sql
    assert ("domain.parent_domain_id IS NULL" in sql) is root_only


def test_empty_domain_list(domain_context) -> None:
    _user, _domain, session = domain_context
    session.scalars.return_value.all.return_value = []
    assert client.get("/domains").json() == []


@pytest.mark.parametrize("role", ["guest"])
def test_admin_domain_overview_denies_non_admins(domain_context, role) -> None:
    user, _domain, session = domain_context
    user.role = role

    response = client.get("/admin/domains")

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "You do not have permission to access this page."
    )
    session.scalars.assert_not_called()


def test_admin_domain_overview_preserves_pagination(domain_context) -> None:
    user, _domain, session = domain_context
    user.role = "admin"

    response = client.get("/admin/domains?offset=2&limit=5")

    assert response.status_code == 200
    assert response.json() == [{"id": 10, **payload}]
    sql = str(
        session.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "LIMIT 5 OFFSET 2" in sql


def test_read_domain(domain_context) -> None:
    response = client.get("/domains/10")
    assert response.status_code == 200
    assert response.json() == {"id": 10, **payload}


def test_update_domain(domain_context) -> None:
    _user, domain, session = domain_context
    response = client.put(
        "/domains/10", json={**payload, "name": "Updated", "description": ""}
    )
    assert response.status_code == 200
    assert domain.name == "Updated"
    assert domain.description == ""
    assert domain.icon == "users"
    session.commit.assert_called_once()


def test_transfer_domain_owner_syncs_domain_responsibilities(domain_context) -> None:
    user, domain, session = domain_context
    user.role = "admin"

    response = client.put("/domains/10", json={**payload, "functional_owner_id": 2})

    assert response.status_code == 200
    assert domain.functional_owner_id == 2
    new_owner_assignment = session.add.call_args.args[0]
    assert isinstance(new_owner_assignment, UserDomainResponsibility)
    assert new_owner_assignment.user_id == 2
    assert new_owner_assignment.domain_id == domain.id
    assert new_owner_assignment.role == "data_domain_owner"
    assert session.execute.call_count == 2
    transfer_cleanup = str(
        session.execute.call_args_list[1]
        .args[0]
        .compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )
    assert "user_domain_responsibility.user_id = 2" in transfer_cleanup
    assert (
        "user_domain_responsibility.role IN ('steward', 'lead_data_steward')"
        in transfer_cleanup
    )


def test_create_domain_with_parent(domain_context) -> None:
    user, _domain, session = domain_context
    user.role = "admin"
    parent = Domain(id=11, name="Business", description="", functional_owner_id=1)
    session.scalars.return_value.all.return_value = [_domain, parent]
    session.get.side_effect = lambda model, identifier: (
        parent
        if model is Domain and identifier == 11
        else Domain(id=10, **payload)
        if model is Domain and identifier == 10
        else User(id=1, role="guest")
        if model is User and identifier in (1, 2)
        else None
    )

    response = client.post("/domains", json={**payload, "parent_domain_id": 11})

    assert response.status_code == 201
    assert response.json()["parent_domain_id"] == 11


@pytest.mark.parametrize("parent_domain_id", [999])
def test_create_domain_rejects_invalid_parent(
    domain_context, parent_domain_id: int
) -> None:
    user, _domain, session = domain_context
    user.role = "admin"

    response = client.post(
        "/domains", json={**payload, "parent_domain_id": parent_domain_id}
    )

    assert response.status_code == 422
    session.add.assert_not_called()


@pytest.mark.parametrize("parent_domain_id", [10, 999])
def test_update_domain_rejects_invalid_parent(
    domain_context, parent_domain_id: int
) -> None:
    _user, _domain, _session = domain_context

    response = client.put(
        "/domains/10", json={**payload, "parent_domain_id": parent_domain_id}
    )

    assert response.status_code == 422


def test_update_domain_parent(domain_context) -> None:
    _user, domain, session = domain_context
    parent = Domain(id=11, name="Business", description="", functional_owner_id=1)
    session.scalars.return_value.all.return_value = [domain, parent]
    session.get.side_effect = lambda model, identifier: (
        parent
        if model is Domain and identifier == 11
        else domain
        if model is Domain and identifier == 10
        else User(id=1, role="guest")
        if model is User and identifier in (1, 2)
        else None
    )

    response = client.put("/domains/10", json={**payload, "parent_domain_id": 11})

    assert response.status_code == 200
    assert response.json()["parent_domain_id"] == 11
    assert domain.parent_domain_id == 11


@pytest.mark.parametrize(
    ("method", "parents", "parent_id", "expected_status"),
    [
        ("POST", {}, 10, 201),
        ("POST", {20: 10}, 20, 201),
        ("POST", {20: 10, 30: 20}, 30, 422),
        ("PUT", {20: 10}, 20, 422),
        ("PUT", {20: 10, 30: 20}, 30, 422),
        ("PUT", {20: 10, 30: 20, 40: None}, 40, 422),
        ("PUT", {20: 10, 40: None}, 40, 200),
        ("PUT", {20: 40, 40: None}, 20, 200),
        ("PUT", {20: 40, 30: 20, 40: None}, 30, 422),
        ("PUT", {20: 30, 30: 20}, 20, 422),
    ],
)
@pytest.mark.parametrize("indexing_enabled", ["true", "false"])
def test_domain_hierarchy_limits(
    domain_context,
    monkeypatch: pytest.MonkeyPatch,
    indexing_enabled: str,
    method: str,
    parents: dict[int, int | None],
    parent_id: int,
    expected_status: int,
) -> None:
    # Hierarchy safety must be identical whether or not catalogue changes queue indexing work.
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", indexing_enabled)
    # Evaluate both the destination ancestors and every descendant of a moved branch.
    user, domain, session = domain_context
    user.role = "admin"
    session.scalars.return_value.all.return_value = [
        domain,
        *(
            Domain(
                id=identifier,
                name=f"Domain {identifier}",
                description="",
                functional_owner_id=user.id,
                parent_domain_id=parent,
            )
            for identifier, parent in parents.items()
        ),
    ]
    path = "/domains" if method == "POST" else "/domains/10"
    response = client.request(
        method, path, json={**payload, "parent_domain_id": parent_id}
    )

    assert response.status_code == expected_status, response.text
    if expected_status == 422:
        session.commit.assert_not_called()
        session.add.assert_not_called()
        assert domain.parent_domain_id is None
    else:
        session.commit.assert_called_once()
    # Check the hierarchy read itself; indexing may subsequently read other catalogue records.
    hierarchy_reads = [
        call.args[0]
        for call in session.scalars.call_args_list
        if call.args[0].column_descriptions[0]["entity"] is Domain
    ]
    assert len(hierarchy_reads) == 1
    statement = hierarchy_reads[0]
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "ORDER BY domain.id" in sql
    assert "FOR UPDATE" in sql
    assert statement.get_execution_options()["populate_existing"] is True


def test_domain_branch_can_be_detached_to_root(domain_context) -> None:
    # Clearing a parent raises the whole branch without changing its descendants.
    _user, domain, session = domain_context
    parent = Domain(id=20, name="Parent", description="", functional_owner_id=1)
    child = Domain(
        id=30, name="Child", description="", functional_owner_id=1, parent_domain_id=10
    )
    domain.parent_domain_id = parent.id
    session.scalars.return_value.all.return_value = [domain, parent, child]

    response = client.put("/domains/10", json=payload)

    assert response.status_code == 200
    assert domain.parent_domain_id is None
    assert child.parent_domain_id == domain.id


@pytest.mark.parametrize("indexing_enabled", ["true", "false"])
def test_omitted_domain_parent_preserves_hierarchy(
    domain_context, monkeypatch: pytest.MonkeyPatch, indexing_enabled: str
) -> None:
    # Ordinary metadata edits retain the parent without locking the hierarchy, in either indexing mode.
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", indexing_enabled)
    _user, domain, session = domain_context
    domain.parent_domain_id = 20
    changes = {
        key: value for key, value in payload.items() if key != "parent_domain_id"
    }

    response = client.put("/domains/10", json={**changes, "name": "Renamed"})

    assert response.status_code == 200
    assert domain.parent_domain_id == 20
    # Indexing reads are allowed; omitting the parent must avoid reading the domain hierarchy.
    assert not any(
        call.args[0].column_descriptions[0]["entity"] is Domain
        for call in session.scalars.call_args_list
    )


def test_update_domain_without_icon_preserves_existing_icon(domain_context) -> None:
    _user, domain, _session = domain_context
    legacy_payload = {key: value for key, value in payload.items() if key != "icon"}

    response = client.put("/domains/10", json={**legacy_payload, "name": "Updated"})

    assert response.status_code == 200
    assert domain.name == "Updated"
    assert domain.icon == "users"


def test_existing_domain_without_icon_remains_readable(domain_context) -> None:
    _user, domain, _session = domain_context
    domain.icon = None

    response = client.get("/domains/10")

    assert response.status_code == 200
    assert response.json()["icon"] is None


def test_unknown_persisted_domain_icon_remains_readable(domain_context) -> None:
    _user, domain, _session = domain_context
    domain.icon = "retired-icon"

    response = client.get("/domains/10")

    assert response.status_code == 200
    assert response.json()["icon"] == "retired-icon"


def test_delete_domain(domain_context) -> None:
    _user, domain, session = domain_context
    response = client.delete("/domains/10")
    assert response.status_code == 204
    assert response.content == b""
    session.delete.assert_called_once_with(domain)
    session.commit.assert_called_once()


@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
def test_missing_domain(domain_context, method: str) -> None:
    assert client.request(method, "/domains/999", json=payload).status_code == 404


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_non_owner_cannot_manage_domain(domain_context, method: str) -> None:
    user, _domain, session = domain_context
    user.id = 2
    assert client.request(method, "/domains/10", json=payload).status_code == 403
    session.commit.assert_not_called()


def test_guest_cannot_create_domain_for_another_user(domain_context) -> None:
    _user, _domain, session = domain_context
    response = client.post("/domains", json={**payload, "functional_owner_id": 2})
    assert response.status_code == 403
    session.add.assert_not_called()


@pytest.fixture
def subdomain_context(domain_context):
    # Give the parent Owner a different child Owner and an unrelated branch.
    actor, parent, session = domain_context
    child = Domain(
        id=11, name="Child", description="", functional_owner_id=2, parent_domain_id=10
    )
    grandchild = Domain(
        id=12,
        name="Grandchild",
        description="",
        functional_owner_id=2,
        parent_domain_id=11,
    )
    unrelated = Domain(id=20, name="Other", description="", functional_owner_id=2)
    domains = {item.id: item for item in (parent, child, grandchild, unrelated)}
    session.get.side_effect = lambda model, identifier: (
        domains.get(identifier)
        if model is Domain
        else actor
        if model is User and identifier in (1, 2)
        else None
    )
    session.scalar.return_value = None
    session.scalars.return_value.all.return_value = list(domains.values())
    return actor, child, session


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
def test_parent_owner_can_manage_direct_subdomain_records(
    subdomain_context, method
) -> None:
    # Parent ownership permits child record maintenance even with a different functional Owner.
    _actor, child, session = subdomain_context
    path = "/domains" if method == "POST" else f"/domains/{child.id}"
    response = client.request(
        method,
        path,
        json={**payload, "functional_owner_id": 2, "parent_domain_id": 10},
    )
    assert response.status_code == {"POST": 201, "PUT": 200, "DELETE": 204}[method], (
        response.text
    )
    session.commit.assert_called_once()


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
@pytest.mark.parametrize("target_id,parent_id", [(12, 11), (20, None)])
def test_parent_owner_cannot_manage_unrelated_or_indirect_descendants(
    subdomain_context, method, target_id, parent_id
) -> None:
    # A parent role is not a recursive grant over grandchildren or another branch.
    _actor, _child, session = subdomain_context
    path = "/domains" if method == "POST" else f"/domains/{target_id}"
    response = client.request(
        method,
        path,
        json={**payload, "functional_owner_id": 2, "parent_domain_id": parent_id},
    )
    assert response.status_code == 403
    session.commit.assert_not_called()
    session.delete.assert_not_called()
    session.add.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [{"parent_domain_id": None}, {"parent_domain_id": 20}, {"functional_owner_id": 1}],
)
def test_parent_owner_cannot_move_or_transfer_a_child(
    subdomain_context, changes
) -> None:
    # Scoped metadata maintenance does not include reparenting or ownership transfer.
    _actor, child, session = subdomain_context
    response = client.put(
        f"/domains/{child.id}",
        json={**payload, "functional_owner_id": 2, "parent_domain_id": 10, **changes},
    )
    assert response.status_code == 403
    assert child.parent_domain_id == 10
    assert child.functional_owner_id == 2
    session.commit.assert_not_called()


def test_parent_owner_capabilities_do_not_inherit_stewardship(
    subdomain_context,
) -> None:
    # Capability discovery matches record writes without widening child governance authority.
    response = client.get(
        "/authorization/capabilities?resource_type=domain&resource_id=11"
    )
    assert response.status_code == 200
    assert response.json()["edit"] is True
    assert response.json()["delete"] is True
    assert response.json()["manage_stewards"] is False
    assert response.json()["manage_ownership"] is False


def test_owner_cannot_transfer_ownership(domain_context) -> None:
    _user, domain, session = domain_context
    response = client.put("/domains/10", json={**payload, "functional_owner_id": 2})
    assert response.status_code == 403
    assert domain.functional_owner_id == 1
    session.commit.assert_not_called()


@pytest.mark.parametrize("method,path", [("POST", "/domains"), ("PUT", "/domains/10")])
def test_admin_can_assign_owner(domain_context, method: str, path: str) -> None:
    user, _domain, session = domain_context
    user.role = "admin"
    response = client.request(method, path, json={**payload, "functional_owner_id": 2})
    assert response.status_code in (200, 201)
    assert response.json()["functional_owner_id"] == 2
    session.commit.assert_called_once()


def test_admin_can_delete_another_owners_domain(domain_context) -> None:
    user, _domain, session = domain_context
    user.id = 2
    user.role = "admin"
    assert client.delete("/domains/10").status_code == 204
    session.commit.assert_called_once()


@pytest.mark.parametrize("method,path", [("POST", "/domains"), ("PUT", "/domains/10")])
def test_rejects_nonexistent_owner(domain_context, method: str, path: str) -> None:
    user, _domain, session = domain_context
    user.role = "admin"
    response = client.request(
        method, path, json={**payload, "functional_owner_id": 999}
    )
    assert response.status_code == 422
    session.commit.assert_not_called()


@pytest.mark.parametrize(
    "changes",
    [
        {"name": ""},
        {"name": "x" * 256},
        {"functional_owner_id": 0},
        {"description": None},
        {"icon": "not-a-curated-icon"},
    ],
)
def test_invalid_domain_input(domain_context, changes: dict[str, object]) -> None:
    _user, _domain, session = domain_context
    assert client.post("/domains", json={**payload, **changes}).status_code == 422
    session.commit.assert_not_called()


@pytest.mark.parametrize("query", ["limit=0", "limit=1001", "offset=-1"])
def test_invalid_pagination(domain_context, query: str) -> None:
    assert client.get(f"/domains?{query}").status_code == 422


@pytest.mark.parametrize("method,path", [("POST", "/domains"), ("PUT", "/domains/10")])
def test_integrity_error_rolls_back(domain_context, method: str, path: str) -> None:
    user, _domain, session = domain_context
    if method == "POST":
        user.role = "admin"
    session.commit.side_effect = IntegrityError(
        "write", {}, Exception("private details")
    )
    response = client.request(method, path, json=payload)
    assert response.status_code == 409
    assert "private details" not in response.text
    session.rollback.assert_called_once()
