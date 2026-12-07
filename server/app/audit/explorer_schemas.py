"""Bounded investigation contracts over existing append-only audit evidence."""

from datetime import UTC, datetime, timedelta
from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from app.audit.schemas import AuditActorKind, AuditLogEntry
from app.audit.vocabulary import (
    AuditOperation,
    AuditOutcome,
    AuditSource,
    AuditSubjectType,
)


class AuditSearch(BaseModel):
    # One filter contract is shared by search, statistics and authorized export.
    q: str = Field(default="", max_length=255)
    subject_type: AuditSubjectType | None = None
    subject_id: str | None = Field(default=None, max_length=255, min_length=1)
    actor_kind: AuditActorKind | None = None
    actor_id: str | None = Field(default=None, max_length=64, min_length=1)
    operation: AuditOperation | None = None
    source: AuditSource | None = None
    outcome: AuditOutcome | None = None
    data_domain_id: int | None = Field(default=None, ge=1)
    application_domain_id: int | None = Field(default=None, ge=1)
    date_from: datetime | None = None
    date_to: datetime | None = None

    @field_validator("date_from", "date_to")
    @classmethod
    def utc_dates(cls, value: datetime | None) -> datetime | None:
        # Wall-clock dates without an offset would make investigations depend on server timezone.
        if value is not None and value.tzinfo is None:
            raise ValueError("Include a timezone offset in audit dates")
        return value.astimezone(UTC) if value is not None else None

    @model_validator(mode="after")
    def valid_window(self) -> Self:
        # Require typed identities and a bounded, forward-moving investigation period.
        if self.subject_id and not self.subject_type:
            raise ValueError("Select a subject type when filtering by subject ID")
        if self.actor_id and not self.actor_kind:
            raise ValueError("Select an actor type when filtering by actor ID")
        end = self.date_to or datetime.now(UTC)
        start = self.date_from or end - timedelta(days=30)
        if end <= start or end - start > timedelta(days=366):
            raise ValueError(
                "Choose a date range of at most 366 days with start before end"
            )
        return self


class AuditSubjectOption(BaseModel):
    # Discovery uses the backend's canonical vocabulary, never frontend aliases.
    value: AuditSubjectType
    label: str


class AuditSubjectLink(BaseModel):
    # IDs survive deletion; display names are current labels, not historical snapshots.
    subject_type: AuditSubjectType
    subject_id: str
    relationship: Literal["primary", "related", "affected"]
    display_name: str | None = None


class AuditExplorerEntry(AuditLogEntry):
    # Existing receipt fields remain available alongside bounded display enrichment.
    subject_label: str | None = None
    actor_label: str
    subjects: list[AuditSubjectLink]


class AuditStatistics(BaseModel):
    # Counts are aggregated by SQL over the complete filtered snapshot, not a downloaded page.
    event_count: int
    subjects_changed: int
    unique_actors: int
    latest_event_at: datetime | None

    @field_validator("latest_event_at")
    @classmethod
    def utc_timestamp(cls, value: datetime | None) -> datetime | None:
        # MySQL retains UTC without an offset; clients must receive an explicit UTC instant.
        return value.replace(tzinfo=UTC) if value is not None else None


class AuditExplorerPage(BaseModel):
    # The snapshot token also allows statistics and exports to use the exact same ceiling.
    filters: AuditSearch
    items: list[AuditExplorerEntry]
    statistics: AuditStatistics
    next_cursor: str | None
    snapshot: str
    date_from: datetime
    date_to: datetime


class AuditPageSearch(AuditSearch):
    # Paging controls are validated alongside the same investigation filters.
    cursor: str | None = Field(default=None, max_length=4096)
    limit: int = Field(default=25, ge=1, le=100)


class AuditSnapshotSearch(AuditSearch):
    # Statistics and export can pin themselves to the current results.
    snapshot: str | None = Field(default=None, max_length=4096)


class AuditExportSearch(AuditSnapshotSearch):
    # The only export formats are safe CSV and structured JSON.
    format: Literal["csv", "json"] = "csv"
