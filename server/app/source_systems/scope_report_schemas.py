"""Source-authorized namespace reports, with explicit historical availability."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

ScopeReportStatus = Literal[
    "processing", "completed", "warning", "failed", "cancelled", "skipped", "unknown"
]
ScopeReportSort = Literal["started", "name", "status"]


class ScanScopeCounts(BaseModel):
    # NULL is unavailable evidence, never a measured zero.
    observed: int | None = None
    created: int | None = None
    updated: int | None = None
    unchanged: int | None = None
    marked_missing: int | None = None


class ScanScopeMilestone(BaseModel):
    # Only controlled checkpoint labels and recorded times are presented as phases.
    key: str
    label: str
    at: datetime


class ScanScopeReportItem(BaseModel):
    scope_id: str
    parent_scope_id: str | None
    kind: str
    name: str
    status: ScopeReportStatus
    started_at: datetime | None
    completed_at: datetime | None
    duration_seconds: float | None
    children_count: int
    counts: ScanScopeCounts
    direct_counts: ScanScopeCounts
    partial: bool
    missing_partial: bool
    missing_detection: str
    information: str
    explanation: str | None
    milestones: list[ScanScopeMilestone]
    received_by_type: dict[str, int]
    origin: Literal["retained", "legacy", "context"]


class ScanScopeReportPage(BaseModel):
    # Pagination counts siblings; child pages are loaded independently under the same filters.
    items: list[ScanScopeReportItem]
    total: int
    available: bool
    status_options: list[ScopeReportStatus]
    missing_assessed: bool = False
