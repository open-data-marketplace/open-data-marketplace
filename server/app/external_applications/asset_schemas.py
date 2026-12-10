"""Safe catalog identities and direct Product allocation for application publishers."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.assets.model import AssetStatus
from app.assets.schemas import AssetDescription
from app.data_products.status import DataProductStatus


class ApplicationAssetFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_system_id: int | None = Field(default=None, gt=0)
    catalog_id: int | None = Field(
        default=None, gt=0, description="Discovered catalog ID returned by scan-scope."
    )
    parent_asset_id: int | None = Field(default=None, gt=0)
    asset_type: str | None = Field(default=None, min_length=1, max_length=100)
    asset_types: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list,
        max_length=20,
        description="Repeat this parameter for multiple type codes. Types are ORed; other filters, including asset_type, intersect this selection.",
    )
    search: str = Field(
        default="",
        max_length=255,
        description="Literal case- and accent-insensitive search in technical name, display name and description.",
    )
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
    data_owner_id: int | None = None
    data_owner_since: datetime | None = None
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


class ApplicationAssetDescriptionUpdate(BaseModel):
    # A description grant cannot smuggle an ownership or technical metadata change.
    model_config = ConfigDict(extra="forbid")
    description: AssetDescription | None


class ApplicationAssetOwnershipUpdate(BaseModel):
    # Null clears only this explicit assignment; normal inheritance remains a read-time rule.
    model_config = ConfigDict(extra="forbid")
    data_owner_id: int | None = Field(gt=0)


class ApplicationAssetMetadataRead(BaseModel):
    # Report explicit ownership without disclosing personal account metadata.
    id: int
    description: str | None
    data_owner_id: int | None
    data_owner_since: datetime | None
    updated_at: datetime
