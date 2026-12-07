"""Read-only publication context keeps creation, release evidence and live state separate."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.data_products.publication_schemas import Channel, ReleaseProvenance
from app.data_products.status import DataProductStatus


class PublicationActor(BaseModel):
    kind: Literal["user", "external_agent", "external_application"]
    id: int
    name: str | None


class ProductMajorSummary(BaseModel):
    id: int
    name: str
    major_version: int
    environment: str
    predecessor_id: int | None
    current_published_version: str | None
    status: DataProductStatus
    is_viewing: bool = False
    is_latest_major: bool = False


class PublicationReleaseSummary(BaseModel):
    id: int
    data_product_id: int
    version: str
    published_at: datetime
    publisher: PublicationActor | None
    channel: Channel
    provenance: ReleaseProvenance | None
    change_summary: list[str] = Field(default_factory=list)
    compatibility: str


class PublicationReleaseSummaryPage(BaseModel):
    items: list[PublicationReleaseSummary]
    total: int
    offset: int
    limit: int


class NextMajorCandidate(BaseModel):
    version: str
    family_id: int
    predecessor_id: int
    available: bool
    reason: str | None


class PublicationPermissions(BaseModel):
    can_manage: bool
    can_publish: bool
    can_create_major: bool
    managed_version: bool


class ProductPublicationDetail(BaseModel):
    data_product_id: int
    family_id: int
    family_public_id: str
    major_version: int
    environment: str
    predecessor_id: int | None
    publication_method: Literal["steward_ui", "programmatic"]
    creation_method_known: bool
    creation_actor: PublicationActor | None
    current_release: PublicationReleaseSummary | None
    siblings: list[ProductMajorSummary]
    next_major: NextMajorCandidate
    permissions: PublicationPermissions


class DeclarationSection(BaseModel):
    key: str
    label: str
    line: int = Field(ge=1)


class PublicationCheck(BaseModel):
    key: str
    label: str
    status: Literal["passed", "failed", "unknown", "initial", "new_major"]
    detail: str | None = None


class ReleaseYamlResponse(BaseModel):
    release: PublicationReleaseSummary
    yaml_text: str | None
    generated: bool
    source_label: str
    filename: str
    unavailable_reason: str | None
    is_current: bool
    read_only: Literal[True] = True
    sections: list[DeclarationSection]
    checks: list[PublicationCheck]
    checks_label: Literal["Checks at publication"] = "Checks at publication"


class AssetMajorMembership(BaseModel):
    asset_id: int
    siblings: list[ProductMajorSummary]


class ProductAssetMemberships(BaseModel):
    items: list[AssetMajorMembership]
