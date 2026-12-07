"""Application scan responses contain only authorized identities and committed outcomes."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.external_applications.scan_model import MetadataOutcome
from app.source_systems.model import SourceSystemSyncStatus


class ScanScopeItem(BaseModel):
    # Policy identifiers explain freshness without exposing rules, delegations or connection settings.
    source_system_id: int
    source_system_name: str
    catalog_id: int
    catalog_name: str
    qualified_name: str
    effective_domain_id: int
    scan_eligible: Literal[True] = True
    source_policy_id: int
    source_policy_version: int
    group_policy_id: int | None = None
    group_policy_version: int | None = None
    scope_revision: str
    last_observed_at: datetime
    live_existence_verified: Literal[False] = False


class ScanScopePage(BaseModel):
    # Counts and pagination are calculated only after authorization filtering.
    domain_id: int
    items: list[ScanScopeItem]
    total: int
    offset: int
    limit: int


class CatalogScanSubmit(BaseModel):
    # Clients select one previously authorized catalog, never executable discovery options.
    model_config = ConfigDict(extra="forbid", strict=True)
    source_system_id: int = Field(gt=0)
    catalog_id: int = Field(gt=0)
    expected_scope_revision: str = Field(min_length=1, max_length=128)


class CatalogScanCounts(BaseModel):
    # Every value comes from committed worker transactions, never a provider estimate.
    assets_created: int = 0
    assets_updated: int = 0
    assets_unchanged: int = 0
    tables_discovered: int = 0
    views_discovered: int = 0
    columns_discovered: int = 0
    assets_marked_missing: int = 0


class CatalogScanMetadata(BaseModel):
    # Metadata completeness remains independent of optional lineage collection.
    outcome: MetadataOutcome
    target_observed: bool
    complete: bool
    counts: CatalogScanCounts


class CatalogScanLineage(BaseModel):
    # Provider labels and arbitrary diagnostic payloads never cross the application boundary.
    status: Literal[
        "disabled",
        "success",
        "partial",
        "unsupported",
        "unavailable",
        "permission_denied",
        "cancelled",
        "error",
    ]
    complete: bool = False


class CatalogScanReadiness(BaseModel):
    # Readiness certifies only this job's completed catalog scope, not a future declaration.
    ready_for_publication_validation: bool
    assessed_at: datetime | None
    basis: Literal["completed_job_catalog_scope"] = "completed_job_catalog_scope"
    publication_validation_required: Literal[True] = True


class CatalogScanJob(BaseModel):
    # Submission-only feedback is absent from ordinary historical reads.
    submission_id: int | None = None
    submission_outcome: Literal["created", "coalesced", "replayed"] | None = None
    submission_message: str | None = None

    # This is an allowlist, deliberately independent of the source-administrator run schema.
    id: UUID
    status: SourceSystemSyncStatus
    status_url: str
    source_system_id: int
    catalog_id: int
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    metadata: CatalogScanMetadata
    lineage: CatalogScanLineage
    readiness: CatalogScanReadiness
    error_code: str | None = None
