"""Bounded application reads expose catalogue metadata and domain responsibility identities."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.business_terms.schemas import MAX_PROPERTIES, DefinitionText, TermProperty
from app.users.domain_responsibility import DomainResponsibilityRole


class ApplicationSearch(BaseModel):
    # Domain scope is taken from the authenticated application, never from query input.
    model_config = ConfigDict(extra="forbid")
    search: str = Field(
        default="",
        max_length=255,
        description="Literal case- and accent-insensitive substring search. Whitespace is trimmed.",
    )
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=100)


class ApplicationTermFilters(ApplicationSearch):
    # A Glossary filter narrows the already authorized public catalogue.
    glossary_id: int | None = Field(default=None, gt=0)


class ApplicationResponsibilityFilters(ApplicationSearch):
    # Roles identify responsibilities, without granting assignment or account-management authority.
    role: DomainResponsibilityRole | None = None


class ApplicationGlossary(BaseModel):
    # Explicit projections omit private catalogues and unrelated collection settings.
    id: int
    name: str
    description: str
    domain_id: int
    glossary_owner_id: int
    status: Literal["public"]
    glossary_parent_id: int | None


class ApplicationGlossaryPage(BaseModel):
    # Counts describe the visible filtered population before pagination.
    domain_id: int
    items: list[ApplicationGlossary]
    total: int
    offset: int
    limit: int


class ApplicationBusinessTerm(BaseModel):
    # Published projections never expose the separate working revision or private reference source.
    id: int
    glossary_id: int
    domain_id: int
    name: str
    definition: str
    business_term_owner_id: int
    version: int
    status: Literal["published"]


class ApplicationBusinessTermPage(BaseModel):
    # Terms retain their stable catalogue identity and bounded published content.
    domain_id: int
    items: list[ApplicationBusinessTerm]
    total: int
    offset: int
    limit: int


class ApplicationDomainResponsibilityPerson(BaseModel):
    # User IDs can be referenced by later workflows; account details and assignment-row IDs stay private.
    user_id: int
    display_name: str
    roles: list[DomainResponsibilityRole]


class ApplicationDomainResponsibilityPage(BaseModel):
    # One person can hold multiple responsibilities and appears once per page.
    domain_id: int
    items: list[ApplicationDomainResponsibilityPerson]
    total: int
    offset: int
    limit: int


class ApplicationGlossaryEdit(BaseModel):
    # Full replacement of this metadata projection cannot change privacy, ownership or hierarchy.
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    description: str


class ApplicationGlossaryCreate(ApplicationGlossaryEdit):
    # Domain and public visibility are server-owned; the responsible human is explicit.
    glossary_owner_id: int = Field(gt=0)


class ApplicationDraftTermCreate(BaseModel):
    # Creation always starts a draft; editing and publication require separate operations and grants.
    model_config = ConfigDict(extra="forbid")
    glossary_id: int = Field(gt=0)
    name: str = Field(min_length=1, max_length=255)
    definition: DefinitionText
    business_term_owner_id: int = Field(gt=0)
    status: Literal["draft"] = "draft"
    properties: list[TermProperty] = Field(
        default_factory=list, max_length=MAX_PROPERTIES
    )


class DraftTermCreationRead(BaseModel):
    # A creation receipt exposes this draft without changing either integration's existing read contracts.
    id: int
    glossary_id: int
    domain_id: int
    name: str
    definition: str
    business_term_owner_id: int
    status: Literal["draft"]
    version: int
    working_revision_id: int
    properties: list[TermProperty]


class ApplicationDraftTermRead(DraftTermCreationRead):
    # Application author attribution is unchanged for the existing API contract.
    creator_application_id: int


class AgentDraftTermRead(DraftTermCreationRead):
    # The human owner is separate from the independent agent that authored the first revision.
    creator_agent_id: int


class ApplicationTermEdit(BaseModel):
    # Content authoring preserves the stable identity, owner, hierarchy and concept kind.
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    definition: DefinitionText
    properties: list[TermProperty] = Field(
        default_factory=list, max_length=MAX_PROPERTIES
    )
    change_reason: str | None = Field(default=None, max_length=500)


class ApplicationTermWorkspace(BaseModel):
    # Authoring readers receive the current draft or published baseline and an explicit concurrency version.
    id: int
    glossary_id: int
    domain_id: int
    business_term_owner_id: int
    row_version: int
    working_revision_id: int | None
    published_revision_id: int | None
    revision_id: int
    version: int
    status: Literal["draft", "published"]
    name: str
    definition: str
    properties: list[TermProperty]
    change_reason: str | None


class ApplicationPublishedTermWorkspace(ApplicationTermWorkspace):
    # Publication responses describe committed published content, never a remaining draft.
    status: Literal["published"]
    working_revision_id: None
    published_revision_id: int
