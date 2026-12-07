from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING

from app.semantic_index.model_runtime.exceptions import ModelError
from app.semantic_index.model_runtime.manager import EmbeddingModelManager
from app.semantic_index.model_runtime.runtime import TransformersRuntime

from .contracts import EmbeddingSession
from .errors import EmbeddingErrorCode, EmbeddingServiceError
from .schemas import BackendCapabilities, BackendEmbedding, ResolvedEmbeddingOptions
from .settings import EmbeddingServiceSettings
from .vectors import normalize_vector

# Local model inference is optional; base installs retain all other type checks.
if TYPE_CHECKING:
    from torch import Tensor  # pyright: ignore[reportMissingImports]

BACKEND_ID = "qwen3_local"


def last_token_pool(hidden: Tensor, attention_mask: Tensor) -> Tensor:
    """Select each row's final unmasked token, independent of padding direction."""
    import torch  # pyright: ignore[reportMissingImports]

    if (
        not isinstance(hidden, torch.Tensor)
        or hidden.ndim != 3
        or attention_mask.ndim != 2
        or hidden.shape[:2] != attention_mask.shape
        or attention_mask.shape[1] == 0
        or not torch.all((attention_mask == 0) | (attention_mask == 1))
        or not torch.all(attention_mask.sum(dim=1) > 0)
    ):
        raise EmbeddingServiceError(EmbeddingErrorCode.OUTPUT)
    positions = torch.arange(attention_mask.shape[1], device=attention_mask.device)
    last = (
        positions.expand_as(attention_mask)
        .masked_fill(attention_mask == 0, -1)
        .max(dim=1)
        .values
    )
    return hidden[torch.arange(hidden.shape[0], device=hidden.device), last]


@dataclass(frozen=True)
class QwenSession:
    runtime: TransformersRuntime
    capabilities: BackendCapabilities
    settings: EmbeddingServiceSettings

    def encode_documents(
        self,
        texts: Sequence[str],
        options: ResolvedEmbeddingOptions,
    ) -> tuple[BackendEmbedding, ...]:
        return self._encode(texts, options)

    def encode_query(
        self,
        text: str,
        options: ResolvedEmbeddingOptions,
    ) -> BackendEmbedding:
        # Match the pinned model card exactly: no inserted space after "Query:".
        formatted = f"Instruct: {self.settings.query_instruction}\nQuery:{text}"
        return self._encode((formatted,), options)[0]

    def _encode(
        self,
        texts: Sequence[str],
        options: ResolvedEmbeddingOptions,
    ) -> tuple[BackendEmbedding, ...]:
        import torch  # pyright: ignore[reportMissingImports]

        tokenizer, model = self.runtime.tokenizer, self.runtime.model
        if tokenizer is None or model is None:
            raise EmbeddingServiceError(EmbeddingErrorCode.MODEL_NOT_READY)
        if tokenizer.padding_side != "left" or tokenizer.pad_token_id is None:
            raise EmbeddingServiceError(EmbeddingErrorCode.CONFIGURATION)
        sequences: list[list[int]] = []
        truncated: list[bool] = []
        # Count the full formatted representation before taking its leading tokens.
        for index, text in enumerate(texts):
            ids = tokenizer.encode(text, add_special_tokens=True, truncation=False)
            was_truncated = len(ids) > options.max_tokens
            if was_truncated and not options.truncation:
                raise EmbeddingServiceError(
                    EmbeddingErrorCode.TEXT_TOO_LONG, input_index=index
                )
            ids = ids[: options.max_tokens]
            if not ids:
                raise EmbeddingServiceError(EmbeddingErrorCode.INPUT, input_index=index)
            sequences.append(ids)
            truncated.append(was_truncated)
        encoded = tokenizer.pad(
            [{"input_ids": ids, "attention_mask": [1] * len(ids)} for ids in sequences],
            padding=True,
            return_tensors="pt",
        )
        encoded.to(model.device)
        with torch.inference_mode():
            output = model(**encoded, use_cache=False, return_dict=True)
            mask = encoded["attention_mask"]
            if not isinstance(mask, torch.Tensor):
                raise EmbeddingServiceError(EmbeddingErrorCode.OUTPUT)
            pooled = last_token_pool(output.last_hidden_state, mask)
            vectors = pooled.to(device="cpu", dtype=torch.float32).tolist()
        if len(vectors) != len(sequences):
            raise EmbeddingServiceError(EmbeddingErrorCode.OUTPUT)
        results: list[BackendEmbedding] = []
        for index, vector in enumerate(vectors):
            try:
                normalized = normalize_vector(vector)
            except EmbeddingServiceError as error:
                raise EmbeddingServiceError(error.code, input_index=index) from error
            results.append(
                BackendEmbedding(
                    vector=normalized,
                    token_count=len(sequences[index]),
                    truncated=truncated[index],
                )
            )
        return tuple(results)


class Qwen3LocalEmbeddingBackend:
    """Use only the manager's leased runtime; never load a second model copy."""

    def __init__(
        self,
        manager: EmbeddingModelManager,
        settings: EmbeddingServiceSettings,
    ) -> None:
        self.manager = manager
        self.settings = settings

    def get_capabilities(self) -> BackendCapabilities:
        info = self.manager.get_model_info()
        runtime = self.manager.runtime
        compatible = False
        if isinstance(runtime, TransformersRuntime):
            model, tokenizer = runtime.model, runtime.tokenizer
            compatible = (
                model is not None
                and tokenizer is not None
                and model.config.model_type == "qwen3"
                and model.config.hidden_size == info.expected_dimensions
                and tokenizer.padding_side == "left"
                and tokenizer.pad_token_id is not None
            )
        return BackendCapabilities(
            backend_id=BACKEND_ID,
            model_id=info.model_id,
            model_revision=info.model_revision,
            dimensions=info.expected_dimensions,
            max_input_tokens=self.manager.settings.max_input_tokens,
            ready=self.manager.is_ready() and compatible,
            preprocessing_recipe="qwen3-left-padding-last-unmasked-token-l2-v1",
        )

    @contextmanager
    def session(self) -> Iterator[EmbeddingSession]:
        try:
            with self.manager.inference_session() as (info, runtime):
                if (
                    not isinstance(runtime, TransformersRuntime)
                    or runtime.model is None
                    or runtime.tokenizer is None
                    or runtime.model.config.hidden_size != info.expected_dimensions
                    or runtime.model.config.model_type != "qwen3"
                ):
                    raise EmbeddingServiceError(EmbeddingErrorCode.MODEL_NOT_READY)
                yield QwenSession(runtime, self.get_capabilities(), self.settings)
        except ModelError as error:
            raise EmbeddingServiceError(EmbeddingErrorCode.MODEL_NOT_READY) from error
