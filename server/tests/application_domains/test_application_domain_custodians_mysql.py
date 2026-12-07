"""Custodian assignment, ownership transfer and migration behavior on isolated PostgreSQL."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application_domains import custodian_service, service
from app.application_domains.model import ApplicationDomain
from app.application_domains.responsibility import (
    UserApplicationDomainResponsibility as Responsibility,
)
from app.application_domains.schemas import (
    ApplicationDomainCustodianCreate,
    ApplicationDomainWrite,
)
from app.core.database.session import SessionLocal, engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL with a database name ending in _test",
)


@dataclass
class World:
    db: Session
    owner: User
    custodian: User
    other: User
    admin: User
    actor: User
    domains: list[ApplicationDomain]
    client: TestClient


@pytest.fixture
def world() -> Generator[World, None, None]:
    # Service commits remain within an outer rollback, preserving other catalogue records.
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as db,
    ):
        code = uuid4().hex
        people = [
            User(
                username=f"custody-{code}-{index}",
                password="unused",
                email=f"{index}@example.test",
                role="admin" if index == 3 else "guest",
            )
            for index in range(4)
        ]
        db.add_all(people)
        db.commit()
        owner, custodian, other, admin = people
        domains = [
            service.create_application_domain(
                ApplicationDomainWrite(
                    name=f"Custody {index}",
                    description="Technical accountability",
                    application_domain_owner_id=owner.id,
                ),
                db,
                admin,
            )
            for index in range(2)
        ]
        state = World(
            db, owner, custodian, other, admin, owner, domains, TestClient(app)
        )
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: state.actor
        try:
            yield state
        finally:
            app.dependency_overrides.clear()
            transaction.rollback()


def test_one_user_can_be_custodian_of_multiple_domains_and_appears_on_profile(
    world: World,
) -> None:
    # Technical custody is many-to-many and is displayed separately from data-domain governance.
    for domain in world.domains:
        response = world.client.post(
            f"/application-domains/{domain.id}/custodians",
            json={"user_id": world.custodian.id},
        )
        assert response.status_code == 201
        assert response.json()["user"]["id"] == world.custodian.id
    detail = world.client.get(f"/users/{world.custodian.id}")
    assert detail.status_code == 200
    assert detail.json()["roles_and_responsibilities"]["items"] == []
    assignments = detail.json()["application_domain_responsibilities"]
    assert {row["application_domain"]["id"] for row in assignments} == {
        domain.id for domain in world.domains
    }
    assert {row["role_label"] for row in assignments} == {"Data Custodian"}
    world.actor = world.custodian
    assert (
        world.client.post(
            f"/application-domains/{world.domains[0].id}/custodians",
            json={"user_id": world.other.id},
        ).status_code
        == 403
    )
    assert (
        world.client.get(
            f"/application-domains/{world.domains[0].id}/custodians"
        ).json()["permissions"]["can_manage_custodians"]
        is False
    )


def test_owner_transfer_preserves_custody_and_reassigns_management(
    world: World,
) -> None:
    # Canonical ownership and its responsibility change atomically; technical assignments remain intact.
    domain = world.domains[0]
    added = world.client.post(
        f"/application-domains/{domain.id}/custodians",
        json={"user_id": world.custodian.id},
    ).json()
    assert (
        world.client.post(
            f"/application-domains/{domain.id}/custodians",
            json={"user_id": world.custodian.id},
        ).status_code
        == 409
    )
    owners = list(
        world.db.scalars(
            select(Responsibility).where(
                Responsibility.application_domain_id == domain.id,
                Responsibility.role == "application_domain_owner",
            )
        )
    )
    assert len(owners) == 1 and owners[0].user_id == world.owner.id
    world.actor = world.admin
    response = world.client.put(
        f"/application-domains/{domain.id}",
        json={
            "name": domain.name,
            "description": domain.description,
            "application_domain_owner_id": world.other.id,
        },
    )
    assert response.status_code == 200
    owners = list(
        world.db.scalars(
            select(Responsibility.user_id).where(
                Responsibility.application_domain_id == domain.id,
                Responsibility.role == "application_domain_owner",
            )
        )
    )
    assert owners == [world.other.id]
    assert world.db.get(Responsibility, added["id"]) is not None
    world.actor = world.owner
    assert (
        world.client.delete(
            f"/application-domains/{domain.id}/custodians/{added['id']}"
        ).status_code
        == 403
    )
    world.actor = world.other
    assert (
        world.client.delete(
            f"/application-domains/{domain.id}/custodians/{added['id']}"
        ).status_code
        == 204
    )


def test_owner_role_protection_scoped_removal_and_database_constraints(
    world: World,
) -> None:
    # Role-aware removal never deletes an owner's record or another domain's custodian record.
    first, second = world.domains
    assignment = world.client.post(
        f"/application-domains/{first.id}/custodians",
        json={"user_id": world.custodian.id},
    ).json()
    assert (
        world.client.delete(
            f"/application-domains/{second.id}/custodians/{assignment['id']}"
        ).status_code
        == 404
    )
    owner_role = world.db.scalar(
        select(Responsibility).where(
            Responsibility.application_domain_id == first.id,
            Responsibility.role == "application_domain_owner",
        )
    )
    assert owner_role is not None
    assert (
        world.client.delete(
            f"/application-domains/{first.id}/custodians/{owner_role.id}"
        ).status_code
        == 404
    )
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.add(
            Responsibility(
                application_domain_id=first.id,
                user_id=world.custodian.id,
                role="data_custodian",
            )
        )
        world.db.flush()
    with pytest.raises(IntegrityError), world.db.begin_nested():
        world.db.add(
            Responsibility(
                application_domain_id=first.id,
                user_id=2147483647,
                role="data_custodian",
            )
        )
        world.db.flush()


def test_owner_can_also_hold_explicit_technical_custody(world: World) -> None:
    # Accountability and technical custody are distinct responsibilities even when held by one person.
    domain = world.domains[0]
    assert (
        world.client.post(
            f"/application-domains/{domain.id}/custodians",
            json={"user_id": world.owner.id},
        ).status_code
        == 201
    )
    roles = set(
        world.db.scalars(
            select(Responsibility.role).where(
                Responsibility.application_domain_id == domain.id,
                Responsibility.user_id == world.owner.id,
            )
        )
    )
    assert roles == {"application_domain_owner", "data_custodian"}


def test_cascade_removes_responsibilities_without_removing_people(world: World) -> None:
    # Removing the application-domain branch clears its responsibilities while preserving users.
    first, second = world.domains
    for domain in world.domains:
        world.client.post(
            f"/application-domains/{domain.id}/custodians",
            json={"user_id": world.custodian.id},
        )
    assert world.client.delete(f"/application-domains/{first.id}").status_code == 204
    assert not list(
        world.db.scalars(
            select(Responsibility).where(
                Responsibility.application_domain_id == first.id
            )
        )
    )
    assert world.db.get(User, world.custodian.id) is not None
    assert (
        world.db.scalar(
            select(Responsibility.id).where(
                Responsibility.application_domain_id == second.id,
                Responsibility.role == "data_custodian",
            )
        )
        is not None
    )
    world.db.delete(world.custodian)
    world.db.commit()
    assert not list(
        world.db.scalars(
            select(Responsibility).where(Responsibility.user_id == world.custodian.id)
        )
    )


@pytest.fixture
def committed_world() -> Generator[tuple[int, int, int, int], None, None]:
    # Independently committed fixtures allow competing sessions to read actual MySQL locks.
    with SessionLocal() as db:
        code = uuid4().hex
        people = [
            User(
                username=f"custody-lock-{code}-{index}",
                password="unused",
                email="",
                role="admin" if index == 2 else "guest",
            )
            for index in range(3)
        ]
        db.add_all(people)
        db.commit()
        owner, custodian, admin = people
        domain = service.create_application_domain(
            ApplicationDomainWrite(
                name="Concurrent custody",
                description="",
                application_domain_owner_id=owner.id,
            ),
            db,
            admin,
        )
        ids = domain.id, owner.id, custodian.id, admin.id
    try:
        yield ids
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(delete(ApplicationDomain).where(ApplicationDomain.id == ids[0]))
            db.execute(delete(User).where(User.id.in_(ids[1:])))


def test_competing_assignments_do_not_duplicate(
    committed_world: tuple[int, int, int, int],
) -> None:
    # Two valid requests for the same responsibility serialize into one assignment and one conflict.
    domain_id, owner_id, custodian_id, _ = committed_world
    barrier = Barrier(2)

    def assign(_: int) -> int:
        # Each caller starts from an independent transaction and the same request boundary.
        with SessionLocal() as db:
            owner = db.get(User, owner_id)
            assert owner is not None
            barrier.wait(timeout=15)
            try:
                custodian_service.add_custodian(
                    domain_id,
                    ApplicationDomainCustodianCreate(user_id=custodian_id),
                    db,
                    owner,
                )
                return 201
            except HTTPException as error:
                db.rollback()
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(assign, (0, 1))) == [201, 409]


def test_cached_old_owner_loses_authority_after_transfer(
    committed_world: tuple[int, int, int, int],
) -> None:
    # A cached application-domain object must not let its former owner assign custodians after transfer.
    domain_id, owner_id, custodian_id, admin_id = committed_world
    with SessionLocal() as old:
        owner = old.get(User, owner_id)
        cached = old.get(ApplicationDomain, domain_id)
        assert owner is not None and cached is not None
        with SessionLocal() as db:
            admin = db.get(User, admin_id)
            assert admin is not None
            service.update_application_domain(
                domain_id,
                ApplicationDomainWrite(
                    name=cached.name,
                    description=cached.description,
                    application_domain_owner_id=custodian_id,
                ),
                db,
                admin,
            )
        with pytest.raises(HTTPException) as error:
            custodian_service.add_custodian(
                domain_id,
                ApplicationDomainCustodianCreate(user_id=admin_id),
                old,
                owner,
            )
        assert error.value.status_code == 403
        old.rollback()
