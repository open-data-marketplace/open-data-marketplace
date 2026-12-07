import os
import socket
from functools import lru_cache
from pathlib import Path
from typing import Self
from uuid import uuid4

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.environment import environment_value

from .errors import IndexingCode, IndexingError


@lru_cache
def process_id() -> str:
    return f"{socket.gethostname()[:100]}:{os.getpid()}:{uuid4().hex[:8]}"


class WorkerSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)
    # Catalogue writes and worker startup opt in together.
    indexing_enabled: bool = False
    background_enabled: bool = True
    background_interval_seconds: float = Field(default=3600, ge=1, le=86400)
    worker_id: str = Field(default_factory=process_id, min_length=1, max_length=255)
    worker_batch_size: int = Field(default=10, ge=1, le=100)
    worker_concurrency: int = Field(default=1, ge=1, le=8)
    worker_poll_interval_seconds: float = Field(default=2, ge=0.1, le=300)
    worker_max_attempts: int = Field(default=5, ge=1, le=100)
    worker_claim_timeout_seconds: int = Field(default=900, ge=30, le=86400)
    worker_shutdown_timeout_seconds: float = Field(default=30, gt=0, le=300)
    worker_retry_base_seconds: float = Field(default=5, gt=0, le=3600)
    worker_retry_max_seconds: float = Field(default=900, gt=0, le=86400)
    worker_retry_jitter: bool = True
    representation_max_characters: int = Field(default=12000, ge=64, le=50000)
    context_max_related_entities: int = Field(default=25, ge=1, le=100)
    embedding_batch_size: int = Field(default=8, ge=1, le=32)

    @model_validator(mode="after")
    def check_limits(self) -> Self:
        if (
            self.worker_retry_max_seconds < self.worker_retry_base_seconds
            or self.worker_concurrency > self.worker_batch_size
            or not self.worker_id.strip()
        ):
            raise ValueError("inconsistent semantic worker limits")
        return self


def worker_settings() -> WorkerSettings:
    load_dotenv(Path(__file__).resolve().parents[3] / ".env", override=False)
    values = {
        name: os.environ[f"SEMANTIC_{name.upper()}"]
        for name in WorkerSettings.model_fields
        if environment_value(f"SEMANTIC_{name.upper()}")
    }
    try:
        return WorkerSettings.model_validate(values)
    except ValidationError as error:
        raise IndexingError(IndexingCode.CONFIGURATION) from error
