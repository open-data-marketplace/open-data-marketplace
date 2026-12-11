"""Automatic indexing shares API resources without spawning an indexing process."""

import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.semantic_index.indexing import background
from app.semantic_index.indexing.fakes import FakeEmbeddingService
from app.semantic_index.indexing.settings import WorkerSettings
from app.semantic_index.indexing.worker import SemanticIndexWorker
from app.semantic_index.vector_store.settings import QdrantSettings


@pytest.fixture
def service(monkeypatch):
    # Replace only infrastructure boundaries; keep the actual semantic worker and lifecycle.
    embedding = FakeEmbeddingService()
    stores = MagicMock(close=AsyncMock())
    monkeypatch.setattr(
        background,
        "vector_store_settings",
        lambda: QdrantSettings(url="https://fixture:6333"),
    )
    monkeypatch.setattr(background, "ConfiguredVectorStores", lambda _: stores)
    monkeypatch.setattr(background, "health", AsyncMock())
    reserve = MagicMock(return_value="background:test")
    monkeypatch.setattr(background.presence, "reserve_start", reserve)

    @asynccontextmanager
    async def presence(*_args):
        yield

    monkeypatch.setattr(background.presence, "worker_presence", presence)
    monkeypatch.setattr(SemanticIndexWorker, "_recover", lambda _: 0)
    claim = MagicMock(return_value=[])
    monkeypatch.setattr(SemanticIndexWorker, "_claim", lambda _: claim())
    controller = background.BackgroundSemanticIndexing(
        MagicMock(),
        MagicMock(),
        embedding,
        WorkerSettings(indexing_enabled=True),
        manager=MagicMock(),
    )
    monkeypatch.setattr(controller, "_prepare", AsyncMock())
    return controller, stores, reserve, claim


def test_automatic_service_starts_once_shares_embedding_and_sleeps_hourly(
    service, monkeypatch
):
    # The existing two-second standalone poll must not become the API's indexing cadence.
    controller, stores, reserve, claim = service
    spawn = AsyncMock(side_effect=AssertionError("Unexpected subprocess"))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)

    async def exercise():
        controller.start()
        task = controller.task
        controller.start()
        assert controller.task is task
        try:
            async with asyncio.timeout(3):
                while not claim.called:
                    await asyncio.sleep(0.001)
            assert controller.worker is not None
            assert controller.worker.processor.embedding is controller.embedding
            await asyncio.sleep(0.05)
            assert claim.call_count == 1
            assert controller.settings.background_interval_seconds == 3600
        finally:
            async with asyncio.timeout(3):
                await controller.close()
        assert task is not None and task.done()
        reserve.assert_called_once()
        stores.close.assert_awaited_once()
        spawn.assert_not_awaited()

    asyncio.run(exercise())


@pytest.mark.parametrize("enabled,background_enabled", [(False, True), (True, False)])
def test_disabled_service_does_not_read_providers_or_claim_jobs(
    service, enabled, background_enabled
):
    # External supervision and globally disabled indexing both retain their existing opt-out.
    controller, stores, reserve, claim = service
    controller.settings = WorkerSettings(
        indexing_enabled=enabled, background_enabled=background_enabled
    )

    async def exercise():
        controller.start()
        assert controller.task is None
        await controller.close()

    asyncio.run(exercise())
    reserve.assert_not_called()
    claim.assert_not_called()
    stores.close.assert_not_awaited()


def test_default_service_does_not_launch_a_task(service, monkeypatch, caplog):
    # A basic installation must never attempt preparation or start a retry timer.
    controller, _stores, reserve, claim = service
    controller.settings = WorkerSettings()
    serve = AsyncMock()
    monkeypatch.setattr(controller, "_serve", serve)

    async def exercise():
        controller.start()
        await asyncio.sleep(0)
        assert controller.task is None
        await controller.close()

    asyncio.run(exercise())
    serve.assert_not_awaited()
    reserve.assert_not_called()
    claim.assert_not_called()
    assert "semantic_background_failed" not in caplog.text


@pytest.mark.parametrize("missing", ["vector_store", "embedding_revision"])
def test_opted_in_background_waits_for_missing_configuration(
    service, monkeypatch, caplog, missing
):
    # Static settings cannot recover on a timer. No queue or provider operation should run.
    controller, stores, reserve, claim = service
    if missing == "vector_store":
        monkeypatch.setattr(background, "vector_store_settings", lambda: None)
    else:
        info = asyncio.run(controller.embedding.get_info())
        monkeypatch.setattr(
            controller.embedding,
            "get_info",
            AsyncMock(return_value=info.model_copy(update={"model_revision": None})),
        )
    prepare = background.BackgroundSemanticIndexing._prepare
    monkeypatch.setattr(controller, "_prepare", lambda: prepare(controller))
    waits = []

    async def wait_for(awaitable, timeout):
        waits.append(timeout)
        awaitable.close()
        controller.stopped.set()

    monkeypatch.setattr(asyncio, "wait_for", wait_for)
    asyncio.run(controller._run())
    assert waits == [None] and controller.error is None
    reserve.assert_not_called()
    claim.assert_not_called()
    stores.close.assert_not_awaited()
    assert "semantic_background_failed" not in caplog.text


def test_existing_worker_prevents_duplicate_in_process_indexing(service):
    # Fresh external-worker presence suppresses automatic ownership by another API.
    controller, stores, reserve, claim = service
    reserve.return_value = None

    async def exercise():
        controller.start()
        try:
            async with asyncio.timeout(3):
                while not reserve.called:
                    await asyncio.sleep(0.001)
            await asyncio.sleep(0.02)
            assert controller.worker is None
            claim.assert_not_called()
        finally:
            await controller.close()
        stores.close.assert_awaited_once()

    asyncio.run(exercise())


def test_failed_dependencies_are_sanitized_and_manual_retry_wakes_same_service(
    service, monkeypatch, caplog
):
    # A missing model/vector service must not break HTTP startup or expose its private error.
    controller, stores, reserve, claim = service
    health = AsyncMock(side_effect=[RuntimeError("private-provider-details"), None])
    monkeypatch.setattr(background, "health", health)

    async def exercise():
        controller.start()
        task = controller.task
        try:
            async with asyncio.timeout(3):
                while controller.error is None:
                    await asyncio.sleep(0.001)
            assert not reserve.called and not claim.called
            assert "private-provider-details" not in controller.error
            controller.request_run()
            async with asyncio.timeout(3):
                while not claim.called:
                    await asyncio.sleep(0.001)
            assert controller.task is task and controller.error is None
        finally:
            await controller.close()
        assert health.await_count == 2
        assert stores.close.await_count == 2

    asyncio.run(exercise())
    assert "semantic_background_failed" in caplog.text
    assert "private-provider-details" not in caplog.text


def test_failed_startup_retries_automatically_after_configured_interval(
    service, monkeypatch
):
    # Startup dependencies recover promptly without an administrator pressing Start.
    controller, _stores, _reserve, _claim = service
    waits = []
    attempts = 0

    async def serve():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("unavailable")
        controller.stopped.set()

    async def wait_for(awaitable, timeout):
        waits.append(timeout)
        awaitable.close()
        return True

    monkeypatch.setattr(controller, "_serve", serve)
    monkeypatch.setattr(asyncio, "wait_for", wait_for)
    asyncio.run(controller._run())
    assert attempts == 2
    assert waits == [30]
