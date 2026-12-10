"""Application administration shares credential lifetime rules, never MCP configuration."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.external_agents.schemas import ExternalAgentTokenExpiryUpdate
from app.external_applications.permission_catalogue import (
    AVAILABLE_PERMISSIONS,
    validate_permissions,
)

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
    # The complete deployed catalogue must fit; adding a supported capability cannot exceed a stale fixed limit.
    api_permissions: list[str] | None = Field(
        default=None,
        max_length=len(AVAILABLE_PERMISSIONS),
        description="Complete API catalogue selection. On update, omission or null preserves existing catalogue permissions; [] revokes them. Separately managed per-source Manual Asset grants are preserved.",
    )

    @model_validator(mode="after")
    def checked_api_permissions(self) -> "ExternalApplicationConfiguration":
        # A complete grant selection cannot be mixed with the legacy partial scan update.
        if self.api_permissions is not None:
            if "scan_permissions" in self.model_fields_set:
                raise ValueError("Use api_permissions or scan_permissions, not both")
            self.api_permissions = validate_permissions(self.api_permissions)
        return self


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
    api_permissions: list[str] = Field(default_factory=list)
    access: Literal["data_product_publication"] = Field(
        default="data_product_publication",
        deprecated=True,
        description="Legacy label only; api_permissions is the authoritative access selection.",
    )
    tokens: list[ExternalApplicationTokenRead]
    created_at: datetime
    updated_at: datetime
