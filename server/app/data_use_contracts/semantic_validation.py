"""Validate portable Marketplace metadata against actual catalogue and policy evidence."""

from pydantic import JsonValue, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased, joinedload

from app.assets.model import Asset
from app.data_products.model import DataProductRelease
from app.data_use_contracts.bundle_scope import (
    product_formats,
    validate_release_bindings,
)
from app.data_use_contracts.models import DataUseContract
from app.data_use_contracts.native_types import (
    asset_batches,
    load_column_attributes,
    resolve_column_metadata,
)
from app.data_use_contracts.odcs_extension import (
    ASSET_PROPERTY,
    AssetIdentity,
    bundle_object,
    custom_value,
    validate_extension,
)
from app.data_use_contracts.physical_locations import (
    UNITY_SOURCE_TYPES,
    resolve_location,
    validate_column_location,
)
from app.data_use_contracts.policy_validation_errors import invalid
from app.data_use_contracts.revision_diff import semantic_equal
from app.data_use_contracts.revision_schemas import FilterPreview, ProposedRevision


def validate_marketplace_extension(
    db: Session,
    contract: DataUseContract,
    proposal: ProposedRevision,
    previews: list[FilterPreview],
) -> None:
    # Retained v3.1 contracts predate this extension; only v3.2 revisions claim its complete semantic guarantees.
    if proposal.odcs_api_version != "v3.2.0":
        return
    scope = validate_extension(proposal.odcs_document, proposal.policies)
    products = {approval.data_product_id for approval in contract.data_products}
    unstructured = product_formats(db, products)
    validate_release_bindings(db, scope.bundles, unstructured)
    if scope.use_case_id is not None and scope.use_case_id != contract.use_case_id:
        raise invalid(
            "ODCS_EXTENSION",
            "customProperties.use_case_id",
            "Use Case must match the contract activity",
        )
    for item in scope.product_releases:
        release = db.get(DataProductRelease, item.release_id)
        if (
            item.data_product_id not in products
            or release is None
            or release.data_product_id != item.data_product_id
            or release.version != item.version
            or (item.data_format == "unstructured")
            != (item.data_product_id in unstructured)
        ):
            raise invalid(
                "ODCS_EXTENSION",
                "customProperties.product_releases",
                "Each captured release must match its participating Product",
            )
    if any(binding.data_product_id in unstructured for binding in proposal.bindings):
        raise invalid(
            "BUNDLE_SCOPE",
            "bindings",
            "Unstructured products cannot carry table bindings",
        )
    if (
        scope.data_use_contract_id != contract.id
        or scope.use_case_activity_id != contract.use_case_activity_id
        or scope.data_product_ids != sorted(products)
    ):
        raise invalid(
            "ODCS_EXTENSION",
            "customProperties",
            "Contract, Activity and Product identities must match this DUC exactly",
        )
    if not semantic_equal(
        [preview.model_dump(mode="json") for preview in scope.filter_previews],
        [preview.model_dump(mode="json") for preview in previews],
    ):
        raise invalid(
            "FILTER_PREVIEW",
            "customProperties.filter_previews",
            "WHERE previews must match the backend-validated predicate and bound parameters",
        )
    expected_columns = {
        (table.data_product_id, table.table_asset_id, column.column_asset_id)
        for table in proposal.bindings
        for column in table.columns
    }
    if expected_columns != {
        (column.data_product_id, column.table_asset_id, column.column_asset_id)
        for column in proposal.policies.columns
    }:
        raise invalid(
            "COLUMN_PROJECTION",
            "policies.columns",
            "Every bound column requires an explicit Include, Exclude or Mask decision",
        )
    for row in proposal.policies.row_filters:
        if (
            not {
                (row.data_product_id, row.table_asset_id, identity)
                for identity in row.referenced_column_asset_ids
            }
            <= expected_columns
        ):
            raise invalid(
                "FILTER_BINDING",
                "policies.row_filters",
                "Filter columns must belong to the originally requested table projection",
            )
    raw_objects = proposal.odcs_document.get("schema")
    assert isinstance(raw_objects, list)
    objects = {item.get("id"): item for item in raw_objects if isinstance(item, dict)}
    servers = proposal.odcs_document.get("servers", [])
    servers = (
        [server for server in servers if isinstance(server, dict)]
        if isinstance(servers, list)
        else []
    )
    # Fetch evidence once, but report errors in the original table and property order.
    column_ids = {column_id for _, _, column_id in expected_columns}
    assets, ambiguous = bound_assets(
        db, column_ids | {binding.table_asset_id for binding in proposal.bindings}
    )
    attributes = load_column_attributes(db, column_ids)
    used_servers: set[str] = set()
    for binding in proposal.bindings:
        table = assets.get(binding.table_asset_id)
        assert table is not None
        if table.source_system is None:
            raise invalid(
                "PHYSICAL_LOCATION",
                "bindings",
                "A table must belong to a Source System",
            )
        location = resolve_location(table, table.source_system)
        validate_location_uniqueness(table, ambiguous)
        used_servers.add(location.server_reference)
        server = [
            entry
            for entry in servers
            if entry.get("server") == location.server_reference
        ]
        if len(server) != 1 or (
            location.catalog is not None
            and (
                # DAP catalogue metadata keeps a custom server while Unity retains its connector type.
                server[0].get("type")
                != (
                    "databricks"
                    if location.source_type == "databricks_unity_catalog"
                    else "custom"
                )
                or server[0].get("catalog") != location.catalog
                or server[0].get("schema") != location.schema_name
            )
        ):
            raise invalid(
                "SOURCE_LOCATION",
                "servers",
                "Each table requires one matching source-qualified server namespace",
            )
        value = objects[binding.odcs_object_id]
        expected = AssetIdentity(
            data_product_id=binding.data_product_id,
            table_asset_id=table.id,
            classification_code=binding.classification_code,
            location=location,
        )
        validate_identity(value, expected)
        if value.get("physicalName") != location.physical_name:
            raise invalid(
                "PHYSICAL_LOCATION",
                "schema.physicalName",
                "Use the canonical qualified physical table name",
            )
        raw_properties = value.get("properties")
        assert isinstance(raw_properties, list)
        properties = {
            item.get("id"): item for item in raw_properties if isinstance(item, dict)
        }
        for column_binding in binding.columns:
            column = assets.get(column_binding.column_asset_id)
            assert column is not None
            column_location = resolve_location(column, table.source_system)
            validate_location_uniqueness(column, ambiguous)
            validate_column_location(column_location, location)
            item = properties[column_binding.odcs_property_id]
            identity = AssetIdentity(
                data_product_id=binding.data_product_id,
                table_asset_id=table.id,
                column_asset_id=column.id,
                classification_code=column_binding.classification_code,
                location=column_location,
            )
            validate_identity(item, identity)
            native, logical, nullable = resolve_column_metadata(column, attributes)
            if (
                item.get("physicalName") != column_location.column
                or item.get("physicalType") != native
                or item.get("logicalType") != logical
                or (nullable is not None and item.get("required") != (not nullable))
            ):
                raise invalid(
                    "COLUMN_METADATA",
                    "schema.properties",
                    "Physical name, type and known nullability must match discovered column metadata",
                )
    for binding in scope.bundles:
        if binding.odcs_object_id is not None and not semantic_equal(
            objects.get(binding.odcs_object_id), bundle_object(binding)
        ):
            raise invalid(
                "BUNDLE_SCOPE",
                "schema",
                "ODCS bundle objects must match the captured recursive roots",
            )
        location = binding.location
        if location is None:
            continue
        used_servers.add(location.server_reference)
        matching = [
            entry
            for entry in servers
            if entry.get("server") == location.server_reference
        ]
        if (
            len(matching) != 1
            or matching[0].get("catalog") != location.catalog
            or matching[0].get("schema") != location.schema_name
        ):
            raise invalid(
                "SOURCE_LOCATION",
                "servers",
                "Each bundle requires its captured source namespace",
            )
        source = custom_value(matching[0], "sourceIdentity")
        if (
            not isinstance(source, dict)
            or source.get("source_system_id") != location.source_system_id
            or source.get("source_system_code") != location.source_system_code
            or source.get("source_type") not in tuple(UNITY_SOURCE_TYPES)
            or location.source_type not in UNITY_SOURCE_TYPES
        ):
            raise invalid(
                "SOURCE_LOCATION",
                "servers",
                "Bundle source identity must match its server",
            )
    if {
        name for entry in servers if isinstance((name := entry.get("server")), str)
    } != used_servers or len(servers) != len(used_servers):
        raise invalid(
            "SOURCE_LOCATION",
            "servers",
            "Declare exactly the source namespaces used by this contract",
        )


def validate_identity(container: dict[str, JsonValue], expected: AssetIdentity) -> None:
    # Identity copies inside portable ODCS must not disagree with validated sidecar bindings or catalogue locations.
    try:
        actual = AssetIdentity.model_validate(custom_value(container, ASSET_PROPERTY))
    except ValidationError:
        raise invalid(
            "ASSET_IDENTITY", "customProperties", "Malformed Marketplace Asset identity"
        ) from None
    if actual != expected:
        raise invalid(
            "ASSET_IDENTITY",
            "customProperties",
            "Stable Product/Asset/source identities and effective classifications must match their bindings",
        )


def bound_assets(db: Session, ids: set[int]) -> tuple[dict[int, Asset], set[int]]:
    # Check each selected path against the entire eligible inventory, including unbound peers.
    peer = aliased(Asset)
    duplicate = (
        select(peer.id)
        .where(
            peer.source_system_id == Asset.source_system_id,
            peer.external_qualified_name == Asset.external_qualified_name,
            peer.id != Asset.id,
            peer.status.in_({"active", "deprecated"}),
        )
        .correlate(Asset)
        .exists()
    )
    assets: dict[int, Asset] = {}
    ambiguous: set[int] = set()
    for batch in asset_batches(ids):
        # Location parsing needs the Asset type even when the session starts with no loaded Assets.
        for asset, conflict in db.execute(
            select(Asset, duplicate)
            .options(joinedload(Asset.asset_type))
            .where(Asset.id.in_(batch))
        ):
            assets[asset.id] = asset
            if conflict:
                ambiguous.add(asset.id)
    return assets, ambiguous


def validate_location_uniqueness(asset: Asset, ambiguous: set[int]) -> None:
    # Native external IDs allow historical path reuse, but only one available record can claim a location.
    if asset.id in ambiguous:
        raise invalid(
            "PHYSICAL_AMBIGUITY",
            f"assets/{asset.id}",
            "Multiple available Assets claim the same source-qualified location; reconcile the inventory before submission",
        )
