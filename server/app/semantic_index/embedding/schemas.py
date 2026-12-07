from pydantic import BaseModel, ConfigDict, Field


class ImmutableModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)


class EmbeddingRequestOptions(ImmutableModel):
    dimensions: int | None = None
    max_tokens: int | None = None
    normalize: bool = True
    truncation: bool = True


class ResolvedEmbeddingOptions(ImmutableModel):
    dimensions: int
    max_tokens: int
    truncation: bool
    preprocessing_version: str


class BackendCapabilities(ImmutableModel):
    backend_id: str
    model_id: str
    model_revision: str | None
    dimensions: int
    max_input_tokens: int
    ready: bool
    preprocessing_recipe: str = Field(min_length=1)


class BackendEmbedding(ImmutableModel):
    vector: tuple[float, ...]
    token_count: int = Field(ge=1)
    truncated: bool


class EmbeddingResult(BackendEmbedding):
    dimensions: int
    normalized: bool
    model_id: str
    model_revision: str
    backend_id: str
    preprocessing_version: str


class EmbeddingBatchResult(ImmutableModel):
    embeddings: tuple[EmbeddingResult, ...]
    count: int
    model_id: str
    model_revision: str
    backend_id: str
    preprocessing_version: str


class EmbeddingServiceInfo(BackendCapabilities):
    normalize: bool
    max_batch_size: int
    preprocessing_version: str
    query_instruction_version: str
