"""Strict provider contracts and refreshable review responses."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class MappingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    asset_id: int = Field(gt=0)


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    business_term_id: int = Field(gt=0)
    asset_id: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=1000)


class CandidateBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    suggestions: list[Candidate] = Field(max_length=100)


class SuggestionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    business_term_id: int
    asset_id: int
    reason: str
    term_context: dict[str, object]
    asset_context: dict[str, object]
    status: Literal["pending", "accepted", "declined"]
    reviewer_id: int | None
    decided_at: datetime | None


class AnalysisRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    requester_id: int
    glossary_id: int
    asset_id: int
    status: Literal["queued", "running", "completed", "incomplete", "failed"]
    scope_context: dict[str, object]
    prompt_version: str
    model_identifier: str
    provider: str
    term_count: int
    asset_count: int
    total_batches: int
    completed_batches: int
    failed_batches: int
    failure_code: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None
    suggestions: list[SuggestionRead] = Field(default_factory=list)
