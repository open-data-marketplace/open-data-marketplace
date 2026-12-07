"""Validated Marketplace metadata using the official ODCS vendor custom-property syntax."""

from pydantic import Field, JsonValue, ValidationError

from app.data_use_contracts.physical_locations import PhysicalLocation
from app.data_use_contracts.policies import PolicyModel
from app.data_use_contracts.policy_validation_errors import invalid
from app.data_use_contracts.revision_diff import semantic_equal
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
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


class AssetIdentity(PolicyModel):
    # A property retains its real parent and source, even when the output column is later excluded.
    data_product_id: int = Field(gt=0)
    table_asset_id: int = Field(gt=0)
    column_asset_id: int | None = Field(default=None, gt=0)
    classification_code: ClassificationCode
    location: PhysicalLocation


class ContractScope(PolicyModel):
    # Future provisioners must join policies to stable IDs; ODCS properties preserve the requested schema.
    extension_version: int = Field(default=1, ge=1, le=1)
    data_use_contract_id: int = Field(gt=0)
    use_case_activity_id: int = Field(gt=0)
    data_product_ids: list[int] = Field(min_length=1)
    policies: AccessPolicyDocument
    # Absent on old immutable declarations; present on newly validated table-aware revisions.
    effective_access: list[EffectiveTableAccess] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    filter_previews: list[FilterPreview] = Field(default_factory=list)


def custom_property(name: str, value: JsonValue) -> dict[str, JsonValue]:
    # ODCS v3.2 uses property/value/vendor entries, not arbitrary root extension fields.
    return {"vendor": VENDOR, "property": name, "value": value}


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
    return scope
