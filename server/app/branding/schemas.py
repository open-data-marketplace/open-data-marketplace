"""Installation identity defaults and the public, deliberately narrow branding contract."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.core.identity import PRODUCT_NAME, PRODUCT_SHORT_NAME

Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
AssetId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
AssetKind = Literal["logo", "hero", "favicon"]


class BrandingValues(BaseModel):
    # New installations and restored profiles use the same neutral identity.
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    schema_version: Literal[1] = 1
    preset: Literal["orange", "blue", "teal", "purple", "slate"] = "blue"
    organization_name: Text = "Your organization"
    organization_short_name: Text = "your organization"
    application_name: Text = PRODUCT_SHORT_NAME
    browser_title: Text = PRODUCT_NAME
    logo_alt: Text = PRODUCT_NAME
    logo: AssetId | None = None
    favicon: AssetId | None = None
    hero: AssetId | None = None
    headline: Text = "Discover trusted data"
    introduction: Annotated[
        str, StringConstraints(strip_whitespace=True, max_length=1000)
    ] = "Find and reuse governed data products across your organization."
    focal_x: int = Field(default=100, ge=0, le=100)
    focal_y: int = Field(default=50, ge=0, le=100)
    overlay: int = Field(default=0, ge=0, le=80)


class BrandingUpdate(BrandingValues):
    # A stale editor must reload explicitly rather than replacing another administrator's work.
    revision: int = Field(ge=0)


class BrandingPublic(BrandingValues):
    revision: int = 0


class BrandingAdmin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current: BrandingPublic
    defaults: BrandingValues
    updated_at: datetime | None
    updated_by: int | None


class BrandingUpload(BaseModel):
    id: str
    kind: AssetKind
