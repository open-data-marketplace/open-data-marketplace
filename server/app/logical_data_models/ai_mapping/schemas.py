"""Strict, namespace-aware physical mapping contracts."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.glossaries.collection_mapping.schemas import LogicalKind


class PhysicalMappingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id: int = Field(gt=0, strict=True)


class PhysicalCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    logical_kind: LogicalKind
    logical_id: int = Field(gt=0)
    asset_id: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=1000)


class PhysicalCandidateBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    suggestions: list[PhysicalCandidate] = Field(max_length=100)


class PhysicalSuggestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    logical_entity_id: int | None
    logical_attribute_id: int | None
    asset_id: int
    reason: str
    logical_context: dict[str, object]
    asset_context: dict[str, object]
    status: Literal["pending", "accepted", "declined"]
    reviewer_id: int | None
    decided_at: datetime | None


class PhysicalAnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    requester_id: int
    logical_model_id: int
    asset_id: int
    status: Literal["queued", "running", "completed", "incomplete", "failed"]
    scope_context: dict[str, object]
    prompt_version: str
    model_identifier: str
    provider: str
    concept_count: int
    asset_count: int
    total_batches: int
    completed_batches: int
    failed_batches: int
    failure_code: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    suggestions: list[PhysicalSuggestionRead] = Field(default_factory=list)


class PhysicalMappingAccess(BaseModel):
    # Existing proposal history and safe-stop declines retain their original governance authority.
    can_read: bool = False
    can_manage: bool
