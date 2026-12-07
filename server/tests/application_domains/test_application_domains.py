"""Application domain contracts, permissions and hierarchy error responses."""

from collections.abc import Generator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError

from app.application_domains.model import ApplicationDomain
from app.core.database.session import get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User

client = TestClient(app)
payload = {
    "name": "Insurance",
    "description": "Software supporting insurance activities",
    "application_domain_owner_id": 1,
    "parent_application_domain_id": None,
}


@pytest.fixture
def context() -> Generator[tuple[User, ApplicationDomain, MagicMock], None, None]:
    # Isolate HTTP behavior from persistence while keeping actual schemas and service rules.
    user = User(id=1, role="guest")
    domain = ApplicationDomain(id=10, **payload)
    db = MagicMock()
    db.info = {}
    db.get.side_effect = lambda model, identifier: (
        domain
        if model is ApplicationDomain and identifier == 10
        else user
        if model is User and identifier in (1, 2)
        else None
    )
    db.scalars.return_value.all.return_value = [domain]

    def refresh(record: ApplicationDomain) -> None:
        # Supply a generated identity for newly created application domains.
        if record.id is None:
            record.id = 11

    db.refresh.side_effect = refresh
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        yield user, domain, db
    finally:
        app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/application-domains"),
        ("GET", "/application-domains"),
        ("GET", "/admin/application-domains"),
        ("GET", "/application-domains/10"),
        ("PUT", "/application-domains/10"),
        ("DELETE", "/application-domains/10"),
    ],
)
def test_login_required(method: str, path: str) -> None:
    # Application domain metadata requires the same authenticated access as data domains.
    assert client.request(method, path, json=payload).status_code == 401


def test_create_and_read(context) -> None:
    # Administrators create domains that signed-in people can discover and read.
    user, _, db = context
    user.role = "admin"
    response = client.post("/application-domains", json=payload)
    assert response.status_code == 201
    assert response.json() == {"id": 11, **payload}
    assert db.info["audit_actor"] is user
    db.commit.assert_called_once()
    assert client.get("/application-domains/10").json() == {"id": 10, **payload}
    assert client.get("/admin/application-domains").status_code == 200


def test_discovery_pagination(context) -> None:
    # Stable bounded pages and empty results keep catalogue discovery predictable.
    _, _, db = context
    response = client.get("/application-domains?offset=2&limit=5")
    assert response.json() == [{"id": 10, **payload}]
    sql = str(
        db.scalars.call_args.args[0].compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )
    assert "ORDER BY application_domain.id" in sql
    assert "LIMIT 5 OFFSET 2" in sql
    db.scalars.return_value.all.return_value = []
    assert client.get("/application-domains").json() == []


@pytest.mark.parametrize("query", ["offset=-1", "limit=0", "limit=1001"])
def test_invalid_pagination(context, query: str) -> None:
    # Discovery cannot request unbounded pages or negative offsets.
    assert client.get(f"/application-domains?{query}").status_code == 422


@pytest.mark.parametrize(
    "method,path",
    [("POST", "/application-domains"), ("GET", "/admin/application-domains")],
)
def test_admin_only(context, method: str, path: str) -> None:
    # Owning an application domain grants no creation or administrator inventory rights.
    _, _, db = context
    assert client.request(method, path, json=payload).status_code == 403
    db.commit.assert_not_called()


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_unrelated_user_cannot_manage(context, method: str) -> None:
    # Ownership is exact; another person's domain cannot be changed or deleted.
    user, _, db = context
    user.id = 3
    assert (
        client.request(method, "/application-domains/10", json=payload).status_code
        == 403
    )
    db.commit.assert_not_called()


def test_owner_update_and_transfer(context) -> None:
    # Owners maintain metadata, but only administrators may transfer accountability.
    user, domain, _ = context
    assert (
        client.put(
            "/application-domains/10", json={**payload, "name": "Banking"}
        ).status_code
        == 200
    )
    assert domain.name == "Banking"
    transfer = {**payload, "application_domain_owner_id": 2}
    assert client.put("/application-domains/10", json=transfer).status_code == 403
    user.role = "admin"
    assert (
        client.put("/application-domains/10", json=transfer).json()[
            "application_domain_owner_id"
        ]
        == 2
    )


@pytest.mark.parametrize(
    "method,path",
    [
        ("GET", "/application-domains/99"),
        ("PUT", "/application-domains/99"),
        ("DELETE", "/application-domains/99"),
    ],
)
def test_missing_domain(context, method: str, path: str) -> None:
    # All detail operations return a deliberate missing-resource response.
    assert client.request(method, path, json=payload).status_code == 404


@pytest.mark.parametrize(
    "changes",
    [
        {"name": ""},
        {"name": "x" * 256},
        {"application_domain_owner_id": 0},
        {"application_domain_owner_id": 99},
        {"parent_application_domain_id": 99},
        {"unexpected": True},
    ],
)
def test_invalid_create(context, changes: dict[str, object]) -> None:
    # Invalid metadata, owners and parents cannot produce partial application domains.
    user, _, db = context
    user.role = "admin"
    assert (
        client.post("/application-domains", json={**payload, **changes}).status_code
        == 422
    )
    db.commit.assert_not_called()


def test_parent_omission_and_null(context) -> None:
    # Omission retains an existing branch; explicit null promotes it to a root.
    _, domain, db = context
    parent = ApplicationDomain(id=20, **payload)
    domain.parent_application_domain_id = 20
    db.scalars.return_value.all.return_value = [domain, parent]
    without_parent = {
        key: value
        for key, value in payload.items()
        if key != "parent_application_domain_id"
    }
    assert (
        client.put("/application-domains/10", json=without_parent).json()[
            "parent_application_domain_id"
        ]
        == 20
    )
    assert (
        client.put("/application-domains/10", json=payload).json()[
            "parent_application_domain_id"
        ]
        is None
    )


@pytest.mark.parametrize("parent_id", [10, 30, 40])
def test_invalid_branch_moves(context, parent_id: int) -> None:
    # Reject self-parenting, descendant cycles and a branch that would reach level four.
    _, domain, db = context
    child = ApplicationDomain(id=20, **{**payload, "parent_application_domain_id": 10})
    grandchild = ApplicationDomain(
        id=30, **{**payload, "parent_application_domain_id": 20}
    )
    root = ApplicationDomain(id=40, **payload)
    db.scalars.return_value.all.return_value = [domain, child, grandchild, root]
    assert (
        client.put(
            "/application-domains/10",
            json={**payload, "parent_application_domain_id": parent_id},
        ).status_code
        == 422
    )
    db.commit.assert_not_called()


def test_delete_branch_preserves_other_domains(context) -> None:
    # Branch removal includes descendants and never removes unrelated application domains.
    _, domain, db = context
    child = ApplicationDomain(id=20, **{**payload, "parent_application_domain_id": 10})
    other = ApplicationDomain(id=30, **payload)
    db.scalars.return_value.all.return_value = [domain, child, other]
    assert client.delete("/application-domains/10").status_code == 204
    assert {call.args[0] for call in db.delete.call_args_list} == {domain, child}
    assert child.parent_application_domain_id is None
    db.commit.assert_called_once()


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/application-domains"),
        ("PUT", "/application-domains/10"),
        ("DELETE", "/application-domains/10"),
    ],
)
def test_save_conflicts_are_sanitized(context, method: str, path: str) -> None:
    # Foreign-key races roll back writes without disclosing database internals.
    user, _, db = context
    user.role = "admin"
    db.commit.side_effect = IntegrityError(
        "write", {}, Exception("private database details")
    )
    response = client.request(method, path, json=payload)
    assert response.status_code == 409
    assert "private database details" not in response.text
    db.rollback.assert_called_once()


def test_delete_flush_conflict_is_sanitized(context) -> None:
    # Failure while detaching children must roll back the branch before deleting anything.
    _, _, db = context
    db.flush.side_effect = IntegrityError(
        "write", {}, Exception("private database details")
    )
    assert client.delete("/application-domains/10").status_code == 409
    db.rollback.assert_called_once()
    db.delete.assert_not_called()
