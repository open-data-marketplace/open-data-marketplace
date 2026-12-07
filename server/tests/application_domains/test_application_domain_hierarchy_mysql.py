"""Verify hierarchy depth and competing changes against isolated PostgreSQL rows."""

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select, update

from app.application_domains.model import ApplicationDomain
from app.application_domains.schemas import ApplicationDomainWrite
from app.application_domains.service import (
    create_application_domain,
    update_application_domain,
)
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.users.model import User

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@dataclass(frozen=True)
class Hierarchy:
    owner_id: int
    domain_ids: tuple[int, ...]


@pytest.fixture
def hierarchy() -> Generator[Hierarchy, None, None]:
    # Commit uniquely owned fixtures so independent transactions can compete over them.
    with SessionLocal() as db:
        owner = User(
            username=f"hierarchy-{uuid4().hex}",
            password="unused",
            email="",
            role="admin",
        )
        db.add(owner)
        db.flush()
        roots = [
            ApplicationDomain(
                name=f"Root {index}",
                description="",
                application_domain_owner_id=owner.id,
            )
            for index in range(4)
        ]
        db.add_all(roots)
        db.commit()
        world = Hierarchy(owner.id, tuple(domain.id for domain in roots))
    try:
        yield world
    finally:
        # Remove only these fixtures, never reset a shared test database.
        with SessionLocal() as db, db.begin():
            db.execute(
                update(ApplicationDomain)
                .where(ApplicationDomain.application_domain_owner_id == world.owner_id)
                .values(parent_application_domain_id=None)
            )
            db.execute(
                delete(ApplicationDomain).where(
                    ApplicationDomain.application_domain_owner_id == world.owner_id
                )
            )
            db.execute(delete(User).where(User.id == world.owner_id))


def domain_write(owner_id: int, parent_id: int | None) -> ApplicationDomainWrite:
    # Keep hierarchy scenarios independent of optional catalogue presentation fields.
    return ApplicationDomainWrite(
        name="Hierarchy test",
        description="",
        application_domain_owner_id=owner_id,
        parent_application_domain_id=parent_id,
    )


def test_create_stops_at_three_levels(hierarchy: Hierarchy) -> None:
    # Levels two and three persist, while level four is rejected without an extra row.
    with SessionLocal() as db:
        owner = db.get(User, hierarchy.owner_id)
        assert owner is not None
        second = create_application_domain(
            domain_write(owner.id, hierarchy.domain_ids[0]), db, owner
        )
        third = create_application_domain(domain_write(owner.id, second.id), db, owner)
        with pytest.raises(HTTPException) as error:
            create_application_domain(domain_write(owner.id, third.id), db, owner)
        assert error.value.status_code == 422
        db.rollback()
        domains = list(
            db.scalars(
                select(ApplicationDomain).where(
                    ApplicationDomain.application_domain_owner_id == owner.id
                )
            )
        )
        assert len(domains) == 6
        assert third.parent_application_domain_id == second.id


@pytest.mark.parametrize("scenario", ["cycle", "depth", "create-and-move"])
@pytest.mark.parametrize("_attempt", range(3))
def test_competing_hierarchy_changes(
    hierarchy: Hierarchy, scenario: str, _attempt: int
) -> None:
    # Each change is valid alone, but together they would create a cycle or fourth level.
    a, b, c, d = hierarchy.domain_ids
    with SessionLocal() as db, db.begin():
        if scenario == "depth":
            db.execute(
                update(ApplicationDomain)
                .where(ApplicationDomain.id == c)
                .values(parent_application_domain_id=d)
            )
        elif scenario == "create-and-move":
            db.execute(
                update(ApplicationDomain)
                .where(ApplicationDomain.id == b)
                .values(parent_application_domain_id=a)
            )
    barrier = Barrier(2)

    def change(index: int) -> int:
        # Both transactions first cache the old hierarchy to detect stale identity-map reads.
        with SessionLocal() as db:
            owner = db.get(User, hierarchy.owner_id)
            assert owner is not None
            cached = list(
                db.scalars(
                    select(ApplicationDomain).where(
                        ApplicationDomain.id.in_(hierarchy.domain_ids)
                    )
                )
            )
            barrier.wait(timeout=10)
            try:
                if scenario == "create-and-move" and index == 0:
                    create_application_domain(domain_write(owner.id, b), db, owner)
                else:
                    target, parent = (
                        (a, b)
                        if index == 0
                        else (b, a)
                        if scenario == "cycle"
                        else (a, c)
                        if scenario == "create-and-move"
                        else (b, c)
                    )
                    update_application_domain(
                        target, domain_write(owner.id, parent), db, owner
                    )
                assert cached
                return 200
            except HTTPException as error:
                db.rollback()
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(change, (0, 1)))
    assert sorted(outcomes) == [200, 422]

    # Confirm the committed graph has no cycles and every branch stops by level three.
    with SessionLocal() as db:
        parents = {
            domain.id: domain.parent_application_domain_id
            for domain in db.scalars(
                select(ApplicationDomain).where(
                    ApplicationDomain.application_domain_owner_id == hierarchy.owner_id
                )
            )
        }
        for identifier in parents:
            seen: set[int] = set()
            ancestor: int | None = identifier
            while ancestor is not None:
                assert ancestor not in seen
                seen.add(ancestor)
                ancestor = parents[ancestor]
            assert len(seen) <= 3
