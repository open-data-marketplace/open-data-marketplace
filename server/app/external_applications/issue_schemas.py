"""Bounded application Issue discovery and server-scoped intake contracts."""

from pydantic import BaseModel, Field

from app.data_issues.schemas import (
    Category,
    EvidenceRead,
    IssueIntakeFields,
    IssueListItem,
    IssueStatus,
    Severity,
)
from app.external_applications.catalog_schemas import ApplicationSearch


class ApplicationIssueCreate(IssueIntakeFields):
    # Application credentials determine the accountable domain; callers cannot redirect intake.
    pass


class ApplicationIssueFilters(ApplicationSearch):
    # Filters intersect visible Issues before counting or paging.
    status: IssueStatus | None = None
    category: Category | None = None
    severity: Severity | None = None
    priority: Severity | None = None


class ApplicationIssuePage(BaseModel):
    # Stable ID ordering supports bounded automation without personal work-queue semantics.
    domain_id: int
    total: int
    offset: int
    limit: int
    items: list[IssueListItem] = Field(default_factory=list)


class ApplicationEvidencePage(BaseModel):
    # Evidence is independently filtered for public revisions and scoped quality results.
    issue_id: int
    domain_id: int
    total: int
    offset: int
    limit: int
    items: list[EvidenceRead] = Field(default_factory=list)
