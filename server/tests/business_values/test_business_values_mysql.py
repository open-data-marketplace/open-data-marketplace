"""Exercise benefits, domain permissions, audit and integrity against isolated PostgreSQL."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import DatabaseError
from sqlalchemy.orm import Session

from app.audit.model import AuditRecord
from app.business_values.model import BusinessValue
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.domains.model import Domain
from app.main import app
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.business_values.test_business_values import PAYLOAD

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL ending in _test",
)


@pytest.fixture
def world():
    # Savepoints contain each scenario without touching the development catalogue.
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        prefix = uuid4().hex
        admin = User(
            username=prefix,
            password="unused",
            email=f"{prefix}@example.test",
            role="admin",
        )
        reader = User(
            username=prefix + "reader",
            password="unused",
            email=f"{prefix}reader@example.test",
            role="guest",
        )
        db.add_all([admin, reader])
        db.flush()
        domain = Domain(
            name=prefix, description="Benefits domain", functional_owner_id=admin.id
        )
        other_domain = Domain(
            name=prefix + "other",
            description="Separate scope",
            functional_owner_id=admin.id,
        )
        db.add_all([domain, other_domain])
        db.flush()
        cases = [
            UseCase(
                name=prefix + str(i),
                description="Business scenario",
                business_objective="Improve outcomes",
                type="offensive",
                status="active",
                domain_id=d.id,
                use_case_owner_id=admin.id,
            )
            for i, d in enumerate([domain, other_domain])
        ]
        db.add_all(cases)
        db.commit()
        old = app.dependency_overrides.copy()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: admin
        try:
            yield TestClient(app), db, admin, reader, cases
        finally:
            app.dependency_overrides.clear()
            app.dependency_overrides.update(old)
            db.close()
            transaction.rollback()


def test_anonymous_benefits_match_authenticated_reads_and_parent_scope(
    world, monkeypatch
) -> None:
    # Real MySQL reads expose the same saved benefits without mixing benefits from other Use Cases.
    monkeypatch.setenv("MARKETPLACE_ACCESS_MODE", "public")
    client, _, _, _, cases = world
    parent = f"/api/use-cases/{cases[0].id}/business-values"
    other_parent = f"/api/use-cases/{cases[1].id}/business-values"
    for path, name in [
        (parent, "First benefit"),
        (other_parent, "Other Use Case benefit"),
        (parent, "Second benefit"),
    ]:
        response = client.post(path, json={**PAYLOAD, "name": name})
        assert response.status_code == 201, response.text
    expected = client.get(parent).json()
    app.dependency_overrides.pop(get_current_user)
    response = client.get(f"/api/public/use-cases/{cases[0].id}/business-values")
    assert response.status_code == 200, response.text
    assert response.json() == expected
    assert [value["name"] for value in response.json()] == [
        "First benefit",
        "Second benefit",
    ]
    assert response.headers["cache-control"] == "no-store"
    other = client.get(f"/api/public/use-cases/{cases[1].id}/business-values")
    assert other.status_code == 200, other.text
    assert [value["name"] for value in other.json()] == ["Other Use Case benefit"]
    assert client.post(parent, json=PAYLOAD).status_code == 401


def test_crud_partial_validation_concurrency_and_audit(world) -> None:
    # A complete benefit can be read, safely changed and deleted with atomic audit receipts.
    client, db, admin, _, cases = world
    parent = f"/use-cases/{cases[0].id}/business-values"
    response = client.post(parent, json=PAYLOAD)
    assert response.status_code == 201, response.text
    body = response.json()
    path = f"/business-values/{body['id']}"
    assert body["use_case_id"] == cases[0].id
    assert body["estimated_value"] == "1234.50"
    assert body["created_at"] and body["updated_at"]
    assert response.headers["etag"] == '"1"'
    assert client.get(path).json() == body
    assert client.get(parent).json() == [body]
    assert client.get(f"/use-cases/{cases[1].id}/business-values").json() == []
    assert client.patch(path, json={"name": "Renamed"}).status_code == 428
    assert client.patch(path, json={}, headers={"If-Match": "bad"}).status_code == 400
    assert (
        client.patch(path, json={"unit": None}, headers={"If-Match": '"1"'}).status_code
        == 422
    )
    assert client.get(path).json() == body
    assert (
        client.patch(
            path, json={"use_case_id": cases[1].id}, headers={"If-Match": '"1"'}
        ).status_code
        == 422
    )
    changed = client.patch(
        path,
        json={
            "value_type": "QUALITATIVE",
            "estimated_value": None,
            "unit": None,
            "frequency": "ONE_OFF",
            "recurrence_period": None,
        },
        headers={"If-Match": '"1"'},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["row_version"] == 2
    assert changed.json()["name"] == PAYLOAD["name"]
    assert changed.headers["etag"] == '"2"'
    assert client.patch(path, json={}, headers={"If-Match": '"1"'}).status_code == 412
    assert client.delete(path, headers={"If-Match": '"1"'}).status_code == 412
    assert client.delete(path).status_code == 428
    assert client.delete(path, headers={"If-Match": '"2"'}).status_code == 204
    assert client.get(path).status_code == 404
    assert client.get(parent).json() == []
    receipts = list(
        db.scalars(
            select(AuditRecord)
            .where(
                AuditRecord.object_type == "business_value",
                AuditRecord.object_id == str(body["id"]),
            )
            .order_by(AuditRecord.id)
        )
    )
    assert [r.operation for r in receipts] == ["create", "update", "delete"]
    assert all(r.user_id == admin.id for r in receipts)
    assert all("1234.50" not in r.description for r in receipts)


@pytest.mark.parametrize("role", ["steward", "lead_data_steward", "data_domain_owner"])
def test_permissions_follow_exact_parent_domain(world, role: str) -> None:
    # Catalogue readers can browse benefits; only existing domain maintainers can change them.
    client, db, _, reader, cases = world
    parent = f"/use-cases/{cases[0].id}/business-values"
    created = client.post(parent, json=PAYLOAD).json()
    path = f"/business-values/{created['id']}"
    app.dependency_overrides[get_current_user] = lambda: reader
    assert client.get(parent).status_code == 200
    assert client.get(path).status_code == 200
    assert client.post(parent, json=PAYLOAD).status_code == 403
    assert client.patch(path, json={}, headers={"If-Match": '"1"'}).status_code == 403
    assert client.delete(path, headers={"If-Match": '"1"'}).status_code == 403
    db.add(
        UserDomainResponsibility(
            user_id=reader.id, domain_id=cases[0].domain_id, role=role
        )
    )
    db.commit()
    assert client.post(parent, json=PAYLOAD).status_code == 201
    assert (
        client.patch(
            path, json={"name": "Allowed"}, headers={"If-Match": '"1"'}
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/use-cases/{cases[1].id}/business-values", json=PAYLOAD
        ).status_code
        == 403
    )
    assert client.delete(path, headers={"If-Match": '"2"'}).status_code == 204


def test_authentication_missing_parents_and_benefits(world) -> None:
    # Unknown identities and unauthenticated callers receive deliberate status codes.
    client, _, _, _, cases = world
    assert (
        client.post("/use-cases/2147483647/business-values", json=PAYLOAD).status_code
        == 404
    )
    assert client.get("/use-cases/2147483647/business-values").status_code == 404
    assert client.get("/business-values/2147483647").status_code == 404
    assert (
        client.patch(
            "/business-values/2147483647", json={}, headers={"If-Match": '"1"'}
        ).status_code
        == 404
    )
    assert (
        client.delete(
            "/business-values/2147483647", headers={"If-Match": '"1"'}
        ).status_code
        == 404
    )
    app.dependency_overrides.pop(get_current_user)
    for method, path, body in [
        ("GET", f"/use-cases/{cases[0].id}/business-values", None),
        ("POST", f"/use-cases/{cases[0].id}/business-values", PAYLOAD),
        ("GET", "/business-values/1", None),
        ("PATCH", "/business-values/1", {}),
        ("DELETE", "/business-values/1", None),
    ]:
        assert client.request(method, path, json=body).status_code == 401


@pytest.mark.parametrize(
    "changes",
    [
        {"estimated_value": -1},
        {"value_type": "QUALITATIVE"},
        {"frequency": "ONE_OFF"},
        {"use_case_id": 2147483647},
        {"name": " "},
    ],
)
def test_database_rejects_inconsistent_benefits(world, changes) -> None:
    # Direct storage writes cannot bypass measurement, period, name or parent integrity.
    _, db, _, _, cases = world
    data = {**PAYLOAD, "use_case_id": cases[0].id, **changes}
    with pytest.raises(DatabaseError), db.begin_nested():
        db.add(BusinessValue(**data))
        db.flush()


def test_parent_deletion_cascades_to_benefits(world) -> None:
    # Benefits cannot outlive their parent Use Case.
    client, db, _, _, cases = world
    response = client.post(f"/use-cases/{cases[0].id}/business-values", json=PAYLOAD)
    identifier = response.json()["id"]
    db.delete(cases[0])
    db.commit()
    db.expire_all()
    assert db.get(BusinessValue, identifier) is None
