"""Bulk direct tag reads for Sources already using a Databricks warehouse."""

import json
from collections import defaultdict

from app.connectors.errors import ConnectorDiscoveryError
from app.tags.validation import TAG_NAME_MAX_LENGTH
from app.unity_catalog.sql_warehouse.metadata import NativeMetadataReader

RELATION_KEYS = {
    "catalogs": ("catalog_tags", ("catalog_name",)),
    "schemas": ("schema_tags", ("catalog_name", "schema_name")),
    "tables": ("table_tags", ("catalog_name", "schema_name", "table_name")),
    "columns": (
        "column_tags",
        ("catalog_name", "schema_name", "table_name", "column_name"),
    ),
    "volumes": ("volume_tags", ("catalog_name", "schema_name", "volume_name")),
}


def information_schema_tags(
    reader: NativeMetadataReader,
    entities: dict[int, tuple[str, tuple[str, ...]]],
) -> dict[int, dict[str, str | None]]:
    # Constrain the metadata query to the observed entities in one application page.
    # User-controlled names are bound parameters and never become SQL identifiers.
    parameters: list[dict[str, str]] = []
    grouped: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    for entity_type, parts in entities.values():
        grouped[entity_type].append(parts)
    statements = []
    for entity_type, locators in sorted(grouped.items()):
        relation, columns = RELATION_KEYS[entity_type]
        predicates = []
        for parts in locators:
            comparisons = []
            for column, value in zip(columns, parts, strict=True):
                key = f"tag_path_{len(parameters)}"
                parameters.append({"name": key, "value": value, "type": "STRING"})
                comparisons.append(f"{column}=:{key}")
            predicates.append("(" + " AND ".join(comparisons) + ")")
        path = ", ".join(columns)
        where = " OR ".join(predicates)
        statements.append(
            f"SELECT '{entity_type}' AS entity_type, to_json(array({path})) AS entity_path, "
            f"tag_name, tag_value FROM system.information_schema.{relation} WHERE {where}"
        )
    identity = {locator: asset_id for asset_id, locator in entities.items()}
    snapshots: dict[int, dict[str, str | None]] = {
        asset_id: {} for asset_id in entities
    }
    # The existing SQL client validates complete inline chunks and rejects oversized results.
    for row in reader.query(" UNION ALL ".join(statements), parameters):
        try:
            parts = tuple(json.loads(row["entity_path"] or "null"))
            entity_type = row["entity_type"]
            if entity_type is None:
                raise ValueError
            asset_id = identity[(entity_type, parts)]
        except (KeyError, TypeError, ValueError):
            raise ConnectorDiscoveryError() from None
        name, value = row.get("tag_name"), row.get("tag_value")
        if (
            not name
            or not name.strip()
            or len(name) > TAG_NAME_MAX_LENGTH
            or "\x00" in name
        ):
            raise ConnectorDiscoveryError()
        if name in snapshots[asset_id] or (value is not None and "\x00" in value):
            raise ConnectorDiscoveryError()
        snapshots[asset_id][name] = value
    return snapshots
