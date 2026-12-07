"""The application contract separates server identity, publication decisions and catalog details."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from app.data_products.compatibility_model import CompatibilityStatus
from app.data_products.compatibility_schemas import ProductCompatibilityResponse
from app.data_products.publication_schemas import VERSION_PATTERN
from app.data_products.status import DataProductStatus


class ApplicationProductOwner(BaseModel):
    id: int
    username: str
    email: str
    firstname: str
    lastname: str
    display_name: str | None
    is_disabled: bool


class ApplicationProductSummary(BaseModel):
    id: int
    family_id: int
    family_public_id: str
    environment: str
    major_version: int
    predecessor_id: int | None
    name: str
    description: str
    type: str
    update_frequency: str
    status: DataProductStatus
    current_published_version: str | None
    domain_id: int
    domain_name: str
    owner: ApplicationProductOwner
    ownership_acknowledged: bool
    certification_status: bool
    last_updated: datetime


class ApplicationProductPage(BaseModel):
    domain_id: int
    items: list[ApplicationProductSummary]
    total: int
    offset: int
    limit: int


class ApplicationProductAsset(BaseModel):
    id: int
    name: str
    description: str | None
    qualified_name: str | None
    kind: str
    status: str
    scan_eligible: bool


class ApplicationProductRelease(BaseModel):
    id: int
    version: str
    declaration_yaml: str
    created_at: datetime


class ApplicationProductDetail(ApplicationProductSummary):
    # Engineering consumers need scan health and its cause independently of publication state.
    compatibility_status: CompatibilityStatus
    review_score: float | None = Field(
        ge=1.0,
        le=10.0,
        description="Advisory average for the current Data Product revision on a 1.0–10.0 scale; null until its review is completed.",
    )
    compatibility: ProductCompatibilityResponse
    assets: list[ApplicationProductAsset]
    current_release: ApplicationProductRelease | None = None


class ApplicationPublicationAuthority(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_id: int = Field(gt=0)
    credential_id: int = Field(gt=0)


class ApplicationDeclarationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    declaration: dict[str, JsonValue] | str = Field(
        description=(
            "ODPS 1.1.0 JSON object or safe YAML, omitting id. The server assigns "
            "family identity on creation and resolves it from the numeric Product path "
            "on updates. Only table mappings are accepted; the token determines the Data Domain."
        )
    )


class ApplicationCreateRequest(ApplicationDeclarationRequest):
    confirmed: Literal[True]


class ApplicationValidationRequest(ApplicationDeclarationRequest):
    expected_current_version: str | None = Field(
        default=None, pattern=VERSION_PATTERN, max_length=64
    )
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class ApplicationUpdateRequest(ApplicationValidationRequest):
    confirmed: Literal[True]


class ApplicationProductResult(BaseModel):
    message: str
    outcome: Literal["ownership_pending", "published", "existing"]
    data_product: ApplicationProductDetail
    release_id: int | None = None
    published_version: str | None = None
    created_new_major: bool = False
