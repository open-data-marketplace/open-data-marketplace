"""Application administration shares credential lifetime rules, never MCP configuration."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.external_agents.schemas import ExternalAgentTokenExpiryUpdate

ScanPermission = Literal[
    "catalog_scan_scope_read",
    "catalog_scan_submit",
    "catalog_scan_job_read",
    "data_quality_mapping_read",
    "data_quality_scan_submit",
    "data_quality_scan_job_read",
    "data_quality_check_read",
    "data_quality_check_create",
    "data_quality_result_read",
    "data_quality_result_publish",
]


class ExternalApplicationConfiguration(BaseModel):
    # Only the administrator can choose accountable domain and enabled state; access is server-defined.
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=4000)
    domain_id: int = Field(gt=0)
    enabled: bool = True
    scan_permissions: list[ScanPermission] = Field(default_factory=list, max_length=10)


class ExternalApplicationTokenRead(BaseModel):
    # The inventory contains no digest or recoverable secret.
    model_config = ConfigDict(from_attributes=True)
    id: int
    token_prefix: str
    created_by_id: int
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ExternalApplicationTokenCreated(ExternalApplicationTokenRead):
    # Only generation and rotation disclose a plaintext credential.
    token: str


class ExternalApplicationTokenCreate(ExternalAgentTokenExpiryUpdate):
    # Reuse the exact timezone-aware future-or-permanent lifetime contract used for agent credentials.
    pass


class ExternalApplicationRead(BaseModel):
    # A removed domain is visible as configuration work and never becomes global authority.
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str
    domain_id: int | None
    enabled: bool
    scan_permissions: list[ScanPermission] = Field(default_factory=list)
    access: Literal["data_product_publication"] = "data_product_publication"
    tokens: list[ExternalApplicationTokenRead]
    created_at: datetime
    updated_at: datetime
