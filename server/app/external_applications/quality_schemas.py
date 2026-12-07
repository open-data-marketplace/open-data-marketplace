"""Domain-scoped quality mappings and restricted shared-run responses."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.source_systems.model import SourceQualityMetrics, SourceSystemSyncStatus


class QualityMapping(BaseModel):
    catalog_name: str
    catalog_asset_id: int
    source_system_id: int
    target_source_system_id: int
    datasource_id: str | None
    datasource_name: str | None
    status: Literal["included", "excluded"]
    label: Literal["Included in scans", "Excluded from scans"]


class QualityMappingPage(BaseModel):
    domain_id: int
    items: list[QualityMapping]
    total: int
    offset: int
    limit: int


class QualityScanSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    catalog_name: str = Field(min_length=1, max_length=255)


class ApplicationQualityScope(BaseModel):
    # The queue retains authority and the exact datasource selection, not a second mapping registry.
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["application_quality"] = "application_quality"
    application_id: int = Field(gt=0)
    credential_id: int = Field(gt=0)
    domain_id: int = Field(gt=0)
    catalog_asset_id: int = Field(gt=0)
    catalog_name: str = Field(min_length=1, max_length=255)
    source_system_id: int = Field(gt=0)
    target_source_system_id: int = Field(gt=0)
    datasource_id: str = Field(min_length=1, max_length=255)
    scope_revision: str = Field(min_length=64, max_length=64)


class QualityScanJob(BaseModel):
    # Raw configuration, diagnostics and lease material never cross the application API boundary.
    id: int
    status: SourceSystemSyncStatus
    status_url: str
    catalog_name: str
    catalog_asset_id: int
    source_system_id: int
    target_source_system_id: int
    datasource_id: str
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    metrics: SourceQualityMetrics = Field(default_factory=SourceQualityMetrics)
    error_code: Literal["QUALITY_SCAN_FAILED", "SCAN_CANCELLED"] | None = None
