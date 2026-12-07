from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.application_domains.responsibility import TechnicalResponsibilityRole
from app.application_domains.schemas import UserApplicationDomainResponsibilitySummary
from app.assets.model import AssetStatus
from app.data_products.status import DataProductStatus
from app.users.password_policy import LocalPassword
from app.users.roles import PlatformRole


class DBModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Keep account inputs within stored limits; admin-created names remain optional.
    username: str = Field(min_length=1, max_length=255)
    password: LocalPassword
    email: str = Field(max_length=255)
    firstname: str = Field(default="", max_length=255)
    lastname: str = Field(default="", max_length=255)


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=255)
    firstname: str = Field(min_length=1, max_length=255)
    lastname: str = Field(min_length=1, max_length=255)
    email: str = Field(max_length=255)
    password: LocalPassword
    password_confirmation: str

    @model_validator(mode="after")
    def passwords_match(self) -> Self:
        if self.password != self.password_confirmation:
            raise ValueError("Passwords do not match")
        return self


class LoginRequest(BaseModel):
    username: str
    password: str


class UserDomainResponsibilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    domain_id: int = Field(gt=0)
    role: Literal["steward", "lead_data_steward", "data_domain_owner"]


class UserDomainReference(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class UserDomainResponsibilitySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: Literal["steward", "lead_data_steward", "data_domain_owner"]
    role_label: str
    description: str
    domain: UserDomainReference


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=255)
    email: str = Field(max_length=255)
    firstname: str | None = Field(default=None, max_length=255)
    lastname: str | None = Field(default=None, max_length=255)
    password: LocalPassword | None = None
    # Normal users prove their local credential; enabled administrators can recover accounts.
    current_password: str | None = Field(default=None, repr=False)
    role: PlatformRole | None = None
    roles_and_responsibilities: list[UserDomainResponsibilityInput] | None = None
    is_disabled: bool | None = None

    @model_validator(mode="after")
    def require_explicit_account_status(self) -> Self:
        # Omission preserves access; clearing a suspension must be an explicit boolean.
        if "is_disabled" in self.model_fields_set and self.is_disabled is None:
            raise ValueError("Account status must be true or false")
        return self


class UserStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Status-only actions must not overwrite the user's profile or responsibilities.
    is_disabled: bool


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    firstname: str
    lastname: str
    email: str
    role: PlatformRole
    is_disabled: bool = Field(
        description="Whether an administrator has disabled this account."
    )
    last_login_at: datetime | None = Field(
        default=None,
        description="UTC date and time of the user's most recent successful sign-in.",
    )
    roles_and_responsibilities: list[UserDomainResponsibilitySummary]


class AuthenticatedUser(UserResponse):
    # Only the signed-in account receives its personal landing destination.
    start_domain_id: int | None = Field(
        default=None, validation_alias="effective_start_domain_id"
    )


class StartPagePreference(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Null selects Marketplace Home, while a positive ID selects a Data Domain.
    start_domain_id: int | None = Field(gt=0, strict=True)


class ManagedTechnicalResponsibility(BaseModel):
    # The assigned scope is a Source System for Application Owners and an Application Domain otherwise.
    role: TechnicalResponsibilityRole
    role_label: str
    scope_id: int
    scope_name: str


class ManagedUserResponse(UserResponse):
    technical_responsibilities: list[ManagedTechnicalResponsibility] = Field(
        default_factory=list
    )
    owned_data_product_count: int = Field(
        default=0,
        ge=0,
        description="Data Products for which this user is the current assigned owner.",
    )
    open_issue_count: int = Field(
        ge=0,
        description="Non-closed Data Issues assigned to this user as confirmed owner.",
    )


class ManagedUserPage(BaseModel):
    # Counts describe the filtered directory independently of the current page.
    items: list[ManagedUserResponse]
    total: int
    catalogue_total: int
    offset: int
    limit: int


class UserIdentity(BaseModel):
    # Shared identities identify catalogue owners without exposing account details.
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    firstname: str
    lastname: str


class UserOwnerOption(BaseModel):
    id: int
    display_name: str
    email: str


class UserOwnerOptionsPage(BaseModel):
    items: list[UserOwnerOption]
    total: int


class UserProfileDetail(UserIdentity):
    # Only the account holder or an administrator can read account metadata.
    display_name: str
    email: str | None
    role: PlatformRole | None
    is_disabled: bool | None
    last_login_at: datetime | None = None
    updated_at: datetime | None


class UserResponsibilityDetail(BaseModel):
    id: int
    role: Literal["steward", "lead_data_steward", "data_domain_owner"]
    role_label: str
    description: str
    domain: UserDomainReference


class UserDataProductSummary(BaseModel):
    id: int
    name: str
    domain: UserDomainReference
    type: Literal["source-system aligned", "subject-oriented", "use case-specific"]
    status: DataProductStatus
    last_updated: datetime


class UserUseCaseSummary(BaseModel):
    id: int
    name: str
    ownership_role: Literal["owner"]
    domain: UserDomainReference
    status: Literal["proposed", "active", "retired"]
    updated_at: datetime


class UserDataAssetSummary(BaseModel):
    id: int
    name: str
    display_name: str | None
    asset_type_id: int
    asset_type_name: str
    domain: UserDomainReference | None
    data_product_id: int | None
    data_product_name: str | None
    source_system_id: int | None
    source_system_name: str | None
    status: AssetStatus
    updated_at: datetime


class UserGlossarySummary(BaseModel):
    id: int
    name: str
    domain: UserDomainReference
    status: Literal["public", "private"]


class UserBusinessTermSummary(BaseModel):
    id: int
    name: str
    status: Literal["draft", "published"]
    archived: bool
    glossary_id: int
    glossary_name: str
    domain: UserDomainReference
    updated_at: datetime


class UserSourceSystemSummary(BaseModel):
    id: int
    name: str
    source_type: str
    is_active: bool
    ownership_role: Literal["application_owner"]
    updated_at: datetime


class PreviewCollection[PreviewItem](BaseModel):
    items: list[PreviewItem]
    total: int


class UserDetailResponse(BaseModel):
    # Application-domain accountability is presented independently of data-domain governance.
    application_domain_responsibilities: list[
        UserApplicationDomainResponsibilitySummary
    ] = Field(default_factory=list)
    user: UserProfileDetail
    roles_and_responsibilities: PreviewCollection[UserResponsibilityDetail]
    data_products: PreviewCollection[UserDataProductSummary]
    use_cases: PreviewCollection[UserUseCaseSummary]
    data_assets: PreviewCollection[UserDataAssetSummary]
    glossaries: PreviewCollection[UserGlossarySummary]
    business_terms: PreviewCollection[UserBusinessTermSummary]
    source_systems: PreviewCollection[UserSourceSystemSummary]


UserOwnedEntityCollection = Literal[
    "data-products",
    "use-cases",
    "data-assets",
    "glossaries",
    "business-terms",
    "source-systems",
]


class UserOwnedEntitySummary(BaseModel):
    id: int
    name: str
    category: str | None
    status: str | None
    context: str | None
    updated_at: datetime | None
    archived: bool | None


class UserOwnedEntityPage(BaseModel):
    collection: UserOwnedEntityCollection
    items: list[UserOwnedEntitySummary]
    total: int
    offset: int
    limit: int
