"""Safe catalog identities and direct Product allocation for application publishers."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.assets.model import AssetStatus
from app.data_products.status import DataProductStatus


class ApplicationAssetFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_system_id: int | None = Field(default=None, gt=0)
    catalog_id: int | None = Field(
        default=None, gt=0, description="Discovered catalog ID returned by scan-scope."
    )
    parent_asset_id: int | None = Field(default=None, gt=0)
    asset_type: str | None = Field(default=None, min_length=1, max_length=100)
    search: str = Field(default="", max_length=255)
    qualified_name: str | None = Field(default=None, min_length=1, max_length=700)
    product_usage: Literal["all", "unassigned", "assigned"] = "all"
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


class ApplicationAssetParent(BaseModel):
    id: int
    name: str
    asset_type: str
    qualified_name: str | None


class ApplicationAssetProduct(BaseModel):
    id: int
    family_public_id: str
    name: str
    major_version: int
    environment: str
    status: DataProductStatus
    current_published_version: str | None


class ApplicationAsset(BaseModel):
    id: int
    name: str
    description: str | None
    asset_type: str
    qualified_name: str | None
    source_system_id: int | None
    effective_domain_id: int
    status: AssetStatus
    scan_eligible: bool
    first_discovered_at: datetime | None
    last_seen_at: datetime | None
    metadata_updated_at: datetime | None
    parents: list[ApplicationAssetParent] = Field(default_factory=list)
    parents_total: int = 0
    products: list[ApplicationAssetProduct] = Field(default_factory=list)
    products_total: int = 0
    family_claimed: bool
    claimed_family_public_id: str | None
    programmatic_publication_eligible: bool
    publication_blockers: list[str]
    available_for_new_product: bool


class ApplicationAssetPage(BaseModel):
    domain_id: int
    items: list[ApplicationAsset]
    total: int
    offset: int
    limit: int
