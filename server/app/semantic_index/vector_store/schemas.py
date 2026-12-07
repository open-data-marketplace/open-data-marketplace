from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StrictInt,
    StrictStr,
)

from app.semantic_index.model import (
    SemanticDistanceMetric,
    SemanticEmbeddingType,
    SemanticEntityType,
)


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


EntityId = Annotated[int, Field(strict=True, ge=1, le=2**63 - 1)]
VectorValue = Annotated[float, Field(strict=True)]


class VectorCollectionSpecification(Contract):
    collection_name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,127}$")
    model_id: str = Field(min_length=1, max_length=255)
    model_revision: str = Field(min_length=1, max_length=128)
    dimensions: int = Field(strict=True, ge=1, le=65536)
    distance_metric: SemanticDistanceMetric = SemanticDistanceMetric.COSINE
    normalized: Literal[True] = True
    preprocessing_version: str = Field(min_length=1, max_length=128)
    collection_schema_version: Literal["v1"] = "v1"


class VectorPayload(Contract):
    point_id: str
    entity_type: SemanticEntityType
    entity_id: EntityId
    embedding_type: SemanticEmbeddingType
    model_id: str = Field(min_length=1, max_length=255)
    model_revision: str = Field(min_length=1, max_length=128)
    dimensions: int = Field(strict=True, ge=1, le=65536)
    normalized: Literal[True] = True
    preprocessing_version: str = Field(min_length=1, max_length=128)
    builder_id: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,128}$")
    builder_version: str = Field(pattern=r"^[a-zA-Z0-9_.-]{1,64}$")
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_updated_at: AwareDatetime
    indexed_at: AwareDatetime
    metadata: dict[str, JsonValue] = Field(default_factory=dict)


class VectorRecord(VectorPayload):
    vector: tuple[VectorValue, ...]


FilterField = Literal[
    "entity_type",
    "entity_id",
    "embedding_type",
    "domain_id",
    "status",
    "classification",
    "model_id",
    "model_revision",
    "preprocessing_version",
    "builder_version",
    "content_hash",
    "is_deleted",
]
FilterValue = StrictStr | StrictInt | StrictBool


class VectorMetadataFilter(Contract):
    field: FilterField
    operation: Literal["equals", "not_equals", "in", "not_in", "exists"]
    values: tuple[FilterValue, ...] = Field(default=(), max_length=100)


class EntityReference(Contract):
    entity_type: SemanticEntityType
    entity_id: EntityId


class VectorFilters(Contract):
    entity_types: tuple[SemanticEntityType, ...] | None = Field(
        default=None, max_length=4
    )
    embedding_types: tuple[SemanticEmbeddingType, ...] | None = Field(
        default=None, max_length=2
    )
    entity_ids: tuple[EntityId, ...] | None = Field(default=None, max_length=100)
    domain_ids: tuple[EntityId, ...] | None = Field(default=None, max_length=100)
    statuses: tuple[str, ...] | None = Field(default=None, max_length=100)
    classifications: tuple[str, ...] | None = Field(default=None, max_length=100)
    metadata_filters: tuple[VectorMetadataFilter, ...] = Field(
        default=(), max_length=20
    )
    exclude_entity_ids: tuple[EntityReference, ...] = Field(default=(), max_length=100)


class VectorSearchRequest(VectorFilters):
    query_vector: tuple[VectorValue, ...]
    limit: int = Field(default=10, ge=1)
    score_threshold: float | None = Field(default=None, ge=-1, le=1)
    include_payload: bool = True
    include_vector: bool = False


class DeleteEntityVectorsRequest(EntityReference):
    embedding_types: tuple[SemanticEmbeddingType, ...] | None = Field(
        default=None, min_length=1, max_length=2
    )
    model_id: str | None = None
    model_revision: str | None = None
    preprocessing_version: str | None = None


class VectorScrollRequest(VectorFilters):
    limit: int = Field(default=100, ge=1)
    cursor: str | None = Field(default=None, max_length=4096)
    include_payload: bool = True
    include_vectors: bool = False


class VectorPoint(Contract):
    point_id: str
    entity_type: SemanticEntityType
    entity_id: int
    embedding_type: SemanticEmbeddingType
    content_hash: str
    model_id: str
    model_revision: str
    preprocessing_version: str
    metadata: dict[str, JsonValue]
    vector: tuple[float, ...] | None = None


class VectorSearchHit(VectorPoint):
    score: float


class VectorSearchResult(Contract):
    hits: tuple[VectorSearchHit, ...]
    count: int
    collection_name: str
    model_id: str
    model_revision: str
    elapsed_ms: float


class VectorScrollResult(Contract):
    points: tuple[VectorPoint, ...]
    cursor: str | None


class VectorWriteResult(Contract):
    requested: int | None
    submitted: int | None
    acknowledged: bool
    wait: bool
    operation_ids: tuple[int | str | None, ...]
    statuses: tuple[str, ...]


class VectorCollectionValidationResult(Contract):
    valid: bool
    exists: bool
    collection_name: str
    dimensions: int | None = None
    distance_metric: str | None = None
    missing_indexes: tuple[str, ...] = ()
    incompatible_indexes: tuple[str, ...] = ()
    error_code: str | None = None


class VectorCollectionInfo(Contract):
    collection_name: str
    dimensions: int
    distance_metric: str
    points_count: int | None = None


class VectorStoreInfo(Contract):
    ready: bool
    backend: Literal["qdrant"] = "qdrant"
    collection_name: str
    dimensions: int
    distance_metric: str
    model_id: str
    model_revision: str
    preprocessing_version: str
    transport: str
    checked_at: datetime
    last_error_code: str | None = None
    last_error_message: str | None = None
