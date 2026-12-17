"""Version 1 historical meaning, independent of persistence and live write rules."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import cast

from pydantic import JsonValue

SCHEMA_VERSION = 1
ASSET_FIELDS = (
    "asset_type_id",
    "name",
    "display_name",
    "description",
    "status",
    "origin",
    "source_system_id",
    "mapping_group_id",
    "mapping_group_policy_id",
    "mapping_group_rule_index",
    "assignment_mode",
    "resolved_domain_kind",
    "effective_data_domain_id",
    "assignment_origin",
    "assignment_policy_id",
    "assignment_rule_id",
    "discovery_container_id",
    "scan_eligible",
    "marketplace_retired_at",
    "data_domain_id",
    "data_owner_id",
    "external_id",
    "external_qualified_name",
    "external_url",
)
CONTEXT_FIELDS = (
    "data_owner_since",
    "first_discovered_at",
    "metadata_updated_at",
)

# Measurements and source-definition bodies never become governed attribute history.
_EXCLUDED_CODES = frozenset(
    """
    row_count file_size row_count_is_estimated estimated_data_length
    estimated_index_length sample_size sample_bytes sampled_at sample_count
    observed_at observations occurrences documents_containing null_observations
    presence_denominator presence_basis presence_fraction null_fraction
    occurrence_count presence_count null_count profiling_count profiling_timestamp
    profiled_at profiling_at profiling_started_at profiling_completed_at
    collected_at collection_timestamp scanned_at scan_timestamp scan_count
    last_seen_at first_discovered_at metadata_updated_at updated_at created_at
    run_id execution_id lease_id retry_count fingerprint application_fingerprint
    schema_observation metadata_visibility metadata_truncated structure_complete
    limitations sampling_enabled sampling_exhaustive sample_strategy
    discovery_source declared_observed_disagreement
    view_definition definition sql sql_text query query_text expression expressions
    index_expression check_expression default_expression generation_expression
    column_default constraint_text validator options view_pipeline
    password credentials connection_string connection_url access_token secret
    """.split()
)
_STRUCTURAL_CODES = frozenset(
    """
    data_type native_type nullable precision scale length table_type view_type
    file_format protocol model_type
    """.split()
)
_DESCRIPTION_KEYS = frozenset(
    ("description", "comment", "table_comment", "column_comment")
)
_PROPERTY_SCALARS = _STRUCTURAL_CODES | frozenset(
    """
    catalog_id schema_id table_id column_id parent_identity catalog_type position
    provider_type engine table_collation character_set_name collation_name
    ordinal_position character_maximum_length character_octet_length
    datetime_precision column_key extra is_partition is_virtual is_primary_key
    is_updatable security_type check_option provider_uuid identity_strategy
    view_source
    """.split()
)
_CONSTRAINT_SCALARS = frozenset(
    """
    name kind type owner status validated deferrable deferred target_owner
    target_catalog target_schema target_table referenced_database referenced_table
    update_rule delete_rule update_action delete_action disabled not_trusted
    unique primary unique_constraint index_type is_visible is_unique is_primary
    index_name constraint_name constraint_type level sparse hidden
    """.split()
)
_COLUMN_SCALARS = frozenset(
    """
    name ordinal_position descending prefix_length collation source_column
    target_column source_external_qualified_name target_external_qualified_name
    """.split()
)
_CONSTRAINT_KEYS = frozenset(
    (
        "primary_key",
        "foreign_keys",
        "indexes",
        "constraints",
        "unique_constraints",
        "check_constraints",
    )
)
_MONGO_CONSTRAINT_NAMES = frozenset(
    (
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "enum",
        "pattern",
        "additionalProperties",
    )
)
_ASSIGNMENT_FIELDS = frozenset(
    (
        "mapping_group_id",
        "mapping_group_policy_id",
        "mapping_group_rule_index",
        "assignment_mode",
        "resolved_domain_kind",
        "effective_data_domain_id",
        "assignment_origin",
        "assignment_policy_id",
        "assignment_rule_id",
        "discovery_container_id",
        "scan_eligible",
        "data_domain_id",
    )
)


@dataclass(frozen=True)
class Snapshot:
    """Keep only canonical bytes-as-text, never caller-owned mutable JSON."""

    document_json: str

    def document(self) -> dict[str, JsonValue]:
        # Every consumer receives a detached document, so old states cannot drift.
        return cast(dict[str, JsonValue], json.loads(self.document_json))


def _canonical(value: JsonValue) -> str:
    # Typed JSON distinguishes booleans from numbers and ignores object key order.
    return json.dumps(
        value,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        allow_nan=False,
    )


def normalize_description(value: object) -> str | None:
    """Normalize historical text without changing accepted live text or its intent."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError("Historical descriptions must be text or null")
    return value.replace("\r\n", "\n").replace("\r", "\n").strip() or None


def attribute_included(code: str) -> bool:
    """Custom persisted codes are historical unless centrally excluded."""
    return code.lower() not in _EXCLUDED_CODES


def _scalar(value: object) -> bool:
    # An allowed scalar key must not smuggle a new arbitrary provider subtree.
    return value is None or isinstance(value, str | bool | int | float)


def _scalars(
    value: Mapping[str, JsonValue], keys: frozenset[str]
) -> dict[str, JsonValue]:
    # Preserve accepted facts, including explicit null, without inventing defaults.
    return {key: item for key, item in value.items() if key in keys and _scalar(item)}


def _sequence(value: JsonValue) -> JsonValue:
    # Structural paths and type lists contain scalar tokens, not arbitrary objects.
    if value is None:
        return None
    return [item for item in value if _scalar(item)] if isinstance(value, list) else []


def _constraint(value: JsonValue) -> JsonValue:
    # All relational adapters use these reviewed structural fields; SQL is omitted.
    if value is None:
        return None
    if isinstance(value, list):
        return [_constraint(item) for item in value if isinstance(item, dict)]
    if not isinstance(value, dict):
        return {}
    result = _scalars(value, _CONSTRAINT_SCALARS)
    for key in ("comment", "description"):
        if key in value and (value[key] is None or isinstance(value[key], str)):
            result[key] = normalize_description(value[key])
    for key in (
        "columns",
        "included_columns",
        "column_mappings",
        "referenced_columns",
        "target_columns",
        "source_positions",
        "target_positions",
        "constraint_column_names",
    ):
        children = value.get(key)
        if isinstance(children, list):
            result[key] = [
                _scalars(item, _COLUMN_SCALARS) if isinstance(item, dict) else item
                for item in children
                if isinstance(item, dict) or _scalar(item)
            ]
    # Mongo index keys are ordered [field, direction] pairs, never filter literals.
    keys = value.get("keys")
    if isinstance(keys, list):
        result["keys"] = [
            pair
            for pair in keys
            if isinstance(pair, list) and len(pair) == 2 and all(map(_scalar, pair))
        ]
    return result


def structural_metadata(value: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """Project structural facts without source SQL or arbitrary provider payloads."""
    result = _scalars(value, _PROPERTY_SCALARS)
    for key in _DESCRIPTION_KEYS:
        if key in value and (value[key] is None or isinstance(value[key], str)):
            result[key] = normalize_description(value[key])
    for key in _CONSTRAINT_KEYS:
        if key in value:
            result[key] = _constraint(value[key])
    for key in ("path", "parent_path"):
        if key in value:
            result[key] = _sequence(value[key])
    for key, allowed in (
        ("declared", frozenset(("types", "required"))),
        ("observed", frozenset(("types", "array_item_types"))),
    ):
        child = value.get(key)
        if not isinstance(child, dict):
            continue
        projected = _scalars(child, allowed)
        for field in ("types", "array_item_types"):
            if field in allowed and field in child:
                projected[field] = _sequence(child[field])
        constraints = child.get("constraints")
        if key == "declared" and isinstance(constraints, dict):
            # Retain declared constraint names only; bounds/patterns/enums are bodies.
            names: list[JsonValue] = [
                name for name in sorted(constraints) if name in _MONGO_CONSTRAINT_NAMES
            ]
            projected["constraints"] = names
        if projected:
            result[key] = projected
    return result


def _sql_enrichment(value: JsonValue) -> dict[str, JsonValue]:
    # Keep reported SQL comments and types with their own provenance and omit operational receipts.
    result: dict[str, JsonValue] = {}
    if isinstance(value, dict):
        for phase in ("catalogs", "schemata", "tables", "columns", "views"):
            row = value.get(phase)
            if not isinstance(row, dict):
                continue
            facts = (
                _scalars(row, frozenset(("data_type", "full_data_type")))
                if phase == "columns"
                else {}
            )
            comment = row.get("comment")
            if isinstance(comment, str) and (
                normalized := normalize_description(comment)
            ):
                facts["comment"] = normalized
            if facts:
                result[phase] = facts
    return result


def _metadata(value: object, persisted_codes: frozenset[str]) -> dict[str, JsonValue]:
    # Unknown provider paths and operational receipts are excluded by default.
    if not isinstance(value, dict):
        return {}
    metadata = cast(dict[str, JsonValue], value)
    result = structural_metadata(metadata)
    if sql := _sql_enrichment(metadata.get("_databricks_sql")):
        result["_databricks_sql"] = sql
    source = metadata.get("_source_sync")
    if not isinstance(source, dict):
        return result
    projected = _scalars(source, frozenset(("connector_type", "identity_base")))
    ownership = source.get("field_ownership")
    owner = ownership.get("description") if isinstance(ownership, dict) else None
    if owner in ("source", "steward", "preserved"):
        projected["field_ownership"] = {"description": owner}
    properties = source.get("properties")
    # Source comments are evidence in their own right, even when a steward owns the live Definition.
    description = source.get("source_description")
    if (
        "source_description" not in source
        and source.get("connector_type") == "mysql"
        and isinstance(properties, dict)
    ):
        # MySQL already stores native comments in Properties, including on Assets scanned before this policy.
        description = properties.get("column_comment", properties.get("table_comment"))
    if isinstance(description, str) and (
        normalized := normalize_description(description)
    ):
        projected["source_description"] = normalized
    if isinstance(properties, dict):
        selected = structural_metadata(properties)
        if selected:
            projected["properties"] = selected
    attributes = source.get("attributes")
    if isinstance(attributes, dict):
        accepted = {
            code: normalize_description(item) if code in _DESCRIPTION_KEYS else item
            for code, item in attributes.items()
            if attribute_included(code)
            and code in (_STRUCTURAL_CODES | persisted_codes)
            and (code not in (_STRUCTURAL_CODES | _DESCRIPTION_KEYS) or _scalar(item))
        }
        if accepted:
            projected["attributes"] = accepted
    if projected:
        result["_source_sync"] = projected
    return result


def _context(value: object) -> JsonValue:
    # Database-naive timestamps are UTC; exported historical context is unambiguous.
    if value is None:
        return None
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime):
        raise TypeError("Historical timestamp context must be a datetime or null")
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return (
        value.astimezone(UTC).isoformat(timespec="microseconds").replace("+00:00", "Z")
    )


def build_snapshot(
    asset: Mapping[str, object],
    attributes: Mapping[str, JsonValue],
    definitions: Mapping[str, JsonValue],
) -> Snapshot:
    """Freeze authoritative accepted values, not ORM internals or live defaults."""
    included = {
        code: normalize_description(value) if code in _DESCRIPTION_KEYS else value
        for code, value in attributes.items()
        if attribute_included(code)
    }
    state: dict[str, JsonValue] = {
        field: cast(JsonValue, asset.get(field))
        for field in ASSET_FIELDS
        if field != "marketplace_retired_at"
    }
    # Keep Asset history JSON portable while exposing the independent retirement transition.
    retired_at = asset.get("marketplace_retired_at")
    state["marketplace_retired_at"] = (
        retired_at.isoformat() if isinstance(retired_at, datetime) else None
    )
    state["description"] = normalize_description(asset.get("description"))
    state["metadata_json"] = _metadata(asset.get("metadata_json"), frozenset(included))
    descriptors: dict[str, JsonValue] = {}
    for code in included:
        definition = definitions.get(code)
        if isinstance(definition, dict):
            descriptors[code] = _scalars(
                definition, frozenset(("data_type", "is_multi_value"))
            )
    return Snapshot(
        _canonical(
            {
                "schema_version": SCHEMA_VERSION,
                "asset": state,
                "attributes": included,
                "attribute_definitions": descriptors,
                "context": {
                    field: _context(asset.get(field)) for field in CONTEXT_FIELDS
                },
            }
        )
    )


def differences(before: Snapshot, after: Snapshot) -> dict[str, JsonValue]:
    """Return presence-aware JSON Pointer leaves for semantic state only."""
    result: dict[str, JsonValue] = {}

    def visit(
        path: str, old: JsonValue, new: JsonValue, old_present: bool, new_present: bool
    ) -> None:
        # Expand like-shaped containers and additions/removals down to actual leaves.
        if old_present and new_present and _canonical(old) == _canonical(new):
            return
        if (isinstance(old, dict) or not old_present) and (
            isinstance(new, dict) or not new_present
        ):
            left = old if isinstance(old, dict) else {}
            right = new if isinstance(new, dict) else {}
            if left or right:
                for key in sorted(left.keys() | right.keys()):
                    escaped = key.replace("~", "~0").replace("/", "~1")
                    visit(
                        f"{path}/{escaped}",
                        left.get(key),
                        right.get(key),
                        key in left,
                        key in right,
                    )
                return
        if (isinstance(old, list) or not old_present) and (
            isinstance(new, list) or not new_present
        ):
            previous = old if isinstance(old, list) else []
            current = new if isinstance(new, list) else []
            if previous or current:
                for index in range(max(len(previous), len(current))):
                    had, has = index < len(previous), index < len(current)
                    visit(
                        f"{path}/{index}",
                        previous[index] if had else None,
                        current[index] if has else None,
                        had,
                        has,
                    )
                return
        result[path] = {
            "old_present": old_present,
            "new_present": new_present,
            "old": old,
            "new": new,
        }

    left, right = before.document(), after.document()
    for root in ("asset", "attributes"):
        visit(f"/{root}", left[root], right[root], True, True)
    return result


def change_category(changes: Mapping[str, JsonValue]) -> str:
    """Classify the full net transition rather than trusting its calling writer."""
    categories: set[str] = set()
    for path in changes:
        parts = path.split("/")[1:]
        if len(parts) < 2:
            continue
        root, field = parts[:2]
        if root == "attributes":
            categories.add("technical_metadata")
        elif root == "asset":
            if (
                field in ("description", "display_name", "data_owner_id")
                or parts[2:]
                in (
                    ["_source_sync", "field_ownership", "description"],
                    ["_source_sync", "source_description"],
                    ["_source_sync", "properties", "table_comment"],
                    ["_source_sync", "properties", "column_comment"],
                )
                or (parts[2:3] == ["_databricks_sql"] and parts[-1] == "comment")
            ):
                categories.add("business_metadata")
            elif field in _ASSIGNMENT_FIELDS:
                categories.add("assignment")
            elif field == "status":
                categories.add("lifecycle")
            elif field in ASSET_FIELDS or field == "metadata_json":
                categories.add("technical_metadata")
    return (
        categories.pop() if len(categories) == 1 else "mixed" if categories else "none"
    )
