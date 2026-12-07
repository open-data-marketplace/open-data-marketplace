from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.authorization.contributions import ContributionDenial

ResourceType = Literal[
    "logical_data_model",
    "business_rule",
    "data_issue",
    "critical_data_element",
    "business_object",
    "business_attribute",
    "collection",
    "domain",
    "glossary",
    "business_term",
    "data_product",
    "use_case",
    "data_use_contract",
    "technical_metadata",
    "source_system",
    "data_asset",
    "data_management_maturity",
    "platform_administration",
]


class EffectiveCapabilities(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_type: ResourceType
    contribution_restriction: ContributionDenial | None = None
    read: bool = False
    read_contribution_history: bool = False
    create: bool = False
    edit: bool = False
    edit_description: bool = False
    scan: bool = False
    access_filter_groups: bool = False
    delete: bool = False
    publish: bool = False
    archive: bool = False
    restore: bool = False
    manage_relationships: bool = False
    manage_ownership: bool = False
    manage_stewards: bool = False
    manage_assets: bool = False
    manage_logical_mappings: bool = False
    manage_classification: bool = False
    certify: bool = False
    link_business_terms: bool = False
    submit_access_request: bool = False
    edit_pending_request: bool = False
    approve_access_request: bool = False
    reject_access_request: bool = False


class EffectiveCapabilityItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_id: int
    capabilities: EffectiveCapabilities


class EffectiveCapabilitiesPage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resource_type: ResourceType
    items: list[EffectiveCapabilityItem]


class PermissionReferenceRole(BaseModel):
    # Role identifiers are stable across the displayed names and permission grants.
    id: str
    label: str
    scope: Literal["platform", "data_domain", "application"]


class PermissionReferenceAction(BaseModel):
    # Explicit grants and conditional access are displayed with different treatments.
    name: str
    label: str
    grants: list[str]
    conditions: dict[str, str]
    context: str | None


class PermissionReferenceApplicationAction(BaseModel):
    # Token grants apply to external application operations, independently of personal roles.
    name: str
    label: str
    required_grants: list[str]
    context: str


class PermissionReferenceAgentRole(BaseModel):
    # Agent role scope and explicit grant examples are both visible in the reference.
    label: str
    context: str
    example_grants: list[str]


class PermissionReferenceExperience(BaseModel):
    # Group actions by the Marketplace experience where an administrator encounters them.
    label: str
    actions: list[PermissionReferenceAction]
    scope_note: str | None = None
    application_actions: list[PermissionReferenceApplicationAction] | None = None
    agent_roles: list[PermissionReferenceAgentRole] | None = None


class PermissionReference(BaseModel):
    # This reference describes role grants independently of the current user's assignments.
    roles: list[PermissionReferenceRole]
    experiences: list[PermissionReferenceExperience]
