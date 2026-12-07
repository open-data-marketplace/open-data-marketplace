"""Expose application domain metadata and hierarchy rules in OpenAPI."""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.application_domains.responsibility import (
    ApplicationDomainRole,
    AssetMetadataRole,
)


class ApplicationDomainWrite(BaseModel):
    # Metadata is replaced together; an omitted parent preserves an existing branch.
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    description: str
    application_domain_owner_id: int = Field(gt=0)
    parent_application_domain_id: int | None = Field(
        default=None,
        gt=0,
        description=(
            "Existing parent application domain, or null for a root. The hierarchy "
            "must be acyclic and at most three levels deep, including descendants "
            "of a moved domain. Omit on update to preserve the current parent."
        ),
    )


class ApplicationDomainResponse(ApplicationDomainWrite):
    # Reads share the canonical write contract and include the stable identity.
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: int


class PublicApplicationDomainResponse(ApplicationDomainResponse):
    # Anonymous visitors can see direct association totals without source configuration.
    source_system_count: int = Field(ge=0)


class ApplicationDomainSourceSystem(BaseModel):
    # Public source associations omit connector settings, URLs and operational history.
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    source_type: str
    is_active: bool


class ApplicationDomainSourceSystemPage(BaseModel):
    # The same bounded catalogue list is available to signed-in and anonymous readers.
    items: list[ApplicationDomainSourceSystem]
    total: int


class ExplorerSourceSystem(ApplicationDomainSourceSystem):
    # Graph leaves retain their optional association without exposing source configuration.
    application_domain_id: int | None


class ExplorerSourceSystemPage(BaseModel):
    # Stable pages let the graph discover source associations without per-domain requests.
    items: list[ExplorerSourceSystem]
    total: int


class ApplicationDomainPerson(BaseModel):
    # Contact cards expose identity metadata without account credentials or platform grants.
    id: int
    display_name: str
    email: str


class ApplicationDomainCustodianCreate(BaseModel):
    # Only technical metadata responsibilities are assignable here; ownership uses the domain's owner field.
    model_config = ConfigDict(extra="forbid")
    user_id: int = Field(gt=0)
    role: AssetMetadataRole = "data_custodian"


class ApplicationDomainCustodianAssignment(BaseModel):
    # Each assignment has its own identity so removal cannot target another domain or its owner role.
    id: int
    role: AssetMetadataRole = "data_custodian"
    created_at: datetime
    user: ApplicationDomainPerson


class ApplicationDomainCustodianPermissions(BaseModel):
    # Management is determined by the current canonical owner on the server.
    can_manage_custodians: bool


class ApplicationDomainCustodians(BaseModel):
    # Keep the accountable owner distinct from technical responsibilities in the contact list.
    application_domain_owner: ApplicationDomainPerson
    assignments: list[ApplicationDomainCustodianAssignment]
    permissions: ApplicationDomainCustodianPermissions


class ApplicationDomainReference(BaseModel):
    # Responsibility summaries link to the application domain's stable identity and name.
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class UserApplicationDomainResponsibilitySummary(BaseModel):
    # User profiles retain a separate application-domain responsibility collection.
    model_config = ConfigDict(from_attributes=True)
    id: int
    role: ApplicationDomainRole
    role_label: str
    description: str
    application_domain: ApplicationDomainReference
