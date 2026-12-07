import asyncio
import math
from threading import Event
from unittest.mock import AsyncMock, MagicMock

import pytest
from pydantic import ValidationError

from app.semantic_index.indexing import cli
from app.semantic_index.indexing.fakes import FakeEmbeddingService, FakeVectorStores
from app.semantic_index.indexing.queue import retry_delay
from app.semantic_index.indexing.resources import offload
from app.semantic_index.indexing.settings import WorkerSettings, worker_settings
from app.semantic_index.indexing.worker import SemanticIndexWorker, install_signals
from app.semantic_index.representations.text import content_hash, normalize, plain


def test_canonical_text_unicode_and_hashes() -> None:
    first = normalize("  Klant   behoud \r\n\r\n Customer\t360  ", 100)
    second = normalize("Klant behoud\nCustomer 360", 100)
    assert first == second == "Klant behoud\nCustomer 360"

    def hash_text(value: str, *, version: str = "marketplace-representation-v1") -> str:
        return content_hash(
            "data_product",
            "core",
            value,
            maximum=100,
            related_limit=25,
            version=version,
        )

    assert hash_text(first) == hash_text(second)
    assert len(hash_text(first)) == 64
    assert hash_text(first) != hash_text(first + "!")
    assert hash_text(first) != hash_text(first, version="v2")
    assert content_hash(
        "data_product",
        "core",
        first,
        maximum=100,
        related_limit=25,
        metadata={"domain_id": 1},
    ) != content_hash(
        "data_product",
        "core",
        first,
        maximum=100,
        related_limit=25,
        metadata={"domain_id": 2},
    )
    assert normalize("Één  polis\n政策", 8) == "Één poli"
    assert (
        plain("<p>Klant &amp; Customer</p><script>secret</script><br>polis")
        == "Klant & Customer polis"
    )


@pytest.mark.parametrize(
    "settings",
    [
        {"worker_batch_size": 0},
        {"worker_batch_size": 101},
        {"worker_concurrency": 9},
        {"worker_poll_interval_seconds": 0},
        {"worker_poll_interval_seconds": float("nan")},
        {"background_interval_seconds": 0},
        {"background_interval_seconds": 86401},
        {"background_interval_seconds": float("nan")},
        {"worker_max_attempts": 0},
        {"worker_retry_max_seconds": 1},
        {"embedding_batch_size": 33},
        {"worker_id": " "},
        {"context_max_related_entities": 101},
    ],
)
def test_worker_settings_reject_unsafe_limits(settings: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        WorkerSettings.model_validate(settings)


def test_settings_and_process_scoped_identity(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", "false")
    monkeypatch.setenv("SEMANTIC_WORKER_ID", "")
    settings = worker_settings()
    assert (
        not settings.indexing_enabled
        and settings.worker_id == worker_settings().worker_id
    )
    assert ":" in settings.worker_id
    monkeypatch.setenv("SEMANTIC_WORKER_POLL_INTERVAL_SECONDS", "0")
    with pytest.raises(RuntimeError, match="semantic_configuration"):
        worker_settings()


def test_indexing_opt_in_is_independent_of_vector_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A configured vector store may serve retrieval without enabling index writes.
    monkeypatch.setattr(
        "app.semantic_index.indexing.settings.load_dotenv",
        lambda *_args, **_kwargs: None,
    )
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:6333")
    monkeypatch.delenv("SEMANTIC_INDEXING_ENABLED", raising=False)
    assert not worker_settings().indexing_enabled
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", "true")
    assert worker_settings().indexing_enabled


def test_retry_backoff_caps_and_equal_jitter() -> None:
    settings = WorkerSettings(
        worker_retry_base_seconds=5,
        worker_retry_max_seconds=20,
        worker_retry_jitter=False,
    )
    assert [retry_delay(i, settings) for i in range(1, 7)] == [5, 10, 20, 20, 20, 20]
    jitter = settings.model_copy(update={"worker_retry_jitter": True})
    assert retry_delay(3, jitter, lambda: 0) == 10
    assert retry_delay(3, jitter, lambda: 1) == 20
    assert retry_delay(100000, jitter, lambda: 0.5) == 15


def test_fake_embeddings_are_stable_ordered_and_normalized() -> None:
    async def scenario() -> None:
        service = FakeEmbeddingService()
        first = await service.embed_documents(
            ("Customer 360", "Polishouder", "Customer 360")
        )
        second = await FakeEmbeddingService().embed_documents(("Customer 360",))
        assert (
            first.embeddings[0].vector
            == first.embeddings[2].vector
            == second.embeddings[0].vector
        )
        assert first.embeddings[0].vector != first.embeddings[1].vector
        assert all(
            math.isclose(math.hypot(*item.vector), 1) for item in first.embeddings
        )
        assert not FakeVectorStores().stores

    asyncio.run(scenario())


def test_worker_bounded_concurrency_and_failure_isolation() -> None:
    async def scenario() -> None:
        settings = WorkerSettings(indexing_enabled=True, worker_concurrency=2)
        active = peak = 0
        calls: list[int] = []

        async def process(identifier: int) -> None:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep(0.01)
                calls.append(identifier)
                if identifier == 1:
                    raise RuntimeError("private exception")
            finally:
                active -= 1

        worker = SemanticIndexWorker(settings, MagicMock(), MagicMock(process=process))
        worker._claim = lambda: [1, 2, 3, 4]
        assert await worker.tick()
        assert sorted(calls) == [1, 2, 3, 4] and peak == 2
        worker.stop()
        assert not await worker.tick()

    asyncio.run(scenario())


@pytest.mark.parametrize("finish", [True, False])
def test_shutdown_grace_and_interrupted_work(finish: bool) -> None:
    async def scenario() -> None:
        settings = WorkerSettings(
            indexing_enabled=True, worker_shutdown_timeout_seconds=0.03
        )
        entered = asyncio.Event()
        completed: list[int] = []

        async def process(identifier: int) -> None:
            entered.set()
            await asyncio.sleep(0.01 if finish else 5)
            completed.append(identifier)

        worker = SemanticIndexWorker(settings, MagicMock(), MagicMock(process=process))
        worker._claim = lambda: [1, 2]
        task = asyncio.create_task(worker.tick())
        await entered.wait()
        worker.stop()
        await task
        assert completed == ([1] if finish else [])

    asyncio.run(scenario())


def test_worker_waits_on_empty_queue_and_restores_signal_handlers() -> None:
    async def scenario() -> None:
        settings = WorkerSettings(
            indexing_enabled=True, worker_poll_interval_seconds=0.1
        )
        worker = SemanticIndexWorker(settings, MagicMock(), MagicMock())
        worker._recover = lambda: 0
        worker._claim = MagicMock(return_value=[])
        restore = install_signals(worker)
        try:
            task = asyncio.create_task(worker.run())
            await asyncio.sleep(0.25)
            worker.stop()
            await task
            assert 2 <= worker._claim.call_count <= 3
        finally:
            restore()

    asyncio.run(scenario())


def test_hourly_worker_drains_due_batches_before_waiting():
    # Hourly cadence applies after draining work, rather than processing just one batch per hour.
    async def scenario():
        settings = WorkerSettings(indexing_enabled=True)
        worker = SemanticIndexWorker(settings, MagicMock(), MagicMock())
        worker._recover = lambda: 0
        worker.tick = AsyncMock(side_effect=[True, True, False])
        waits = []

        async def wait_for(awaitable, timeout):
            waits.append(timeout)
            awaitable.close()
            worker.stop()
            return True

        from unittest.mock import patch

        with patch("asyncio.wait_for", wait_for):
            await worker.run(idle_interval_seconds=3600)
        assert worker.tick.await_count == 3
        assert waits == [3600]

    asyncio.run(scenario())


def test_offload_drains_transaction_before_cancellation_returns() -> None:
    async def scenario() -> None:
        started, finish, drained = Event(), Event(), Event()

        def operation() -> None:
            started.set()
            finish.wait(2)
            drained.set()

        task = asyncio.create_task(offload(operation))
        await asyncio.to_thread(started.wait, 1)
        task.cancel()
        await asyncio.sleep(0.01)
        assert not task.done()
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert drained.is_set()

    asyncio.run(scenario())


def test_cli_rejects_unbounded_pagination() -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main(["reindex-all", "--page-size", "0"])
    assert caught.value.code == 2


def test_cli_rejects_nonpositive_entity_id() -> None:
    with pytest.raises(SystemExit) as caught:
        cli.main(["reindex-entity", "data_product", "0"])
    assert caught.value.code == 2


def test_cli_health_reports_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app.semantic_index.indexing.errors import IndexingCode, IndexingError

    monkeypatch.setattr(
        cli, "execute", AsyncMock(side_effect=IndexingError(IndexingCode.MODEL))
    )
    assert cli.main(["health"]) == 1
    assert '"ready": false' in capsys.readouterr().out
