import os
import re
from pathlib import Path
from typing import Literal, Self

from dotenv import load_dotenv
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from app.core.environment import environment_value, normalize_boolean_value

from .exceptions import ModelError, ModelErrorCode

REPOSITORY_ROOT = Path(__file__).resolve().parents[4]
MODEL_ID = "Qwen/Qwen3-Embedding-0.6B"


class EmbeddingModelSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    model_id: Literal["Qwen/Qwen3-Embedding-0.6B"] = MODEL_ID
    revision: str | None = None
    path: Path = Path("models/qwen3-embedding-0.6b")
    runtime: Literal["transformers"] = "transformers"
    device: Literal["cpu", "cuda"] = "cpu"
    download_enabled: bool = False
    local_files_only: bool = True
    cache_dir: Path = Path("models/.cache")
    download_timeout_seconds: float = Field(default=1800, gt=0, le=86400)
    lock_timeout_seconds: float = Field(default=60, gt=0, le=86400)
    download_on_startup: bool = True
    load_on_startup: bool = False
    expected_dimensions: int = Field(default=1024, ge=1024, le=1024)
    max_input_tokens: int = Field(default=32768, ge=1, le=32768)

    @field_validator("download_enabled", mode="before")
    @classmethod
    def normalize_download_enabled(cls, value: object) -> object:
        # Deployment portals can retain literal quotes; Pydantic still validates the boolean.
        return normalize_boolean_value(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_policy(self) -> Self:
        """Only immutable snapshots and the verified full-width model are supported."""
        if self.revision is not None and not re.fullmatch(
            r"[0-9a-f]{40}", self.revision
        ):
            raise ValueError("revision must be an immutable 40-character commit SHA")
        if self.download_enabled and (self.revision is None or self.local_files_only):
            raise ValueError("downloads require a revision and online mode")
        for name in ("path", "cache_dir"):
            configured = getattr(self, name)
            if ".." in configured.parts:
                raise ValueError("parent path traversal is not allowed")
            absolute = (
                configured if configured.is_absolute() else REPOSITORY_ROOT / configured
            )
            if absolute == Path(absolute.anchor):
                raise ValueError("filesystem root is not model storage")
            # Keep lexical paths so later validation can reject symlink components.
            object.__setattr__(self, name, absolute)
        if self.cache_dir == self.path or self.path in self.cache_dir.parents:
            raise ValueError("the download cache must be outside the final artifact")
        return self


def embedding_model_settings() -> EmbeddingModelSettings:
    """Read the established server .env without depending on database configuration."""
    load_dotenv(REPOSITORY_ROOT / "server" / ".env", override=False)
    names = {
        "model_id": "ID",
        **{
            name: name.upper()
            for name in EmbeddingModelSettings.model_fields
            if name != "model_id"
        },
    }
    try:
        return EmbeddingModelSettings.model_validate(
            {
                name: os.environ[f"EMBEDDING_MODEL_{suffix}"]
                for name, suffix in names.items()
                if environment_value(f"EMBEDDING_MODEL_{suffix}")
            }
        )
    except ValidationError:
        raise ModelError(ModelErrorCode.CONFIGURATION) from None
