from __future__ import annotations

import asyncio
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest

# Local model inference is optional; base installs retain all other type checks.
if TYPE_CHECKING:
    from torch import Tensor  # pyright: ignore[reportMissingImports]

from app.semantic_index.embedding.errors import (
    EmbeddingErrorCode,
    EmbeddingServiceError,
)
from app.semantic_index.embedding.factory import create_embedding_service
from app.semantic_index.embedding.qwen import (
    Qwen3LocalEmbeddingBackend,
    last_token_pool,
)
from app.semantic_index.embedding.schemas import EmbeddingRequestOptions
from app.semantic_index.embedding.settings import EmbeddingServiceSettings
from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.model_runtime.runtime import TransformersRuntime
from app.semantic_index.model_runtime.schemas import (
    ModelManifest,
    ModelValidationResult,
)
from app.semantic_index.model_runtime.settings import EmbeddingModelSettings

torch = pytest.importorskip("torch")
transformers = pytest.importorskip("transformers")


@pytest.mark.parametrize(
    "mask,indices",
    [
        ([[1, 1, 1], [1, 0, 0]], [2, 0]),
        ([[1, 1, 1], [0, 0, 1]], [2, 2]),
        ([[0, 1, 1], [1, 1, 0]], [2, 1]),
        ([[0, 1, 0], [1, 0, 0]], [1, 0]),
    ],
)
def test_pooling_both_padding_directions(
    mask: list[list[int]], indices: list[int]
) -> None:
    hidden = torch.arange(12).reshape(2, 3, 2).float()
    actual = last_token_pool(hidden, torch.tensor(mask))
    assert torch.equal(actual, hidden[torch.arange(2), indices])


@pytest.mark.parametrize(
    "mask",
    [
        [[0, 0, 0], [1, 1, 0]],
        [[1, 2, 0], [1, 1, 0]],
        [[1], [1]],
        [1, 1],
    ],
)
def test_pooling_invalid_masks(mask: list) -> None:
    with pytest.raises(EmbeddingServiceError) as error:
        last_token_pool(torch.ones(2, 3, 2), torch.tensor(mask))
    assert error.value.code == EmbeddingErrorCode.OUTPUT


@pytest.fixture
def qwen(tmp_path: Path) -> tuple[EmbeddingModelManager, MagicMock, MagicMock]:
    tokenizer = MagicMock(padding_side="left", pad_token_id=0)
    tokenizer.encode.side_effect = lambda text, **kwargs: list(
        range(1, len(text.split()) + 1)
    )

    def pad(sequences: list[dict[str, list[int]]], **kwargs: object) -> object:
        width = max(len(row["input_ids"]) for row in sequences)
        return transformers.BatchEncoding(
            {
                name: torch.tensor(
                    [[0] * (width - len(row[name])) + row[name] for row in sequences]
                )
                for name in ("input_ids", "attention_mask")
            }
        )

    tokenizer.pad.side_effect = pad
    model = MagicMock(device="cpu")
    model.config.hidden_size = 1024
    model.config.model_type = "qwen3"

    def forward(input_ids: Tensor, attention_mask: Tensor, **kwargs: object) -> object:
        assert not torch.is_grad_enabled()
        assert kwargs["use_cache"] is False
        hidden = torch.ones((*input_ids.shape, 1024))
        hidden[:, :, 0] = input_ids.float()
        return SimpleNamespace(last_hidden_state=hidden)

    model.side_effect = forward
    runtime = TransformersRuntime()

    def load(*args: object) -> None:
        runtime.model, runtime.tokenizer = model, tokenizer

    runtime.load = MagicMock(side_effect=load)
    settings = EmbeddingModelSettings(
        revision="a" * 40,
        path=tmp_path / "model",
        cache_dir=tmp_path / "cache",
    )
    manager = EmbeddingModelManager(settings, runtime)
    manager.validator.inspect = MagicMock(
        return_value=ModelValidationResult(
            valid=True,
            manifest=ModelManifest(
                model_id=settings.model_id,
                model_revision=settings.revision or "",
                download_completed_at=datetime.now(UTC),
            ),
            validated_at=datetime.now(UTC),
        )
    )
    return manager, tokenizer, model


def test_qwen_query_format_counts_and_documents(qwen: tuple) -> None:
    manager, tokenizer, _ = qwen
    settings = EmbeddingServiceSettings(
        batch_size=2, max_input_tokens=64, query_instruction="Retrieve business data."
    )
    service = create_embedding_service(settings, manager)

    async def run() -> None:
        docs = await service.embed_documents(("one", "two three", "four five six"))
        query = await service.embed_query("Find insurance data")
        assert [row.token_count for row in docs.embeddings] == [1, 2, 3]
        assert not any(row.truncated for row in docs.embeddings)
        assert query.token_count == len(
            "Instruct: Retrieve business data.\nQuery:Find insurance data".split()
        )
        for row in (*docs.embeddings, query):
            assert row.dimensions == 1024 and math.hypot(*row.vector) == pytest.approx(
                1, abs=1e-5
            )
        assert docs.embeddings[0].vector != docs.embeddings[1].vector

    asyncio.run(run())
    assert [call.args[0] for call in tokenizer.encode.call_args_list] == [
        "one",
        "two three",
        "four five six",
        "Instruct: Retrieve business data.\nQuery:Find insurance data",
    ]
    assert manager.runtime.load.call_count == 1
    assert manager.runtime.model is not None
    manager.unload_sync()


def test_qwen_truncation_and_safe_failed_index(qwen: tuple) -> None:
    manager, tokenizer, _ = qwen
    service = create_embedding_service(
        EmbeddingServiceSettings(batch_size=2, max_input_tokens=3),
        manager,
    )

    async def run() -> None:
        result = await service.embed_documents(("a b c", "a b c d", "a"))
        assert [row.truncated for row in result.embeddings] == [False, True, False]
        assert [row.token_count for row in result.embeddings] == [3, 3, 1]
        first_inputs = tokenizer.pad.call_args_list[0].args[0]
        assert first_inputs[1]["input_ids"] == [1, 2, 3]
        with pytest.raises(EmbeddingServiceError) as error:
            await service.embed_documents(
                ("a", "b", "c", "d e f g"),
                options=EmbeddingRequestOptions(truncation=False),
            )
        assert error.value.code == EmbeddingErrorCode.TEXT_TOO_LONG
        assert error.value.input_index == 3

    asyncio.run(run())


@pytest.mark.parametrize("action", ["unload_sync", "reload_sync"])
def test_lifecycle_waits_for_whole_inference_request(qwen: tuple, action: str) -> None:
    manager, _, model = qwen
    service = create_embedding_service(EmbeddingServiceSettings(batch_size=1), manager)
    entered, release = Event(), Event()
    forward = model.side_effect

    def blocked(**kwargs: object) -> object:
        entered.set()
        assert release.wait(5)
        return forward(**kwargs)

    model.side_effect = blocked
    with ThreadPoolExecutor(max_workers=2) as executor:
        inference = executor.submit(
            lambda: asyncio.run(service.embed_documents(("a", "a b")))
        )
        assert entered.wait(5)
        lifecycle = executor.submit(getattr(manager, action))
        try:
            assert not lifecycle.done()
        finally:
            release.set()
        assert inference.result(timeout=10).count == 2
        lifecycle.result(timeout=10)
    assert model.call_count == 2


def test_concurrent_first_requests_load_once(qwen: tuple) -> None:
    manager, _, _ = qwen
    service = create_embedding_service(EmbeddingServiceSettings(), manager)

    async def run() -> None:
        await asyncio.gather(*(service.embed_query("hello") for _ in range(3)))

    asyncio.run(run())
    assert manager.runtime.load.call_count == 1


def test_qwen_factory_and_mismatched_runtime(qwen: tuple) -> None:
    manager, _, model = qwen
    backend = Qwen3LocalEmbeddingBackend(manager, EmbeddingServiceSettings())
    service = create_embedding_service(EmbeddingServiceSettings(), manager)
    assert not asyncio.run(service.is_ready())
    manager.load_sync()
    assert asyncio.run(service.is_ready())
    model.config.hidden_size = 32
    with pytest.raises(EmbeddingServiceError) as error, backend.session():
        pass
    assert error.value.code == EmbeddingErrorCode.MODEL_NOT_READY
