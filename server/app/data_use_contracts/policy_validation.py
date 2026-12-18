"""Catalogue-backed access policy checks and parameterized, display-only relational previews."""

from pydantic import JsonValue, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetAttributeType, AssetAttributeValue
from app.authorization.principal import Principal
from app.classifications.definitions import ClassificationTargetType
from app.classifications.schemas import TargetReference
from app.data_use_contracts.bundle_scope import validate_bundle_decisions
from app.data_use_contracts.filter_predicates import (
    FilterComparison,
    FilterExpression,
    Scalar,
)
from app.data_use_contracts.filter_types import validate_filter_types
from app.data_use_contracts.models import DataUseContract
from app.data_use_contracts.native_types import (
    asset_batches,
    load_column_attributes,
    load_columns,
)
from app.data_use_contracts.odcs_extension import (
    SCOPE_PROPERTY,
    ContractScope,
    custom_value,
)
from app.data_use_contracts.odcs_metadata import shared_document_properties
from app.data_use_contracts.physical_locations import (
    UNITY_SOURCE_TYPES,
    resolve_location,
)
from app.data_use_contracts.policies import (
    AccessPolicies,
    Author,
    ColumnPolicy,
    MaskPolicy,
    ProductScope,
    RowFilter,
    TablePolicy,
)
from app.data_use_contracts.policy_validation_errors import invalid as invalid
from app.data_use_contracts.product_membership import ProductMembership
from app.data_use_contracts.requested_scope import effective_codes
from app.data_use_contracts.revision_schemas import (
    AccessPolicyDocument,
    ColumnSnapshot,
    FilterPreview,
    ProposedRevision,
    ScopeSnapshot,
    TableSnapshot,
)
from app.data_use_contracts.revisions import (
    MaskRegistry,
    _descendants,
    _validate_policies,
)
from app.users.model import User


def stored_policies(
    document: AccessPolicyDocument,
    actor: Author,
    summary: str,
    before: AccessPolicies,
    changed: set[int],
    tables: list[TableSnapshot],
) -> AccessPolicies:
    # Unchanged scopes retain the exact stored owner attribution and legacy fingerprint representation.
    previous = {product.data_product_id: product for product in before.products}
    ids = (
        {t.data_product_id for t in tables}
        | {t.data_product_id for t in document.tables}
        | {c.data_product_id for c in document.columns}
        | {r.data_product_id for r in document.row_filters}
        | {p.data_product_id for p in document.product_conditions}
    )
    products = []
    for product_id in sorted(ids):
        if product_id not in changed and product_id in previous:
            products.append(previous[product_id].model_copy(deep=True))
            continue
        table_ids = (
            {t.table_asset_id for t in tables if t.data_product_id == product_id}
            | {
                t.table_asset_id
                for t in document.tables
                if t.data_product_id == product_id
            }
            | {
                c.table_asset_id
                for c in document.columns
                if c.data_product_id == product_id
            }
            | {
                r.table_asset_id
                for r in document.row_filters
                if r.data_product_id == product_id
            }
        )
        policies = []
        for table_id in sorted(table_ids):
            columns = []
            for column in sorted(
                (
                    c
                    for c in document.columns
                    if c.data_product_id == product_id and c.table_asset_id == table_id
                ),
                key=lambda c: c.column_asset_id,
            ):
                mask = (
                    MaskPolicy(
                        policy_id=column.masking_policy_id,
                        version=column.masking_policy_version,
                        parameters=column.parameters,
                        expected_output_type=column.expected_output_type,
                        scope=f"product:{product_id}/table:{table_id}",
                        reason=column.reason,
                    )
                    if column.action == "mask"
                    and column.masking_policy_id is not None
                    and column.masking_policy_version is not None
                    else None
                )
                columns.append(
                    ColumnPolicy(
                        column_asset_id=column.column_asset_id,
                        action=column.action,
                        mask=mask,
                        reason=column.reason,
                    )
                )
            filters = [
                RowFilter(
                    table_asset_id=table_id,
                    filter_id=str(row.filter_id),
                    expression=row.predicate,
                    parameters=row.parameters,
                    reason=row.reason,
                    author=actor,
                )
                for row in sorted(
                    document.row_filters, key=lambda row: str(row.filter_id)
                )
                if row.data_product_id == product_id and row.table_asset_id == table_id
            ]
            policies.append(
                TablePolicy(
                    table_asset_id=table_id,
                    action=next(
                        (
                            t.action
                            for t in document.tables
                            if t.data_product_id == product_id
                            and t.table_asset_id == table_id
                        ),
                        None,
                    ),
                    reason=next(
                        (
                            t.reason
                            for t in document.tables
                            if t.data_product_id == product_id
                            and t.table_asset_id == table_id
                        ),
                        None,
                    ),
                    columns=columns,
                    row_filters=filters,
                )
            )
        conditions = next(
            (
                p.conditions
                for p in document.product_conditions
                if p.data_product_id == product_id
            ),
            [],
        )
        products.append(
            ProductScope(
                data_product_id=product_id,
                tables=policies,
                conditions=conditions,
                author=actor,
                reason=summary,
            )
        )
    return AccessPolicies(
        products=products, shared_conditions=document.shared_conditions
    )


def _render_filter(
    expression: FilterExpression,
    names: dict[int, str],
    input_parameters: dict[str, Scalar | list[Scalar]],
    parameters: dict[str, Scalar],
) -> str:
    # Every name comes from an already validated catalogue record; parameter slots are server-generated.
    if not isinstance(expression, FilterComparison):
        return (
            "("
            + f" {expression.op.upper()} ".join(
                _render_filter(item, names, input_parameters, parameters)
                for item in expression.arguments
            )
            + ")"
        )
    identifier = "`" + names[expression.column_asset_id].replace("`", "``") + "`"
    operators = {
        "eq": "=",
        "ne": "<>",
        "gt": ">",
        "gte": ">=",
        "lt": "<",
        "lte": "<=",
        "in": "IN",
        "not_in": "NOT IN",
        "is_null": "IS NULL",
        "is_not_null": "IS NOT NULL",
    }
    operator = operators[expression.op]
    if expression.parameter is None:
        return f"{identifier} {operator}"
    value = input_parameters[expression.parameter]
    values = value if isinstance(value, list) else [value]
    slots = []
    for item in values:
        key = f"p{len(parameters)}"
        parameters[key] = item
        slots.append(":" + key)
    value_preview = (
        "(" + ", ".join(slots) + ")" if isinstance(value, list) else slots[0]
    )
    return f"{identifier} {operator} {value_preview}"


def validate_policy_document(
    db: Session,
    contract: DataUseContract,
    document: AccessPolicyDocument,
    actor: Principal,
    masks: MaskRegistry,
) -> list[FilterPreview]:
    # Reuse Task 1's real table/column membership and approved masking schema validation.
    owner = (
        Author(user_id=actor.id)
        if isinstance(actor, User)
        else Author(agent_id=actor.agent_id)
    )
    policies = stored_policies(
        document,
        owner,
        "Policy validation",
        AccessPolicies(),
        {c.data_product_id for c in document.columns}
        | {t.data_product_id for t in document.tables}
        | {r.data_product_id for r in document.row_filters}
        | {p.data_product_id for p in document.product_conditions},
        [],
    )
    try:
        _validate_policies(db, contract, policies, masks)
    except (ValueError, ValidationError) as error:
        # Do not reflect rejected parameter values from Pydantic exception text.
        message = (
            "Masking parameters do not match the approved policy schema"
            if isinstance(error, ValidationError)
            else str(error)
        )
        raise invalid("ACCESS_POLICY", "policies", message) from None
    # Multiple filters may use the same physical column, including repeated comparisons.
    filter_columns = load_columns(
        db,
        (
            identity
            for row in document.row_filters
            for identity in row.referenced_column_asset_ids
        ),
    )
    attributes = (
        load_column_attributes(db, filter_columns)
        if document.target == "source_system"
        else {}
    )
    previews = []
    for row in document.row_filters:
        table = db.get(Asset, row.table_asset_id)
        # Catalogue-only DAP restrictions are metadata previews under the source-system profile.
        dap_profile = (
            table is not None
            and table.source_system is not None
            and table.source_system.source_type == "other"
            and document.target == "source_system"
            and (table.external_qualified_name or "").startswith("dap_catalog://")
        )
        if (
            table is None
            or table.source_system is None
            or (
                table.source_system.source_type not in (UNITY_SOURCE_TYPES | {"mysql"})
                and not dap_profile
            )
            or (
                document.target == "mysql"
                and table.source_system.source_type != "mysql"
            )
            or (
                document.target == "databricks"
                and table.source_system.source_type not in UNITY_SOURCE_TYPES
            )
        ):
            raise invalid(
                "FILTER_TARGET",
                "policies.row_filters",
                "Choose a supported filter profile matching the table's Source System",
            )
        if dap_profile:
            # The preview must still reference a canonical registered DAP table.
            resolve_location(table, table.source_system)
        names: dict[int, str] = {}
        for identity in row.referenced_column_asset_ids:
            column = filter_columns.get(identity)
            assert column is not None
            # Generated contracts use connector-qualified physical column names; old MySQL snapshots retain their profile.
            names[identity] = (
                (resolve_location(column, table.source_system).column or column.name)
                if document.target != "mysql"
                else column.name
            )
        # Generated ODCS profiles carry reviewed native types; legacy manual snapshots retain their older compatibility path.
        if document.target == "source_system":
            validate_filter_types(row, filter_columns, attributes)
        parameters: dict[str, Scalar] = {}

        previews.append(
            FilterPreview(
                filter_id=row.filter_id,
                data_product_id=row.data_product_id,
                table_asset_id=row.table_asset_id,
                where_preview="WHERE "
                + _render_filter(row.predicate, names, row.parameters, parameters),
                parameters=parameters,
            )
        )
    return previews


def _objects(
    document: dict[str, JsonValue], key: str
) -> dict[str, dict[str, JsonValue]]:
    # Stable ODCS IDs are mandatory for Marketplace bindings, even where the standard makes them optional.
    values = document.get(key, [])
    if not isinstance(values, list):
        raise invalid(
            "ODCS_BINDING", key, "Expected an array of identified ODCS schema elements"
        )
    result = {}
    for item in values:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise invalid(
                "ODCS_BINDING",
                key,
                "Each bound ODCS schema element requires a stable id",
            )
        identity = item["id"]
        assert isinstance(identity, str)
        if identity in result:
            raise invalid(
                "ODCS_BINDING",
                key,
                "ODCS element IDs must be unique within their containing array",
            )
        result[identity] = item
    return result


def _snapshot_native_types(
    db: Session, columns: dict[int, Asset]
) -> dict[int, str | None]:
    # Legacy snapshots compare only the native_type attribute, preferring text over string.
    result: dict[int, str | None] = {}
    for batch in asset_batches(columns):
        rows = db.execute(
            select(
                AssetAttributeValue.asset_id,
                func.coalesce(
                    AssetAttributeValue.value_text, AssetAttributeValue.value_string
                ),
            )
            .join(
                AssetAttributeType,
                AssetAttributeType.id == AssetAttributeValue.attribute_type_id,
            )
            .where(
                AssetAttributeValue.asset_id.in_(batch),
                AssetAttributeType.code == "native_type",
            )
        )
        for identity, native in rows:
            result.setdefault(identity, native)
    return result


def build_snapshot(
    db: Session, actor: Principal, proposal: ProposedRevision
) -> ScopeSnapshot:
    # Bind the entire document projection: unbound schema objects cannot bypass product authorization.
    objects = _objects(proposal.odcs_document, "schema")
    result = proposal_snapshot(proposal)
    validate_bundle_decisions(result.bundles, proposal.policies)
    references: list[tuple[TargetReference, str]] = []
    columns_by_id = load_columns(
        db,
        (
            column.column_asset_id
            for binding in proposal.bindings
            for column in binding.columns
        ),
    )
    native_types = _snapshot_native_types(db, columns_by_id)
    # Recheck the live catalogue independently of preview and subsequent policy checks.
    membership = ProductMembership(db)
    membership.load(
        {binding.table_asset_id for binding in proposal.bindings}
        | {
            column.column_asset_id
            for binding in proposal.bindings
            for column in binding.columns
        }
    )
    for binding in proposal.bindings:
        table = db.get(Asset, binding.table_asset_id)
        if (
            table is None
            or table.asset_type.code not in {"table", "view"}
            or not membership.table_belongs(
                table.id,
                binding.data_product_id,
                {c.column_asset_id for c in binding.columns},
            )
        ):
            raise invalid(
                "TABLE_MEMBERSHIP",
                "bindings",
                "Table must belong unambiguously to the selected Data Product",
            )
        if binding.canonical_location != table.external_qualified_name:
            raise invalid(
                "CANONICAL_LOCATION",
                "bindings.canonical_location",
                "Canonical location must match the stable catalogue Asset's current qualified name",
            )
        object_value = objects[binding.odcs_object_id]
        physical_names = {
            None,
            table.name,
            table.external_qualified_name,
        }
        if proposal.odcs_api_version == "v3.2.0":
            if table.source_system is None:
                raise invalid(
                    "PHYSICAL_LOCATION", "bindings", "Table requires a Source System"
                )
            physical_names.add(
                resolve_location(table, table.source_system).physical_name
            )
        if object_value.get("physicalName") not in physical_names:
            raise invalid(
                "PHYSICAL_NAME",
                "odcs_document.schema.physicalName",
                "Physical name must match the bound catalogue table",
            )
        columns = _objects(object_value, "properties")
        if set(columns) != {column.odcs_property_id for column in binding.columns}:
            raise invalid(
                "ODCS_BINDING",
                "bindings.columns",
                "Bind every ODCS property exactly once; nested or unbound properties require a supported catalogue mapping",
            )
        descendants = _descendants(db, table.id)
        references.append(
            (
                TargetReference(
                    target_type=ClassificationTargetType.DATA_ASSET, target_id=table.id
                ),
                binding.classification_code,
            )
        )
        for column_binding in binding.columns:
            column = columns_by_id.get(column_binding.column_asset_id)
            if (
                column is None
                or column.asset_type.code != "column"
                or column.id not in descendants
                or not membership.belongs(column.id, binding.data_product_id)
            ):
                raise invalid(
                    "COLUMN_MEMBERSHIP",
                    "bindings.columns",
                    "Column must be a descendant of this table and accountable to the same product",
                )
            if column_binding.canonical_location != column.external_qualified_name:
                raise invalid(
                    "CANONICAL_LOCATION",
                    "bindings.columns.canonical_location",
                    "Column location must match its stable catalogue Asset",
                )
            value = columns[column_binding.odcs_property_id]
            column_names = {
                None,
                column.name,
                column.external_qualified_name,
            }
            if proposal.odcs_api_version == "v3.2.0" and column.source_system:
                column_names.add(resolve_location(column, column.source_system).column)
            if value.get("physicalName") not in column_names:
                raise invalid(
                    "PHYSICAL_NAME",
                    "odcs_document.schema.properties.physicalName",
                    "Physical name must match the bound catalogue column",
                )
            if value.get("properties") or value.get("items"):
                raise invalid(
                    "UNSUPPORTED_NESTED_MAPPING",
                    "bindings.columns",
                    "Nested property mappings are not supported by the current table/column target",
                )
            if value.get("classification") not in {
                None,
                column_binding.classification_code,
            }:
                raise invalid(
                    "CLASSIFICATION",
                    "odcs_document.schema.properties.classification",
                    "ODCS classification must match the bound effective classification",
                )
            # Native types can be stored as text or as legacy string attributes.
            native = native_types.get(column.id)
            if native is not None and value.get("physicalType") != native:
                raise invalid(
                    "PHYSICAL_TYPE",
                    "odcs_document.schema.properties.physicalType",
                    "Physical type must match the catalogue native_type attribute",
                )
            references.append(
                (
                    TargetReference(
                        target_type=ClassificationTargetType.DATA_ASSET,
                        target_id=column.id,
                    ),
                    column_binding.classification_code,
                )
            )
    # Reuse the existing inheritance resolver; unclassified stays explicit rather than defaulting to Public.
    # Both human and independent-agent submissions use the same provenance-free classification calculation.
    for offset in range(0, len(references), 100):
        batch = references[offset : offset + 100]
        actual = effective_codes(db, {reference.target_id for reference, _ in batch})
        for reference, expected in batch:
            if expected != actual[reference.target_id]:
                raise invalid(
                    "CLASSIFICATION",
                    "bindings.classification_code",
                    "Classification obligations must match the Asset's effective inherited classification",
                )
    table_columns = {
        (table.data_product_id, table.table_asset_id): {
            column.column_asset_id for column in table.columns
        }
        for table in result.tables
    }
    for policy in proposal.policies.columns:
        if policy.column_asset_id not in table_columns.get(
            (policy.data_product_id, policy.table_asset_id), set()
        ):
            raise invalid(
                "POLICY_BINDING",
                "policies.columns",
                "Policy column is not part of the bound ODCS projection",
            )
    for table in proposal.policies.tables:
        # A catalogue table outside the captured request is never a valid access decision.
        if (table.data_product_id, table.table_asset_id) not in table_columns:
            raise invalid(
                "POLICY_BINDING",
                "policies.tables",
                "Table decision must reference a requested bound table",
            )
    for row in proposal.policies.row_filters:
        if (
            not set(row.referenced_column_asset_ids)
            <= table_columns.get((row.data_product_id, row.table_asset_id), set())
            or (row.data_product_id, row.table_asset_id) not in table_columns
        ):
            raise invalid(
                "POLICY_BINDING",
                "policies.row_filters",
                "Every filter column must be bound to the same product and table",
            )
    return result


def proposal_snapshot(proposal: ProposedRevision) -> ScopeSnapshot:
    # Inspect declared changes before any target lookups so unauthorized product mutations return 403.
    objects = _objects(proposal.odcs_document, "schema")
    bundles = (
        ContractScope.model_validate(
            custom_value(proposal.odcs_document, SCOPE_PROPERTY)
        ).bundles
        if proposal.policies.bundles
        else []
    )
    bound = {binding.odcs_object_id for binding in proposal.bindings}
    bundle_objects = {
        binding.odcs_object_id
        for binding in bundles
        if binding.odcs_object_id is not None
    }
    if bound & bundle_objects or set(objects) != bound | bundle_objects:
        raise invalid(
            "ODCS_BINDING", "bindings", "Bind every ODCS schema object exactly once"
        )
    tables = []
    for binding in proposal.bindings:
        value = objects[binding.odcs_object_id]
        properties = _objects(value, "properties")
        if set(properties) != {column.odcs_property_id for column in binding.columns}:
            raise invalid(
                "ODCS_BINDING",
                "bindings.columns",
                "Bind every ODCS property exactly once",
            )
        columns = [
            ColumnSnapshot(
                column_asset_id=column.column_asset_id,
                odcs_property_id=column.odcs_property_id,
                canonical_location=column.canonical_location,
                classification_code=column.classification_code,
                logical_type=properties[column.odcs_property_id].get("logicalType"),
                physical_type=properties[column.odcs_property_id].get("physicalType"),
                properties={
                    key: item
                    for key, item in properties[column.odcs_property_id].items()
                    if key not in {"logicalType", "physicalType", "id"}
                },
            )
            for column in binding.columns
        ]
        tables.append(
            TableSnapshot(
                data_product_id=binding.data_product_id,
                table_asset_id=binding.table_asset_id,
                odcs_object_id=binding.odcs_object_id,
                canonical_location=binding.canonical_location,
                classification_code=binding.classification_code,
                logical_type=value.get("logicalType"),
                physical_type=value.get("physicalType"),
                properties={
                    key: item
                    for key, item in value.items()
                    if key not in {"logicalType", "physicalType", "id", "properties"}
                },
                columns=columns,
            )
        )
    return ScopeSnapshot(
        bindings_complete=True,
        policies=proposal.policies,
        tables=tables,
        bundles=bundles,
        document_properties=shared_document_properties(proposal.odcs_document),
    )
