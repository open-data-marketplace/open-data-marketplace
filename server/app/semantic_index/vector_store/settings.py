import os
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SecretStr,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from app.core.config import application_environment
from app.core.environment import environment_value

from .errors import VectorErrorCode, VectorStoreError


class QdrantSettings(BaseModel):
    model_config = ConfigDict(
        frozen=True, extra="forbid", allow_inf_nan=False, hide_input_in_errors=True
    )

    backend: Literal["qdrant"] = "qdrant"
    url: str = Field(min_length=1)
    api_key: SecretStr | None = None
    collection_prefix: str = Field(
        default="marketplace", pattern=r"^[a-z][a-z0-9_]{0,39}$"
    )
    collection_strategy: Literal["per_model_revision"] = "per_model_revision"
    request_timeout_seconds: int = Field(default=10, ge=1, le=300)
    connect_timeout_seconds: int = Field(default=5, ge=1, le=60)
    operation_timeout_seconds: float = Field(default=30, gt=0, le=900)
    collection_timeout_seconds: float = Field(default=180, gt=0, le=900)
    max_attempts: int = Field(default=3, ge=1, le=5)
    retry_backoff_seconds: float = Field(default=0.1, ge=0, le=5)
    prefer_grpc: bool = False
    grpc_port: int = Field(default=6334, ge=1, le=65535)
    verify_tls: bool = True
    max_upsert_batch_size: int = Field(default=128, ge=1, le=1024)
    max_operation_points: int = Field(default=1024, ge=1, le=4096)
    max_search_limit: int = Field(default=100, ge=1, le=1000)
    default_search_limit: int = Field(default=10, ge=1)
    max_scroll_limit: int = Field(default=250, ge=1, le=1000)
    write_wait: bool = True
    create_collections: bool = False
    enable_destructive_admin_operations: bool = False

    @model_validator(mode="after")
    def check_policy(self) -> Self:
        """The URL owns transport security; insecure authentication is never allowed."""
        try:
            TypeAdapter(HttpUrl).validate_python(self.url)
            url = urlsplit(self.url)
            port = url.port
        except ValueError:
            raise ValueError("invalid endpoint") from None
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or url.path not in {"", "/"}
            or any(character.isspace() or ord(character) < 32 for character in self.url)
            or (port is not None and port < 1)
        ):
            raise ValueError("use an HTTP(S) endpoint without credentials or a path")
        # Anonymous HTTP is a loopback-only development convenience, never a production transport.
        production = application_environment() == "PRODUCTION"
        loopback = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if url.scheme != "https" and (production or not loopback):
            raise ValueError("Remote and production Qdrant endpoints require HTTPS")
        if (
            production
            and not loopback
            and not (self.api_key and self.api_key.get_secret_value().strip())
        ):
            raise ValueError("Remote production Qdrant requires an API key")
        if self.api_key and url.scheme != "https":
            raise ValueError("API keys require HTTPS")
        if not self.verify_tls or self.enable_destructive_admin_operations:
            raise ValueError(
                "TLS verification is required and destructive administration is unsupported"
            )
        if (
            self.default_search_limit > self.max_search_limit
            or self.max_upsert_batch_size > self.max_operation_points
            or self.connect_timeout_seconds > self.request_timeout_seconds
        ):
            raise ValueError("inconsistent limits")
        return self


def vector_store_settings() -> QdrantSettings | None:
    """No URL means the optional vector capability is not configured, not ready."""
    if environment_value("VECTOR_STORE_BACKEND", "qdrant") != "qdrant":
        raise VectorStoreError(VectorErrorCode.CONFIGURATION)
    if not environment_value("QDRANT_URL"):
        return None
    values = {
        name: os.environ[f"QDRANT_{name.upper()}"]
        for name in QdrantSettings.model_fields
        if name != "backend" and environment_value(f"QDRANT_{name.upper()}")
    }
    if environment_value("VECTOR_STORE_BACKEND"):
        values["backend"] = os.environ["VECTOR_STORE_BACKEND"]
    try:
        return QdrantSettings.model_validate(values)
    except ValidationError as error:
        raise VectorStoreError(VectorErrorCode.CONFIGURATION) from error
