"""Validated Marketplace metadata using the official ODCS vendor custom-property syntax."""

from typing import Literal, Self

from pydantic import Field, JsonValue, ValidationError, model_validator

from app.data_products.okf_assets import bundle_location
from app.data_use_contracts.physical_locations import PhysicalLocation, identifier
from app.data_use_contracts.policies import PolicyModel
from app.data_use_contracts.policy_validation_errors import invalid
from app.data_use_contracts.revision_diff import semantic_equal
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    BundleBinding,
    ClassificationCode,
    FilterPreview,
)

VENDOR = "marketplace"
SCOPE_PROPERTY = "contractScope"
ASSET_PROPERTY = "assetIdentity"


class EffectiveTableAccess(PolicyModel):
    # This allowlist, together with the reviewed masks and row policies, is the access projection.
    data_product_id: int
    table_asset_id: int
    column_asset_ids: list[int]


def effective_access(policies: AccessPolicyDocument) -> list[EffectiveTableAccess]:
    # Descriptive ODCS schemas preserve requested keys and relationships; they are never access grants.
    excluded = {
        (t.data_product_id, t.table_asset_id)
        for t in policies.tables
        if t.action == "exclude"
    }
    tables: dict[tuple[int, int], list[int]] = {}
    for column in policies.columns:
        key = (column.data_product_id, column.table_asset_id)
        if key not in excluded and column.action != "exclude":
            tables.setdefault(key, []).append(column.column_asset_id)
    return [
        EffectiveTableAccess(
            data_product_id=product,
            table_asset_id=table,
            column_asset_ids=sorted(columns),
        )
        for (product, table), columns in sorted(tables.items())
    ]


def included_bundle_keys(policies: AccessPolicyDocument) -> set[tuple[int, int]]:
    # Keep only paths that were explicitly included by the governing policy.
    return {
        (b.data_product_id, b.bundle_asset_id)
        for b in policies.bundles
        if b.action == "include"
    }


class AssetIdentity(PolicyModel):
    # A property retains its real parent and source, even when the output column is later excluded.
    data_product_id: int = Field(gt=0)
    table_asset_id: int = Field(gt=0)
    column_asset_id: int | None = Field(default=None, gt=0)
    classification_code: ClassificationCode
    location: PhysicalLocation


class ProductReleaseReference(PolicyModel):
    # The ODCS business revision and each participating Product release follow independent version rules.
    data_product_id: int = Field(gt=0)
    release_id: int = Field(gt=0)
    version: str
    data_format: Literal["structured", "unstructured"]


class ContractScope(PolicyModel):
    # Future provisioners must join policies to stable IDs; ODCS properties preserve the requested schema.
    extension_version: Literal[1, 2] = 1
    data_use_contract_id: int = Field(gt=0)
    use_case_activity_id: int = Field(gt=0)
    use_case_id: int | None = Field(
        default=None, gt=0, exclude_if=lambda value: value is None
    )
    product_releases: list[ProductReleaseReference] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    data_product_ids: list[int] = Field(min_length=1)
    policies: AccessPolicyDocument
    # Absent on old immutable declarations; present on newly validated table-aware revisions.
    effective_access: list[EffectiveTableAccess] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    bundles: list[BundleBinding] = Field(
        default_factory=list, max_length=500, exclude_if=lambda value: not value
    )
    effective_bundles: list[BundleBinding] = Field(
        default_factory=list, max_length=500, exclude_if=lambda value: not value
    )
    filter_previews: list[FilterPreview] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_bundle_locations(self) -> Self:
        # Legacy v1 receipts retain their original locator-only representation.
        if self.extension_version == 1 and any(
            row.location is not None or row.odcs_object_id is not None
            for row in self.bundles
        ):
            raise ValueError(
                "Bundle source identities require Marketplace extension v2"
            )
        releases = {row.data_product_id: row for row in self.product_releases}
        if len(releases) != len(self.product_releases):
            raise ValueError("Duplicate participating Product release")
        if releases and any(
            root.data_product_id not in releases
            or releases[root.data_product_id].data_format != "unstructured"
            or releases[root.data_product_id].release_id != root.release_id
            or releases[root.data_product_id].version != root.release_version
            for root in self.bundles
        ):
            raise ValueError(
                "Bundle releases must match the participating Product's captured release"
            )
        if self.extension_version == 2:
            if not self.bundles:
                raise ValueError("Marketplace extension v2 requires a bundle inventory")
            for binding in self.bundles:
                location = binding.location
                if (
                    location is None
                    or location.canonical_uri != binding.qualified_name
                    or location.server_reference
                    != "/".join(binding.qualified_name.split("/")[:5])
                    or bundle_location(binding.qualified_name)
                    != [
                        location.catalog,
                        location.schema_name,
                        location.volume,
                        *location.directory_parts,
                    ]
                    or (
                        binding.odcs_object_id is not None
                        and binding.odcs_object_id
                        != f"product-{binding.data_product_id}-{binding.kind}-{binding.bundle_asset_id}"
                    )
                    or (binding.kind == "directory") != bool(location.directory_parts)
                    or not (
                        binding.entry_point
                        and binding.validation_evidence
                        and binding.inclusion_scope
                    )
                ):
                    raise ValueError(
                        "Bundle requires its exact source, volume and recursive scope metadata"
                    )
        return self


def effective_bundles(scope: ContractScope) -> list[BundleBinding]:
    # Portable access carries exact paths; the descriptive inventory retains excluded roots for review.
    included = included_bundle_keys(scope.policies)
    return [
        b for b in scope.bundles if (b.data_product_id, b.bundle_asset_id) in included
    ]


def custom_property(name: str, value: JsonValue) -> dict[str, JsonValue]:
    # ODCS v3.2 uses property/value/vendor entries, not arbitrary root extension fields.
    return {"vendor": VENDOR, "property": name, "value": value}


def bundle_object(binding: BundleBinding) -> dict[str, JsonValue]:
    # ODCS permits these physical types without a relational property list.
    location = binding.location
    assert location is not None and binding.odcs_object_id is not None
    physical_name = "/".join(
        [
            identifier([location.catalog, location.schema_name, location.volume]),
            *location.directory_parts,
        ]
    )
    object_value: dict[str, JsonValue] = {
        "id": binding.odcs_object_id,
        "name": f"product-{binding.data_product_id}:{location.source_system_code}:{physical_name}",
        "businessName": binding.logical_name,
        "physicalName": physical_name,
        "physicalType": binding.kind,
        "logicalType": "object",
        "customProperties": [
            custom_property(
                ASSET_PROPERTY,
                binding.model_dump(
                    mode="json",
                    include={
                        "data_product_id",
                        "bundle_asset_id",
                        "release_id",
                        "release_version",
                        "data_format",
                        "kind",
                        "classification_code",
                        "location",
                    },
                ),
            ),
            custom_property(
                "knowledgeFormat",
                binding.model_dump(
                    mode="json",
                    include={
                        "format",
                        "entry_point",
                        "validation_evidence",
                        "inclusion_scope",
                    },
                ),
            ),
        ],
    }
    if binding.description is not None:
        object_value["description"] = binding.description
    return object_value


def custom_value(container: dict[str, JsonValue], name: str) -> JsonValue:
    # Duplicate names in the Marketplace namespace would leave effective scope ambiguous.
    entries = container.get("customProperties", [])
    matches = (
        [
            entry.get("value")
            for entry in entries
            if isinstance(entry, dict)
            and entry.get("vendor") == VENDOR
            and entry.get("property") == name
        ]
        if isinstance(entries, list)
        else []
    )
    if len(matches) != 1:
        raise invalid(
            "ODCS_EXTENSION",
            "customProperties",
            f"Provide exactly one marketplace/{name} custom property",
        )
    return matches[0]


def validate_extension(
    document: dict[str, JsonValue],
    policies: AccessPolicyDocument,
    *,
    check_effective: bool = True,
) -> ContractScope:
    # Sidecar storage and the portable ODCS policy extension must describe identical access decisions.
    try:
        scope = ContractScope.model_validate(custom_value(document, SCOPE_PROPERTY))
    except ValidationError:
        raise invalid(
            "ODCS_EXTENSION",
            "customProperties",
            "Invalid Marketplace contract scope or access-policy structure",
        ) from None
    if not semantic_equal(
        scope.policies.model_dump(mode="json"), policies.model_dump(mode="json")
    ):
        raise invalid(
            "ODCS_EXTENSION",
            "customProperties",
            "Marketplace extension policies must match the validated revision policies",
        )
    if check_effective and (
        (policies.tables and scope.effective_access is None)
        or (
            scope.effective_access is not None
            and scope.effective_access != effective_access(policies)
        )
    ):
        raise invalid(
            "EFFECTIVE_ACCESS",
            "customProperties",
            "Effective access must omit excluded tables and columns and match the reviewed policies",
        )
    if check_effective and scope.effective_bundles != effective_bundles(scope):
        raise invalid(
            "BUNDLE_SCOPE",
            "customProperties",
            "Effective bundles must match the included roots",
        )
    return scope
