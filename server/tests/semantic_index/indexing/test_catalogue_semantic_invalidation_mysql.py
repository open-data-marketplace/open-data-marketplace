"""Verify catalogue freshness uses the same transactions as business changes."""

import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.exc import DBAPIError

from app.business_terms import service as terms
from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.business_terms.schemas import BusinessTermCreate, WorkingRevisionWrite
from app.core.database.session import SessionLocal
from app.data_products import service as products
from app.data_products.model import DataProduct
from app.data_products.schemas import DataProductUpdate
from app.domains import service as domains
from app.domains.repository import delete_domain_contents
from app.domains.schemas import DomainWrite
from app.glossaries import service as glossaries
from app.glossaries.schemas import GlossaryWrite
from app.semantic_index.indexing import catalogue
from app.semantic_index.indexing.providers import active_spec
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.model import SemanticIndexJob
from app.semantic_index.model import SemanticIndexJobReason as Reason
from app.semantic_index.model import SemanticIndexJobStatus as Status
from app.use_cases import service as use_cases
from app.use_cases.model import UseCase
from app.users.model import User
from tests.semantic_index.indexing import test_semantic_worker_mysql as worker

pytestmark = worker.pytestmark
semantic_index_world = worker.world


@pytest.fixture
def catalogue_world(
    semantic_index_world: worker.World, monkeypatch: pytest.MonkeyPatch
) -> Iterator[worker.World]:
    # Local binding prevents similarly named full-suite fixtures replacing this world.
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", "true")
    world = semantic_index_world
    try:
        yield world
    finally:
        # Additional creation examples must be removed before their parent glossary.
        with SessionLocal() as db, db.begin():
            extras = list(
                db.scalars(
                    select(BusinessTerm.id).where(
                        BusinessTerm.glossary_id == world.glossary,
                        BusinessTerm.id != world.term,
                    )
                )
            )
            if extras:
                db.execute(
                    delete(SemanticIndexJob).where(
                        SemanticIndexJob.entity_type == Entity.BUSINESS_TERM,
                        SemanticIndexJob.entity_id.in_(extras),
                    )
                )
                db.execute(
                    update(BusinessTerm)
                    .where(BusinessTerm.id.in_(extras))
                    .values(
                        published_revision_id=None,
                        working_revision_id=None,
                    )
                )
                revisions = select(BusinessTermRevision.id).where(
                    BusinessTermRevision.business_term_id.in_(extras)
                )
                db.execute(
                    delete(BusinessTermRevisionProperty).where(
                        BusinessTermRevisionProperty.revision_id.in_(revisions)
                    )
                )
                db.execute(
                    delete(BusinessTermRevision).where(
                        BusinessTermRevision.business_term_id.in_(extras)
                    )
                )
                db.execute(delete(BusinessTerm).where(BusinessTerm.id.in_(extras)))
        # Publication adds revision history; detach its parent links before fixture cleanup.
        with SessionLocal() as db, db.begin():
            db.execute(
                update(BusinessTermRevision)
                .where(BusinessTermRevision.business_term_id == world.term)
                .values(parent_revision_id=None)
            )


def queued() -> dict[tuple[Entity, int], Reason]:
    # Observe committed work independently of the transaction changing metadata.
    with SessionLocal() as db:
        return {
            (job.entity_type, job.entity_id): job.reason
            for job in db.scalars(select(SemanticIndexJob))
        }


def clear_jobs() -> None:
    # Separate successive business actions without relying on coalescing internals.
    with SessionLocal() as db, db.begin():
        db.execute(delete(SemanticIndexJob))


def change_privacy(world: worker.World, status: str) -> None:
    # Exercise the normal glossary update workflow instead of writing flags directly.
    with SessionLocal() as db:
        actor = db.get(User, world.user)
        assert actor is not None
        glossaries.update_glossary(
            world.glossary,
            GlossaryWrite.model_validate(
                dict(
                    name="Insurance",
                    description="Business vocabulary",
                    domain_id=world.domain,
                    glossary_owner_id=world.user,
                    status=status,
                )
            ),
            db,
            actor,
        )


@pytest.mark.parametrize("published", [False, True])
def test_creation_queues_publication_transactionally(
    catalogue_world: worker.World, published: bool
) -> None:
    # Rolled-back imports must leave neither a new term nor a refresh request behind.
    world = catalogue_world
    with SessionLocal() as db:
        actor = db.get(User, world.user)
        assert actor is not None
        term = terms.create_term(
            db,
            BusinessTermCreate(
                name="New concept",
                definition="Business description.",
                status="published" if published else "draft",
                glossary_id=world.glossary,
                business_term_owner_id=world.user,
            ),
            actor,
            commit=False,
        )
        identifier = term.id
        jobs = list(db.scalars(select(SemanticIndexJob)))
        assert [(job.entity_type, job.entity_id) for job in jobs] == (
            [(Entity.BUSINESS_TERM, identifier)] if published else []
        )
        assert not queued()
        db.rollback()
        assert db.get(BusinessTerm, identifier) is None
    assert not queued()


def test_publication_and_archive_refresh_context(catalogue_world: worker.World) -> None:
    # Draft editing leaves published snapshots intact until publication approval.
    world = catalogue_world
    with SessionLocal() as db:
        actor = db.get(User, world.user)
        assert actor is not None
        current = db.get(BusinessTerm, world.term)
        assert current is not None
        term = terms.save_working_revision(
            db,
            world.term,
            WorkingRevisionWrite(
                name="Updated policyholder",
                definition="Updated.",
            ),
            actor,
            current.row_version,
        )
        assert not queued()
        assert term.working_revision_id is not None
        terms.publish_working_revision(
            db, world.term, term.working_revision_id, actor, term.row_version
        )
    assert set(queued()) == set(world.entities)
    for archived in (True, False):
        clear_jobs()
        with SessionLocal() as db:
            actor = db.get(User, world.user)
            assert actor is not None
            current = db.get(BusinessTerm, world.term)
            assert current is not None
            terms.set_archived(
                db,
                world.term,
                archived,
                actor,
                current.row_version,
            )
        assert set(queued()) == set(world.entities)


def test_privacy_worker_cleanup_and_rapid_restore(
    catalogue_world: worker.World,
) -> None:
    # Existing vectors must disappear via automatically queued glossary changes.
    world = catalogue_world
    settings, embedding, stores, processor = worker.configured()
    for kind, identifier in world.entities:
        worker.enqueue(settings, kind, identifier)
    for identifier in worker.claim(settings):
        asyncio.run(processor.process(identifier))
    store = stores.get(active_spec(embedding.info, stores))
    assert len(store.records) == 6
    clear_jobs()
    change_privacy(world, "private")
    assert set(queued()) == set(world.entities)
    assert set(queued().values()) == {Reason.ENTITY_UPDATED}
    embedding.calls.clear()
    for identifier in worker.claim(settings):
        asyncio.run(processor.process(identifier))
    assert len(store.records) == 4
    assert all(
        record.entity_type != Entity.BUSINESS_TERM for record in store.records.values()
    )
    assert "Policyholder" not in " ".join(
        text for batch in embedding.calls for text in batch
    )
    with SessionLocal() as db:
        assert set(db.scalars(select(SemanticIndexJob.status))) == {Status.COMPLETED}
    # Older privacy work processed last must preserve the latest Public state.
    change_privacy(world, "public")
    change_privacy(world, "private")
    change_privacy(world, "public")
    for identifier in reversed(worker.claim(settings)):
        asyncio.run(processor.process(identifier))
    assert len(store.records) == 6


@pytest.mark.parametrize("kind", [Entity.DATA_PRODUCT, Entity.USE_CASE])
def test_display_updates_refresh_neighbours(
    catalogue_world: worker.World, kind: Entity
) -> None:
    # Names appear in linked entities' context as well as their own representation.
    world = catalogue_world
    with SessionLocal() as db:
        if kind == Entity.DATA_PRODUCT:
            product = db.get(DataProduct, world.product)
            assert product is not None
            products.update_data_product(
                product.id,
                DataProductUpdate(name="Renamed product"),
                db,
                db.get_one(User, world.user),
            )
        else:
            case = db.get(UseCase, world.use_case)
            assert case is not None
            case.name = "Renamed case"
            use_cases.commit_use_case(case, db)
    assert set(queued()) == set(world.entities)


def test_unlink_and_delete_refresh_removed_neighbours(
    catalogue_world: worker.World,
) -> None:
    # Capture neighbours before deletion removes the links needed to find them.
    world = catalogue_world
    with SessionLocal() as db:
        actor = db.get(User, world.user)
        assert actor is not None
        products.unlink_use_case(world.product, world.use_case, db, actor)
    assert (Entity.USE_CASE, world.use_case) in queued()
    clear_jobs()
    with SessionLocal() as db:
        actor = db.get(User, world.user)
        assert actor is not None
        with pytest.raises(HTTPException) as error:
            products.delete_data_product(world.product, db, actor)
        assert error.value.status_code == 409
        db.rollback()
    assert not queued()


def test_domain_deletion_captures_bulk_deleted_identities(
    catalogue_world: worker.World,
) -> None:
    # A published contract prevents bulk deletion and rolls back its queued cleanup work.
    world = catalogue_world
    with SessionLocal() as db:
        with pytest.raises(DBAPIError):
            delete_domain_contents(world.domain, db)
        db.rollback()
    assert not queued()


def test_savepoint_rollback_keeps_later_refresh(catalogue_world: worker.World) -> None:
    # A retried change after rolling back a savepoint still needs durable work.
    world = catalogue_world
    with SessionLocal() as db, db.begin():
        savepoint = db.begin_nested()
        catalogue.entities_changed(db, [(Entity.BUSINESS_TERM, world.term)])
        savepoint.rollback()
        catalogue.entities_changed(db, [(Entity.BUSINESS_TERM, world.term)])
    assert set(queued()) == set(world.entities)


def test_related_concurrent_changes_do_not_lock_neighbours(
    catalogue_world: worker.World,
) -> None:
    # Related source owners can save while each holds its own source row lock.
    world = catalogue_world
    barrier = Barrier(2)

    def edit(kind: Entity, identifier: int) -> None:
        # Synchronize source locks before both transactions enqueue shared context.
        model = BusinessTerm if kind == Entity.BUSINESS_TERM else DataProduct
        with SessionLocal() as db, db.begin():
            db.scalar(select(model).where(model.id == identifier).with_for_update())
            barrier.wait(timeout=10)
            catalogue.entities_changed(db, [(kind, identifier)])

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(edit, kind, identifier)
            for kind, identifier in world.entities[:2]
        ]
        for future in futures:
            future.result(timeout=20)
    assert set(queued()) == set(world.entities)


def test_disabled_indexing_does_not_enqueue(
    catalogue_world: worker.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Explicitly disabling indexing preserves ordinary metadata saves without jobs.
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", "false")
    change_privacy(catalogue_world, "private")
    assert not queued()


def test_published_creation_and_paged_glossary_fanout(
    catalogue_world: worker.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Every committed publication needs work, including terms beyond the first fan-out page.
    world = catalogue_world
    monkeypatch.setattr(catalogue, "PAGE_SIZE", 1)
    identifiers = []
    for index in range(3):
        with SessionLocal() as db:
            actor = db.get(User, world.user)
            assert actor is not None
            term = terms.create_term(
                db,
                BusinessTermCreate(
                    name=f"Published concept {index}",
                    definition="Approved definition.",
                    status="published",
                    glossary_id=world.glossary,
                    business_term_owner_id=world.user,
                ),
                actor,
            )
            identifiers.append(term.id)
    assert set(queued()) == {
        (Entity.BUSINESS_TERM, identifier) for identifier in identifiers
    }
    clear_jobs()
    change_privacy(world, "private")
    assert set(queued()) == set(world.entities) | {
        (Entity.BUSINESS_TERM, identifier) for identifier in identifiers
    }


def test_queue_failure_rolls_back_metadata(
    catalogue_world: worker.World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Rejecting durable work must prevent a metadata commit with no corresponding refresh.
    world = catalogue_world

    def unavailable(*args: object, **kwargs: object) -> None:
        # Simulate a queue persistence error before the editing transaction can commit.
        raise RuntimeError("queue unavailable")

    monkeypatch.setattr(catalogue.repository, "create_job", unavailable)
    with pytest.raises(RuntimeError, match="queue unavailable"), SessionLocal() as db:
        product = db.get(DataProduct, world.product)
        assert product is not None
        products.update_data_product(
            product.id,
            DataProductUpdate(name="Must roll back"),
            db,
            db.get_one(User, world.user),
        )
    with SessionLocal() as db:
        product = db.get(DataProduct, world.product)
        assert product is not None and product.name == "Customer 360"
    assert not queued()


def test_domain_rename_refreshes_all_representations(
    catalogue_world: worker.World,
) -> None:
    # Domain labels are shared context for every supported entity in that domain.
    world = catalogue_world
    with SessionLocal() as db:
        actor = db.get(User, world.user)
        assert actor is not None
        domains.update_domain(
            world.domain,
            DomainWrite(
                name="Renamed domain",
                description="Updated domain",
                functional_owner_id=world.user,
            ),
            db,
            actor,
        )
    assert set(queued()) == set(world.entities)


def test_use_case_term_removal_refreshes_both_endpoints(
    catalogue_world: worker.World,
) -> None:
    # A removed term must lose its reciprocal Use Case context after replacement.
    world = catalogue_world
    with SessionLocal() as db, db.begin():
        actor = db.get(User, world.user)
        case = db.get(UseCase, world.use_case)
        assert actor is not None and case is not None
        use_cases.link_business_terms(db, case, [], actor, replace=True)
    assert set(queued()) == set(world.entities)
