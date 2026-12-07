"""Real MySQL locking and worker end-to-end tests; run sequentially on *_test."""

import asyncio
import json
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import timedelta
from threading import Barrier
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from app.business_terms.models.revision import (
    BusinessTermRevision,
    BusinessTermRevisionProperty,
)
from app.business_terms.models.term import BusinessTerm
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import SessionLocal, engine
from app.data_issues.model import DataIssue
from app.data_products.model import (
    DataProduct,
    DataProductBusinessTerm,
    DataProductUseCase,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.semantic_index import repository
from app.semantic_index.indexing import admin, background, cli
from app.semantic_index.indexing.errors import IndexingCode
from app.semantic_index.indexing.fakes import FakeEmbeddingService, FakeVectorStores
from app.semantic_index.indexing.invalidation import RelationshipInvalidation
from app.semantic_index.indexing.processor import SemanticIndexJobProcessor
from app.semantic_index.indexing.providers import active_spec
from app.semantic_index.indexing.queue import (
    ChangeCategory,
    SemanticIndexEnqueuer,
    now,
    recover,
)
from app.semantic_index.indexing.resources import acquire_lease
from app.semantic_index.indexing.settings import WorkerSettings
from app.semantic_index.indexing.worker import SemanticIndexWorker, health
from app.semantic_index.model import (
    SemanticDistanceMetric,
    SemanticIndexJob,
    SemanticIndexRecord,
    SemanticModelRegistry,
)
from app.semantic_index.model import (
    SemanticEmbeddingType as Kind,
)
from app.semantic_index.model import (
    SemanticEntityType as Entity,
)
from app.semantic_index.model import (
    SemanticIndexJobReason as Reason,
)
from app.semantic_index.model import (
    SemanticIndexJobStatus as JobStatus,
)
from app.semantic_index.model import (
    SemanticIndexRecordStatus as RecordStatus,
)
from app.semantic_index.representations.builder import MarketplaceRepresentationBuilder
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.use_cases.model import UseCase, UseCaseBusinessTerm
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL 8 database ending in _test",
)


def test_api_background_indexes_queued_metadata_and_publishes_presence(
    world, monkeypatch
):
    # The same API-lifetime service uses real PostgreSQL jobs without model downloads or a child process.
    from app.semantic_index.administration.model import SemanticWorkerHeartbeat

    stores = FakeVectorStores()
    embedding = FakeEmbeddingService()
    settings = WorkerSettings(indexing_enabled=True)
    monkeypatch.setattr(background, "ConfiguredVectorStores", lambda _: stores)
    monkeypatch.setattr(background, "vector_store_settings", lambda: object())
    with SessionLocal() as db, db.begin():
        queued = SemanticIndexEnqueuer(settings).enqueue_manual_reindex(
            db, Entity.DATA_PRODUCT, world.product, (Kind.CORE, Kind.CONTEXT)
        )
        job_id = queued.id

    async def exercise():
        service = background.BackgroundSemanticIndexing(
            SessionLocal, engine, embedding, settings, manager=MagicMock()
        )
        monkeypatch.setattr(service, "_prepare", AsyncMock())
        service.start()
        worker_id = None
        try:
            async with asyncio.timeout(15):
                while True:
                    with SessionLocal() as db:
                        job = db.get_one(SemanticIndexJob, job_id)
                        if job.status == JobStatus.COMPLETED:
                            rows = db.scalars(
                                select(SemanticWorkerHeartbeat).where(
                                    SemanticWorkerHeartbeat.state == "running"
                                )
                            ).all()
                            assert len(rows) == 1
                            worker_id = rows[0].worker_id
                            records = db.scalars(
                                select(SemanticIndexRecord).where(
                                    SemanticIndexRecord.entity_id == world.product,
                                    SemanticIndexRecord.entity_type
                                    == Entity.DATA_PRODUCT,
                                )
                            ).all()
                            assert len(records) == 2
                            assert all(
                                row.status == RecordStatus.INDEXED for row in records
                            )
                            break
                        assert job.status != JobStatus.FAILED
                    await asyncio.sleep(0.01)
            assert embedding.calls
            assert service.error is None
        finally:
            await service.close()
        with SessionLocal() as db:
            row = db.scalar(
                select(SemanticWorkerHeartbeat).where(
                    SemanticWorkerHeartbeat.worker_id == worker_id
                )
            )
            assert row is not None and row.state == "stopped"

    asyncio.run(exercise())


@dataclass
class World:
    user: int
    domain: int
    glossary: int
    term: int
    revision: int
    product: int
    use_case: int
    model: int

    @property
    def entities(self) -> tuple[tuple[Entity, int], ...]:
        return (
            (Entity.DATA_PRODUCT, self.product),
            (Entity.BUSINESS_TERM, self.term),
            (Entity.USE_CASE, self.use_case),
        )


def edit_product(db: Session, world: World, definition: str) -> None:
    from app.data_products import service
    from app.data_products.schemas import DataProductUpdate

    service.update_data_product(
        world.product,
        DataProductUpdate(definition=definition),
        db,
        db.get_one(User, world.user),
        commit=False,
    )


@pytest.fixture
def world(committed_catalogue, monkeypatch: pytest.MonkeyPatch) -> Iterator[World]:
    from tests.publication_fixture import publish_fixture

    monkeypatch.setattr(__name__ + ".engine", committed_catalogue)
    # Reused fixtures must refuse application databases even if a caller forgets the module's skip marker.
    assert engine.dialect.name == "postgresql" and (engine.url.database or "").endswith(
        "_test"
    ), "Semantic worker fixtures require an isolated PostgreSQL *_test database"
    with SessionLocal() as db, db.begin():
        assert repository.get_active_model_configuration(db) is None, (
            "use a dedicated empty semantic test registry"
        )
        # Workers claim the whole queue; isolate this disposable test world from earlier catalogue suites.
        db.execute(delete(SemanticIndexJob))
        user = User(
            username=f"semantic-{uuid4().hex}",
            password="not-a-login-hash",
            email="fixture@example.test",
            role="admin",
        )
        db.add(user)
        db.flush()
        domain = Domain(
            name="Customer", description="Customer domain", functional_owner_id=user.id
        )
        db.add(domain)
        db.flush()
        glossary = Glossary(
            name="Insurance",
            description="Business vocabulary",
            domain_id=domain.id,
            glossary_owner_id=user.id,
            status="public",
        )
        db.add(glossary)
        db.flush()
        term = BusinessTerm(
            name="Policyholder",
            definition="Draft private definition",
            status="draft",
            glossary_id=glossary.id,
            business_term_owner_id=user.id,
        )
        db.add(term)
        db.flush()
        revision = BusinessTermRevision(
            business_term_id=term.id,
            revision_number=1,
            name="Policyholder",
            definition="Polishouder: de persoon die de polis houdt.",
            state="published",
            created_by_id=user.id,
            published_by_id=user.id,
            published_at=now(),
        )
        db.add(revision)
        db.flush()
        term.published_revision_id = revision.id
        db.add(
            BusinessTermRevisionProperty(
                revision_id=revision.id,
                ordinal=0,
                name="synonym",
                value="Verzekeringnemer",
            )
        )
        product = DataProduct(
            name="Customer 360",
            definition="<p>Consolidated customer information.</p>",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=user.id,
            domain_id=domain.id,
            certification_status=False,
            status="build",
        )
        use_case = UseCase(
            name="Customer Retention Analysis",
            description="Find churn risks.",
            business_objective="Behoud klanten.",
            type="offensive",
            use_case_owner_id=user.id,
            domain_id=domain.id,
            status="active",
        )
        db.add_all([product, use_case])
        db.flush()
        publish_fixture(db, product, actor=user)
        db.add_all(
            [
                DataProductUseCase(data_product_id=product.id, use_case_id=use_case.id),
                UseCaseBusinessTerm(use_case_id=use_case.id, business_term_id=term.id),
                DataProductBusinessTerm(
                    data_product_id=product.id,
                    business_term_id=term.id,
                    state="published",
                    created_by_user_id=user.id,
                    updated_by_user_id=user.id,
                    introduced_revision_id=revision.id,
                ),
            ]
        )
        model = repository.create_model_configuration(
            db,
            model_id="test/fake",
            model_revision="fake-v1",
            model_path="test-only",
            embedding_dimensions=8,
            distance_metric=SemanticDistanceMetric.COSINE,
            provider="fake",
        )
        repository.activate_model_configuration(db, model.id)
        # Publication legitimately queues refresh work; each scenario starts after that fixture setup.
        db.flush()
        db.execute(delete(SemanticIndexJob))
        value = World(
            user.id,
            domain.id,
            glossary.id,
            term.id,
            revision.id,
            product.id,
            use_case.id,
            model.id,
        )
    try:
        yield value
    finally:
        with SessionLocal() as db, db.begin():
            for kind, identifier in value.entities:
                db.execute(
                    delete(SemanticIndexJob).where(
                        SemanticIndexJob.entity_type == kind,
                        SemanticIndexJob.entity_id == identifier,
                    )
                )
                db.execute(
                    delete(SemanticIndexRecord).where(
                        SemanticIndexRecord.entity_type == kind,
                        SemanticIndexRecord.entity_id == identifier,
                    )
                )
            db.execute(
                delete(SemanticModelRegistry).where(
                    SemanticModelRegistry.model_id == "test/fake"
                )
            )
            db.execute(
                delete(DataProductBusinessTerm).where(
                    DataProductBusinessTerm.data_product_id == value.product
                )
            )
            db.execute(
                delete(DataProductUseCase).where(
                    DataProductUseCase.data_product_id == value.product
                )
            )
            db.execute(
                delete(UseCaseBusinessTerm).where(
                    UseCaseBusinessTerm.use_case_id == value.use_case
                )
            )
            db.execute(
                update(DataProduct)
                .where(DataProduct.id == value.product)
                .values(status="retired")
            )
            db.execute(delete(UseCase).where(UseCase.id == value.use_case))
            db.execute(
                update(BusinessTerm)
                .where(BusinessTerm.id == value.term)
                .values(published_revision_id=None, working_revision_id=None)
            )
            db.execute(
                delete(BusinessTermRevisionProperty).where(
                    BusinessTermRevisionProperty.revision_id == value.revision
                )
            )
            db.execute(
                delete(BusinessTermRevision).where(
                    BusinessTermRevision.business_term_id == value.term
                )
            )
            db.execute(delete(BusinessTerm).where(BusinessTerm.id == value.term))
            db.execute(delete(Glossary).where(Glossary.id == value.glossary))


def configured() -> tuple[
    WorkerSettings, FakeEmbeddingService, FakeVectorStores, SemanticIndexJobProcessor
]:
    settings = WorkerSettings(
        indexing_enabled=True, worker_id="test-worker", worker_retry_jitter=False
    )
    embedding, stores = FakeEmbeddingService(), FakeVectorStores()
    return (
        settings,
        embedding,
        stores,
        SemanticIndexJobProcessor(
            SessionLocal,
            engine,
            settings,
            embedding,
            stores,
            MarketplaceRepresentationBuilder(settings),
        ),
    )


def enqueue(
    settings: WorkerSettings,
    kind: Entity,
    identifier: int,
    *,
    reason: Reason = Reason.MANUAL_REINDEX,
    kinds: tuple[Kind, ...] = tuple(Kind),
) -> int:
    with SessionLocal() as db, db.begin():
        return (
            SemanticIndexEnqueuer(settings)
            .enqueue(db, kind, identifier, reason, kinds)
            .id
        )


def claim(settings: WorkerSettings) -> list[int]:
    with SessionLocal() as db, db.begin():
        return [
            job.id
            for job in repository.claim_next_jobs(
                db, claimed_by=settings.worker_id, batch_size=10
            )
        ]


@pytest.mark.parametrize("kind", list(Entity))
def test_real_builder_core_context_visibility_and_payload(
    world: World, kind: Entity
) -> None:
    settings = WorkerSettings()
    builder = MarketplaceRepresentationBuilder(settings)
    with SessionLocal() as db:
        # Issues are a newer indexed entity; the legacy worker portfolio deliberately retains three members.
        if kind == Entity.DATA_ISSUE:
            issue = DataIssue(
                title="Customer delivery concern",
                description="Investigate incomplete delivery",
                category="ACCESS",
                severity="low",
                priority="low",
                data_domain_id=world.domain,
                reporter_id=world.user,
                origin="MANUAL",
            )
            db.add(issue)
            db.flush()
            identifier = issue.id
        else:
            identifier = dict(world.entities)[kind]
        snapshot = builder.build(db, kind, identifier, set(Kind))
        assert len(snapshot.representations) == 2
        by_kind = {item.embedding_type: item for item in snapshot.representations}
        assert "Domain: Customer" in by_kind[Kind.CONTEXT].text
        assert by_kind[Kind.CORE].payload == {
            "domain_id": world.domain,
            "status": "NEW"
            if kind == Entity.DATA_ISSUE
            else "active"
            if kind == Entity.USE_CASE
            else "published",
        }
        assert "Draft private" not in str(snapshot)
        assert all(
            item.source_updated_at.tzinfo is not None
            for item in snapshot.representations
        )
        if kind == Entity.BUSINESS_TERM:
            assert "Verzekeringnemer" in by_kind[Kind.CORE].text
            assert "Polishouder" in by_kind[Kind.CORE].text
            assert "Glossary: Insurance" in by_kind[Kind.CONTEXT].text
        elif kind == Entity.DATA_PRODUCT:
            assert "Consolidated customer information." in by_kind[Kind.CORE].text
            assert "<p>" not in by_kind[Kind.CORE].text
        assert snapshot == builder.build(db, kind, identifier, set(Kind))
        if kind == Entity.DATA_ISSUE:
            # Closed Issues remain searchable so teams can reuse their resolution history.
            issue.status = "CLOSED"
            db.flush()
            assert builder.build(db, kind, identifier, set(Kind)).representations
            db.rollback()
            return
        db.rollback()
        if kind == Entity.BUSINESS_TERM:
            db.execute(
                update(BusinessTerm)
                .where(BusinessTerm.id == world.term)
                .values(archived=True)
            )
        elif kind == Entity.DATA_PRODUCT:
            db.execute(
                update(DataProduct)
                .where(DataProduct.id == world.product)
                .values(status="retired")
            )
        else:
            db.execute(
                update(UseCase)
                .where(UseCase.id == world.use_case)
                .values(status="proposed")
            )
        assert not builder.build(db, kind, identifier, set(Kind)).representations
        db.rollback()


def test_fake_provider_end_to_end_all_entities_and_unchanged_skip(world: World) -> None:
    settings, embedding, stores, processor = configured()

    async def scenario() -> None:
        for kind, identifier in world.entities:
            enqueue(settings, kind, identifier)
        worker = SemanticIndexWorker(settings, SessionLocal, processor)
        await health(SessionLocal, embedding, stores)
        await worker.run(once=True)
        store = stores.get(active_spec(await embedding.get_info(), stores))
        assert len(store.records) == store.upserts == 6
        with SessionLocal() as db:
            assert all(
                row.status == RecordStatus.INDEXED
                for row in db.scalars(select(SemanticIndexRecord))
            )
            assert all(
                job.status == JobStatus.COMPLETED
                for job in db.scalars(select(SemanticIndexJob))
            )
        calls = len(embedding.calls)
        for kind, identifier in world.entities:
            enqueue(settings, kind, identifier)
        await worker.tick()
        assert len(embedding.calls) == calls and store.upserts == 6
        # A changed core-only job must not rewrite the context point.
        with SessionLocal() as db, db.begin():
            edit_product(db, world, "Changed business scope.")
        identifier = enqueue(
            settings, Entity.DATA_PRODUCT, world.product, kinds=(Kind.CORE,)
        )
        claim(settings)
        await processor.process(identifier)
        assert store.upserts == 7

    asyncio.run(scenario())


def test_multibyte_representation_fits_tracking_text_column(world: World) -> None:
    settings, embedding, stores, _ = configured()
    settings = settings.model_copy(update={"representation_max_characters": 50000})
    processor = SemanticIndexJobProcessor(
        SessionLocal,
        engine,
        settings,
        embedding,
        stores,
        MarketplaceRepresentationBuilder(settings),
    )
    # Individually valid source fields can exceed the tracking TEXT byte budget together.
    with SessionLocal() as db, db.begin():
        case = db.get_one(UseCase, world.use_case)
        case.description = "\U0001f600" * 9000
        case.business_objective = "\U0001f600" * 9000
    identifier = enqueue(settings, Entity.USE_CASE, world.use_case)
    claim(settings)
    asyncio.run(processor.process(identifier))
    with SessionLocal() as db:
        assert db.get_one(SemanticIndexJob, identifier).status == JobStatus.COMPLETED
        records = repository.get_for_entity(db, Entity.USE_CASE, world.use_case)
        assert len(records) == 2
        assert all(len(row.embedded_text.encode("utf-8")) <= 65535 for row in records)
        assert all(row.embedded_text in embedding.calls[0] for row in records)


def test_external_work_has_no_transaction_and_write_precedes_indexed(
    world: World,
) -> None:
    settings, embedding, stores, processor = configured()
    store = stores.get(active_spec(embedding.info, stores))
    original = store.upsert
    pool = engine.pool
    assert isinstance(pool, QueuePool)
    fixture_connections = pool.checkedout()

    async def observed(records):
        with SessionLocal() as db:
            rows = list(db.scalars(select(SemanticIndexRecord)))
            assert rows and all(row.status == RecordStatus.PENDING for row in rows)
            assert all(
                row.vector_collection and row.preprocessing_version for row in rows
            )
        # With only the advisory-lock connection checked out, no ORM transaction
        # is retained from source loading/inference.
        assert pool.checkedout() == fixture_connections + 1
        return await original(records)

    store.upsert = observed
    identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
    claim(settings)
    asyncio.run(processor.process(identifier))
    with SessionLocal() as db:
        assert db.get_one(SemanticIndexJob, identifier).status == JobStatus.COMPLETED


@pytest.mark.parametrize("failure", ["count", "dimension", "nan", "infinity", "model"])
def test_invalid_embedding_fails_without_vector_writes(
    world: World, failure: str
) -> None:
    settings, embedding, stores, processor = configured()
    original = embedding.embed_documents

    async def invalid(texts, **kwargs):
        result = await original(texts)
        if failure == "count":
            return result.model_copy(update={"embeddings": (), "count": 0})
        if failure == "model":
            return result.model_copy(update={"model_revision": "wrong"})
        item = result.embeddings[0]
        updates = (
            {"dimensions": 2}
            if failure == "dimension"
            else {
                "vector": (float("nan") if failure == "nan" else float("inf"),)
                + (0.0,) * 7
            }
        )
        return result.model_copy(
            update={
                "embeddings": (item.model_copy(update=updates), *result.embeddings[1:])
            }
        )

    embedding.embed_documents = invalid
    identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
    claim(settings)
    asyncio.run(processor.process(identifier))
    assert not any(store.records for store in stores.stores.values())
    with SessionLocal() as db:
        job = db.get_one(SemanticIndexJob, identifier)
        assert job.status == JobStatus.FAILED and job.attempt_count == 1
        assert job.last_error is not None and len(job.last_error) < 200


def test_source_change_during_upsert_prevents_finalization_then_recovers(
    world: World,
) -> None:
    settings, embedding, stores, processor = configured()
    store = stores.get(active_spec(embedding.info, stores))
    original = store.upsert

    async def changed(records):
        result = await original(records)
        with SessionLocal() as db, db.begin():
            edit_product(db, world, "Changed while embedding")
        return result

    store.upsert = changed
    identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
    claim(settings)
    asyncio.run(processor.process(identifier))
    with SessionLocal() as db, db.begin():
        job = db.get_one(SemanticIndexJob, identifier)
        assert (
            job.status == JobStatus.PENDING
            and job.last_error == IndexingCode.SOURCE_CHANGED
        )
        assert not any(
            row.status == RecordStatus.INDEXED
            for row in db.scalars(select(SemanticIndexRecord))
        )
        job.available_at = now()
    store.upsert = original
    claim(settings)
    asyncio.run(processor.process(identifier))
    assert len(store.records) == 2
    with SessionLocal() as db:
        assert db.get_one(SemanticIndexJob, identifier).status == JobStatus.COMPLETED


def test_database_failure_after_upsert_is_idempotently_recoverable(
    world: World,
) -> None:
    settings, embedding, stores, processor = configured()
    original = processor._persist

    def fail_final(*args, **kwargs):
        if kwargs["final"]:
            raise OperationalError(
                "private query", {}, Exception("private"), connection_invalidated=True
            )
        return original(*args, **kwargs)

    identifier = enqueue(settings, Entity.USE_CASE, world.use_case)
    claim(settings)
    with patch.object(processor, "_persist", fail_final):
        asyncio.run(processor.process(identifier))
    with SessionLocal() as db, db.begin():
        job = db.get_one(SemanticIndexJob, identifier)
        assert job.status == JobStatus.PENDING and job.attempt_count == 1
        assert job.last_error == "semantic_transient"
        job.available_at = now()
    claim(settings)
    asyncio.run(processor.process(identifier))
    store = stores.get(active_spec(embedding.info, stores))
    assert len(store.records) == 2 and store.upserts == 4


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (VectorErrorCode.TIMEOUT, JobStatus.PENDING),
        (VectorErrorCode.UNAVAILABLE, JobStatus.PENDING),
        (VectorErrorCode.AUTHENTICATION, JobStatus.FAILED),
        (VectorErrorCode.INCOMPATIBLE, JobStatus.FAILED),
    ],
)
def test_vector_failures_track_safe_intents_and_retry_policy(
    world: World, code: VectorErrorCode, expected: JobStatus, caplog
) -> None:
    settings, embedding, stores, processor = configured()
    store = stores.get(active_spec(embedding.info, stores))

    async def fail(records):
        raise VectorStoreError(code) from RuntimeError("private provider secret")

    store.upsert = fail
    identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
    claim(settings)
    asyncio.run(processor.process(identifier))
    with SessionLocal() as db:
        job = db.get_one(SemanticIndexJob, identifier)
        assert job.status == expected and job.last_error == code
        records = repository.get_for_entity(db, Entity.DATA_PRODUCT, world.product)
        assert len(records) == 2
        assert all(row.status == RecordStatus.FAILED for row in records)
        assert all(row.vector_collection and row.vector_point_id for row in records)
    assert "private provider secret" not in caplog.text
    assert "Consolidated customer" not in caplog.text


def test_cancellation_after_upsert_preserves_recoverable_intent(world: World) -> None:
    settings, embedding, stores, processor = configured()
    store = stores.get(active_spec(embedding.info, stores))
    original = store.upsert

    async def interrupted(records):
        await original(records)
        raise asyncio.CancelledError()

    store.upsert = interrupted
    identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
    claim(settings)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(processor.process(identifier))
    with SessionLocal() as db, db.begin():
        job = db.get_one(SemanticIndexJob, identifier)
        assert job.status == JobStatus.PROCESSING
        records = repository.get_for_entity(db, Entity.DATA_PRODUCT, world.product)
        assert len(records) == 2 and all(
            row.status == RecordStatus.PENDING for row in records
        )
        job.claimed_at = now() - timedelta(seconds=1000)
    with SessionLocal() as db, db.begin():
        assert recover(db, settings) == 1
        db.get_one(SemanticIndexJob, identifier).available_at = now()
    store.upsert = original
    claim(settings)
    asyncio.run(processor.process(identifier))
    assert len(store.records) == 2
    with SessionLocal() as db:
        assert db.get_one(SemanticIndexJob, identifier).status == JobStatus.COMPLETED


def test_live_entity_lease_prevents_second_job_inference(world: World) -> None:
    settings, embedding, stores, processor = configured()
    identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
    claim(settings)
    lease = acquire_lease(engine, Entity.DATA_PRODUCT, world.product)
    try:
        asyncio.run(processor.process(identifier))
        assert not embedding.calls
        with SessionLocal() as db:
            job = db.get_one(SemanticIndexJob, identifier)
            assert (
                job.status == JobStatus.PENDING and job.last_error == IndexingCode.BUSY
            )
    finally:
        lease.close()


def test_retry_exhaustion_and_filtered_administrative_replacement(world: World) -> None:
    settings, embedding, stores, processor = configured()
    store = stores.get(active_spec(embedding.info, stores))

    async def unavailable(records):
        raise VectorStoreError(VectorErrorCode.UNAVAILABLE)

    store.upsert = unavailable
    identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
    with SessionLocal() as db, db.begin():
        db.get_one(SemanticIndexJob, identifier).max_attempts = 1
    claim(settings)
    asyncio.run(processor.process(identifier))
    with SessionLocal() as db, db.begin():
        job = db.get_one(SemanticIndexJob, identifier)
        assert job.status == JobStatus.FAILED and job.attempt_count == 1
        enqueuer = SemanticIndexEnqueuer(settings)
        assert (
            admin.retry_failed(db, enqueuer, limit=1, entity_type=Entity.USE_CASE) == 0
        )
        assert (
            admin.retry_failed(db, enqueuer, limit=1, model_revision="not-present") == 0
        )
        assert admin.retry_failed(db, enqueuer, limit=1, dry_run=True) == 1
        assert job.status == JobStatus.FAILED
        assert admin.retry_failed(db, enqueuer, limit=1, model_revision="fake-v1") == 1
        assert job.status == JobStatus.SUPERSEDED
        assert admin.retry_failed(db, enqueuer, limit=1) == 0
        replacements = list(
            db.scalars(
                select(SemanticIndexJob).where(
                    SemanticIndexJob.correlation_id == f"retry:{identifier}"
                )
            )
        )
        assert len(replacements) == 1 and replacements[0].attempt_count == 0


def test_private_terms_and_related_context_are_excluded_from_index(
    world: World,
) -> None:
    builder = MarketplaceRepresentationBuilder(WorkerSettings())
    with SessionLocal() as db, db.begin():
        original = builder.build(db, Entity.DATA_PRODUCT, world.product, set(Kind))
        assert (
            "Policyholder" in original.representations[0].text
            or "Policyholder" in original.representations[1].text
        )
        db.get_one(Glossary, world.glossary).status = "private"
        db.flush()
        current = builder.build(db, Entity.DATA_PRODUCT, world.product, set(Kind))
        # Private vocabulary must not be embedded directly or through related public products.
        assert all("Policyholder" not in item.text for item in current.representations)
        term_snapshot = builder.build(db, Entity.BUSINESS_TERM, world.term, set(Kind))
        assert not term_snapshot.representations
        assert current.version != original.version


def test_reindex_removes_previously_public_terms_after_glossary_becomes_private(
    world: World,
) -> None:
    # Privacy changes must remove existing term vectors, rather than merely skipping new embeddings.
    settings, embedding, stores, processor = configured()

    async def scenario() -> None:
        job = enqueue(settings, Entity.BUSINESS_TERM, world.term)
        claim(settings)
        await processor.process(job)
        store = stores.get(active_spec(embedding.info, stores))
        assert store.records
        with SessionLocal() as db, db.begin():
            db.get_one(Glossary, world.glossary).status = "private"
        job = enqueue(settings, Entity.BUSINESS_TERM, world.term)
        claim(settings)
        await processor.process(job)
        assert not store.records
        with SessionLocal() as db:
            records = repository.get_for_entity(db, Entity.BUSINESS_TERM, world.term)
            assert records and all(
                row.status == RecordStatus.DELETED for row in records
            )

    asyncio.run(scenario())


def test_delete_and_ineligible_update_cleanup_all_scopes(world: World) -> None:
    settings, embedding, stores, processor = configured()

    async def process_new(kind, identifier, **kwargs):
        job = enqueue(settings, kind, identifier, **kwargs)
        claim(settings)
        await processor.process(job)
        return job

    async def scenario() -> None:
        await process_new(Entity.DATA_PRODUCT, world.product)
        await process_new(Entity.USE_CASE, world.use_case)
        store = stores.get(active_spec(embedding.info, stores))
        await process_new(
            Entity.DATA_PRODUCT, world.product, reason=Reason.DELETE_ENTITY
        )
        assert len(store.records) == 2 and all(
            item.entity_type == Entity.USE_CASE for item in store.records.values()
        )
        await process_new(
            Entity.DATA_PRODUCT, world.product, reason=Reason.DELETE_ENTITY
        )
        with SessionLocal() as db, db.begin():
            db.execute(
                update(UseCase)
                .where(UseCase.id == world.use_case)
                .values(status="retired")
            )
        await process_new(Entity.USE_CASE, world.use_case)
        assert not store.records
        with SessionLocal() as db:
            assert all(
                row.status == RecordStatus.DELETED
                for row in db.scalars(select(SemanticIndexRecord))
            )

    asyncio.run(scenario())


def test_model_revision_coexistence_and_cross_scope_deletion(world: World) -> None:
    settings, embedding, stores, processor = configured()

    async def scenario() -> None:
        identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
        claim(settings)
        await processor.process(identifier)
        with SessionLocal() as db, db.begin():
            newer = repository.create_model_configuration(
                db,
                model_id="test/fake",
                model_revision="fake-v2",
                model_path="test-only",
                embedding_dimensions=8,
                distance_metric=SemanticDistanceMetric.COSINE,
                provider="fake",
            )
            repository.activate_model_configuration(db, newer.id)
        embedding.info = embedding.info.model_copy(update={"model_revision": "fake-v2"})
        identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
        claim(settings)
        await processor.process(identifier)
        assert len(stores.stores) == 2
        assert (
            len({point for store in stores.stores.values() for point in store.records})
            == 4
        )
        with SessionLocal() as db:
            assert (
                len(repository.get_for_entity(db, Entity.DATA_PRODUCT, world.product))
                == 4
            )
        identifier = enqueue(
            settings, Entity.DATA_PRODUCT, world.product, reason=Reason.DELETE_ENTITY
        )
        claim(settings)
        await processor.process(identifier)
        assert all(not store.records for store in stores.stores.values())

    asyncio.run(scenario())


def test_recovery_live_lock_recent_claim_backoff_and_exhaustion(world: World) -> None:
    settings, _, _, _ = configured()
    identifier = enqueue(settings, Entity.DATA_PRODUCT, world.product)
    claim(settings)
    with SessionLocal() as db, db.begin():
        assert recover(db, settings) == 0
        job = db.get_one(SemanticIndexJob, identifier)
        job.claimed_at = now() - timedelta(hours=1)
    lease = acquire_lease(engine, Entity.DATA_PRODUCT, world.product)
    try:
        with SessionLocal() as db, db.begin():
            assert recover(db, settings) == 0
    finally:
        lease.close()
    with SessionLocal() as db, db.begin():
        before = now()
        assert recover(db, settings) == 1
        job = db.get_one(SemanticIndexJob, identifier)
        assert job.status == JobStatus.PENDING and job.attempt_count == 1
        assert (
            job.claimed_by is None and job.claimed_at is None and job.started_at is None
        )
        assert job.available_at >= before + timedelta(seconds=5)
        job.available_at = now()
    claim(settings)
    with SessionLocal() as db, db.begin():
        job = db.get_one(SemanticIndexJob, identifier)
        job.claimed_at = now() - timedelta(hours=1)
        job.max_attempts = job.attempt_count
    with SessionLocal() as db, db.begin():
        assert recover(db, settings) == 1
        assert db.get_one(SemanticIndexJob, identifier).status == JobStatus.FAILED


def test_parallel_claims_and_recovery_are_disjoint(world: World) -> None:
    settings, _, _, _ = configured()
    for kind, identifier in world.entities:
        enqueue(settings, kind, identifier)
    barrier = Barrier(2)

    def competing(worker: str) -> list[int]:
        with SessionLocal() as db, db.begin():
            db.connection(execution_options={"isolation_level": "READ COMMITTED"})
            barrier.wait(timeout=5)
            jobs = repository.claim_next_jobs(db, claimed_by=worker, batch_size=2)
            return [job.id for job in jobs]

    with ThreadPoolExecutor(2) as pool:
        first, second = list(pool.map(competing, ("worker-a", "worker-b")))
    assert not set(first) & set(second)
    # A skip-locked scan may temporarily skip an index entry locked by the other
    # scanner; a subsequent poll must claim the remaining durable work.
    remaining = SemanticIndexWorker(settings, SessionLocal, configured()[3])._claim()
    claimed = first + second + remaining
    assert len(set(claimed)) == len(claimed) == 3
    with SessionLocal() as db, db.begin():
        db.execute(
            update(SemanticIndexJob)
            .where(SemanticIndexJob.id.in_(claimed))
            .values(claimed_at=now() - timedelta(hours=1))
        )
    barrier = Barrier(2)

    def recovery(_: int) -> int:
        with SessionLocal() as db, db.begin():
            db.connection(execution_options={"isolation_level": "READ COMMITTED"})
            barrier.wait(timeout=5)
            result = recover(db, settings)
            return result

    with ThreadPoolExecutor(2) as pool:
        recovered = sum(pool.map(recovery, (1, 2)))
    with SessionLocal() as db, db.begin():
        db.connection(execution_options={"isolation_level": "READ COMMITTED"})
        assert recovered + recover(db, settings) == 3


def test_enqueue_invalidation_and_mutation_transaction_rollback(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.use_cases.service import link_business_terms

    settings, _, _, _ = configured()
    enqueuer = SemanticIndexEnqueuer(settings)
    with SessionLocal() as db:
        job = enqueuer.enqueue_entity_created(db, Entity.DATA_PRODUCT, world.product)
        assert set(job.requested_embedding_types) == set(Kind)
        assert (
            enqueuer.enqueue_entity_updated(
                db, Entity.DATA_PRODUCT, world.product, ChangeCategory.CONTENT
            ).id
            == job.id
        )
        deletion = enqueuer.enqueue_delete(db, Entity.DATA_PRODUCT, world.product)
        assert deletion.id != job.id and deletion.reason == Reason.DELETE_ENTITY
        enqueuer.enqueue_entity_updated(
            db, Entity.DATA_PRODUCT, world.product, ChangeCategory.BOTH
        )
        assert deletion.status == JobStatus.PENDING
        invalidation = RelationshipInvalidation(enqueuer)
        for endpoints in (
            ((Entity.DATA_PRODUCT, world.product), (Entity.BUSINESS_TERM, world.term)),
            ((Entity.DATA_PRODUCT, world.product), (Entity.USE_CASE, world.use_case)),
        ):
            assert len(invalidation.endpoints(db, *endpoints)) == 2
        assert invalidation.glossary_terms(db, world.glossary)[0] == 1
        assert invalidation.domain_entities(db, world.domain, Entity.USE_CASE)[0] == 1
        db.rollback()
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", "true")
    with SessionLocal() as db:
        case, actor = db.get(UseCase, world.use_case), db.get(User, world.user)
        assert case is not None and actor is not None
        link_business_terms(db, case, [], actor, replace=True)
        jobs = list(db.scalars(select(SemanticIndexJob)))
        # Association edits now refresh both representations and directly affected context.
        assert {(job.entity_type, job.entity_id) for job in jobs} == set(world.entities)
        assert all(set(job.requested_embedding_types) == set(Kind) for job in jobs)
        assert not list(
            db.scalars(
                select(UseCaseBusinessTerm).where(
                    UseCaseBusinessTerm.use_case_id == world.use_case
                )
            )
        )
        db.rollback()
    with SessionLocal() as db:
        assert not list(db.scalars(select(SemanticIndexJob)))
        assert db.scalar(
            select(UseCaseBusinessTerm.id).where(
                UseCaseBusinessTerm.use_case_id == world.use_case
            )
        )


def test_admin_cli_pagination_filters_dry_run_status_and_fake_health(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Deterministic fake providers run only in the supported local development environment.
    monkeypatch.setenv("ENV", "development")
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", "true")
    # Catalogue-wide commands must also visit records retained by earlier independent scenarios.
    with SessionLocal() as db:
        expected_count = sum(
            db.scalar(select(func.count()).select_from(model)) or 0
            for model in (DataProduct, UseCase, BusinessTerm)
        )
        product_ids = set(db.scalars(select(DataProduct.id)))
    assert cli.main(["reindex-all", "--page-size", "1", "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "enqueued": expected_count,
        "dry_run": True,
    }
    with SessionLocal() as db:
        assert not list(db.scalars(select(SemanticIndexJob)))
    assert (
        cli.main(
            [
                "reindex-all",
                "--entity-type",
                "data_product",
                "--embedding-type",
                "core",
                "--page-size",
                "1",
            ]
        )
        == 0
    )
    capsys.readouterr()
    with SessionLocal() as db, db.begin():
        # Verify complete paged admission, then process only this scenario's product with the fake worker.
        jobs = list(db.scalars(select(SemanticIndexJob)))
        assert {(job.entity_type, job.entity_id) for job in jobs} == {
            (Entity.DATA_PRODUCT, identifier) for identifier in product_ids
        }
        assert all(job.requested_embedding_types == [Kind.CORE] for job in jobs)
        db.execute(
            delete(SemanticIndexJob).where(SemanticIndexJob.entity_id != world.product)
        )
    assert (
        cli.main(
            [
                "reindex-entity",
                "data_product",
                str(world.product),
                "--embedding-type",
                "core",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert cli.main(["health", "--fake"]) == 0
    assert '"ready": true' in capsys.readouterr().out
    assert cli.main(["worker", "--fake", "--once"]) == 0
    capsys.readouterr()
    assert cli.main(["status"]) == 0
    assert '"completed": 1' in capsys.readouterr().out
    with SessionLocal() as db:
        summary = admin.status(db)
        assert summary["jobs"] == {"completed": 1}
