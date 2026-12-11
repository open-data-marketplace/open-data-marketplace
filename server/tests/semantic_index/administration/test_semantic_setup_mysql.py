"""Actual MySQL registration, audit, rollback and concurrency behind the setup API."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.audit.model import AuditRecord
from app.core.database.session import engine
from app.main import app
from app.semantic_index import repository
from app.semantic_index.administration import presence, router, setup
from app.semantic_index.administration.model import SemanticWorkerHeartbeat
from app.semantic_index.administration.runtime import SemanticServiceController
from app.semantic_index.administration.schemas import SemanticPrepareRequest
from app.semantic_index.indexing import background
from app.semantic_index.indexing.fakes import FakeEmbeddingService
from app.semantic_index.indexing.settings import WorkerSettings
from app.semantic_index.model import (
    SemanticDistanceMetric,
    SemanticIndexJob,
    SemanticModelRegistry,
)
from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.vector_store.contracts import SemanticVectorStore
from app.semantic_index.vector_store.errors import VectorErrorCode, VectorStoreError
from app.semantic_index.vector_store.settings import QdrantSettings
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def configured(monkeypatch):
    """Only SQL is real; Azure, Qdrant and worker processes are controlled test doubles."""
    connection = engine.connect()
    transaction = connection.begin()
    sessions = sessionmaker(
        bind=connection,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )
    suffix = uuid4().hex
    with sessions() as db, db.begin():
        db.execute(update(SemanticModelRegistry).values(is_active=False))
        db.execute(delete(SemanticWorkerHeartbeat))
        actor = User(
            username=f"setup-{suffix}",
            email="setup@example.test",
            password="not-a-login",
            role="admin",
        )
        db.add(actor)
        db.flush()
    embedding = FakeEmbeddingService()
    embedding.info = embedding.info.model_copy(
        update={
            "backend_id": "azure_openai",
            "model_id": f"deployment-{suffix}",
            "model_revision": "azure-v1",
        }
    )
    vectors = MagicMock(spec=SemanticVectorStore)
    available = [False]
    vectors.is_ready = AsyncMock(side_effect=lambda: available[0])

    async def ensure(_spec):
        available[0] = True

    vectors.ensure_collection = AsyncMock(side_effect=ensure)
    vectors.close = AsyncMock()
    monkeypatch.setattr(setup, "create_vector_store", lambda *_args: vectors)
    monkeypatch.setattr(
        setup,
        "vector_store_settings",
        lambda: QdrantSettings(url="https://qdrant.invalid"),
    )
    manager = MagicMock(spec=EmbeddingModelManager)
    manager.is_loaded.return_value = False
    manager.validator = MagicMock()
    controller = SemanticServiceController(
        sessions, manager, embedding, vectors, WorkerSettings(indexing_enabled=True)
    )
    monkeypatch.setattr(
        controller,
        "start_indexing",
        AsyncMock(
            side_effect=lambda _actor: presence.publish(
                sessions, "test-setup-worker", "running"
            )
        ),
    )
    service = setup.SemanticSetupService(controller)
    model = setup.configured_model(embedding.info)
    assert model is not None
    request = SemanticPrepareRequest(configuration_id=model.configuration_id)
    app.dependency_overrides[router.admin_actor] = lambda: actor
    app.dependency_overrides[router.get_controller] = lambda: controller
    try:
        yield service, controller, sessions, actor, request, vectors, available
    finally:
        app.dependency_overrides.pop(router.admin_actor, None)
        app.dependency_overrides.pop(router.get_controller, None)
        transaction.rollback()
        connection.close()


def test_setup_prepare_start_persist_and_reconstruct_state(configured):
    service, controller, sessions, actor, request, vectors, _available = configured
    client = TestClient(app)
    with sessions() as db:
        original_jobs = db.scalar(select(func.count()).select_from(SemanticIndexJob))
    initial = client.get("/admin/semantic-services/setup")
    assert initial.status_code == 200 and initial.json()["state"] == "MODEL_AVAILABLE"
    assert initial.headers["cache-control"] == "no-store"
    assert set(initial.json()["available_models"][0]) == {
        "configuration_id",
        "provider",
        "deployment_name",
        "model_revision",
        "embedding_dimensions",
    }
    first = client.post("/admin/semantic-services/prepare", json=request.model_dump())
    assert first.status_code == 200 and first.json()["state"] == "PREPARED"
    second = client.post("/admin/semantic-services/prepare", json=request.model_dump())
    assert second.json()["active_model_id"] == first.json()["active_model_id"]
    with sessions() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(SemanticModelRegistry)
                .where(
                    SemanticModelRegistry.model_id == controller.embedding.info.model_id
                )
            )
            == 1
        )
        assert (
            db.scalar(select(func.count()).select_from(SemanticIndexJob))
            == original_jobs
        )
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditRecord)
                .where(
                    AuditRecord.user_id == actor.id,
                    AuditRecord.object_type == "semantic_model_registry",
                )
            )
            # Embedding-model bookkeeping is derived search-index state, not governed data.
            == 0
        )
    result = client.post("/admin/semantic-services/start")
    assert result.status_code == 200 and result.json()["worker_ready"]
    assert client.get("/admin/semantic-services/setup").json()["state"] == "READY"
    assert client.post("/admin/semantic-services/start").json()["state"] == "READY"
    controller.start_indexing.assert_awaited_once()
    vectors.ensure_collection.assert_awaited()


@pytest.fixture
def automatic(configured, monkeypatch):
    # Keep real registration, leases and heartbeats while isolating inference and network I/O.
    _service, controller, sessions, _actor, _request, vectors, _available = configured
    monkeypatch.setattr(
        background, "vector_store_settings", setup.vector_store_settings
    )
    monkeypatch.setattr(background, "create_vector_store", setup.create_vector_store)
    monkeypatch.setattr(
        background,
        "ConfiguredVectorStores",
        lambda settings: MagicMock(
            prefix=settings.collection_prefix,
            backend_id="qdrant",
            get=MagicMock(return_value=vectors),
            close=AsyncMock(),
        ),
    )
    monkeypatch.setattr(background.SemanticIndexWorker, "_recover", lambda _: 0)
    monkeypatch.setattr(background.SemanticIndexWorker, "_claim", lambda _: [])
    worker = background.BackgroundSemanticIndexing(
        sessions,
        engine,
        controller.embedding,
        WorkerSettings(indexing_enabled=True),
        manager=controller.manager,
    )
    controller.background = worker
    return worker


def test_startup_prepares_and_runs_without_administrator_actions(
    configured, automatic, migration_catalogue
):
    service, controller, _sessions, actor, _request, vectors, _available = configured
    # Startup and heartbeat transactions need independent connections, not a savepoint fixture.
    isolated, _config = migration_catalogue
    sessions = sessionmaker(bind=isolated, expire_on_commit=False)
    controller.sessions = automatic.sessions = sessions
    automatic.engine = isolated
    with sessions() as db:
        original_jobs = db.scalar(select(func.count()).select_from(SemanticIndexJob))

    async def exercise():
        assert (await service.status(actor)).state == "MODEL_AVAILABLE"
        automatic.start()
        try:
            async with asyncio.timeout(5):
                while automatic.worker is None:
                    await asyncio.sleep(0.01)
            assert (await service.status(actor)).state == "READY"
            controller.start_indexing.assert_not_awaited()
        finally:
            await automatic.close()
        # A server restart reuses the same model and collection without a manual prepare.
        with sessions() as db:
            active = repository.get_active_model_configuration(db)
            assert active is not None
            identifier = active.id
        await automatic._prepare()
        with sessions() as db:
            active = repository.get_active_model_configuration(db)
            assert active is not None and active.id == identifier
            assert (
                db.scalar(select(func.count()).select_from(SemanticIndexJob))
                == original_jobs
            )
        assert vectors.ensure_collection.await_count == 2
        assert not controller.embedding.calls

    asyncio.run(exercise())


def test_automatic_prepare_recovers_from_vector_timeout(configured, automatic):
    _service, _controller, sessions, _actor, _request, vectors, _available = configured
    ensure = vectors.ensure_collection.side_effect

    async def exercise():
        vectors.ensure_collection.side_effect = VectorStoreError(
            VectorErrorCode.TIMEOUT
        )
        with pytest.raises(VectorStoreError):
            await automatic._prepare()
        with sessions() as db:
            assert repository.get_active_model_configuration(db) is None
        vectors.ensure_collection.side_effect = ensure
        await automatic._prepare()
        with sessions() as db:
            assert repository.get_active_model_configuration(db) is not None
        assert vectors.close.await_count == 2

    asyncio.run(exercise())


@pytest.mark.parametrize("mismatch", ["model_id", "embedding_dimensions", "provider"])
def test_automatic_prepare_never_switches_an_active_model(
    configured, automatic, mismatch
):
    _service, _controller, sessions, _actor, _request, vectors, _available = configured
    info = _controller.embedding.info
    with sessions() as db, db.begin():
        former = repository.create_model_configuration(
            db,
            model_id=info.model_id,
            model_revision=info.model_revision,
            model_path="azure_openai",
            embedding_dimensions=info.dimensions,
            distance_metric=SemanticDistanceMetric.COSINE,
            provider=info.backend_id,
        )
        setattr(former, mismatch, 16 if mismatch == "embedding_dimensions" else "other")
        db.flush()
        repository.activate_model_configuration(db, former.id)
        identifier = former.id
    with pytest.raises(background.IndexingError):
        asyncio.run(automatic._prepare())
    with sessions() as db:
        active = repository.get_active_model_configuration(db)
        assert active is not None and active.id == identifier
    vectors.ensure_collection.assert_not_awaited()


def test_automatic_prepare_requires_local_model_files(configured, automatic):
    _service, controller, sessions, _actor, _request, vectors, _available = configured
    controller.embedding.info = controller.embedding.info.model_copy(
        update={"backend_id": "qwen3_local"}
    )
    controller.manager.validator.inspect.return_value.valid = False
    with pytest.raises(background.IndexingError):
        asyncio.run(automatic._prepare())
    with sessions() as db:
        assert repository.get_active_model_configuration(db) is None
    vectors.ensure_collection.assert_not_awaited()
    controller.manager.load.assert_not_called()


@pytest.mark.parametrize(
    "code", [VectorErrorCode.INCOMPATIBLE, VectorErrorCode.CONNECTION]
)
def test_vector_failure_does_not_activate_a_model(configured, code):
    _service, _controller, sessions, _actor, request, vectors, _available = configured
    vectors.ensure_collection.side_effect = VectorStoreError(code)
    response = TestClient(app).post(
        "/admin/semantic-services/prepare", json=request.model_dump()
    )
    assert response.status_code == (
        409 if code == VectorErrorCode.INCOMPATIBLE else 503
    )
    with sessions() as db:
        assert repository.get_active_model_configuration(db) is None
    vectors.close.assert_awaited_once()


def test_explicit_switch_preserves_former_model_and_requires_stopped_workers(
    configured,
):
    service, _controller, sessions, actor, request, _vectors, _available = configured
    with sessions() as db, db.begin():
        former = repository.create_model_configuration(
            db,
            model_id="former-model",
            model_revision=uuid4().hex,
            model_path="azure_openai",
            embedding_dimensions=8,
            distance_metric=SemanticDistanceMetric.COSINE,
            provider="azure_openai",
        )
        repository.activate_model_configuration(db, former.id)
        former_id = former.id
    client = TestClient(app)
    assert client.get("/admin/semantic-services/setup").json()["requires_model_switch"]
    assert (
        client.post(
            "/admin/semantic-services/prepare", json=request.model_dump()
        ).status_code
        == 409
    )
    confirmed = request.model_copy(update={"confirm_model_switch": True})
    presence.publish(sessions, "external-worker", "running")
    assert (
        client.post(
            "/admin/semantic-services/prepare", json=confirmed.model_dump()
        ).status_code
        == 409
    )
    presence.publish(sessions, "external-worker", "stopped")
    result = asyncio.run(service.prepare(actor, confirmed))
    assert result.state == "PREPARED" and result.active_model_id != former_id
    with sessions() as db:
        former = db.get(SemanticModelRegistry, former_id)
        assert former is not None and not former.is_active


def test_registration_failure_rolls_back_active_selection(configured, monkeypatch):
    _service, _controller, sessions, _actor, request, _vectors, _available = configured
    original = setup.register_hosted_model

    def failed(db, info):
        original(db, info)
        raise OperationalError("test-only failure", {}, RuntimeError("test-only"))

    monkeypatch.setattr(setup, "register_hosted_model", failed)
    result = TestClient(app).post(
        "/admin/semantic-services/prepare", json=request.model_dump()
    )
    assert result.status_code == 503
    with sessions() as db:
        assert repository.get_active_model_configuration(db) is None
        assert (
            db.scalar(
                select(func.count())
                .select_from(SemanticModelRegistry)
                .where(
                    SemanticModelRegistry.model_id
                    == _controller.embedding.info.model_id
                )
            )
            == 0
        )


@pytest.mark.parametrize("startup", [False, True])
def test_concurrent_prepares_are_fenced_and_retry_is_idempotent(
    configured, automatic, startup
):
    service, controller, sessions, actor, request, vectors, _available = configured
    entered, release = Event(), Event()
    original = vectors.ensure_collection.side_effect

    async def wait(spec):
        entered.set()
        await asyncio.to_thread(release.wait, 5)
        await original(spec)

    vectors.ensure_collection.side_effect = wait
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(
            lambda: asyncio.run(
                automatic._prepare() if startup else service.prepare(actor, request)
            )
        )
        try:
            assert entered.wait(5)
            result = TestClient(app).post(
                "/admin/semantic-services/prepare", json=request.model_dump()
            )
            assert (
                result.status_code == 409 and "in progress" in result.json()["detail"]
            )
        finally:
            release.set()
        first.result()
    with sessions() as db:
        active = repository.get_active_model_configuration(db)
        assert active is not None
        identifier = active.id
    assert asyncio.run(service.prepare(actor, request)).active_model_id == identifier
    with sessions() as db:
        assert (
            db.scalar(
                select(func.count())
                .select_from(SemanticModelRegistry)
                .where(
                    SemanticModelRegistry.model_id == controller.embedding.info.model_id
                )
            )
            == 1
        )


def test_untrusted_or_changed_configuration_is_not_registered(configured):
    _service, _controller, _sessions, _actor, request, vectors, _available = configured
    client = TestClient(app)
    assert client.post("/admin/semantic-services/start").status_code == 409
    assert (
        client.post(
            "/admin/semantic-services/prepare",
            json={
                **request.model_dump(),
                "provider": "untrusted",
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/admin/semantic-services/prepare",
            json={
                "configuration_id": "not-configured",
            },
        ).status_code
        == 400
    )
    vectors.ensure_collection.assert_not_awaited()
