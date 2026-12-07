"""Admin status and startup must reflect real readiness and protect operational controls."""

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.semantic_index.administration import router, runtime
from app.semantic_index.administration.schemas import SemanticIndexStatistics
from app.semantic_index.administration.statistics import DatabaseStatus
from app.semantic_index.embedding.contracts import EmbeddingService
from app.semantic_index.indexing.fakes import FakeEmbeddingService
from app.semantic_index.indexing.settings import WorkerSettings
from app.semantic_index.model_runtime.exceptions import ModelError, ModelErrorCode
from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.model_runtime.schemas import ModelValidationResult
from app.semantic_index.vector_store.contracts import SemanticVectorStore
from app.users.model import User


@pytest.fixture
def control(monkeypatch):
    # Keep status tests independent of model weights, Qdrant and live worker processes.
    database = DatabaseStatus(
        "test/fake",
        "revision-1",
        8,
        0,
        False,
        None,
        SemanticIndexStatistics(
            data_products=12,
            use_cases=8,
            business_terms=40,
            data_issues=6,
            pending_jobs=0,
            processing_jobs=0,
            failed_jobs=0,
        ),
    )
    monkeypatch.setattr(runtime, "read_status", lambda _db: database)
    sessions = MagicMock()
    manager = MagicMock(spec=EmbeddingModelManager)
    manager.validator = MagicMock()
    manager.validator.inspect.return_value = ModelValidationResult(valid=True)
    manager.is_ready.return_value = False
    manager.is_loaded.return_value = False
    manager.get_model_info.return_value.last_error_message = None
    manager.load = AsyncMock()
    embedding = MagicMock(spec=EmbeddingService)
    embedding.get_info = AsyncMock(
        return_value=asyncio.run(FakeEmbeddingService(8, "revision-1").get_info())
    )
    vectors = MagicMock(spec=SemanticVectorStore)
    vectors.is_ready = AsyncMock(return_value=True)
    controller = runtime.SemanticServiceController(
        sessions, manager, embedding, vectors, WorkerSettings(indexing_enabled=True)
    )
    return controller, database, manager, vectors


def test_stopped_loaded_and_stale_workers_have_deliberate_status(control, monkeypatch):
    # A local artifact makes Qwen green without loading; only a fresh heartbeat makes the worker green.
    controller, database, manager, _vectors = control
    actor = User(id=7, role="admin")
    initial = asyncio.run(controller.status(actor))
    assert initial.embedding.live and initial.embedding.can_start
    assert initial.embedding.state == "configured"
    assert not initial.embedding_loaded_in_api
    assert not initial.indexing.live and initial.indexing.can_start
    assert initial.statistics.data_products == 12
    assert initial.statistics.data_issues == 6
    manager.is_ready.return_value = True
    manager.is_loaded.return_value = True
    monkeypatch.setattr(
        runtime, "read_status", lambda _db: replace(database, workers=1)
    )
    current = asyncio.run(controller.status(actor))
    assert current.embedding.live and current.indexing.live
    assert not current.embedding.can_start and not current.indexing.can_start
    monkeypatch.setattr(runtime, "read_status", lambda _db: database)
    assert not asyncio.run(controller.status(actor)).indexing.live


def test_unavailable_vector_store_and_registry_mismatch_are_not_green(
    control, monkeypatch
):
    # Dependency errors are safe diagnostics rather than raw URLs, credentials or exceptions.
    controller, database, manager, vectors = control
    actor = User(id=7, role="admin")
    manager.is_ready.return_value = True
    vectors.is_ready.side_effect = RuntimeError("private provider detail")
    status = asyncio.run(controller.status(actor))
    assert not status.indexing.can_start and not status.vector_store_ready
    assert "private provider detail" not in status.model_dump_json()
    vectors.is_ready.side_effect = None
    monkeypatch.setattr(
        runtime, "read_status", lambda _db: replace(database, revision="other-revision")
    )
    status = asyncio.run(controller.status(actor))
    assert status.embedding.live and not status.embedding.can_start
    assert not status.indexing.can_start


def test_start_embedding_is_single_flight_and_reports_failure(control):
    # Legacy explicit API loads remain single-flight without changing model configuration status.
    controller, _database, manager, _vectors = control
    actor = User(id=7, role="admin")

    async def exercise():
        # Hold one model load open while a second start reaches the controller.
        release = asyncio.Event()

        async def load():
            await release.wait()
            raise ModelError(ModelErrorCode.RUNTIME)

        manager.load.side_effect = load
        await controller.start_embedding(actor)
        await controller.start_embedding(actor)
        loading = await controller.status(actor)
        assert loading.embedding.state == "configured" and loading.embedding.live
        assert not loading.embedding.can_start
        release.set()
        await controller.close()
        manager.load.assert_awaited_once()
        failed = await controller.status(actor)
        assert failed.embedding.state == "configured" and failed.embedding.live
        assert not failed.embedding_loaded_in_api
        assert "failed" in failed.embedding.detail

    asyncio.run(exercise())


def test_start_indexing_uses_fixed_worker_and_reaps_it(control, monkeypatch):
    # Browser input never controls executable paths, arguments or environment overrides.
    controller, _database, _manager, _vectors = control
    monkeypatch.setattr(
        runtime.presence, "reserve_start", lambda _sessions: "settings:test-worker"
    )
    publish = MagicMock()
    monkeypatch.setattr(runtime.presence, "publish", publish)
    process = MagicMock()
    process.returncode = None
    spawn = AsyncMock(return_value=process)
    monkeypatch.setattr(runtime.asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        # The controller owns shutdown only for the subprocess it launched.
        stopped = asyncio.Event()

        async def wait():
            await stopped.wait()
            process.returncode = 0
            return 0

        process.wait = wait
        process.terminate.side_effect = stopped.set
        await controller.start_indexing(User(id=7, role="admin"))
        assert spawn.call_args.args == (
            runtime.sys.executable,
            "-m",
            "app.semantic_index.indexing.worker",
        )
        assert (
            spawn.call_args.kwargs["env"]["SEMANTIC_WORKER_ID"]
            == "settings:test-worker"
        )
        await controller.close()
        process.terminate.assert_called_once()
        assert not controller.processes
        assert publish.call_args.args[-1] == "stopped"

    asyncio.run(exercise())


def test_disabled_indexing_cannot_start(control):
    # A browser administrator cannot bypass deployment configuration or provision missing dependencies.
    controller, _database, _manager, _vectors = control
    controller.settings = WorkerSettings()
    status = asyncio.run(controller.status(User(id=7, role="admin")))
    assert status.indexing.state == "not_configured"
    assert not status.indexing.live and not status.indexing.can_start
    assert "SEMANTIC_INDEXING_ENABLED=true" in status.indexing.detail
    with pytest.raises(HTTPException) as denied:
        asyncio.run(controller.start_indexing(User(id=7, role="admin")))
    assert denied.value.status_code == 409


def test_missing_vector_configuration_differs_from_an_indexing_failure(control):
    # Optional configuration and an enabled service's operational failure have different states.
    controller, _database, _manager, vectors = control
    actor = User(id=7, role="admin")
    controller.vectors = None
    absent = asyncio.run(controller.status(actor))
    assert absent.indexing.state == "not_configured"
    assert (
        not absent.indexing.can_start and "Configure Qdrant" in absent.indexing.detail
    )
    controller.vectors = vectors
    controller.background = MagicMock(error="Automatic indexing failed.")
    failed = asyncio.run(controller.status(actor))
    assert failed.indexing.state == "failed"
    assert failed.indexing.can_start


def test_start_indexing_wakes_automatic_service_without_spawning(control, monkeypatch):
    # Settings retains its explicit retry action without creating a second indexing process.
    controller, _database, _manager, _vectors = control
    service = MagicMock(error=None)
    controller.background = service
    spawn = AsyncMock(side_effect=AssertionError("Unexpected subprocess"))
    monkeypatch.setattr(runtime.asyncio, "create_subprocess_exec", spawn)
    asyncio.run(controller.start_indexing(User(id=7, role="admin")))
    service.request_run.assert_called_once()
    spawn.assert_not_awaited()


def test_guest_and_missing_session_cannot_read_or_start(monkeypatch):
    # Admin authorization runs before a service controller or subprocess can be accessed.
    client = TestClient(app)
    paths = (
        "/admin/semantic-services/embedding/start",
        "/admin/semantic-services/indexing/start",
    )
    assert client.get("/admin/semantic-services").status_code == 401
    for path in paths:
        assert client.post(path).status_code == 401
    monkeypatch.setattr(
        router, "get_current_user", lambda _db, _token: User(id=9, role="guest")
    )
    assert client.get("/admin/semantic-services").status_code == 403
    for path in paths:
        assert client.post(path).status_code == 403


def test_admin_status_contract_and_accepted_start(control):
    # Accepted commands return a fresh documented status without claiming startup completed.
    controller, _database, manager, _vectors = control
    previous = app.dependency_overrides.copy()
    app.dependency_overrides[router.admin_actor] = lambda: User(id=7, role="admin")
    app.dependency_overrides[router.get_controller] = lambda: controller
    try:
        client = TestClient(app)
        response = client.get("/admin/semantic-services")
        assert (
            response.status_code == 200
            and response.headers["cache-control"] == "no-store"
        )
        assert response.json()["statistics"]["data_issues"] == 6
        manager.load.side_effect = ModelError(ModelErrorCode.RUNTIME)
        response = client.post("/admin/semantic-services/embedding/start")
        assert response.status_code == 202
        assert "model_path" not in response.text
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_live_worker_is_green_even_when_api_model_is_unloaded_and_qdrant_is_down(
    control, monkeypatch
):
    # Process liveness remains distinct from dependent service readiness and API startup flags.
    controller, database, manager, vectors = control
    controller.settings = WorkerSettings(indexing_enabled=False)
    vectors.is_ready.return_value = False
    monkeypatch.setattr(
        runtime, "read_status", lambda _db: replace(database, workers=1)
    )
    status = asyncio.run(controller.status(User(id=7, role="admin")))
    assert status.indexing.live and status.indexing.state == "running"
    assert not status.indexing.can_start and not status.vector_store_ready
    assert status.embedding.live and not status.embedding_loaded_in_api
    manager.load.assert_not_awaited()


def test_missing_configuration_is_red_without_inspecting_or_loading_files(control):
    # A default model name is not sufficient when its immutable revision is unconfigured.
    controller, _database, manager, _vectors = control
    info = asyncio.run(controller.embedding.get_info())
    controller.embedding.get_info.return_value = info.model_copy(
        update={"model_revision": None}
    )
    status = asyncio.run(controller.status(User(id=7, role="admin")))
    assert not status.embedding.live and status.embedding.state == "not_configured"
    assert not status.embedding.can_start
    assert status.indexing.state == "not_configured"
    manager.validator.inspect.assert_not_called()
    manager.load.assert_not_awaited()


def test_removed_or_incomplete_download_turns_embedding_red_on_refresh(control):
    # Recheck disk availability rather than leaving a stale configured flag green forever.
    controller, _database, manager, _vectors = control
    actor = User(id=7, role="admin")
    assert asyncio.run(controller.status(actor)).embedding.live
    manager.validator.inspect.return_value = ModelValidationResult(
        valid=False, error_code=ModelErrorCode.MISSING
    )
    status = asyncio.run(controller.status(actor))
    assert not status.embedding.live and status.embedding.state == "unavailable"
    assert not status.embedding.can_start
    manager.validator.inspect.assert_called_with(validate_runtime=False)


def test_api_allocation_is_informational_when_inference_readiness_is_false(control):
    # Allocated model weights and an available on-disk model are distinct from inference readiness.
    controller, _database, manager, _vectors = control
    manager.is_loaded.return_value = True
    status = asyncio.run(controller.status(User(id=7, role="admin")))
    assert status.embedding_loaded_in_api
    assert status.embedding.live and status.embedding.state == "configured"
    assert not status.embedding.can_start
