"""Semantic service counts, idle-worker heartbeats and start reservation use real MySQL."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

import pytest
from sqlalchemy import delete, inspect, select, update

from app.core.database.session import SessionLocal, engine
from app.semantic_index.administration import presence
from app.semantic_index.administration.model import SemanticWorkerHeartbeat
from app.semantic_index.administration.statistics import read_status
from app.semantic_index.model import (
    SemanticEmbeddingType,
    SemanticEntityType,
    SemanticIndexRecord,
    SemanticIndexRecordStatus,
    SemanticModelRegistry,
)

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires migrated isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def active_model():
    # Restore the previously selected model after exercising a unique isolated model scope.
    with SessionLocal() as db:
        previous = list(
            db.scalars(
                select(SemanticModelRegistry.id).where(
                    SemanticModelRegistry.is_active.is_(True)
                )
            )
        )
        db.execute(update(SemanticModelRegistry).values(is_active=False))
        model = SemanticModelRegistry(
            model_id=f"test/semantic-admin-{uuid4().hex}",
            model_revision="revision-1",
            model_path="test-only",
            embedding_dimensions=8,
            distance_metric="cosine",
            provider="fake",
            is_active=True,
        )
        db.add(model)
        db.commit()
        try:
            yield model
        finally:
            db.rollback()
            db.execute(
                delete(SemanticIndexRecord).where(
                    SemanticIndexRecord.model_id == model.model_id
                )
            )
            db.delete(model)
            db.flush()
            if previous:
                db.execute(
                    update(SemanticModelRegistry)
                    .where(SemanticModelRegistry.id.in_(previous))
                    .values(is_active=True)
                )
            db.commit()


def test_counts_deduplicate_core_context_and_exclude_old_failed_deleted(active_model):
    # Count entities once within the active revision, never all catalogue rows or vector representations.
    model = active_model
    with SessionLocal() as db:

        def add(
            kind,
            identifier,
            embedding,
            revision="revision-1",
            state=SemanticIndexRecordStatus.INDEXED,
        ):
            # Indexed representations have the complete vector references required by the contract.
            record = SemanticIndexRecord(
                entity_type=kind,
                entity_id=identifier,
                embedding_type=embedding,
                model_id=model.model_id,
                model_revision=revision,
                embedding_dimensions=8,
                content_hash="a" * 64,
                embedded_text="Test metadata",
                source_updated_at=presence.utcnow(),
                status=state,
                indexed_at=presence.utcnow()
                if state == SemanticIndexRecordStatus.INDEXED
                else None,
                vector_store="qdrant",
                vector_point_id=str(uuid4()),
                vector_collection="test-semantic-admin",
                preprocessing_version="test-v1",
            )
            db.add(record)

        for kind in SemanticEntityType:
            add(kind, 1, SemanticEmbeddingType.CORE)
            add(kind, 1, SemanticEmbeddingType.CONTEXT)
            add(kind, 2, SemanticEmbeddingType.CORE, revision="old-revision")
            add(
                kind,
                3,
                SemanticEmbeddingType.CORE,
                state=SemanticIndexRecordStatus.FAILED,
            )
            add(
                kind,
                4,
                SemanticEmbeddingType.CORE,
                state=SemanticIndexRecordStatus.STALE,
            )
            add(
                kind,
                5,
                SemanticEmbeddingType.CORE,
                state=SemanticIndexRecordStatus.DELETED,
            )
        db.commit()
        status = read_status(db)
        assert status.statistics.data_products == 1
        assert status.statistics.use_cases == 1
        assert status.statistics.business_terms == 1
        assert status.statistics.data_issues == 1
        assert status.model_id == model.model_id


def test_worker_presence_is_live_while_idle_and_expires_after_missed_heartbeats(
    monkeypatch,
):
    # A quiet queue does not make a healthy worker red; stale presence never stays green.
    monkeypatch.setattr(presence, "HEARTBEAT_SECONDS", 0.01)
    worker_id = f"test-presence:{uuid4().hex}"
    try:

        async def exercise():
            # No indexing job is claimed or written while this worker advertises idle presence.
            async with presence.worker_presence(SessionLocal, worker_id):
                with SessionLocal() as db:
                    row = db.scalar(
                        select(SemanticWorkerHeartbeat).where(
                            SemanticWorkerHeartbeat.worker_id == worker_id
                        )
                    )
                    assert row is not None and row.state == "running"
                    first_heartbeat = row.heartbeat_at
                await asyncio.sleep(0.05)
                with SessionLocal() as db:
                    row = db.scalar(
                        select(SemanticWorkerHeartbeat).where(
                            SemanticWorkerHeartbeat.worker_id == worker_id
                        )
                    )
                    assert row is not None and row.heartbeat_at > first_heartbeat
            with SessionLocal() as db:
                row = db.scalar(
                    select(SemanticWorkerHeartbeat).where(
                        SemanticWorkerHeartbeat.worker_id == worker_id
                    )
                )
                assert row is not None and row.state == "stopped"

        asyncio.run(exercise())
        presence.publish(SessionLocal, worker_id, "running")
        with SessionLocal() as db:
            baseline = read_status(db).workers
            assert baseline >= 1
            db.execute(
                update(SemanticWorkerHeartbeat)
                .where(SemanticWorkerHeartbeat.worker_id == worker_id)
                .values(
                    heartbeat_at=presence.utcnow()
                    - timedelta(seconds=presence.STALE_SECONDS + 1)
                )
            )
            db.commit()
            assert read_status(db).workers == baseline - 1
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(
                delete(SemanticWorkerHeartbeat).where(
                    SemanticWorkerHeartbeat.worker_id == worker_id
                )
            )


def test_concurrent_admin_starts_reserve_only_one_worker(active_model):
    # Two API instances cannot both launch a worker before its first heartbeat appears.
    barrier = Barrier(2)

    def reserve():
        # Synchronize the requests so MySQL's active-model row lock arbitrates their race.
        barrier.wait()
        return presence.reserve_start(SessionLocal)

    with ThreadPoolExecutor(max_workers=2) as pool:
        reservations = list(pool.map(lambda _: reserve(), range(2)))
    identifiers = [identifier for identifier in reservations if identifier is not None]
    try:
        assert len(identifiers) == 1
        assert presence.reserve_start(SessionLocal) is None
        assert presence.refresh_start(SessionLocal, identifiers[0])
        presence.publish(SessionLocal, identifiers[0], "running")
        assert not presence.refresh_start(SessionLocal, identifiers[0])
    finally:
        with SessionLocal() as db, db.begin():
            db.execute(
                delete(SemanticWorkerHeartbeat).where(
                    SemanticWorkerHeartbeat.worker_id.in_(identifiers)
                )
            )


def test_presence_schema_has_required_final_timestamps():
    # Heartbeat persistence follows the same timestamp and lookup conventions as other models.
    schema = inspect(engine)
    columns = schema.get_columns("semantic_worker_heartbeat")
    assert [column["name"] for column in columns][-2:] == ["created_at", "updated_at"]
    assert all(not column["nullable"] for column in columns[-2:])
    assert any(
        index["name"] == "ix_semantic_worker_heartbeat_liveness"
        for index in schema.get_indexes("semantic_worker_heartbeat")
    )


def test_admin_api_uses_fresh_sql_status_without_retaining_auth_connection(
    active_model, monkeypatch
):
    # A one-connection pool proves admin authentication finishes before probing service resources.
    from unittest.mock import AsyncMock, MagicMock

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import QueuePool

    from app.core.dependencies import SESSION_COOKIE
    from app.core.security import create_session_token
    from app.main import app
    from app.semantic_index.administration import router
    from app.semantic_index.administration.runtime import SemanticServiceController
    from app.semantic_index.embedding.contracts import EmbeddingService
    from app.semantic_index.indexing.fakes import FakeEmbeddingService
    from app.semantic_index.indexing.settings import WorkerSettings
    from app.semantic_index.model_runtime.manager import EmbeddingModelManager
    from app.semantic_index.model_runtime.schemas import ModelValidationResult
    from app.semantic_index.model_runtime.validator import ModelArtifactValidator
    from app.semantic_index.vector_store.contracts import SemanticVectorStore
    from app.users.model import User

    isolated = create_engine(engine.url, pool_size=1, max_overflow=0, pool_timeout=1)
    sessions = sessionmaker(bind=isolated, autoflush=False, expire_on_commit=False)
    manager = MagicMock(spec=EmbeddingModelManager)
    # Model artifacts and API-local allocation are separate parts of the current status contract.
    manager.validator = MagicMock(spec=ModelArtifactValidator)
    manager.validator.inspect.return_value = ModelValidationResult(valid=True)
    manager.is_loaded.return_value = True
    manager.is_ready.return_value = True
    manager.get_model_info.return_value.last_error_message = None
    manager.load = AsyncMock()
    embedding = MagicMock(spec=EmbeddingService)
    info = asyncio.run(FakeEmbeddingService(8, active_model.model_revision).get_info())
    embedding.get_info = AsyncMock(
        return_value=info.model_copy(update={"model_id": active_model.model_id})
    )
    vectors = MagicMock(spec=SemanticVectorStore)
    vectors.is_ready = AsyncMock(return_value=True)
    controller = SemanticServiceController(
        sessions, manager, embedding, vectors, WorkerSettings(indexing_enabled=True)
    )
    worker_id = f"test-api:{uuid4().hex}"
    previous = app.dependency_overrides.copy()
    monkeypatch.setattr(router, "SessionLocal", sessions)
    app.dependency_overrides[router.get_controller] = lambda: controller
    with sessions() as db:
        actor = User(
            username=f"semantic-admin-{uuid4().hex}",
            password="unused",
            email="admin@example.test",
            role="admin",
        )
        db.add(actor)
        db.commit()
        actor_id, version = actor.id, actor.session_version
    try:
        presence.publish(sessions, worker_id, "running")
        client = TestClient(app, headers={"X-Marketplace-CSRF": "1"})
        client.cookies.set(
            SESSION_COOKIE, create_session_token(actor_id, session_version=version)
        )
        response = client.get("/admin/semantic-services")
        assert (
            response.status_code == 200
            and response.headers["cache-control"] == "no-store"
        )
        assert (
            response.json()["embedding"]["live"] and response.json()["indexing"]["live"]
        )
        assert response.json()["active_model"] == active_model.model_id
        assert (
            client.post("/admin/semantic-services/embedding/start").status_code == 202
        )
        assert client.post("/admin/semantic-services/indexing/start").status_code == 202
        manager.load.assert_not_awaited()
        pool = isolated.pool
        assert isinstance(pool, QueuePool) and pool.checkedout() == 0
        # Removing platform authority immediately blocks operational information and both starts.
        with sessions() as db, db.begin():
            db.execute(update(User).where(User.id == actor_id).values(role="guest"))
        assert client.get("/admin/semantic-services").status_code == 403
        assert (
            client.post("/admin/semantic-services/embedding/start").status_code == 403
        )
        assert client.post("/admin/semantic-services/indexing/start").status_code == 403
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        with sessions() as db, db.begin():
            db.execute(
                delete(SemanticWorkerHeartbeat).where(
                    SemanticWorkerHeartbeat.worker_id == worker_id
                )
            )
            db.execute(delete(User).where(User.id == actor_id))
        isolated.dispose()
