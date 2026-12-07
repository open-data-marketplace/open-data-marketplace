from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from .exceptions import ModelError, ModelErrorCode
from .settings import EmbeddingModelSettings

# Local model inference is optional; base installs retain all other type checks.
if TYPE_CHECKING:
    from transformers import PreTrainedModel, PreTrainedTokenizerBase  # pyright: ignore[reportMissingImports]


class EmbeddingModelRuntime(Protocol):
    def validate_artifact(
        self, path: Path, settings: EmbeddingModelSettings
    ) -> None: ...
    def load(self, path: Path, settings: EmbeddingModelSettings) -> None: ...
    def unload(self) -> None: ...
    def is_loaded(self) -> bool: ...
    def runtime_version(self) -> str | None: ...


class TransformersRuntime:
    """Keep heavy imports and weight allocation out of module import and startup."""

    def __init__(self) -> None:
        self.model: PreTrainedModel | None = None
        self.tokenizer: PreTrainedTokenizerBase | None = None

    def runtime_version(self) -> str | None:
        try:
            return version("transformers")
        except PackageNotFoundError:
            return None

    def validate_artifact(self, path: Path, settings: EmbeddingModelSettings) -> None:
        """Parse the native configuration/tokenizer without reading model weights."""
        try:
            from transformers import AutoConfig, AutoTokenizer  # pyright: ignore[reportMissingImports]
        except ImportError:
            raise ModelError(ModelErrorCode.RUNTIME) from None
        try:
            config = AutoConfig.from_pretrained(
                path, local_files_only=True, trust_remote_code=False
            )
            if (
                config.model_type != "qwen3"
                or config.hidden_size != settings.expected_dimensions
                or config.max_position_embeddings < settings.max_input_tokens
            ):
                raise ModelError(ModelErrorCode.MISMATCH)
            AutoTokenizer.from_pretrained(
                path,
                local_files_only=True,
                trust_remote_code=False,
                padding_side="left",
            )
        except ModelError:
            raise
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            raise ModelError(ModelErrorCode.INVALID) from None

    def load(self, path: Path, settings: EmbeddingModelSettings) -> None:
        """Load safetensors only, using explicit local-only and no remote-code policy."""
        try:
            import torch  # pyright: ignore[reportMissingImports]
            from transformers import AutoModel, AutoTokenizer  # pyright: ignore[reportMissingImports]
        except ImportError:
            raise ModelError(ModelErrorCode.RUNTIME) from None
        try:
            if settings.device == "cuda" and not torch.cuda.is_available():
                raise ModelError(ModelErrorCode.LOAD)
            tokenizer = AutoTokenizer.from_pretrained(
                path,
                local_files_only=True,
                trust_remote_code=False,
                padding_side="left",
            )
            with torch.no_grad():
                model = AutoModel.from_pretrained(
                    path,
                    local_files_only=True,
                    trust_remote_code=False,
                    use_safetensors=True,
                    attn_implementation="eager",
                )
                model.to(settings.device)
                model.eval()
                model.requires_grad_(False)
            if model.config.hidden_size != settings.expected_dimensions:
                raise ModelError(ModelErrorCode.MISMATCH)
            self.tokenizer, self.model = tokenizer, model
        except ModelError:
            raise
        except (OSError, ValueError, RuntimeError, KeyError, TypeError):
            raise ModelError(ModelErrorCode.LOAD) from None

    def unload(self) -> None:
        """Release this process's references; do not alter shared artifacts or GPU caches."""
        self.model = None
        self.tokenizer = None

    def is_loaded(self) -> bool:
        return self.model is not None
