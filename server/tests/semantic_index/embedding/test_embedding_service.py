import asyncio
import math
import os
import subprocess
import sys
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from threading import Event, Lock
from unittest.mock import MagicMock

import pytest
from anyio import move_on_after
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.semantic_index.embedding.contracts import EmbeddingSession
from app.semantic_index.embedding.errors import (
    EmbeddingErrorCode,
    EmbeddingServiceError,
)
from app.semantic_index.embedding.factory import (
    EmbeddingServiceDependency,
    create_embedding_service,
)
from app.semantic_index.embedding.schemas import (
    BackendCapabilities,
    BackendEmbedding,
    EmbeddingRequestOptions,
    ResolvedEmbeddingOptions,
)
from app.semantic_index.embedding.service import LocalEmbeddingService
from app.semantic_index.embedding.settings import (
    EmbeddingServiceSettings,
    embedding_service_settings,
)
from app.semantic_index.embedding.vectors import normalize_vector, validate_vector


class FakeBackend:
    """Reusable contract fixture: deterministic vectors and visible batch boundaries."""

    def __init__(self) -> None:
        self.capabilities = BackendCapabilities(
            backend_id="qwen3_local",
            model_id="test/model",
            model_revision="a" * 40,
            dimensions=3,
            max_input_tokens=32,
            ready=True,
            preprocessing_recipe="fake-v1",
        )
        self.calls: list[tuple[str, tuple[str, ...]]] = []
        self.active = 0
        self.peak = 0
        self.delay = 0.0
        self.error: Exception | None = None
        self.output: tuple[BackendEmbedding, ...] | None = None
        self.entered = Event()
        self.lock = Lock()

    def get_capabilities(self) -> BackendCapabilities:
        return self.capabilities

    @contextmanager
    def session(self) -> Iterator[EmbeddingSession]:
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            self.entered.set()
            time.sleep(self.delay)
            if self.error:
                raise self.error
            yield self
        finally:
            with self.lock:
                self.active -= 1

    def _encode(
        self, operation: str, texts: Sequence[str]
    ) -> tuple[BackendEmbedding, ...]:
        self.calls.append((operation, tuple(texts)))
        if self.output is not None:
            return self.output
        return tuple(
            BackendEmbedding(
                vector=normalize_vector((float(len(text)), 1.0, 2.0)),
                token_count=1,
                truncated=False,
            )
            for text in texts
        )

    def encode_documents(
        self,
        texts: Sequence[str],
        options: ResolvedEmbeddingOptions,
    ) -> tuple[BackendEmbedding, ...]:
        return self._encode("documents", texts)

    def encode_query(
        self,
        text: str,
        options: ResolvedEmbeddingOptions,
    ) -> BackendEmbedding:
        return self._encode("query", (text,))[0]


def service_settings(**values: object) -> EmbeddingServiceSettings:
    return EmbeddingServiceSettings.model_validate(
        {
            "batch_size": 2,
            "max_batch_size": 4,
            "max_input_tokens": 16,
            "max_input_characters": 64,
            **values,
        }
    )


@pytest.fixture
def backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def service(backend: FakeBackend) -> LocalEmbeddingService:
    return LocalEmbeddingService(backend, service_settings())


def test_backend_contract_and_batch_order(
    service: LocalEmbeddingService, backend: FakeBackend
) -> None:
    texts = ("a", "bbb", "a", "dddd")
    result = asyncio.run(service.embed_documents(texts))
    assert result.count == 4
    assert [call[1] for call in backend.calls] == [texts[:2], texts[2:]]
    assert result.embeddings[0].vector == result.embeddings[2].vector
    assert result.embeddings[0].vector != result.embeddings[1].vector
    for item in result.embeddings:
        assert len(item.vector) == item.dimensions == 3
        validate_vector(item.vector, 3)
        assert item.normalized and item.model_id == result.model_id == "test/model"
        assert item.model_revision == result.model_revision == "a" * 40
        assert item.preprocessing_version == result.preprocessing_version
    query = asyncio.run(service.embed_query("a"))
    assert query.backend_id == result.backend_id
    assert backend.calls[-1] == ("query", ("a",))
    with pytest.raises(ValidationError):
        query.token_count = 12


@pytest.mark.parametrize(
    "texts,code",
    [
        ([], EmbeddingErrorCode.INPUT),
        (["a"] * 5, EmbeddingErrorCode.BATCH_TOO_LARGE),
        ([""], EmbeddingErrorCode.INPUT),
        ([" \t\n"], EmbeddingErrorCode.INPUT),
        ([None], EmbeddingErrorCode.INPUT),
        ([1], EmbeddingErrorCode.INPUT),
        (None, EmbeddingErrorCode.INPUT),
        ("text", EmbeddingErrorCode.INPUT),
        (["a" * 65], EmbeddingErrorCode.TEXT_TOO_LONG),
    ],
)
def test_document_validation(
    service: LocalEmbeddingService,
    backend: FakeBackend,
    texts: object,
    code: EmbeddingErrorCode,
) -> None:
    with pytest.raises(EmbeddingServiceError) as error:
        asyncio.run(service.embed_documents(texts))  # type: ignore[arg-type]
    assert error.value.code == code and not backend.calls


@pytest.mark.parametrize("text", ["", "  ", None, 12, "a" * 65])
def test_query_validation(service: LocalEmbeddingService, text: object) -> None:
    with pytest.raises(EmbeddingServiceError):
        asyncio.run(service.embed_query(text))  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "options,code",
    [
        (EmbeddingRequestOptions(dimensions=4), EmbeddingErrorCode.DIMENSION),
        (EmbeddingRequestOptions(dimensions=2), EmbeddingErrorCode.DIMENSION),
        (EmbeddingRequestOptions(dimensions=0), EmbeddingErrorCode.DIMENSION),
        (EmbeddingRequestOptions(max_tokens=17), EmbeddingErrorCode.OPTIONS),
        (EmbeddingRequestOptions(max_tokens=0), EmbeddingErrorCode.OPTIONS),
        (EmbeddingRequestOptions(normalize=False), EmbeddingErrorCode.OPTIONS),
    ],
)
def test_option_validation(
    service: LocalEmbeddingService,
    backend: FakeBackend,
    options: EmbeddingRequestOptions,
    code: EmbeddingErrorCode,
) -> None:
    with pytest.raises(EmbeddingServiceError) as error:
        asyncio.run(service.embed_query("secret query", options=options))
    assert error.value.code == code
    assert "secret" not in str(error.value) and not backend.calls


def test_preprocessing_and_recipe_versions(
    service: LocalEmbeddingService, backend: FakeBackend
) -> None:
    result = asyncio.run(
        service.embed_query("  Klant\r\nVERLOOP\réén \ud800 Insurance\n\t")
    )
    assert backend.calls[-1] == (
        "query",
        ("  Klant\nVERLOOP\néén \ufffd Insurance\n\t",),
    )
    changed = asyncio.run(
        service.embed_query("same", options=EmbeddingRequestOptions(max_tokens=8))
    )
    assert result.preprocessing_version != changed.preprocessing_version
    other = LocalEmbeddingService(
        backend, service_settings(query_instruction="Another task.")
    )
    assert (
        asyncio.run(other.get_info()).preprocessing_version
        != result.preprocessing_version
    )


@pytest.mark.parametrize(
    "vector",
    [
        (0.0, 0.0, 0.0),
        (math.nan, 1.0, 0.0),
        (math.inf, 1.0, 0.0),
        (-math.inf, 1.0, 0.0),
        (1.0, 1.0, 0.0),
    ],
)
def test_invalid_unit_vectors(
    service: LocalEmbeddingService, backend: FakeBackend, vector: tuple[float, ...]
) -> None:
    backend.output = (BackendEmbedding(vector=vector, token_count=1, truncated=False),)
    with pytest.raises(EmbeddingServiceError) as error:
        asyncio.run(service.embed_query("input"))
    assert error.value.code == EmbeddingErrorCode.NORMALIZATION
    assert error.value.input_index == 0


@pytest.mark.parametrize(
    "output,code",
    [
        ((), EmbeddingErrorCode.OUTPUT),
        (
            (BackendEmbedding(vector=(1.0, 0.0), token_count=1, truncated=False),),
            EmbeddingErrorCode.DIMENSION,
        ),
        (
            (
                BackendEmbedding(
                    vector=(1.0, 0.0, 0.0), token_count=17, truncated=False
                ),
            ),
            EmbeddingErrorCode.OUTPUT,
        ),
    ],
)
def test_invalid_backend_outputs(
    service: LocalEmbeddingService,
    backend: FakeBackend,
    output: tuple[BackendEmbedding, ...],
    code: EmbeddingErrorCode,
) -> None:
    backend.output = output
    with pytest.raises(EmbeddingServiceError) as error:
        asyncio.run(service.embed_documents(("input",)))
    assert error.value.code == code


def test_metadata_mismatch_and_lightweight_readiness(
    service: LocalEmbeddingService, backend: FakeBackend
) -> None:
    assert asyncio.run(service.is_ready())
    info = asyncio.run(service.get_info())
    assert "path" not in info.model_dump_json() and not backend.calls
    for changes in (
        {"model_revision": "b" * 40},
        {"backend_id": "wrong"},
        {"dimensions": 8},
        {"ready": False},
    ):
        original = backend.capabilities
        backend.capabilities = original.model_copy(update=changes)
        assert not asyncio.run(service.is_ready())
        with pytest.raises(EmbeddingServiceError):
            asyncio.run(service.embed_query("input"))
        backend.capabilities = original


def test_global_failed_index_and_no_partial_result(
    service: LocalEmbeddingService, backend: FakeBackend
) -> None:
    encode = backend.encode_documents

    def fail_second(
        texts: Sequence[str], options: ResolvedEmbeddingOptions
    ) -> tuple[BackendEmbedding, ...]:
        if len(backend.calls) == 1:
            raise EmbeddingServiceError(EmbeddingErrorCode.TEXT_TOO_LONG, input_index=1)
        return encode(texts, options)

    backend.encode_documents = fail_second
    with pytest.raises(EmbeddingServiceError) as error:
        asyncio.run(service.embed_documents(("a", "b", "c", "d")))
    assert error.value.input_index == 3


def test_capacity_responsiveness_and_failure_release(backend: FakeBackend) -> None:
    service = LocalEmbeddingService(
        backend, service_settings(max_concurrent_requests=1)
    )
    backend.delay = 0.04

    async def run() -> None:
        task = asyncio.create_task(service.embed_query("first"))
        while not backend.entered.is_set():
            await asyncio.sleep(0.001)
        assert not task.done()
        await asyncio.gather(task, *(service.embed_query("next") for _ in range(3)))
        backend.error = RuntimeError("private-source-text")
        with pytest.raises(EmbeddingServiceError) as error:
            await service.embed_query("input")
        assert error.value.__cause__ is backend.error
        assert "private" not in str(error.value)
        backend.error = None
        await service.embed_query("after failure")

    asyncio.run(run())
    assert backend.peak == 1 and backend.active == 0


def test_capacity_timeout_is_typed(backend: FakeBackend) -> None:
    service = LocalEmbeddingService(
        backend,
        service_settings(
            max_concurrent_requests=1,
            queue_timeout_seconds=0.02,
        ),
    )
    backend.delay = 0.08

    async def run() -> None:
        first = asyncio.create_task(service.embed_query("first"))
        while not backend.entered.is_set():
            await asyncio.sleep(0.001)
        with pytest.raises(EmbeddingServiceError) as error:
            await service.embed_query("second")
        assert error.value.code == EmbeddingErrorCode.CAPACITY
        await first

    asyncio.run(run())


def test_cancelled_request_does_not_release_running_inference(
    backend: FakeBackend,
) -> None:
    service = LocalEmbeddingService(
        backend, service_settings(max_concurrent_requests=1)
    )
    backend.delay = 0.1

    async def run() -> None:
        first = asyncio.create_task(service.embed_query("first"))
        while not backend.entered.is_set():
            await asyncio.sleep(0.001)
        first.cancel()
        second = asyncio.create_task(service.embed_query("second"))
        with pytest.raises(asyncio.CancelledError):
            await first
        await second

    asyncio.run(run())
    assert backend.peak == 1 and backend.active == 0


def test_anyio_cancellation_drains_worker(backend: FakeBackend) -> None:
    service = LocalEmbeddingService(
        backend, service_settings(max_concurrent_requests=1)
    )
    backend.delay = 0.06

    async def run() -> None:
        with move_on_after(0.02):
            await service.embed_query("cancelled")
        assert backend.active == 0
        await service.embed_query("next")

    asyncio.run(run())
    assert backend.peak == 1


def test_safe_logs(
    service: LocalEmbeddingService, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("INFO"):
        asyncio.run(service.embed_query("SECRET metadata"))
    assert "event=embedding_completed" in caplog.text and "SECRET" not in caplog.text


@pytest.mark.parametrize(
    "values",
    [
        {"batch_size": 0},
        {"batch_size": 5, "max_batch_size": 4},
        {"max_batch_size": 33},
        {"max_input_tokens": 0},
        {"max_input_characters": 0},
        {"max_concurrent_requests": 0},
        {"normalize": False},
        {"backend": "external"},
        {"preprocessing_version": ""},
        {"query_instruction_version": ""},
        {"query_instruction": " "},
        {"query_instruction": "line\nline"},
    ],
)
def test_configuration_validation(values: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        EmbeddingServiceSettings.model_validate(values)


def test_factory_and_environment(
    backend: FakeBackend, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = create_embedding_service(service_settings(), MagicMock(), backend=backend)
    assert asyncio.run(service.is_ready())
    monkeypatch.setenv("EMBEDDING_SERVICE_BACKEND", "unsupported")
    with pytest.raises(EmbeddingServiceError) as error:
        embedding_service_settings()
    assert error.value.code == EmbeddingErrorCode.CONFIGURATION
    with pytest.raises(EmbeddingServiceError):
        LocalEmbeddingService(backend, EmbeddingServiceSettings())


def test_application_dependency_returns_composed_service(
    service: LocalEmbeddingService,
) -> None:
    app = FastAPI()
    app.state.embedding_service = service

    @app.get("/internal-test-info")
    async def info(dependency: EmbeddingServiceDependency) -> dict[str, object]:
        assert dependency is service
        return (await dependency.get_info()).model_dump(mode="json")

    with TestClient(app) as api:
        response = api.get("/internal-test-info")
    assert response.status_code == 200
    assert response.json()["model_id"] == "test/model"
    assert "model_path" not in response.json()


def test_normalization_is_stable() -> None:
    for vector in ((3.0, 4.0), (1e-200, 1e-200), (1e200, 1e200)):
        unit = normalize_vector(vector)
        assert math.hypot(*unit) == pytest.approx(1)
        assert normalize_vector(unit) == pytest.approx(unit)
        validate_vector(unit, 2)
    for vector in ((0.0,), (math.nan,), (math.inf,), (-math.inf,)):
        with pytest.raises(EmbeddingServiceError):
            normalize_vector(vector)


def test_service_import_is_inert() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; import app.semantic_index.embedding.factory; "
            "assert 'torch' not in sys.modules; assert 'transformers' not in sys.modules",
        ],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(
    os.environ.get("EMBEDDING_SERVICE_REAL_TEST") != "1",
    reason="explicit real-model opt-in",
)
def test_real_local_embedding_service() -> None:
    from app.semantic_index.model_runtime.manager import EmbeddingModelManager
    from app.semantic_index.model_runtime.settings import embedding_model_settings

    config = embedding_model_settings().model_copy(
        update={"download_enabled": False, "local_files_only": True}
    )
    manager = EmbeddingModelManager(config)
    service = create_embedding_service(EmbeddingServiceSettings(), manager)
    assert manager.inspect_sync().valid

    async def run() -> None:
        texts = (
            "Customer insurance policy renewal history.",
            "Klantverloop en klantbehoud bij verzekeringen.",
        )
        batch = await service.embed_documents(texts)
        repeated = await service.embed_documents(texts)
        single = await service.embed_documents((texts[1],))
        query = await service.embed_query(
            "Find data for predicting insurance customer churn"
        )
        assert batch.count == 2 and batch.model_revision == config.revision
        for first, second in zip(batch.embeddings, repeated.embeddings, strict=True):
            assert first.dimensions == 1024
            validate_vector(first.vector, 1024)
            assert second.vector == pytest.approx(first.vector, abs=1e-5, rel=1e-5)
        assert batch.embeddings[0].vector != batch.embeddings[1].vector
        assert batch.embeddings[1].vector == pytest.approx(
            single.embeddings[0].vector, abs=1e-5, rel=1e-5
        )
        validate_vector(query.vector, 1024)
        assert await service.is_ready()

    try:
        asyncio.run(run())
    finally:
        manager.unload_sync()
