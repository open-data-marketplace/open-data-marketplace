"""Administrator contracts never include saved credential digests."""

from datetime import UTC, datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from app.authorization.principal import AgentRole
from app.external_agents.permissions import SUPPORTED_PERMISSIONS


class AgentConfiguration(BaseModel):
    # An administrator assigns a single exact domain and explicit grants independently of credentials.
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    name: str = Field(min_length=1, max_length=255)
    description: str = Field(min_length=1, max_length=4000)
    domain_id: int = Field(gt=0)
    domain_role: AgentRole = "reader"
    enabled: bool = True
    permissions: list[str] = Field(
        default_factory=list, max_length=len(SUPPORTED_PERMISSIONS)
    )

    @field_validator("permissions")
    @classmethod
    def known_permissions(cls, values: list[str]) -> list[str]:
        # New tools remain denied until supported and explicitly granted by an administrator.
        if len(values) != len(set(values)) or any(
            value not in SUPPORTED_PERMISSIONS for value in values
        ):
            raise ValueError("Select distinct supported tools and actions")
        return sorted(values)


class ExternalAgentTokenCreate(AgentConfiguration):
    # Identity configuration is required before issuing an independently authorized credential.
    expires_at: AwareDatetime | None = None

    @field_validator("expires_at")
    @classmethod
    def future_expiry(cls, value: datetime | None) -> datetime | None:
        # Permanent credentials omit expiry; temporary credentials must still be usable.
        if value is not None and value <= datetime.now(UTC):
            raise ValueError("Expiry must be in the future")
        return value


class ExternalAgentTokenRead(BaseModel):
    # Administrators can identify and revoke credentials without recovering the secret.
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str
    agent_id: int | None
    domain_id: int | None
    domain_role: AgentRole
    enabled: bool
    permissions: list[str]
    token_prefix: str
    created_by_id: int
    expires_at: datetime | None
    revoked_at: datetime | None
    created_at: datetime
    updated_at: datetime


class ExternalAgentTokenCreated(ExternalAgentTokenRead):
    # This response is the sole opportunity to copy the full credential.
    token: str


class ExternalAgentTokenExpiryUpdate(BaseModel):
    # A deliberate expiry change requires an explicit future instant or permanent lifetime.
    model_config = ConfigDict(extra="forbid")
    expires_at: AwareDatetime | None

    @field_validator("expires_at")
    @classmethod
    def future_expiry(cls, value: datetime | None) -> datetime | None:
        # Immediate expiry has a separate action using the server's clock.
        if value is not None and value <= datetime.now(UTC):
            raise ValueError("Expiry must be in the future")
        return value


class AgentToolOption(BaseModel):
    # Settings describe exactly the registered capabilities available to independent agents.
    name: str
    label: str
    description: str
    available: bool = True
    category: Literal[
        "discovery", "products_assets", "quality", "governance", "workflows", "other"
    ] = "other"
    permission_type: Literal["read", "action", "capability", "unclassified"] = (
        "unclassified"
    )
    scope: Literal[
        "all_domains",
        "assigned_domain",
        "own_requests",
        "enterprise",
        "restricted",
        "unspecified",
    ] = "unspecified"
    source_tool: str | None = None
    restrictions: list[str] = Field(default_factory=list)
    required_permissions: list[str] = Field(default_factory=list)
    required_roles: list[str] = Field(default_factory=list)
    # Business authority and transport side effects are separate dimensions.
    business_area: str = "Other"
    action: Literal["read", "write", "publish", "unclassified"] = "read"
    transport: Literal["mcp", "http", "capability"] = "mcp"
    scope_policy: str = "Resource authorization is checked on every invocation."
    human_approval: list[str] = Field(default_factory=list)
    confirmation: str = "No mutation confirmation required."


class ExternalAgentRead(BaseModel):
    # Stable registration survives credential expiry, revocation and rotation.
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str
    domain_id: int | None
    domain_role: AgentRole
    enabled: bool
    permissions: list[str]
    created_by_id: int | None
    created_at: datetime
    updated_at: datetime
    tokens: list[ExternalAgentTokenRead] = Field(default_factory=list)


class ExternalAgentCredentialCreate(ExternalAgentTokenExpiryUpdate):
    # Credential issuance selects lifetime only; identity and authority stay on the registration.
    expires_at: AwareDatetime | None = None


class McpPermissionGroup(BaseModel):
    # Both Settings and the reference consume the same business-area grouping.
    label: str
    permissions: list[AgentToolOption]


class McpToolReference(BaseModel):
    # Schemas come from the installed registry, never a frontend signature inventory.
    name: str
    description: str
    input_schema: dict[str, object]
    output_schema: dict[str, object] | None = None
    annotations: dict[str, object] = Field(default_factory=dict)
    permissions: list[AgentToolOption]
    supported_callers: list[str]


class McpReference(BaseModel):
    # This public metadata contains no credentials, business records or caller-specific grants.
    version: int = 1
    endpoint: str = "/mcp/"
    groups: list[McpPermissionGroup]
    tools: list[McpToolReference]


class AgentInvocationRead(BaseModel):
    # Administrators inspect attribution without seeing prompts, arguments, secrets or result payloads.
    model_config = ConfigDict(from_attributes=True)
    id: int
    agent_id: int | None
    credential_id: int | None
    agent_name: str
    domain_id: int | None
    tool_name: str
    action: str | None
    correlation_id: str
    outcome: Literal["succeeded", "denied", "failed"]
    status_code: int
    duration_ms: int
    created_at: datetime
