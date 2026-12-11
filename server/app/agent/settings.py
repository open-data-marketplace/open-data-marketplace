"""Server-only provider configuration, following the existing environment conventions."""

import os
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, HttpUrl, SecretStr, ValidationError, model_validator

from app.core.environment import environment_value
from app.semantic_index.retrieval.schemas import Contract, Mode


class AgentSettings(Contract):
    enabled: bool = True
    provider: Literal["openai", "azure_openai"] = "openai"
    api_key: SecretStr | None = None
    azure_endpoint: HttpUrl | None = None
    azure_api_version: str = Field(default="2025-04-01-preview", min_length=1)
    max_retries: int = Field(default=2, ge=0, le=5)
    model: str = Field(
        default="gpt-5.4-mini",
        min_length=1,
        max_length=128,
        pattern=r"^[a-zA-Z0-9._:-]+$",
    )
    max_turns: int = Field(default=8, ge=1, le=20)
    temperature: float | None = Field(default=None, ge=0, le=2)
    streaming_enabled: bool = True
    retrieval_mode: Mode = Mode.HYBRID
    retrieval_limit: int = Field(default=10, ge=1, le=20)
    relationship_expansion: bool = True
    max_message_characters: int = Field(default=4000, ge=1, le=4000)
    max_history_messages: int = Field(default=20, ge=2, le=40)
    max_context_characters: int = Field(default=20000, ge=1000, le=40000)
    max_answer_characters: int = Field(default=20000, ge=1000, le=40000)
    timeout_seconds: int = Field(default=120, ge=5, le=300)
    max_tool_calls: int = Field(default=16, ge=1, le=40)
    tool_read_retries: int = Field(default=1, ge=0, le=1)
    tool_retry_delay_seconds: float = Field(default=0.05, ge=0, le=1)
    read_duplicate_window_seconds: float = Field(default=5, ge=0, le=30)
    max_tool_result_bytes: int = Field(default=65536, ge=1000, le=100000)
    max_concurrent_per_user: int = Field(default=2, ge=1, le=256)
    max_concurrent_global: int = Field(default=8, ge=1, le=1024)
    # Durable Product reviews cannot accumulate provider work without a deployment bound.
    max_queued_reviews_per_principal: int = Field(default=32, ge=1, le=100)
    max_queued_reviews_global: int = Field(default=64, ge=1, le=1000)
    evidence_ttl_hours: int = Field(default=24, ge=1, le=168)

    @model_validator(mode="after")
    def supported_options(self) -> Self:
        if self.provider == "azure_openai":
            if self.azure_endpoint is None:
                raise ValueError("Azure OpenAI requires an endpoint")
            if (
                self.azure_endpoint.scheme != "https"
                or self.azure_endpoint.username
                or self.azure_endpoint.password
                or self.azure_endpoint.query
                or self.azure_endpoint.fragment
            ):
                raise ValueError(
                    "Azure OpenAI requires a credential-free HTTPS endpoint"
                )
        # Only explicitly supported model families receive the optional temperature.
        if self.temperature is not None and not self.model.startswith(
            ("gpt-4.1", "gpt-4o")
        ):
            raise ValueError(
                "Temperature is only configured for supported GPT-4.1/GPT-4o models"
            )
        return self

    @property
    def ready(self) -> bool:
        # Missing credentials disable generation without breaking metadata browsing.
        return self.enabled and bool(
            self.api_key and self.api_key.get_secret_value().strip()
        )


@lru_cache
def agent_settings() -> AgentSettings:
    # Core configuration loads server/.env before this factory is called.
    values = {
        name: os.environ[f"MARKETPLACE_AGENT_{name.upper()}"]
        for name in AgentSettings.model_fields
        if environment_value(f"MARKETPLACE_AGENT_{name.upper()}")
        and name not in {"api_key", "model", "azure_endpoint", "azure_api_version"}
    }
    prefix = "AZURE_OPENAI" if values.get("provider") == "azure_openai" else "OPENAI"
    for field in ("api_key", "model"):
        if environment_value(f"{prefix}_{field.upper()}"):
            values[field] = os.environ[f"{prefix}_{field.upper()}"]
    if values.get("provider") == "azure_openai":
        # The gateway's deployment names differ from the public provider's default model.
        values.setdefault("model", "gpt-4.1-mini")
    for field, variable in (
        ("azure_endpoint", "AZURE_OPENAI_ENDPOINT"),
        ("azure_api_version", "AZURE_OPENAI_API_VERSION"),
    ):
        if values.get("provider") == "azure_openai" and environment_value(variable):
            values[field] = os.environ[variable]
    try:
        return AgentSettings.model_validate(values)
    except ValidationError:
        raise RuntimeError(
            "Invalid Marketplace agent configuration; check server environment settings"
        ) from None
