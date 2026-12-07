from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.semantic_index.model import PUBLIC_ENTITY_TYPES
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.model import SemanticEntityType as Entity

from .errors import Code

Id = Annotated[int, Field(strict=True, ge=1, le=2**31 - 1)]


class Contract(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class RetrievalErrorDetail(Contract):
    # Retrieval failures expose a fixed public code, never provider or database causes.
    code: Code


class RetrievalErrorResponse(Contract):
    detail: RetrievalErrorDetail


class Mode(StrEnum):
    HYBRID = "hybrid"
    VECTOR = "vector_only"
    KEYWORD = "keyword_only"


class Source(StrEnum):
    CORE = "vector_core"
    CONTEXT = "vector_context"
    KEYWORD = "keyword"
    RELATIONSHIP = "relationship"


class RetrievalRequest(Contract):
    query: str = Field(min_length=1, max_length=2000)
    entity_types: tuple[Entity, ...] | None = Field(default=None, max_length=3)
    domain_ids: tuple[Id, ...] | None = Field(default=None, max_length=100)
    statuses: tuple[str, ...] | None = Field(default=None, max_length=20)
    classifications: tuple[str, ...] | None = Field(default=None, max_length=20)
    embedding_types: tuple[Kind, ...] = Field(
        default=tuple(Kind), min_length=1, max_length=2
    )
    include_relationship_expansion: bool = True
    relationship_depth: int = Field(default=1, ge=0, le=1)
    limit: int | None = Field(default=None, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=500)
    minimum_score: float | None = Field(default=None, ge=0)
    search_mode: Mode | None = None


class RetrievalContext(Contract):
    principal_id: Id
    # Internal browser claim used by long-running retrieval, never provider-visible context.
    session_version: int | None = Field(default=None, ge=0, exclude=True)
    tenant_id: None = None
    authorized_domain_ids: frozenset[Id] | None = Field(default=None, max_length=100)
    allowed_classifications: frozenset[str] = frozenset()
    allowed_entity_types: frozenset[Entity] = frozenset(PUBLIC_ENTITY_TYPES)
    include_drafts: bool = False
    include_archived: bool = False
    is_administrator: bool = False


class AuthorizedRetrievalFilters(Contract):
    entity_types: tuple[Entity, ...]
    domain_ids: tuple[Id, ...] | None = None
    statuses: tuple[str, ...] | None = None
    entity_ids: tuple[Id, ...] | None = Field(default=None, max_length=100)
    include_drafts: bool = False
    include_archived: bool = False


class NormalizedRetrievalQuery(Contract):
    original: str
    normalized: str
    query_hash: str


class RetrievalPlan(Contract):
    mode: Mode
    vector_candidate_limit: int
    keyword_candidate_limit: int
    relationship_seed_limit: int
    relationship_candidate_limit: int
    final_limit: int
    filters: AuthorizedRetrievalFilters
    embedding_types: tuple[Kind, ...]


class VectorEvidence(Contract):
    embedding_type: Kind
    rank: int = Field(ge=1)
    score: float
    point_id: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class KeywordEvidence(Contract):
    rank: int = Field(ge=1)
    score: float = Field(ge=0)
    match_type: Literal[
        "exact_name", "exact_synonym", "prefix", "phrase", "token_overlap"
    ]
    matched_fields: tuple[str, ...]


class RelationshipEvidence(Contract):
    source_entity_type: Entity
    source_entity_id: Id
    relationship_type: str
    direction: Literal["outgoing", "incoming"]
    seed_rank: int = Field(ge=1)
    path_length: Literal[1] = 1
    weight: float = Field(ge=0, le=1)


class Candidate(Contract):
    entity_type: Entity
    entity_id: Id
    vector_matches: tuple[VectorEvidence, ...] = Field(default=(), max_length=2)
    keyword_matches: tuple[KeywordEvidence, ...] = Field(default=(), max_length=1)
    relationship_matches: tuple[RelationshipEvidence, ...] = Field(
        default=(), max_length=10
    )

    @property
    def identity(self) -> tuple[Entity, int]:
        return self.entity_type, self.entity_id


class DomainSummary(Contract):
    id: Id
    name: str


class EntitySummary(Contract):
    entity_type: Entity
    entity_id: Id
    name: str
    description: str | None
    domain: DomainSummary | None
    status: str
    classification: None = None
    url: str | None = None


class LoadedEntity(EntitySummary):
    synonyms: tuple[str, ...] = ()


class ScoreBreakdown(Contract):
    vector_core_contribution: float
    vector_context_contribution: float
    keyword_contribution: float
    exact_match_contribution: float
    metadata_contribution: float
    relationship_contribution: float
    final_score: float
    scoring_policy_version: str


class Explanation(Contract):
    matched_sources: tuple[Source, ...]
    matched_embedding_types: tuple[Kind, ...]
    exact_match_fields: tuple[str, ...]
    matched_relationships: tuple[RelationshipEvidence, ...]
    summary_reasons: tuple[str, ...] = Field(max_length=6)


class RetrievalResult(EntitySummary):
    score: float = Field(ge=0)
    score_breakdown: ScoreBreakdown | None
    explanation: Explanation
    matched_embedding_types: tuple[Kind, ...]
    relationship_only: bool


class RetrievalResponse(Contract):
    query: str
    mode: Mode
    results: tuple[RetrievalResult, ...]
    total_candidates_considered: int | None = None
    returned_count: int
    degraded: bool
    warnings: tuple[str, ...]
    scoring_policy_version: str
    model_id: str | None = None
    model_revision: str | None = None
    preprocessing_version: str | None = None
    elapsed_ms: float
    stage_elapsed_ms: dict[str, float] = Field(default_factory=dict)


class RelatedEntitiesRequest(Contract):
    entity_type: Entity
    entity_id: Id
    relationship_types: tuple[str, ...] | None = Field(default=None, max_length=10)
    target_entity_types: tuple[Entity, ...] | None = Field(default=None, max_length=3)
    depth: Literal[1] = 1
    limit: int = Field(default=20, ge=1, le=50)


class RelatedEntitiesResponse(Contract):
    results: tuple[RetrievalResult, ...]
    returned_count: int
    scoring_policy_version: str


class RetrievalServiceInfo(Contract):
    ready: bool
    default_mode: Mode
    vector_available: bool
    keyword_available: bool
    relationship_available: bool
    scoring_policy_version: str
    last_error_code: str | None = None
    last_error_message: str | None = None
