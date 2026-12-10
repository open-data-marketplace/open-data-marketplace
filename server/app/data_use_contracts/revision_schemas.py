"""Typed revision APIs and Marketplace bindings, kept outside the official ODCS document."""

import json
from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import Field, JsonValue, StringConstraints, model_validator

from app.data_use_contracts.filter_predicates import (
    FilterExpression,
    Scalar,
    validate_values,
)
from app.data_use_contracts.models.revision import RevisionStatus, RevisionType
from app.data_use_contracts.policies import AddendumChange, Author, PolicyModel

Identity = Annotated[int, Field(gt=0, le=2147483647, strict=True)]
Text = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)
]
StableId = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9_-]+$", max_length=255)
]
ClassificationCode = Literal[
    "UNCLASSIFIED", "PUBLIC", "INTERNAL", "CONFIDENTIAL", "HIGHLY_CONFIDENTIAL"
]


class ColumnPolicy(PolicyModel):
    # Explicit product/table context prevents ambiguous column-only mutation requests.
    data_product_id: Identity
    table_asset_id: Identity
    column_asset_id: Identity
    action: Literal["include", "exclude", "mask"]
    masking_policy_id: Text | None = None
    masking_policy_version: Text | None = None
    parameters: dict[str, JsonValue] = Field(default_factory=dict)
    expected_output_type: Text | None = None
    reason: Text

    @model_validator(mode="after")
    def validate_mask(self) -> Self:
        # Only masking decisions can carry an approved policy configuration.
        if self.action == "mask":
            if self.masking_policy_id is None or self.masking_policy_version is None:
                raise ValueError("Mask actions require approved policy ID and version")
        elif (
            self.masking_policy_id is not None
            or self.masking_policy_version is not None
            or self.parameters
            or self.expected_output_type is not None
        ):
            raise ValueError("Only mask actions accept masking configuration")
        return self


class TableAccessDecision(PolicyModel):
    # Table access takes precedence without discarding the reviewer's individual column decisions.
    data_product_id: Identity
    table_asset_id: Identity
    action: Literal["include", "exclude"]
    reason: Text


class BundleDecision(PolicyModel):
    # The bundle root is the only selectable unit for unstructured access.
    data_product_id: Identity
    bundle_asset_id: Identity
    action: Literal["include", "exclude"]
    reason: Text


class BundleLocation(PolicyModel):
    # Bind the recursive root to the same catalogue/schema namespace used by structured ODCS servers.
    source_system_id: Identity
    source_system_code: Text
    source_type: Text
    environment: str | None = None
    catalog: Text
    schema_name: Text
    volume: Text
    volume_asset_id: Identity
    directory_parts: list[Text] = Field(default_factory=list)
    server_reference: Text
    canonical_uri: Text


class BundleBinding(PolicyModel):
    # Immutable publication evidence supplies the exact source URI and release.
    data_product_id: Identity
    bundle_asset_id: Identity
    release_id: Identity
    odcs_object_id: StableId | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    release_version: Text
    data_format: Literal["unstructured"] = "unstructured"
    kind: Literal["volume", "directory"]
    logical_name: Text
    qualified_name: Text
    format: Literal["okf"] = "okf"
    location: BundleLocation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    entry_point: Literal["index.md"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    validation_evidence: Literal["okf-validation.json"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    inclusion_scope: Literal["recursive"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    description: str | None = None
    classification_code: ClassificationCode = "UNCLASSIFIED"


class RowFilterPolicy(PolicyModel):
    # A caller-retained UUID allows predicate modifications to be compared as one filter.
    filter_id: UUID
    data_product_id: Identity
    table_asset_id: Identity
    predicate: FilterExpression
    referenced_column_asset_ids: list[Identity] = Field(min_length=1, max_length=100)
    parameters: dict[str, Scalar | list[Scalar]] = Field(default_factory=dict)
    reason: Text

    @model_validator(mode="after")
    def validate_references(self) -> Self:
        # The asserted column list must be complete and cannot conceal a predicate reference.
        actual = validate_values(self.predicate, self.parameters)
        if len(self.referenced_column_asset_ids) != len(
            set(self.referenced_column_asset_ids)
        ) or actual != set(self.referenced_column_asset_ids):
            raise ValueError("Referenced column IDs must exactly match the predicate")
        return self


class ProductConditions(PolicyModel):
    # Product-local restrictions never enter another owner's approval fingerprint.
    data_product_id: Identity
    conditions: list[Text] = Field(default_factory=list, max_length=100)


class AccessPolicyDocument(PolicyModel):
    # MySQL and Databricks profiles use resolved source identities; no provisioning executor is enabled.
    target: Literal["mysql", "databricks", "source_system"] = "mysql"
    tables: list[TableAccessDecision] = Field(
        default_factory=list, max_length=500, exclude_if=lambda value: not value
    )
    bundles: list[BundleDecision] = Field(
        default_factory=list, max_length=500, exclude_if=lambda value: not value
    )
    columns: list[ColumnPolicy] = Field(default_factory=list, max_length=2000)
    row_filters: list[RowFilterPolicy] = Field(default_factory=list, max_length=500)
    product_conditions: list[ProductConditions] = Field(
        default_factory=list, max_length=100
    )
    shared_conditions: list[Text] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def unique_decisions(self) -> Self:
        # A complete snapshot has one decision for a column and one identity per filter.
        for identities in (
            [(t.data_product_id, t.table_asset_id) for t in self.tables],
            [(b.data_product_id, b.bundle_asset_id) for b in self.bundles],
            [
                (c.data_product_id, c.table_asset_id, c.column_asset_id)
                for c in self.columns
            ],
            [str(f.filter_id) for f in self.row_filters],
            [c.data_product_id for c in self.product_conditions],
        ):
            if len(identities) != len(set(identities)):
                raise ValueError("Duplicate policy identity")
        return self


class ColumnBinding(PolicyModel):
    # ODCS IDs are standard strings; stable catalogue IDs remain separate typed references.
    column_asset_id: Identity
    odcs_property_id: StableId
    canonical_location: Text | None
    classification_code: ClassificationCode


class TableBinding(PolicyModel):
    data_product_id: Identity
    table_asset_id: Identity
    odcs_object_id: StableId
    canonical_location: Text | None
    classification_code: ClassificationCode
    columns: list[ColumnBinding] = Field(default_factory=list, max_length=2000)

    @model_validator(mode="after")
    def unique_columns(self) -> Self:
        # Each ODCS property binds to exactly one stable column within its table.
        for ids in (
            [c.column_asset_id for c in self.columns],
            [c.odcs_property_id for c in self.columns],
        ):
            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate column binding")
        return self


class ExpectedRevision(PolicyModel):
    # Explicit null means no current revision; omission is never a blind mutation.
    expected_revision_id: Identity | None


class PolicyValidationRequest(ExpectedRevision):
    # Policy-only validation uses existing revision bindings and never writes a revision.
    policies: AccessPolicyDocument


class ProposedRevision(ExpectedRevision):
    odcs_api_version: Literal["v3.1.0", "v3.2.0"]
    odcs_document: dict[str, JsonValue]
    bindings: list[TableBinding] = Field(max_length=500)
    policies: AccessPolicyDocument
    change_summary: Text

    @model_validator(mode="after")
    def bound_document(self) -> Self:
        # Bound validator and diff work before walking owner-controlled document trees.
        if len(json.dumps(self.odcs_document, allow_nan=False).encode()) > 2_000_000:
            raise ValueError("ODCS documents must not exceed 2 MB")
        if sum(len(binding.columns) for binding in self.bindings) > 2000:
            raise ValueError("A revision supports at most 2000 bound columns")
        for ids in (
            [(b.data_product_id, b.table_asset_id) for b in self.bindings],
            [b.odcs_object_id for b in self.bindings],
        ):
            if len(ids) != len(set(ids)):
                raise ValueError("Duplicate table binding")
        return self


class DraftRevisionRequest(ProposedRevision):
    # Durable event metadata binds retries to the same actor and exact request body.
    idempotency_key: UUID


class ValidationIssue(PolicyModel):
    layer: Literal["official", "marketplace"]
    code: str
    path: str
    message: str


class FilterPreview(PolicyModel):
    # Display SQL uses catalogue names and server-generated parameter slots, never raw literals.
    filter_id: UUID
    data_product_id: int
    table_asset_id: int
    where_preview: str
    parameters: dict[str, Scalar]


class ValidationResult(PolicyModel):
    valid: bool
    official_status: Literal["valid", "not_run"]
    marketplace_status: Literal["valid"]
    schema_reference: str | None = None
    schema_sha256: str | None = None
    previews: list[FilterPreview] = Field(default_factory=list)


class ColumnSnapshot(PolicyModel):
    # Only reviewed snapshot metadata is compared; present-day catalogue changes cannot rewrite history.
    column_asset_id: int
    odcs_property_id: str | None
    canonical_location: str | None
    classification_code: str | None
    logical_type: JsonValue = None
    physical_type: JsonValue = None
    properties: dict[str, JsonValue] = Field(default_factory=dict)


class TableSnapshot(PolicyModel):
    data_product_id: int
    table_asset_id: int
    odcs_object_id: str | None
    canonical_location: str | None
    classification_code: str | None
    logical_type: JsonValue = None
    physical_type: JsonValue = None
    properties: dict[str, JsonValue] = Field(default_factory=dict)
    columns: list[ColumnSnapshot] = Field(default_factory=list)


class ScopeSnapshot(PolicyModel):
    # This envelope accompanies ODCS; it never renames or injects standard fields.
    bindings_complete: bool
    policies: AccessPolicyDocument
    tables: list[TableSnapshot] = Field(default_factory=list)
    bundles: list[BundleBinding] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    document_properties: dict[str, JsonValue] = Field(default_factory=dict)


class SemanticChange(PolicyModel):
    # Stable group identities and named fields make comparisons independent of array position.
    change_type: str
    field: str
    before: JsonValue = None
    after: JsonValue = None
    actor: Author | None
    reason: str | None = None


class ColumnChanges(PolicyModel):
    column_asset_id: int
    changes: list[SemanticChange]


class TableChanges(PolicyModel):
    table_asset_id: int
    changes: list[SemanticChange] = Field(default_factory=list)
    columns: list[ColumnChanges] = Field(default_factory=list)


class ProductChanges(PolicyModel):
    data_product_id: int
    changes: list[SemanticChange] = Field(default_factory=list)
    tables: list[TableChanges] = Field(default_factory=list)


class RevisionComparison(PolicyModel):
    from_revision_id: int | None
    to_revision_id: int
    complete: bool
    products: list[ProductChanges]
    shared_changes: list[SemanticChange]
    limitations: list[str] = Field(default_factory=list)


class CommittedAddendumChange(AddendumChange):
    # HTTP includes the immutable containing revision ID without updating its stored JSON after insertion.
    resulting_revision_id: Identity


class RevisionResponse(PolicyModel):
    committed_changes: list[CommittedAddendumChange] = Field(default_factory=list)
    id: int
    revision_number: int
    parent_revision_id: int | None
    revision_type: RevisionType
    revision_status: RevisionStatus
    author: Author
    created_at: datetime
    submitted_at: datetime | None
    approved_at: datetime | None
    validation_status: Literal["valid", "not_validated"]
    is_current: bool
    is_effective: bool
    change_summary: str
    content_hash: str
    odcs_api_version: str
    product_changes: list[ProductChanges]
    comparison_complete: bool
    odcs_yaml: str | None = Field(default=None, exclude_if=lambda value: value is None)
    odcs_document: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    policies: AccessPolicyDocument | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    bundles: list[BundleBinding] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    requester_bundle_decisions: list[BundleDecision] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    bindings: list[TableBinding] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class RevisionPage(PolicyModel):
    # History remains bounded and ordered by the persisted revision number.
    items: list[RevisionResponse]
    total: int
    offset: int
    limit: int


class RequestFieldIssue(PolicyModel):
    # FastAPI transport validation and business validation retain distinct typed error shapes.
    type: str
    loc: list[str | int]
    msg: str
    input: JsonValue = None
    ctx: dict[str, JsonValue] | None = None


class RevisionErrorResponse(PolicyModel):
    # Existing string errors coexist with actionable official/Marketplace field diagnostics.
    detail: str | list[ValidationIssue | RequestFieldIssue]


class MaskingPolicyOption(PolicyModel):
    # Only approved registry entries are offered; SQL templates are never part of this API.
    policy_id: str
    version: str
    output_type: str | None
    parameter_schema: dict[str, JsonValue]
