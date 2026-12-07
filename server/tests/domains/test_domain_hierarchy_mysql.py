"""Verify hierarchy depth and competing changes against isolated PostgreSQL 8 rows."""

from collections.abc import Generator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from queue import Queue
from threading import Barrier, Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import Connection, delete, event, func, select, text, update

from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.domains.model import Domain
from app.domains.repository import lock_domain_hierarchy
from app.domains.schemas import DomainWrite
from app.domains.service import create_domain, delete_domain, update_domain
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
def hierarchy(mysql_catalogue) -> Generator[Hierarchy, None, None]:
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
            Domain(name=f"Root {index}", description="", functional_owner_id=owner.id)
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
                update(Domain)
                .where(Domain.functional_owner_id == world.owner_id)
                .values(parent_domain_id=None)
            )
            db.execute(
                delete(Domain).where(Domain.functional_owner_id == world.owner_id)
            )
            db.execute(delete(User).where(User.id == world.owner_id))


def domain_write(owner_id: int, parent_id: int | None) -> DomainWrite:
    # Keep hierarchy scenarios independent of optional catalogue presentation fields.
    return DomainWrite(
        name="Hierarchy test",
        description="",
        functional_owner_id=owner_id,
        parent_domain_id=parent_id,
    )


def test_create_stops_at_three_levels(hierarchy: Hierarchy) -> None:
    # Levels two and three persist, while level four is rejected without an extra row.
    with SessionLocal() as db:
        owner = db.get(User, hierarchy.owner_id)
        assert owner is not None
        second = create_domain(
            domain_write(owner.id, hierarchy.domain_ids[0]), db, owner
        )
        third = create_domain(domain_write(owner.id, second.id), db, owner)
        with pytest.raises(HTTPException) as error:
            create_domain(domain_write(owner.id, third.id), db, owner)
        assert error.value.status_code == 422
        db.rollback()
        domains = list(
            db.scalars(select(Domain).where(Domain.functional_owner_id == owner.id))
        )
        assert len(domains) == 6
        assert third.parent_domain_id == second.id


def test_parent_owner_can_maintain_child_owned_by_another_user(
    hierarchy: Hierarchy,
) -> None:
    # Exercise the scoped record grant and its fixed-parent boundary with real persisted ownership.
    with SessionLocal() as db:
        owner = db.get(User, hierarchy.owner_id)
        assert owner is not None
        owner.role = "guest"
        child_owner = User(
            username=f"child-owner-{uuid4().hex}",
            password="unused",
            email="",
            role="guest",
        )
        db.add(child_owner)
        db.flush()
        child_owner_id = child_owner.id
        parent_id = hierarchy.domain_ids[0]
        try:
            data = domain_write(child_owner_id, parent_id)
            child = create_domain(data, db, owner)
            child_id = child.id
            assert child.functional_owner_id == child_owner_id
            assert child.parent_domain_id == parent_id
            renamed = update_domain(
                child_id, data.model_copy(update={"name": "Renamed child"}), db, owner
            )
            assert renamed.name == "Renamed child"
            with pytest.raises(HTTPException) as error:
                update_domain(
                    child_id,
                    data.model_copy(update={"parent_domain_id": None}),
                    db,
                    owner,
                )
            assert error.value.status_code == 403
            db.rollback()
            delete_domain(child_id, db, owner)
            assert db.get(Domain, child_id) is None
            assert db.get(Domain, parent_id) is not None
            assert db.get(User, child_owner_id) is not None
        finally:
            # Remove only this test's named fixtures, including an incomplete failing scenario.
            db.rollback()
            db.execute(
                delete(Domain).where(Domain.functional_owner_id == child_owner_id)
            )
            db.execute(delete(User).where(User.id == child_owner_id))
            db.commit()


@pytest.mark.parametrize("scenario", ["cycle", "depth", "create-and-move"])
def test_competing_hierarchy_changes(hierarchy: Hierarchy, scenario: str) -> None:
    # Each change is valid alone, but together they would create a cycle or fourth level.
    a, b, c, d = hierarchy.domain_ids
    with SessionLocal() as db, db.begin():
        if scenario == "depth":
            db.execute(update(Domain).where(Domain.id == c).values(parent_domain_id=d))
        elif scenario == "create-and-move":
            db.execute(update(Domain).where(Domain.id == b).values(parent_domain_id=a))
    barrier = Barrier(2)

    def change(index: int) -> int:
        # Both transactions first cache the old hierarchy to detect stale identity-map reads.
        with SessionLocal() as db:
            owner = db.get(User, hierarchy.owner_id)
            assert owner is not None
            cached = list(
                db.scalars(select(Domain).where(Domain.id.in_(hierarchy.domain_ids)))
            )
            barrier.wait(timeout=10)
            try:
                if scenario == "create-and-move" and index == 0:
                    create_domain(domain_write(owner.id, b), db, owner)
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
                    update_domain(target, domain_write(owner.id, parent), db, owner)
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
            domain.id: domain.parent_domain_id
            for domain in db.scalars(
                select(Domain).where(Domain.functional_owner_id == hierarchy.owner_id)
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


def wait_for_hierarchy_block(
    observer: Connection, waiter_pid: int, holder_pid: int, waiter: Future[int]
) -> None:
    # Observe a real database wait so the old population query has started before the child commits.
    deadline = monotonic() + 2
    while monotonic() < deadline:
        assert not waiter.done(), (
            "Hierarchy edit completed without waiting for its predecessor"
        )
        blockers = observer.scalar(
            text("SELECT pg_blocking_pids(:pid)"), {"pid": waiter_pid}
        )
        if holder_pid in blockers:
            return
        sleep(0.01)
    pytest.fail("Hierarchy edit did not wait for the competing transaction")


@pytest.mark.parametrize("operation", ["move", "delete"])
def test_waiting_domain_change_sees_newly_committed_child(
    hierarchy: Hierarchy, operation: str
) -> None:
    # A waiting move must count the new descendant; deletion must remove that descendant atomically.
    root, parent, destination, sibling = hierarchy.domain_ids
    with SessionLocal() as db, db.begin():
        db.execute(
            update(Domain).where(Domain.id == parent).values(parent_domain_id=root)
        )
    inserted = Event()
    release_creator = Event()
    creator_pid: Queue[int] = Queue()
    waiter_pid: Queue[int] = Queue()

    def create_child() -> int:
        # Hold the inserted child uncommitted until the competing operation is blocked in PostgreSQL.
        with SessionLocal() as db:
            creator_pid.put(db.scalar(text("SELECT pg_backend_pid()")))
            owner = db.get(User, hierarchy.owner_id)
            assert owner is not None

            def pause_commit(_session) -> None:
                # The child has been flushed, but the waiting operation cannot see it until commit.
                inserted.set()
                assert release_creator.wait(timeout=10)

            event.listen(db, "before_commit", pause_commit)
            try:
                return create_domain(domain_write(owner.id, parent), db, owner).id
            finally:
                event.remove(db, "before_commit", pause_commit)

    def change_branch() -> int:
        # Keep cached parents alive to verify the later locked population also refreshes existing rows.
        with SessionLocal() as db:
            waiter_pid.put(db.scalar(text("SELECT pg_backend_pid()")))
            owner = db.get(User, hierarchy.owner_id)
            assert owner is not None
            cached = list(db.scalars(select(Domain)))
            try:
                if operation == "move":
                    update_domain(root, domain_write(owner.id, destination), db, owner)
                else:
                    delete_domain(root, db, owner)
                assert cached
                return 200
            except HTTPException as error:
                db.rollback()
                return error.status_code

    with ThreadPoolExecutor(max_workers=2) as executor, engine.connect() as observer:
        creator = executor.submit(create_child)
        try:
            assert inserted.wait(timeout=10)
            waiter = executor.submit(change_branch)
            wait_for_hierarchy_block(
                observer,
                waiter_pid.get(timeout=10),
                creator_pid.get(timeout=10),
                waiter,
            )
        finally:
            release_creator.set()
        child = creator.result(timeout=10)
        assert waiter.result(timeout=10) == (422 if operation == "move" else 200)

    # Retained parents prove the rejected move made no changes, or the deletion included the new child.
    with SessionLocal() as db:
        parents = dict(
            db.execute(
                select(Domain.id, Domain.parent_domain_id).where(
                    Domain.functional_owner_id == hierarchy.owner_id
                )
            ).all()
        )
    assert parents == (
        {root: None, parent: root, destination: None, sibling: None, child: parent}
        if operation == "move"
        else {destination: None, sibling: None}
    )


@pytest.mark.parametrize("finish", ["commit", "rollback"])
def test_empty_hierarchy_fence_releases_when_transaction_finishes(
    mysql_catalogue, finish: str
) -> None:
    # Even an empty Domain population must serialize writers and release its fence on either outcome.
    waiter_pid: Queue[int] = Queue()

    def read_hierarchy() -> int:
        # This independent transaction must wait even though there are no Domain rows to lock.
        with SessionLocal() as db, db.begin():
            waiter_pid.put(db.scalar(text("SELECT pg_backend_pid()")))
            return len(lock_domain_hierarchy(db))

    with SessionLocal() as holder, engine.connect() as observer:
        assert holder.scalar(select(func.count()).select_from(Domain)) == 0
        assert lock_domain_hierarchy(holder) == {}
        holder_pid = holder.scalar(text("SELECT pg_backend_pid()"))
        with ThreadPoolExecutor(max_workers=1) as executor:
            waiter = executor.submit(read_hierarchy)
            try:
                wait_for_hierarchy_block(
                    observer, waiter_pid.get(timeout=10), holder_pid, waiter
                )
            finally:
                if finish == "commit":
                    holder.commit()
                else:
                    holder.rollback()
            assert waiter.result(timeout=10) == 0
