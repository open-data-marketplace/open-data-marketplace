"""Validated confidentiality metadata contracts; effective levels are never stored."""

from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.classifications.definitions import ClassificationTargetType

Identity = Annotated[int, Field(gt=0, le=9223372036854775807)]
ReferenceIdentity = Annotated[int, Field(gt=0, le=2147483647)]


class TargetReference(BaseModel):
    # Stable IDs distinguish entities whose names or scopes may change.
    model_config = ConfigDict(extra="forbid", frozen=True)
    target_type: ClassificationTargetType
    target_id: Identity

    def __hash__(self) -> int:
        # Shared graph nodes deduplicate by the stable polymorphic identity.
        return hash((self.target_type, self.target_id))


class ClassificationResponse(BaseModel):
    # The centrally managed catalogue is read-only to ordinary application callers.
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    name: str
    rank: int
    description: str | None


class AssignmentCreate(TargetReference):
    # The authenticated service supplies creator, timestamps and concurrency metadata.
    classification_id: ReferenceIdentity


class AssignmentPatch(BaseModel):
    # Changing scope or attribution requires a separate assignment, never a disguised edit.
    model_config = ConfigDict(extra="forbid")
    classification_id: ReferenceIdentity


class AssignmentResponse(TargetReference):
    # Row versions expose the token required by the existing If-Match contract.
    model_config = ConfigDict(from_attributes=True, extra="forbid", frozen=True)
    id: int
    classification_id: int
    classification: ClassificationResponse
    created_by: int
    row_version: int
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def utc_timestamp(cls, value: datetime) -> datetime:
        # Communicate the shared UTC-naive MySQL timestamp convention explicitly to API clients.
        return (
            value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        )


class ClassificationAssignmentPage(BaseModel):
    # Visibility is applied before both pagination and counting.
    items: list[AssignmentResponse]
    total: int
    offset: int
    limit: int


class EffectiveLevel(BaseModel):
    # UNCLASSIFIED has no persisted reference ID or rank in the four-level hierarchy.
    model_config = ConfigDict(frozen=True)
    code: str
    rank: int | None


class ClassificationTargetSummary(TargetReference):
    # Readable source context is projected in bulk, without changing assignment request fields.
    target_name: str | None = None
    asset_type: str | None = None


class InheritanceSource(ClassificationTargetSummary):
    # Each source has one deterministic supported path, without private entity names.
    classification: EffectiveLevel
    path: list[ClassificationTargetSummary]


class EffectiveClassification(TargetReference):
    # Redaction protects private CDE identities without weakening the effective label.
    direct_classification: EffectiveLevel | None
    direct_assignment_id: int | None
    effective_classification: EffectiveLevel
    is_inherited: bool
    inherited_from: list[InheritanceSource]
    sources_redacted: bool = False
    sources_truncated: bool = False


class BatchRequest(BaseModel):
    # Bound overview work before graph traversal; duplicates reuse the same calculation.
    model_config = ConfigDict(extra="forbid")
    targets: list[TargetReference] = Field(min_length=1, max_length=100)


class ImpactRequest(TargetReference):
    # Explicit null previews removal; omitting the proposed decision remains a validation error.
    classification_id: ReferenceIdentity | None = Field(
        description="A fixed classification ID, or null to preview removal of the direct assignment."
    )
    sample_limit: int = Field(default=25, ge=1, le=100)


class ImpactChange(ClassificationTargetSummary):
    # Only effective-level changes count, even when explanation paths would change.
    previous: EffectiveLevel
    proposed: EffectiveLevel


class ImpactResponse(BaseModel):
    # Graph limits fail explicitly rather than reporting a misleading partial total.
    total: int
    counts_by_type: dict[ClassificationTargetType, int]
    sample: list[ImpactChange]
    sample_truncated: bool
    operation: Literal["replace_direct"] = "replace_direct"


class ClassificationPropagationSummary(TargetReference):
    # Counts describe current reachable targets, not effective-level changes under a proposal.
    classification: EffectiveLevel
    total: int
    counts_by_type: dict[str, int]


class ClassificationStatistic(ClassificationResponse):
    # Counts include readable, non-archived entities at this exact effective level.
    effective_count: int


class ClassificationDiscoveryFilters(BaseModel):
    # SQL filters apply to the complete classified set, never a single client-side page.
    model_config = ConfigDict(extra="forbid")
    mode: Literal["effective", "direct"] = "effective"
    classification_origin: Literal["all", "direct", "inherited"] = "all"
    search: str = Field(default="", max_length=255)
    entity_type: (
        Literal["data_asset", "data_product", "critical_data_element", "tag"] | None
    ) = None
    content_types: list[
        Literal["data_asset", "data_product", "critical_data_element", "tag"]
    ] = Field(default_factory=list, max_length=4)
    domain_ids: list[Identity] = Field(default_factory=list, max_length=100)
    source_system_ids: list[Identity] = Field(default_factory=list, max_length=100)
    owner_ids: list[Identity] = Field(default_factory=list, max_length=100)
    asset_types: list[str] = Field(default_factory=list, max_length=50)
    sort: Literal["updated", "name-asc", "name-desc"] = "updated"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=100)
