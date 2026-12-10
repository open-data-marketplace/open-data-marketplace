"""Capture and validate Catalogue evidence for a Data Product's declared interfaces."""

from copy import deepcopy

from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.attribute_values import read_value
from app.assets.model import (
    Asset,
    AssetAttributeType,
    AssetAttributeValue,
    AssetRelationship,
    AssetRelationshipType,
)
from app.connectors.errors import ConnectorDiscoveryError
from app.connectors.models import complete_column_population
from app.data_products.declaration_errors import DeclarationIssue, pointer
from app.data_products.publication_declaration import (
    invalid,
    mapping_path,
    qualified_name_key,
)
from app.data_products.publication_schemas import OutputElement
from app.data_products.release_compatibility import (
    SCHEMA_ATTRIBUTES,
    SCHEMA_METADATA,
    connector_schema_facts,
    element_parent_key,
    facts,
    normalize_schema_facts,
    same_schema_value,
)
from app.source_systems.model import SourceSystemSyncRun
from app.source_systems.scan_model import DiscoveredContainer

JSON_VALUE = TypeAdapter(JsonValue)


MAX_SCHEMA_COLUMNS = 2000


def column_parent(db: Session, column: Asset) -> Asset:
    # Hidden conflicting parents also invalidate a column's physical identity.
    parents = list(
        db.scalars(
            select(Asset)
            .join(AssetRelationship, AssetRelationship.source_asset_id == Asset.id)
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.target_asset_id == column.id,
                AssetRelationshipType.code == "contains",
                AssetRelationshipType.is_active.is_(True),
            )
            .order_by(Asset.id)
            .limit(2)
            .with_for_update(of=(Asset, AssetRelationship, AssetRelationshipType))
            .execution_options(populate_existing=True, include_excluded_assets=True)
        )
    )
    if (
        len(parents) != 1
        or parents[0].asset_type.code not in {"table", "view"}
        or not parents[0].asset_type.is_active
        or parents[0].status != "active"
        or not parents[0].scan_eligible
        or parents[0].marketplace_retired_at is not None
        or parents[0].source_system_id != column.source_system_id
        or parents[0].effective_domain_id != column.effective_domain_id
    ):
        raise invalid(
            "Published columns require one eligible direct table/view parent",
            "ASSET_CONTAINMENT",
        )
    return parents[0]


def complete_schema_outputs(
    db: Session, outputs: dict[str, tuple[OutputElement, Asset]]
) -> tuple[
    dict[str, tuple[OutputElement, Asset]], dict[str, JsonValue], dict[int, int]
]:
    # Descendant evidence is a publication promise, not additional live Product membership.
    from app.unity_catalog.sync.generation_coverage import finalization_pending

    # Reads may expose committed partial metadata, but publication cannot certify any unsettled source generation.
    for source_id in sorted(
        {
            asset.source_system_id
            for _, asset in outputs.values()
            if asset.source_system_id is not None
        }
    ):
        if finalization_pending(db, source_id, lock=True):
            raise invalid(
                "Complete staged metadata finalization before publication",
                "SCHEMA_POPULATION_INCOMPLETE",
            )
    resolved = dict(outputs)
    explicit = {asset.id: name for name, (_mapping, asset) in outputs.items()}
    populations: dict[str, JsonValue] = {}
    parent_ids: dict[int, int] = {}
    column_count = sum(mapping.kind == "column" for mapping, _asset in outputs.values())
    for name, (mapping, table) in sorted(outputs.items()):
        if mapping.kind == "column":
            parent = column_parent(db, table)
            parent_ids[table.id] = parent.id
            declared_parent = outputs.get(
                element_parent_key(name, {"parent": mapping.parent})
            )
            if declared_parent is not None and declared_parent[1].id != parent.id:
                raise invalid(
                    "Explicit column parent conflicts with containment",
                    "ASSET_CONTAINMENT",
                )
        if mapping.kind not in {"table", "view"}:
            continue
        containers = list(
            db.scalars(
                select(Asset)
                .join(AssetRelationship, AssetRelationship.source_asset_id == Asset.id)
                .join(AssetRelationshipType)
                .where(
                    AssetRelationship.target_asset_id == table.id,
                    AssetRelationshipType.code == "contains",
                )
                .limit(2)
                .with_for_update(of=(Asset, AssetRelationship, AssetRelationshipType))
                .execution_options(include_excluded_assets=True, populate_existing=True)
            )
        )
        if len(containers) > 1 or any(
            parent.asset_type.code not in {"catalog", "database", "schema"}
            or parent.id == table.id
            for parent in containers
        ):
            raise invalid(
                "Resolve ambiguous or invalid table/view containment",
                "ASSET_CONTAINMENT",
            )
        # Check the table once and each child directly; duplicate endpoint probes can repeatedly scan
        # the whole catalogue in a cached plan. Keep both visibility checks and the existing row locks.
        source_is_eligible = (
            select(Asset.id)
            .where(
                Asset.id == table.id,
                Asset.scan_eligible.is_(True),
                Asset.marketplace_retired_at.is_(None),
            )
            .correlate(None)
            .exists()
        )
        children = list(
            db.scalars(
                select(Asset)
                .join(AssetRelationship, AssetRelationship.target_asset_id == Asset.id)
                .join(AssetRelationshipType)
                .where(
                    AssetRelationship.source_asset_id == table.id,
                    AssetRelationshipType.code == "contains",
                    Asset.scan_eligible.is_(True),
                    Asset.marketplace_retired_at.is_(None),
                    source_is_eligible,
                )
                .order_by(Asset.id)
                .limit(MAX_SCHEMA_COLUMNS + 1)
                .with_for_update(of=(Asset, AssetRelationship, AssetRelationshipType))
                .execution_options(include_excluded_assets=True, populate_existing=True)
            )
        )
        if len(children) > MAX_SCHEMA_COLUMNS:
            raise invalid(
                "A release supports at most 2000 discovered columns", "SCHEMA_LIMIT"
            )
        inventory = list(
            db.scalars(
                select(DiscoveredContainer)
                .where(DiscoveredContainer.imported_asset_id == table.id)
                .limit(2)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        if len(inventory) > 1 or any(
            not item.enumeration_complete for item in inventory
        ):
            raise invalid(
                "Complete table/view column discovery before publication",
                "SCHEMA_POPULATION_INCOMPLETE",
            )
        if inventory:
            run = (
                db.get(
                    SourceSystemSyncRun,
                    inventory[0].discovery_run_id,
                    with_for_update=True,
                    populate_existing=True,
                )
                if inventory[0].discovery_run_id is not None
                else None
            )
            effective = (
                (run.scope_json or {}).get("effective") if run is not None else None
            )
            if (
                run is None
                or run.job_kind != "sync"
                or run.status not in {"succeeded", "partially_succeeded"}
                or not isinstance(effective, dict)
                or effective.get("include_columns") is not True
                or inventory[0].kind != table.asset_type.code
                or inventory[0].qualified_name != table.external_qualified_name
                or inventory[0].source_system_id != table.source_system_id
                or run.source_system_id != table.source_system_id
            ):
                raise invalid(
                    "Complete a column-inclusive metadata scan before publication",
                    "SCHEMA_POPULATION_INCOMPLETE",
                )
            try:
                from app.unity_catalog.sync.enumeration_evidence import for_locators

                enumerations = for_locators(db, run, [inventory[0].qualified_name])
            except (ValidationError, ConnectorDiscoveryError):
                raise invalid(
                    "Column population enumeration evidence is invalid",
                    "SCHEMA_POPULATION_INCOMPLETE",
                ) from None
            if not complete_column_population(
                inventory[0].qualified_name, enumerations
            ):
                raise invalid(
                    "Complete authoritative column enumeration before publication",
                    "SCHEMA_POPULATION_INCOMPLETE",
                )
        elif table.origin == "discovered":
            raise invalid(
                "Discovered tables/views require completed column inventory evidence",
                "SCHEMA_POPULATION_INCOMPLETE",
            )
        if not children and not inventory:
            raise invalid(
                "Discover a complete table/view column population before publication",
                "SCHEMA_POPULATION_INCOMPLETE",
            )
        column_names: set[str] = set()
        qualified_names: set[str] = set()
        identities: set[tuple[int | None, str]] = set()
        column_keys: list[JsonValue] = []
        for column in children:
            if column.asset_type.code != "column" or column.id == table.id:
                raise invalid(
                    "Tables/views may contain only direct columns", "ASSET_CONTAINMENT"
                )
            if column.status in {"archived", "missing"}:
                continue
            if (
                column.status != "active"
                or not column.asset_type.is_active
                or not column.name
                or not column.external_qualified_name
                or column_parent(db, column).id != table.id
            ):
                raise invalid(
                    "Refresh unavailable or ambiguous column metadata before publication",
                    "ASSET_CONTAINMENT",
                )
            identity = (
                column.source_system_id,
                column.external_id or column.external_qualified_name,
            )
            if (
                column.name in column_names
                or column.external_qualified_name in qualified_names
                or identity in identities
            ):
                raise invalid(
                    "Table/view column names and identities must be unique",
                    "ASSET_CONTAINMENT",
                )
            column_names.add(column.name)
            qualified_names.add(column.external_qualified_name)
            identities.add(identity)
            parent_ids[column.id] = table.id
            key = explicit.get(column.id)
            if key is None:
                # Declarations prohibit slashes in logical names, so this internal namespace cannot collide.
                key = f"{name.split('/', 1)[0]}//{table.id}/{column.id}"
                resolved[key] = (
                    OutputElement(
                        logical_name=column.name,
                        kind="column",
                        qualified_name=column.external_qualified_name,
                        parent=mapping.logical_name,
                    ),
                    column,
                )
                column_count += 1
            column_keys.append(key)
        if column_count > MAX_SCHEMA_COLUMNS:
            raise invalid(
                "A release supports at most 2000 discovered columns", "SCHEMA_LIMIT"
            )
        if not column_keys and not inventory:
            raise invalid(
                "A table/view without eligible columns requires complete inventory evidence",
                "SCHEMA_POPULATION_INCOMPLETE",
            )
        populations[name] = {
            "state": "complete",
            "scope": "eligible_direct_catalogue_columns",
            "columns": column_keys,
        }
    # Flat table schemas cannot contain nested columns or a cycle through a column.
    column_ids = [
        asset.id for mapping, asset in resolved.values() if mapping.kind == "column"
    ]
    if (
        db.scalar(
            select(AssetRelationship.id)
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.source_asset_id.in_(column_ids),
                AssetRelationshipType.code == "contains",
            )
            .limit(1)
            .with_for_update()
            .execution_options(include_excluded_assets=True)
        )
        is not None
    ):
        raise invalid(
            "Published columns cannot contain nested or cyclic Assets",
            "ASSET_CONTAINMENT",
        )
    return resolved, populations, parent_ids


def schema_snapshot(
    db: Session,
    outputs: dict[str, tuple[OutputElement, Asset]],
    inputs: dict[str, tuple[OutputElement, Asset]],
    *,
    require_complete: bool = True,
    description_overrides: dict[int, str | None] | None = None,
    expand_columns: bool = True,
) -> dict[str, JsonValue]:
    explicit_names = set(outputs)
    populations: dict[str, JsonValue] = {}
    parent_ids: dict[int, int] = {}
    if expand_columns:
        outputs, populations, parent_ids = complete_schema_outputs(db, outputs)
    descriptions = description_overrides if description_overrides is not None else {}
    elements: dict[str, JsonValue] = {}
    for name, (mapping, asset) in sorted(outputs.items()):
        attributes: dict[str, JsonValue] = {}
        for definition, value in db.execute(
            select(AssetAttributeType, AssetAttributeValue)
            .join(
                AssetAttributeValue,
                AssetAttributeType.id == AssetAttributeValue.attribute_type_id,
            )
            .where(
                AssetAttributeValue.asset_id == asset.id,
                AssetAttributeType.code.in_(SCHEMA_ATTRIBUTES | SCHEMA_METADATA),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ):
            if definition.code in attributes:
                raise invalid(
                    "Schema metadata requires unambiguous single-valued attributes"
                )
            attributes[definition.code] = read_value(
                definition.data_type, definition.is_multi_value, [value]
            )
        # Retained provider observations supersede stale, previously promoted copies of the same facts.
        source_metadata = asset.metadata_json or {}
        connector_facts = connector_schema_facts(source_metadata, mapping.kind)
        metadata = (
            connector_facts
            if isinstance(source_metadata.get("_source_sync"), dict)
            else dict(source_metadata)
        )
        attributes = normalize_schema_facts(attributes)
        metadata = normalize_schema_facts(metadata)
        elements[name] = {
            "asset_id": asset.id,
            "qualified_name": mapping.qualified_name,
            "kind": mapping.kind,
            "parent": mapping.parent,
            "catalog_name": asset.name,
            "description": descriptions.get(asset.id, asset.description),
            "attributes": attributes,
            "metadata": JSON_VALUE.validate_python(
                {k: v for k, v in metadata.items() if k in SCHEMA_METADATA}
            ),
        }
        if expand_columns and any(
            key in metadata and not same_schema_value(value, metadata[key])
            for key, value in attributes.items()
        ):
            raise invalid(
                "Catalog attribute and connector metadata disagree",
                "CATALOG_EVIDENCE_CONFLICT",
            )
        if require_complete and mapping.kind == "column":
            # Unknown physical type/nullability cannot establish a safe first schema baseline.
            if not any(
                isinstance(attributes.get(k, metadata.get(k)), str)
                for k in ("native_type", "data_type")
            ):
                raise invalid("Discover a column type before publication")
            if not isinstance(
                attributes.get("nullable", metadata.get("nullable")), bool
            ):
                raise invalid("Discover column nullability before publication")
    asset_ids = sorted(
        {asset.id for _mapping, asset in [*outputs.values(), *inputs.values()]}
    )
    relationships: list[JsonValue] = [
        {
            "type": kind.code,
            "source_asset_id": edge.source_asset_id,
            "target_asset_id": edge.target_asset_id,
            "metadata": JSON_VALUE.validate_python(edge.metadata_json),
        }
        for edge, kind in db.execute(
            select(AssetRelationship, AssetRelationshipType)
            .join(AssetRelationshipType)
            .where(
                AssetRelationship.source_asset_id.in_(asset_ids),
                AssetRelationship.target_asset_id.in_(asset_ids),
            )
            .order_by(
                AssetRelationshipType.code,
                AssetRelationship.source_asset_id,
                AssetRelationship.target_asset_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ]
    snapshot: dict[str, JsonValue] = {
        "elements": elements,
        "relationships": relationships,
        "inputs": {
            name: {
                **mapping.model_dump(
                    mode="json",
                    exclude={
                        "schema_assertions",
                        "description",
                        "format",
                        "entry_point",
                        "validation_evidence",
                    },
                ),
                "description": descriptions.get(asset.id, asset.description),
                "asset_id": asset.id,
            }
            for name, (mapping, asset) in sorted(inputs.items())
        },
    }
    if expand_columns:
        # Explicit markers distinguish a complete future baseline from immutable historical shallow evidence.
        snapshot["snapshot_version"] = 2
        snapshot["inferred_elements"] = [
            name for name in sorted(set(outputs) - explicit_names)
        ]
        snapshot["asset_identities"] = {
            name: {
                **(
                    {"source_system_id": asset.source_system_id}
                    if asset.source_system_id is not None
                    else {}
                ),
                **(
                    {"external_id": asset.external_id}
                    if asset.external_id is not None
                    else {}
                ),
                **(
                    {"parent_asset_id": parent_ids[asset.id]}
                    if asset.id in parent_ids
                    else {}
                ),
            }
            for name, (_mapping, asset) in sorted(outputs.items())
        }
        for population in populations.values():
            columns = (
                population.get("columns") if isinstance(population, dict) else None
            )
            if isinstance(population, dict) and isinstance(columns, list):

                def order(key: JsonValue) -> tuple[bool, int, str]:
                    evidence = elements.get(key) if isinstance(key, str) else None
                    physical = facts(evidence) if isinstance(evidence, dict) else None
                    position = (
                        physical.get("ordinal_position")
                        if isinstance(physical, dict)
                        else None
                    )
                    if isinstance(position, int) and not isinstance(position, bool):
                        return False, position, str(key)
                    return True, 0, str(key)

                population["columns"] = sorted(columns, key=order)
        snapshot["column_populations"] = populations
    return snapshot


def qualified_name_snapshot(snapshot: dict[str, JsonValue]) -> dict[str, JsonValue]:
    # Compare legacy steward aliases with Qualified-Name-based API identities without rewriting stored evidence.
    result = deepcopy(snapshot)
    renames: dict[str, str] = {}
    for field in ("elements", "inputs"):
        elements = result.get(field)
        if not isinstance(elements, dict):
            continue
        for name, element in elements.items():
            if not isinstance(element, dict) or element.get("kind") not in {
                "table",
                "volume",
                "directory",
            }:
                continue
            qualified_name = element.get("qualified_name")
            if isinstance(qualified_name, str):
                renames[name] = (
                    name.split("/", 1)[0] + "/" + qualified_name_key(qualified_name)
                )
        normalized: dict[str, JsonValue] = {}
        for name, element in elements.items():
            if isinstance(element, dict):
                parent = element.get("parent")
                if isinstance(parent, str):
                    parent_key = name.split("/", 1)[0] + "/" + parent
                    if parent_key in renames:
                        element["parent"] = renames[parent_key].split("/", 1)[1]
                if field == "inputs" and name in renames:
                    element["logical_name"] = renames[name].split("/", 1)[1]
            normalized[renames.get(name, name)] = element
        result[field] = normalized
    for field in ("asset_identities", "column_populations"):
        values = result.get(field)
        if isinstance(values, dict):
            result[field] = {
                renames.get(name, name): value for name, value in values.items()
            }
    return result


def validate_schema_evidence(
    document: dict[str, JsonValue],
    outputs: dict[str, tuple[OutputElement, Asset]],
    snapshot: dict[str, JsonValue],
    *,
    field: str = "outputPorts",
    require_complete: bool = True,
) -> list[DeclarationIssue]:
    # Claims describe expected physical facts; discovery remains the only source of evidence.
    issues: list[DeclarationIssue] = []
    elements = snapshot["elements"]
    if not isinstance(elements, dict):
        raise RuntimeError("Catalog snapshot elements must be an object")
    for name, (mapping, _asset) in outputs.items():
        path = mapping_path(document, name, field)
        evidence = elements[name]
        if not isinstance(evidence, dict):
            raise RuntimeError("Catalog element evidence must be an object")
        attributes, metadata = evidence["attributes"], evidence["metadata"]
        if not isinstance(attributes, dict) or not isinstance(metadata, dict):
            raise RuntimeError("Catalog schema evidence must be an object")
        for key in attributes.keys() & metadata.keys():
            if (
                attributes[key] is not None
                and metadata[key] is not None
                and not same_schema_value(attributes[key], metadata[key])
            ):
                raise invalid(
                    "Catalog attribute and connector metadata disagree",
                    "CATALOG_EVIDENCE_CONFLICT",
                    path + "/schema/" + key,
                )
        available = {**metadata, **attributes}
        unknown_if_null = SCHEMA_ATTRIBUTES | {
            "constraints",
            "foreign_keys",
            "indexes",
            "unique_constraints",
            "check_constraints",
        }
        for key, proposed in mapping.schema_assertions.items():
            if key not in SCHEMA_METADATA | SCHEMA_ATTRIBUTES:
                raise invalid(
                    "Unsupported schema assertion",
                    "SCHEMA_ASSERTION",
                    path + "/schema" + pointer([key]),
                )
            if key not in available or (
                key in unknown_if_null and available[key] is None
            ):
                issues.append(
                    DeclarationIssue(
                        code="SCHEMA_EVIDENCE_INCOMPLETE",
                        path=path + "/schema" + pointer([key]),
                        message="Submitted assertion cannot be verified from current catalog evidence",
                    )
                )
            elif not same_schema_value(
                available[key], normalize_schema_facts({key: proposed})[key]
            ):
                raise invalid(
                    "Submitted schema contradicts catalog evidence",
                    "SCHEMA_CONTRADICTION",
                    path + "/schema" + pointer([key]),
                )
        required = (
            (
                "native_type",
                "nullable",
                "precision",
                "scale",
                "constraints",
                "column_key",
            )
            if mapping.kind in {"column", "field"}
            else ("primary_key", "foreign_keys", "indexes", "constraints")
            if mapping.kind in ("table", "view", "collection")
            else ()
        )
        for key in required:
            known = key in available and not (
                key in unknown_if_null and available[key] is None
            )
            if key == "native_type":
                known = any(
                    isinstance(available.get(type_key), str)
                    and bool(available[type_key])
                    for type_key in ("native_type", "data_type")
                )
            elif key == "nullable":
                known = isinstance(available.get(key), bool)
            if not known:
                issues.append(
                    DeclarationIssue(
                        code="SCHEMA_EVIDENCE_INCOMPLETE",
                        path=path + "/schema/" + key,
                        message="Catalog has no evidence for this physical schema fact; omission does not mean absent",
                    )
                )
        if (
            require_complete
            and mapping.kind in {"column", "field"}
            and not any(
                isinstance(available.get(key), str) and bool(available[key])
                for key in ("native_type", "data_type")
            )
        ):
            raise invalid(
                "Discover a column type before publication",
                "SCHEMA_EVIDENCE_REQUIRED",
                path + "/schema/native_type",
            )
        if (
            require_complete
            and mapping.kind in {"column", "field"}
            and not isinstance(available.get("nullable"), bool)
        ):
            raise invalid(
                "Discover column nullability before publication",
                "SCHEMA_EVIDENCE_REQUIRED",
                path + "/schema/nullable",
            )
    return issues
