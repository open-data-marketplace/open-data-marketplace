from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from .exceptions import ModelErrorCode

REQUIRED_FILES = (
    "config.json",
    "tokenizer_config.json",
    "tokenizer.json",
    "vocab.json",
    "merges.txt",
    "model.safetensors",
)
MANIFEST = ".marketplace-model.json"
IN_PROGRESS = ".marketplace-download-in-progress"


class EmbeddingModelState(StrEnum):
    NOT_CHECKED = "not_checked"
    CHECKING = "checking"
    NOT_AVAILABLE = "not_available"
    DOWNLOADING = "downloading"
    AVAILABLE = "available"
    LOADING = "loading"
    LOADED = "loaded"
    UNLOADING = "unloading"
    FAILED = "failed"


class ModelManifest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    model_id: str
    model_revision: str = Field(pattern=r"^[0-9a-f]{40}$")
    runtime: Literal["transformers"] = "transformers"
    expected_dimensions: int = Field(default=1024, ge=1024, le=1024)
    download_completed_at: AwareDatetime
    required_files: tuple[str, ...] = REQUIRED_FILES

    @field_validator("required_files")
    @classmethod
    def exact_inventory(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """A manifest cannot omit weights or introduce arbitrary filesystem paths."""
        if len(value) != len(REQUIRED_FILES) or set(value) != set(REQUIRED_FILES):
            raise ValueError("unsupported artifact inventory")
        return value

    @field_validator("download_completed_at")
    @classmethod
    def utc_timestamp(cls, value: datetime) -> datetime:
        offset = value.utcoffset()
        if offset is None or offset.total_seconds() != 0:
            raise ValueError("completion timestamp must be UTC")
        return value


class ModelValidationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    valid: bool
    manifest: ModelManifest | None = None
    validated_at: datetime | None = None
    missing_files: tuple[str, ...] = ()
    error_code: ModelErrorCode | None = None
    errors: tuple[str, ...] = ()


class EmbeddingModelInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    model_id: str
    model_revision: str | None
    model_path: str
    runtime: str
    runtime_version: str | None
    device: str
    expected_dimensions: int
    state: EmbeddingModelState = EmbeddingModelState.NOT_CHECKED
    available: bool = False
    loaded: bool = False
    manifest_schema_version: int | None = None
    validated_at: datetime | None = None
    loaded_at: datetime | None = None
    last_error_code: ModelErrorCode | None = None
    last_error_message: str | None = None
