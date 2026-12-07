"""Separate logical kinds prevent overlapping Entity and Attribute IDs being confused."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

LogicalKind = Literal["logical_entity", "logical_attribute"]


class CollectionMappingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    logical_model_id: int = Field(gt=0, strict=True)


class LogicalCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    business_term_id: int = Field(gt=0)
    logical_kind: LogicalKind
    logical_id: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=1000)


class LogicalCandidateBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    suggestions: list[LogicalCandidate] = Field(max_length=100)


class CollectionSuggestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    business_term_id: int
    logical_entity_id: int | None
    logical_attribute_id: int | None
    reason: str
    term_context: dict[str, object]
    logical_context: dict[str, object]
    status: Literal["pending", "accepted", "declined"]
    reviewer_id: int | None
    decided_at: datetime | None


class CollectionAnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    requester_id: int
    glossary_id: int
    logical_model_id: int
    status: Literal["queued", "running", "completed", "incomplete", "failed"]
    scope_context: dict[str, object]
    prompt_version: str
    model_identifier: str
    provider: str
    term_count: int
    concept_count: int
    total_batches: int
    completed_batches: int
    failed_batches: int
    failure_code: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    suggestions: list[CollectionSuggestionRead] = Field(default_factory=list)
