import os
from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from app.core.environment import environment_value

from .errors import EmbeddingErrorCode, EmbeddingServiceError


class EmbeddingServiceSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    backend: Literal["qwen3_local", "azure_openai"] = "qwen3_local"
    batch_size: int = Field(default=8, ge=1, le=32)
    max_batch_size: int = Field(default=32, ge=1, le=32)
    max_input_tokens: int = Field(default=2048, ge=1, le=32768)
    max_input_characters: int = Field(default=50000, ge=1, le=1000000)
    max_concurrent_requests: int = Field(default=2, ge=1, le=8)
    queue_timeout_seconds: float = Field(default=30, gt=0, le=300)
    normalize: Literal[True] = True
    preprocessing_version: str = Field(default="v1", pattern=r"^[a-zA-Z0-9_.-]{1,64}$")
    query_instruction_version: str = Field(
        default="v1", pattern=r"^[a-zA-Z0-9_.-]{1,64}$"
    )
    query_instruction: str = Field(
        default="Retrieve relevant enterprise data products, business terms, and use cases "
        "that support the user's business information need.",
        min_length=1,
        max_length=2000,
    )

    @model_validator(mode="after")
    def check_limits(self) -> Self:
        if self.batch_size > self.max_batch_size:
            raise ValueError("operational batch exceeds maximum")
        if not self.query_instruction.strip() or any(
            character in "\r\n" or 0xD800 <= ord(character) <= 0xDFFF
            for character in self.query_instruction
        ):
            raise ValueError("instruction must be one nonempty line")
        return self


def embedding_service_settings() -> EmbeddingServiceSettings:
    """Use the same explicit environment loader convention as other feature settings."""
    try:
        values: dict[str, object] = {
            name: os.environ[f"EMBEDDING_SERVICE_{name.upper()}"]
            for name in EmbeddingServiceSettings.model_fields
            if environment_value(f"EMBEDDING_SERVICE_{name.upper()}")
        }
        # Environment strings must become booleans before enforcing unit-vector policy.
        if "normalize" in values:
            values["normalize"] = TypeAdapter(bool).validate_python(values["normalize"])
        return EmbeddingServiceSettings.model_validate(values)
    except ValidationError as error:
        raise EmbeddingServiceError(EmbeddingErrorCode.CONFIGURATION) from error
