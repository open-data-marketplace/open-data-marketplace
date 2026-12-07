"""Verify application domain API persistence, constraints and reversible MySQL schema."""

from collections.abc import Generator
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application_domains.model import ApplicationDomain
from app.audit.model import AuditRecord
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@pytest.fixture
def world() -> Generator[tuple[Session, User, TestClient], None, None]:
    # Real service commits stay inside an outer rollback so unrelated catalogue data survives.
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        owner = User(
            username=f"application-domain-{uuid4().hex}",
            password="unused",
            email="",
            role="admin",
        )
        db.add(owner)
        db.commit()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: owner
        try:
            yield db, owner, TestClient(app)
        finally:
            app.dependency_overrides.clear()
            transaction.rollback()


def test_api_branch_lifecycle_timestamps_and_audit(world) -> None:
    # Exercise actual routes and MySQL storage through a complete three-level branch lifecycle.
    db, owner, client = world
    payload = {
        "name": "Insurance",
        "description": "Insurance software",
        "application_domain_owner_id": owner.id,
    }
    root = client.post("/application-domains", json=payload)
    assert root.status_code == 201
    root_id = root.json()["id"]
    child = client.post(
        "/application-domains",
        json={**payload, "parent_application_domain_id": root_id},
    ).json()
    leaf = client.post(
        "/application-domains",
        json={**payload, "parent_application_domain_id": child["id"]},
    ).json()
    fourth = client.post(
        "/application-domains",
        json={**payload, "parent_application_domain_id": leaf["id"]},
    )
    assert fourth.status_code == 422
    assert (
        client.get(f"/application-domains/{leaf['id']}").json()[
            "parent_application_domain_id"
        ]
        == child["id"]
    )
    assert root_id in [
        row["id"] for row in client.get("/application-domains?limit=1000").json()
    ]

    # Server-side defaults and automatic update timestamps apply even to direct database writes.
    row = db.get(ApplicationDomain, root_id)
    assert row is not None and row.created_at is not None and row.updated_at is not None
    db.connection().execute(
        text("UPDATE application_domain SET updated_at = '2000-01-01' WHERE id = :id"),
        {"id": root_id},
    )
    db.commit()
    assert (
        client.put(
            f"/application-domains/{root_id}",
            json={**payload, "name": "Insurance operations"},
        ).status_code
        == 200
    )
    db.refresh(row)
    assert row.updated_at.year > 2000
    assert (
        client.put(
            f"/application-domains/{root_id}",
            json={**payload, "parent_application_domain_id": leaf["id"]},
        ).status_code
        == 422
    )

    # Deletion removes the whole branch while retaining its owner and durable change receipts.
    assert client.delete(f"/application-domains/{root_id}").status_code == 204
    assert client.get(f"/application-domains/{leaf['id']}").status_code == 404
    assert db.get(User, owner.id) is not None
    receipts = list(
        db.scalars(
            select(AuditRecord).where(
                AuditRecord.object_type == "application_domain",
                AuditRecord.user_id == owner.id,
            )
        )
    )
    assert {receipt.operation for receipt in receipts} == {"create", "update", "delete"}
    assert any(
        "application_domain_owner_id" in receipt.description for receipt in receipts
    )


def test_foreign_keys_protect_owners_and_parents(world) -> None:
    # Database constraints also protect people and parents when API validation is bypassed.
    db, owner, client = world
    payload = {
        "name": "Banking",
        "description": "",
        "application_domain_owner_id": owner.id,
    }
    root_id = client.post("/application-domains", json=payload).json()["id"]
    client.post(
        "/application-domains",
        json={**payload, "parent_application_domain_id": root_id},
    )
    for table, identifier in (("users", owner.id), ("application_domain", root_id)):
        with pytest.raises(IntegrityError), db.begin_nested():
            db.connection().execute(
                text(f"DELETE FROM {table} WHERE id = :id"), {"id": identifier}
            )
    for field in ("application_domain_owner_id", "parent_application_domain_id"):
        with pytest.raises(IntegrityError), db.begin_nested():
            db.connection().execute(
                text(
                    f"UPDATE application_domain SET {field} = 2147483647 WHERE id = :id"
                ),
                {"id": root_id},
            )
