"""The versioned Marketplace profile supplies explicit ODPS output mappings."""

import re
from datetime import datetime
from typing import Literal, Self
from uuid import UUID

from pydantic import (
    AliasPath,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    field_validator,
    model_validator,
)

from app.data_products.declaration_errors import DeclarationIssue

PROFILE = "marketplace-publishing-v1"
POLICY_VERSION = "marketplace-publishing-policy-v1"
VERSION_PATTERN = r"^[1-9][0-9]*\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$"
Version = str
Channel = Literal["api", "mcp", "native_assistant", "steward_ui"]


class ReleaseProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    repository: str | None = Field(default=None, min_length=1, max_length=2048)
    commit: str | None = Field(default=None, min_length=1, max_length=128)
    pipeline: str | None = Field(default=None, min_length=1, max_length=512)
    run: str | None = Field(default=None, min_length=1, max_length=512)


class ProfileModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class OutputElement(ProfileModel):
    logical_name: str = Field(min_length=1, max_length=255)
    kind: Literal[
        "database",
        "schema",
        "table",
        "view",
        "column",
        "collection",
        "field",
        "volume",
        "directory",
    ]
    qualified_name: str = Field(min_length=1, max_length=700)
    format: Literal["okf"] | None = None
    entry_point: Literal["index.md"] | None = None
    validation_evidence: Literal["okf-validation.json"] | None = None
    parent: str | None = Field(default=None, min_length=1, max_length=255)
    # Presence, never the default value, distinguishes preserve from an explicit clear.
    description: str | None = Field(
        default=None,
        description="Explicit catalog Asset description intent: omit to preserve, text to set, null/blank to clear. Requires independent Asset metadata authority.",
    )
    schema_assertions: dict[str, JsonValue] = Field(
        alias="schema",
        default_factory=dict,
        description="Optional physical schema assertions, verified against catalog evidence; never used to update Assets.",
    )

    @field_validator("description")
    @classmethod
    def catalog_text_budget(cls, value: str | None) -> str | None:
        # Preserve the publishing-v1 description budget before publication; this is not a PostgreSQL storage limit.
        if value is not None and value.strip() and len(value.encode("utf-8")) > 65535:
            raise ValueError("Asset description must fit within 65,535 UTF-8 bytes")
        return value


class RootProfile(ProfileModel):
    data_format: Literal["structured", "unstructured"] = "structured"
    profile: Literal["marketplace-publishing-v1"]
    domain_id: int = Field(gt=0)
    environment: Literal["catalog"]
    owner_reference_kind: Literal["username", "email"]
    update_frequency: Literal[
        "real-time", "hourly", "daily", "weekly", "monthly", "one-off extract"
    ]
    predecessor_id: int | None = Field(
        default=None,
        gt=0,
        description="Optional document assertion; must match the trusted new-major operation's explicit predecessor.",
    )
    deployment_provenance: ReleaseProvenance | None = None


class PortProfile(ProfileModel):
    profile: Literal["marketplace-publishing-v1"]
    elements: list[OutputElement] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def unique_elements(self) -> Self:
        if len({e.logical_name for e in self.elements}) != len(self.elements):
            raise ValueError("Logical names must be unique within a port")
        return self


class ProgrammaticRootProfile(ProfileModel):
    data_format: Literal["structured", "unstructured"] = "structured"
    profile: Literal["marketplace-publishing-v1"]
    domain_id: int | None = Field(default=None, gt=0)
    environment: Literal["catalog"]
    owner_reference_kind: str | None = Field(default=None, min_length=1, max_length=255)
    owner_email_reference_kind: str | None = Field(
        default=None, min_length=1, max_length=255
    )
    update_frequency: Literal[
        "real-time", "hourly", "daily", "weekly", "monthly", "one-off extract"
    ]
    predecessor_id: int | None = Field(default=None, gt=0)
    deployment_provenance: ReleaseProvenance | None = None

    @model_validator(mode="after")
    def one_owner_reference(self) -> Self:
        # A publisher nominates one human by username or email, never competing references.
        if (self.owner_reference_kind is None) == (
            self.owner_email_reference_kind is None
        ):
            raise ValueError(
                "Provide exactly one owner_reference_kind (username) or owner_email_reference_kind (email address)"
            )
        return self


class ProgrammaticOutputElement(OutputElement):
    # Author labels are retained as documentation; catalog identity comes only from the Qualified Name.
    logical_name: str = ""
    kind: Literal["table", "volume", "directory"]


class ProgrammaticPortProfile(ProfileModel):
    profile: Literal["marketplace-publishing-v1"]
    elements: list[ProgrammaticOutputElement] = Field(min_length=1, max_length=500)


class PublicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    declaration: dict[str, JsonValue] | str = Field(
        description=(
            "ODPS 1.1.0 JSON object or bounded safe YAML with Marketplace profile v1. "
            "Outputs resolve by exact catalog qualified_name to tables or explicitly declared OKF bundle roots. "
            "Use exactly one root-profile owner_reference_kind containing an existing username "
            "or owner_email_reference_kind containing an existing email address. "
            "External application tokens may omit domain_id; other publishers must supply it. "
            "logical_name is optional internal documentation. New releases must exceed the latest family version."
        )
    )
    data_product_id: int | None = Field(default=None, gt=0)
    family_id: int | None = Field(default=None, gt=0)
    predecessor_id: int | None = Field(default=None, gt=0)
    expected_current_version: str | None = Field(
        default=None, pattern=VERSION_PATTERN, max_length=64
    )
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")

    @model_validator(mode="after")
    def explicit_target(self) -> Self:
        if (self.family_id is None) != (self.predecessor_id is None):
            raise ValueError("New major requires both family_id and predecessor_id")
        if self.data_product_id is not None and self.family_id is not None:
            raise ValueError(
                "Target an existing product or an explicit new major, not both"
            )
        if self.data_product_id is None and self.expected_current_version is not None:
            raise ValueError(
                "Expected current version applies only to an existing product"
            )
        return self


class PublishRequest(PublicationRequest):
    confirmed: Literal[True]

    # ODPS technical status is separate; this endpoint publishes, while proposals use create_draft.
    @property
    def status(self) -> Literal["published"]:
        # Publication outcome is server-owned and never a caller-writable lifecycle field.
        return "published"


class ComparedRelease(BaseModel):
    id: int
    data_product_id: int
    version: str


class ReleaseChange(BaseModel):
    code: str
    path: str
    category: Literal["metadata", "additive", "breaking", "unknown"]
    scope: Literal[
        "product_metadata",
        "product_interface",
        "catalog_evidence",
        "publication_provenance",
    ]
    before: JsonValue = None
    after: JsonValue = None


class AffectedMajor(BaseModel):
    data_product_id: int
    major_version: int
    environment: str
    compared_release: ComparedRelease
    shared_asset_ids: list[int]
    changes: list[ReleaseChange]
    blockers: list[DeclarationIssue]
    warnings: list[DeclarationIssue]


class CompatibilityReport(BaseModel):
    policy_version: Literal["marketplace-release-compatibility-v1"] = (
        "marketplace-release-compatibility-v1"
    )
    compared_release: ComparedRelease | None
    requested_release: str
    changes: list[ReleaseChange] = Field(default_factory=list)
    minimum_version_category: Literal["initial", "patch", "minor", "major", "unproven"]
    interface_compatibility: Literal[
        "initial", "catalog_proven", "breaking", "unproven"
    ]
    permitted: bool
    blockers: list[DeclarationIssue] = Field(default_factory=list)
    warnings: list[DeclarationIssue] = Field(default_factory=list)
    affected_sibling_majors: list[AffectedMajor] = Field(default_factory=list)
    physical_runtime_compatibility: Literal["not_established"] = "not_established"


class PublicationAssetReference(BaseModel):
    asset_id: int
    qualified_name: str | None
    kind: str | None
    catalog_name: str | None
    logical_names: list[str] = Field(default_factory=list)
    details_authorized: bool = True


class PublicationOwnerReference(BaseModel):
    id: int
    username: str
    email: str | None
    reference_kind: Literal["username", "email"]


class PublicationMembershipChanges(BaseModel):
    claim: list[PublicationAssetReference] = Field(default_factory=list)
    share: list[PublicationAssetReference] = Field(default_factory=list)
    retain: list[PublicationAssetReference] = Field(default_factory=list)
    unlink: list[PublicationAssetReference] = Field(default_factory=list)


class PublicationApprovalRequirements(BaseModel):
    ownership_draft_required: bool
    owner_acknowledgement_required: bool
    confirmation_required: Literal[True] = True
    certification_granted: Literal[False] = False


class UiPublicationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: str = Field(pattern=VERSION_PATTERN, max_length=64)
    expected_current_version: str | None = Field(
        default=None, pattern=VERSION_PATTERN, max_length=64
    )
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    confirmed: Literal[True] | None = None
    name: str | None = Field(default=None, min_length=1, max_length=255)
    purpose: str | None = Field(default=None, min_length=1)
    motivation: str | None = Field(default=None, min_length=1, max_length=500)
    new_major: bool = False
    data_product_owner_id: int | None = Field(default=None, gt=0)
    exposed_asset_ids: list[int] | None = Field(
        default=None, min_length=1, max_length=500
    )


class ReleaseReadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data_product_id: int = Field(gt=0)
    version: str = Field(pattern=VERSION_PATTERN, max_length=64)


class ReleaseHistoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data_product_id: int = Field(gt=0)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)


class PublicationValidation(BaseModel):
    valid: Literal[True] = True
    family_public_id: UUID
    version: str
    data_product_id: int | None
    family_id: int | None
    exposed_asset_ids: list[int]
    schema_sha256: str
    profile_version: str = PROFILE
    limitations: list[str]
    evidence_issues: list[DeclarationIssue] = Field(default_factory=list)
    advisory: Literal[True] = True
    comparison: CompatibilityReport
    existing_release_id: int | None = None
    major_version: int
    environment: str
    predecessor_id: int | None
    predecessor_release: ComparedRelease | None
    expected_current_version: str | None
    expected_revision: str
    resolved_owner: PublicationOwnerReference
    resolved_outputs: list[PublicationAssetReference]
    proposed_metadata: dict[str, JsonValue]
    proposed_schema_snapshot: dict[str, JsonValue]
    declaration_sha256: str
    schema_snapshot_sha256: str
    metadata_changes: list[ReleaseChange]
    membership_changes: PublicationMembershipChanges
    approval_requirements: PublicationApprovalRequirements
    ready_to_publish: bool
    warnings: list[DeclarationIssue]
    applies_changes: bool = True


class ReleaseResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    data_product_id: int
    version: str
    declaration: dict[str, JsonValue]
    schema_snapshot: dict[str, JsonValue]
    schema_sha256: str
    profile_version: str
    channel: Channel
    actor_user_id: int | None
    actor_agent_id: int | None
    actor_application_id: int | None = None
    created_at: datetime
    updated_at: datetime
    original_submitted_yaml: str | None
    declaration_yaml: str | None = None
    declaration_source: str
    declaration_sha256: str
    schema_snapshot_sha256: str
    standard_version: str
    policy_version: str
    predecessor_release_id: int | None
    resolved_references: dict[str, JsonValue]
    validation_report: dict[str, JsonValue]
    family_id: int
    environment: str
    actor_snapshot: dict[str, JsonValue]
    source_repository: str | None
    source_commit: str | None
    source_pipeline: str | None
    source_run: str | None
    publisher_name: str | None = None
    change_summary: list[str] = Field(default_factory=list)
    compatibility_status: str = "unknown"
    comparison: CompatibilityReport | None = Field(
        default=None,
        validation_alias=AliasPath("validation_report", "comparison"),
    )


class ReleasePage(BaseModel):
    items: list[ReleaseResponse]
    total: int
    offset: int
    limit: int


class ReleaseSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    data_product_id: int
    version: str
    declaration_sha256: str
    channel: Channel
    actor_user_id: int | None
    actor_agent_id: int | None
    actor_application_id: int | None = None
    created_at: datetime


class ReleaseHistoryPage(BaseModel):
    items: list[ReleaseSummary]
    total: int
    offset: int
    limit: int


class DriftResponse(BaseModel):
    data_product_id: int
    version: str
    changed_logical_elements: list[str]
    missing_asset_ids: list[int]
    membership_matches: bool
    limitations: list[str]


def semantic_version(value: str) -> tuple[int, int, int]:
    if len(value) > 64 or re.fullmatch(VERSION_PATTERN, value, re.ASCII) is None:
        raise ValueError(
            "Use a normal positive-major semantic version without prerelease/build labels"
        )
    parts = tuple(int(part) for part in value.split("."))
    if any(part > 2**31 - 1 for part in parts):
        raise ValueError("Version components must fit a signed 32-bit integer")
    return parts[0], parts[1], parts[2]
