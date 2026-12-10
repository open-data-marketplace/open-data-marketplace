"""Deterministic interface comparison; catalog snapshots are not runtime guarantees."""

import json
import re
from typing import Literal

from pydantic import JsonValue

from app.data_products.declaration_errors import DeclarationIssue, pointer
from app.data_products.publication_schemas import (
    ComparedRelease,
    CompatibilityReport,
    ReleaseChange,
    semantic_version,
)

TABLE_FACTS = ("primary_key", "foreign_keys", "indexes", "constraints")
SCHEMA_ATTRIBUTES = frozenset(
    {"data_type", "native_type", "precision", "scale", "nullable", "length"}
)
SCHEMA_METADATA = frozenset(
    {
        "data_type",
        "native_type",
        "precision",
        "scale",
        "nullable",
        "ordinal_position",
        "character_maximum_length",
        "character_octet_length",
        "datetime_precision",
        "character_set_name",
        "collation_name",
        "table_collation",
        "column_default",
        "extra",
        "generation_expression",
        "column_key",
        "primary_key",
        "foreign_keys",
        "indexes",
        "constraints",
        "unique_constraints",
        "check_constraints",
    }
)
CONSTRAINT_FACTS = frozenset(
    {
        "primary_key",
        "foreign_keys",
        "indexes",
        "constraints",
        "unique_constraints",
        "check_constraints",
        "column_key",
        "column_default",
        "extra",
        "generation_expression",
    }
)
COLLECTION_FACTS = frozenset(
    {
        "constraints",
        "foreign_keys",
        "indexes",
        "unique_constraints",
        "check_constraints",
    }
)


def normalize_schema_facts(values: dict[str, JsonValue]) -> dict[str, JsonValue]:
    # Constraint populations are unordered, but compound-key columns inside each constraint are ordered.
    return {
        key: sorted(value, key=canonical)
        if key in COLLECTION_FACTS and isinstance(value, list)
        else value
        for key, value in values.items()
    }


def same_schema_value(left: JsonValue, right: JsonValue) -> bool:
    # JSON booleans are not numbers; equivalent numeric encodings do not change a schema.
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(
            same_schema_value(value, right[key]) for key, value in left.items()
        )
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(
            same_schema_value(a, b) for a, b in zip(left, right, strict=True)
        )
    return left == right


def facts(element: dict[str, JsonValue]) -> dict[str, JsonValue]:
    attributes, metadata = element.get("attributes"), element.get("metadata")
    combined = {
        **(metadata if isinstance(metadata, dict) else {}),
        **(attributes if isinstance(attributes, dict) else {}),
    }
    return normalize_schema_facts(
        {
            key: value
            for key, value in combined.items()
            if key in SCHEMA_METADATA | SCHEMA_ATTRIBUTES
        }
    )


def known_mapping(element: dict[str, JsonValue], key: str) -> bool:
    if key not in element:
        return False
    value = element[key]
    if key == "asset_id":
        return isinstance(value, int) and not isinstance(value, bool)
    if key == "kind":
        return isinstance(value, str) and value in (
            "database",
            "schema",
            "table",
            "view",
            "column",
            "collection",
            "field",
            "volume",
            "directory",
        )
    if key == "parent" and element.get("kind") in (
        "database",
        "schema",
        "table",
        "view",
        "collection",
        "volume",
        "directory",
    ):
        return value is None
    return isinstance(value, str) and bool(value)


def unknown_facts(name: str, element: dict[str, JsonValue]) -> list[DeclarationIssue]:
    # Completeness is an explicit supported contract, never inferred from submitted assertions.
    physical = facts(element)
    # Sampling/partial validators cannot certify exhaustive document-schema compatibility between releases.
    if element.get("kind") in {"collection", "field"}:
        return [
            DeclarationIssue(
                code="COMPATIBILITY_UNPROVEN",
                path=pointer(["elements", name]),
                message="Document structure is declared or sampled and is not an exhaustive schema contract",
            )
        ]
    # Unsupported key and constraint discovery does not prevent comparing the supported interface.
    required: list[str] = ["nullable"] if element.get("kind") == "column" else []
    if element.get("kind") in {"table", "view", "column"}:
        # Supplied constraint facts must still be well formed; omitted/null populations remain unknown.
        required.extend(
            key for key in TABLE_FACTS if key in physical and physical[key] is not None
        )
    if element.get("kind") in {"column", "field"}:
        data_type = physical.get("native_type", physical.get("data_type"))
        if not isinstance(data_type, str) or not data_type:
            required.append("native_type")
        elif re.match(r"^(decimal|numeric|number)\b", data_type, re.IGNORECASE):
            required.extend(["precision", "scale"])
    issues: list[DeclarationIssue] = []
    attributes, metadata = element.get("attributes"), element.get("metadata")
    if isinstance(attributes, dict) and isinstance(metadata, dict):
        for key in sorted(
            attributes.keys() & metadata.keys() & (SCHEMA_METADATA | SCHEMA_ATTRIBUTES)
        ):
            if not same_schema_value(attributes[key], metadata[key]):
                issues.append(
                    DeclarationIssue(
                        code="COMPATIBILITY_UNPROVEN",
                        path=pointer(["elements", name, "metadata", key]),
                        message="Catalog evidence sources disagree",
                    )
                )
    if element.get("kind") in {"column", "field"} and (
        not isinstance(element.get("parent"), str) or not element.get("parent")
    ):
        issues.append(
            DeclarationIssue(
                code="COMPATIBILITY_UNPROVEN",
                path=pointer(["elements", name, "parent"]),
                message="Column parent mapping is unknown",
            )
        )
    for key in ("asset_id", "qualified_name", "kind"):
        if not known_mapping(element, key):
            issues.append(
                DeclarationIssue(
                    code="COMPATIBILITY_UNPROVEN",
                    path=pointer(["elements", name, key]),
                    message="Immutable or live physical mapping evidence is unknown",
                )
            )
    for key in sorted(set(required)):
        if not known_fact(physical, key, kind=element.get("kind")):
            issues.append(
                DeclarationIssue(
                    code="COMPATIBILITY_UNPROVEN",
                    path=pointer(["elements", name, "metadata", key]),
                    message="Relevant catalog schema evidence is unknown",
                )
            )
    if not isinstance(element.get("catalog_name"), str) or not element.get(
        "catalog_name"
    ):
        issues.append(
            DeclarationIssue(
                code="COMPATIBILITY_UNPROVEN",
                path=pointer(["elements", name, "catalog_name"]),
                message="Historical or live consumer-visible physical name is unknown",
            )
        )
    return issues


def known_fact(
    values: dict[str, JsonValue], key: str, *, kind: JsonValue = None
) -> bool:
    if key not in values:
        return False
    value = values[key]
    if key == "nullable":
        return isinstance(value, bool)
    if key in {
        "precision",
        "scale",
        "length",
        "ordinal_position",
        "datetime_precision",
        "character_maximum_length",
        "character_octet_length",
    }:
        return isinstance(value, int) and not isinstance(value, bool)
    if key in {"data_type", "native_type"}:
        return isinstance(value, str) and bool(value)
    if key in {
        "constraints",
        "foreign_keys",
        "indexes",
        "unique_constraints",
        "check_constraints",
    }:
        return isinstance(value, list)
    if key == "primary_key":
        # Columns can record key membership as a flag; tables still require a key definition.
        return (
            kind == "column"
            and isinstance(value, bool)
            or value is None
            or isinstance(value, (list, dict))
        )
    return True


def canonical(value: JsonValue) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )


def snapshot_asset_ids(snapshot: dict[str, JsonValue]) -> set[int]:
    elements = snapshot.get("elements")
    inferred = snapshot.get("inferred_elements", [])
    result: set[int] = set()
    if isinstance(elements, dict):
        for name, value in elements.items():
            if isinstance(inferred, list) and name in inferred:
                continue
            if isinstance(value, dict):
                identifier = value.get("asset_id")
                if isinstance(identifier, int) and not isinstance(identifier, bool):
                    result.add(identifier)
    return result


def element_parent_key(name: str, element: dict[str, JsonValue]) -> str:
    # Inferred columns use a reserved, slash-delimited key without changing the declared parent label.
    return f"{name.split('/', 1)[0]}/{element.get('parent')}"


def comparison_elements(
    snapshot: dict[str, JsonValue],
    other: dict[str, JsonValue] | None,
    warnings: list[DeclarationIssue],
) -> dict[str, JsonValue]:
    # A shallow historical table cannot prove which newly captured descendants existed at publication.
    elements = snapshot.get("elements")
    if not isinstance(elements, dict):
        return {}
    result = dict(elements)
    populations = snapshot.get("column_populations")
    other_elements = other.get("elements") if other is not None else None
    other_populations = other.get("column_populations") if other is not None else None
    if isinstance(populations, dict) and isinstance(other_elements, dict):
        for name, population in populations.items():
            if name not in other_elements:
                continue
            counterpart = (
                other_populations.get(name)
                if isinstance(other_populations, dict)
                else None
            )
            if (
                not isinstance(counterpart, dict)
                or counterpart.get("state") != "complete"
            ):
                warnings.append(
                    DeclarationIssue(
                        code="COMPATIBILITY_UNPROVEN",
                        path=pointer(["column_populations", name]),
                        message="Historical or live complete column-population evidence is unavailable",
                    )
                )
                columns = (
                    population.get("columns") if isinstance(population, dict) else None
                )
                if isinstance(columns, list):
                    for column in columns:
                        if isinstance(column, str) and column not in other_elements:
                            result.pop(column, None)
    return result


def compatibility_relationship_metadata(metadata: JsonValue) -> JsonValue:
    # Scanner ownership is provenance; provider properties can still describe foreign-key contracts.
    if not isinstance(metadata, dict):
        return metadata
    structural = {
        key: value for key, value in metadata.items() if key != "_source_sync"
    }
    source = metadata.get("_source_sync")
    properties = source.get("properties") if isinstance(source, dict) else None
    if properties not in (None, {}):
        structural["_source_sync"] = {"properties": properties}
    return structural or None


def comparison_relationships(
    snapshot: dict[str, JsonValue], elements: dict[str, JsonValue]
) -> JsonValue:
    # Unrecorded historical descendants cannot prove their containment edges were absent either.
    edges = snapshot.get("relationships")
    all_ids = snapshot_asset_ids({"elements": snapshot.get("elements")})
    compared_ids = snapshot_asset_ids({"elements": elements})
    # OKF bundle containment is encoded by each canonical locator. Edges between
    # selected roots vary with membership without changing an existing bundle binding.
    excluded = (all_ids - compared_ids) | snapshot_asset_ids(
        {
            "elements": {
                name: element
                for name, element in elements.items()
                if isinstance(element, dict)
                and element.get("kind") in {"volume", "directory"}
            }
        }
    )
    if not isinstance(edges, list):
        return edges
    return [
        {
            **edge,
            "metadata": compatibility_relationship_metadata(edge.get("metadata")),
        }
        if isinstance(edge, dict)
        else edge
        for edge in edges
        if not isinstance(edge, dict)
        or all(
            not isinstance(identifier, int) or identifier not in excluded
            for identifier in (edge.get("source_asset_id"), edge.get("target_asset_id"))
        )
    ]


def change(
    code: str,
    parts: list[str | int],
    category: Literal["metadata", "additive", "breaking", "unknown"],
    before: JsonValue,
    after: JsonValue,
    *,
    scope: Literal[
        "product_metadata",
        "product_interface",
        "catalog_evidence",
        "publication_provenance",
    ] = "product_interface",
) -> ReleaseChange:
    return ReleaseChange(
        code=code,
        path=pointer(parts),
        category=category,
        scope=scope,
        before=before,
        after=after,
    )


def input_contract(value: JsonValue) -> JsonValue:
    # Input descriptions are resolved catalog metadata; every other upstream mapping fact remains contractual.
    if not isinstance(value, dict):
        return value
    return {
        name: {key: item for key, item in mapping.items() if key != "description"}
        if isinstance(mapping, dict)
        else mapping
        for name, mapping in value.items()
    }


def document_changes(
    old: dict[str, JsonValue], new: dict[str, JsonValue]
) -> list[ReleaseChange]:
    # Business descriptions are metadata; port names/identities and bindings are consumer contracts.
    descriptive = {
        "name",
        "description",
        "tags",
        "synonyms",
        "support",
        "authoritativeDefinitions",
        "productCreatedTs",
        "team",
    }
    ignored = {"id", "version", "outputPorts", "inputPorts", "customProperties"}
    changes: list[ReleaseChange] = []
    for key in sorted((old.keys() | new.keys()) - ignored):
        if not same_schema_value(old.get(key), new.get(key)):
            changes.append(
                change(
                    "PRODUCT_METADATA_CHANGED"
                    if key in descriptive
                    else "PRODUCT_CONTRACT_CHANGED",
                    [key],
                    "metadata" if key in descriptive else "breaking",
                    old.get(key),
                    new.get(key),
                    scope="product_metadata",
                )
            )
    if not same_schema_value(old.get("customProperties"), new.get("customProperties")):
        changes.append(
            change(
                "PUBLICATION_METADATA_CHANGED",
                ["customProperties"],
                "metadata",
                old.get("customProperties"),
                new.get("customProperties"),
                scope="publication_provenance",
            )
        )
    for direction in ("outputPorts", "inputPorts"):
        prior_ports, new_ports = old.get(direction, []), new.get(direction, [])
        if not isinstance(prior_ports, list) or not isinstance(new_ports, list):
            changes.append(
                change(
                    "PORT_CONTRACT_CHANGED",
                    [direction],
                    "breaking",
                    prior_ports,
                    new_ports,
                )
            )
            continue
        prior: dict[str, dict[str, JsonValue]] = {}
        current: dict[str, dict[str, JsonValue]] = {}
        for ports, result in ((prior_ports, prior), (new_ports, current)):
            for port in ports:
                if isinstance(port, dict):
                    name = port.get("name")
                    if isinstance(name, str):
                        result[name] = port
        for name in sorted(prior.keys() & current.keys()):
            a, b = prior[name], current[name]
            if not same_schema_value(
                a.get("customProperties"), b.get("customProperties")
            ):
                changes.append(
                    change(
                        "PORT_DECLARATION_CHANGED",
                        [direction, name, "customProperties"],
                        "metadata",
                        a.get("customProperties"),
                        b.get("customProperties"),
                        scope="publication_provenance",
                    )
                )
            for key in sorted((a.keys() | b.keys()) - {"name", "customProperties"}):
                if not same_schema_value(a.get(key), b.get(key)):
                    changes.append(
                        change(
                            "PORT_DESCRIPTION_CHANGED"
                            if key == "description"
                            else "PORT_CONTRACT_CHANGED",
                            [direction, name, key],
                            "metadata" if key == "description" else "breaking",
                            a.get(key),
                            b.get(key),
                        )
                    )
    return changes


def version_progression_issues(
    requested: str, compared: ComparedRelease | None
) -> list[DeclarationIssue]:
    # Metadata and interface releases follow the same consecutive semantic-version rules.
    requested_parts = semantic_version(requested)
    if compared is None:
        if requested_parts == (1, 0, 0):
            return []
        message = "The first managed independent or adopted release must be 1.0.0"
    else:
        old_parts = semantic_version(compared.version)
        forward = (
            requested_parts == (old_parts[0] + 1, 0, 0)
            if requested_parts[0] != old_parts[0]
            else (
                requested_parts == (old_parts[0], old_parts[1], old_parts[2] + 1)
                or requested_parts == (old_parts[0], old_parts[1] + 1, 0)
            )
        )
        if forward:
            return []
        message = "Advance exactly one patch, one minor with patch zero, or the next explicit major; skipped versions are unsupported"
    return [
        DeclarationIssue(code="VERSION_PROGRESSION", path="/version", message=message)
    ]


def compare_metadata_release(
    old_document: dict[str, JsonValue],
    new_document: dict[str, JsonValue],
    *,
    requested: str,
    compared: ComparedRelease,
    old_owner_id: int,
    new_owner_id: int,
) -> CompatibilityReport:
    # Descriptive revisions keep their existing interface promise without inspecting physical schema evidence.
    changes = document_changes(old_document, new_document)
    owner_changed = old_owner_id != new_owner_id
    blockers = version_progression_issues(requested, compared)
    if owner_changed:
        changes.append(
            change(
                "OWNER_CHANGED",
                ["team", "members"],
                "additive",
                old_owner_id,
                new_owner_id,
                scope="product_metadata",
            )
        )
        if semantic_version(requested)[:2] == semantic_version(compared.version)[:2]:
            blockers.append(
                DeclarationIssue(
                    code="VERSION_COMPATIBILITY",
                    path="/version",
                    message="Requested version does not cover the classified interface changes",
                )
            )
    return CompatibilityReport(
        compared_release=compared,
        requested_release=requested,
        changes=changes,
        minimum_version_category="minor" if owner_changed else "patch",
        interface_compatibility="unproven",
        permitted=not blockers,
        blockers=blockers,
        warnings=[
            DeclarationIssue(
                code="SCHEMA_COMPATIBILITY_NOT_ASSESSED",
                path="/",
                message="Metadata-only release retains the previous schema baseline; schema compatibility was not assessed",
            )
        ],
    )


def compare_release(
    old: dict[str, JsonValue] | None,
    new: dict[str, JsonValue],
    *,
    requested: str,
    compared: ComparedRelease | None,
    old_document: dict[str, JsonValue] | None = None,
    new_document: dict[str, JsonValue] | None = None,
    old_owner_id: int | None = None,
    new_owner_id: int | None = None,
) -> CompatibilityReport:
    changes: list[ReleaseChange] = []
    warnings: list[DeclarationIssue] = []
    blockers: list[DeclarationIssue] = []
    if not isinstance(new.get("elements"), dict) or (
        old is not None and not isinstance(old.get("elements"), dict)
    ):
        blockers.append(
            DeclarationIssue(
                code="SNAPSHOT_UNAVAILABLE",
                path="/elements",
                message="Immutable interface evidence is unavailable",
            )
        )
    current = comparison_elements(new, old, warnings)
    previous = comparison_elements(old, new, warnings) if old is not None else {}
    # Giving an already promised inferred column a declared alias does not remove its physical schema.
    inferred = old.get("inferred_elements") if old is not None else None
    if isinstance(inferred, list):
        for name in inferred:
            if not isinstance(name, str) or name in current:
                continue
            element = previous.get(name)
            if not isinstance(element, dict) or element.get("kind") != "column":
                continue
            identifier = element.get("asset_id")
            if not isinstance(identifier, int) or isinstance(identifier, bool):
                continue
            matches = [
                key
                for key, candidate in current.items()
                if isinstance(candidate, dict)
                and candidate.get("kind") == "column"
                and candidate.get("asset_id") == identifier
            ]
            if len(matches) == 1 and matches[0] not in previous:
                previous[matches[0]] = previous.pop(name)
    for name, element in sorted(current.items()):
        if isinstance(element, dict):
            warnings.extend(unknown_facts(name, element))
        else:
            warnings.append(
                DeclarationIssue(
                    code="COMPATIBILITY_UNPROVEN",
                    path=pointer(["elements", name]),
                    message="Schema element evidence is unavailable",
                )
            )
    for name, element in sorted(previous.items()):
        if isinstance(element, dict):
            warnings.extend(unknown_facts(name, element))
        else:
            warnings.append(
                DeclarationIssue(
                    code="COMPATIBILITY_UNPROVEN",
                    path=pointer(["elements", name]),
                    message="Historical schema element evidence is unavailable",
                )
            )
    if old is not None:
        old_ids = sorted(snapshot_asset_ids(old))
        new_ids = sorted(snapshot_asset_ids(new))
        if old_ids != new_ids:
            before_membership: list[JsonValue] = list(old_ids)
            after_membership: list[JsonValue] = list(new_ids)
            changes.append(
                change(
                    "EXPOSED_MEMBERSHIP_CHANGED",
                    ["membership"],
                    "additive" if set(old_ids) <= set(new_ids) else "breaking",
                    before_membership,
                    after_membership,
                )
            )
        containments: set[tuple[int, int]] = set()
        for name, value in current.items():
            if not isinstance(value, dict) or value.get("kind") != "column":
                continue
            parent = current.get(element_parent_key(name, value))
            identifier = value.get("asset_id")
            parent_id = parent.get("asset_id") if isinstance(parent, dict) else None
            if (
                isinstance(identifier, int)
                and isinstance(parent_id, int)
                and isinstance(parent, dict)
                and parent.get("kind") in ("table", "view", "collection")
            ):
                containments.add((parent_id, identifier))
        for name in sorted(previous.keys() - current.keys()):
            before = previous[name]
            kind = before.get("kind") if isinstance(before, dict) else None
            changes.append(
                change(
                    {
                        "database": "DATABASE_REMOVED",
                        "schema": "SCHEMA_REMOVED",
                        "column": "COLUMN_REMOVED",
                        "volume": "OKF_BUNDLE_REMOVED",
                        "directory": "OKF_BUNDLE_REMOVED",
                    }.get(str(kind), "TABLE_REMOVED"),
                    ["elements", name],
                    "breaking",
                    before,
                    None,
                )
            )
        added_ids: set[int] = set()
        for name, value in current.items():
            if name not in previous and isinstance(value, dict):
                identifier = value.get("asset_id")
                if isinstance(identifier, int) and not isinstance(identifier, bool):
                    added_ids.add(identifier)
        for name in sorted(current.keys() - previous.keys()):
            value = current[name]
            if not isinstance(value, dict):
                continue
            category: Literal["additive", "breaking", "unknown"] = "additive"
            if value.get("kind") == "column":
                parent_key = element_parent_key(name, value)
                nullable = facts(value).get("nullable")
                if parent_key in previous and nullable is not True:
                    category = "breaking" if nullable is False else "unknown"
                parent = current.get(parent_key)
                if not isinstance(parent, dict) or parent.get("kind") not in (
                    "table",
                    "view",
                ):
                    category = "unknown"
                edges = new.get("relationships")
                if not isinstance(edges, list) or not any(
                    isinstance(edge, dict)
                    and edge.get("type") == "contains"
                    and edge.get("target_asset_id") == value.get("asset_id")
                    and isinstance(parent, dict)
                    and edge.get("source_asset_id") == parent.get("asset_id")
                    for edge in edges
                ):
                    category = "unknown"
            changes.append(
                change(
                    {
                        "database": "DATABASE_ADDED",
                        "schema": "SCHEMA_ADDED",
                        "column": "COLUMN_ADDED",
                        "volume": "OKF_BUNDLE_ADDED",
                        "directory": "OKF_BUNDLE_ADDED",
                    }.get(str(value.get("kind")), "TABLE_ADDED"),
                    ["elements", name],
                    category,
                    None,
                    value,
                )
            )
        for name in sorted(current.keys() & previous.keys()):
            before, after = previous[name], current[name]
            if not isinstance(before, dict) or not isinstance(after, dict):
                continue
            for key in ("asset_id", "qualified_name", "kind", "parent", "catalog_name"):
                if not same_schema_value(before.get(key), after.get(key)):
                    changes.append(
                        change(
                            "CONSUMER_NAME_CHANGED"
                            if key == "catalog_name"
                            else "PHYSICAL_MAPPING_CHANGED",
                            ["elements", name, key],
                            "breaking"
                            if known_mapping(before, key) and known_mapping(after, key)
                            else "unknown",
                            before.get(key),
                            after.get(key),
                            scope="catalog_evidence"
                            if key == "catalog_name"
                            else "product_interface",
                        )
                    )
            if not same_schema_value(
                before.get("description"), after.get("description")
            ):
                changes.append(
                    change(
                        "ASSET_DESCRIPTION_CHANGED",
                        ["elements", name, "description"],
                        "metadata",
                        before.get("description"),
                        after.get("description"),
                        scope="catalog_evidence",
                    )
                )
            a, b = facts(before), facts(after)
            for key in sorted(a.keys() | b.keys()):
                # Missing and null unsupported populations do not create a structural change.
                if (
                    key in TABLE_FACTS
                    and not known_fact(a, key, kind=before.get("kind"))
                    and not known_fact(b, key, kind=after.get("kind"))
                ):
                    continue
                if not same_schema_value(a.get(key), b.get(key)) or (key in a) != (
                    key in b
                ):
                    code = {
                        "native_type": "TYPE_CHANGED",
                        "data_type": "TYPE_CHANGED",
                        "precision": "PRECISION_CHANGED",
                        "scale": "SCALE_CHANGED",
                        "nullable": "NULLABILITY_CHANGED",
                    }.get(
                        key,
                        "CONSTRAINT_CHANGED"
                        if key in CONSTRAINT_FACTS
                        else "STRUCTURE_CHANGED",
                    )
                    changes.append(
                        change(
                            code,
                            ["elements", name, "metadata", key],
                            "breaking"
                            if known_fact(a, key, kind=before.get("kind"))
                            and known_fact(b, key, kind=after.get("kind"))
                            else "unknown",
                            a.get(key),
                            b.get(key),
                            scope="catalog_evidence",
                        )
                    )
        for key in ("inputs", "relationships"):
            before, after = (
                (
                    comparison_relationships(old, previous),
                    comparison_relationships(new, current),
                )
                if key == "relationships"
                else (old.get(key), new.get(key))
            )
            if key == "inputs":
                if not same_schema_value(input_contract(before), input_contract(after)):
                    changes.append(
                        change(
                            "UPSTREAM_MAPPING_CHANGED", [key], "breaking", before, after
                        )
                    )
                if isinstance(before, dict) and isinstance(after, dict):
                    for name in sorted(before.keys() & after.keys()):
                        prior, current_input = before[name], after[name]
                        if (
                            isinstance(prior, dict)
                            and isinstance(current_input, dict)
                            and not same_schema_value(
                                prior.get("description"),
                                current_input.get("description"),
                            )
                        ):
                            changes.append(
                                change(
                                    "ASSET_DESCRIPTION_CHANGED",
                                    ["inputs", name, "description"],
                                    "metadata",
                                    prior.get("description"),
                                    current_input.get("description"),
                                    scope="catalog_evidence",
                                )
                            )
            elif not isinstance(before, list) or not isinstance(after, list):
                warnings.append(
                    DeclarationIssue(
                        code="COMPATIBILITY_UNPROVEN",
                        path="/relationships",
                        message="Relationship evidence is unknown",
                    )
                )
            else:
                a, b = (
                    {canonical(edge): edge for edge in before},
                    {canonical(edge): edge for edge in after},
                )
                for edge in sorted(a.keys() - b.keys()):
                    changes.append(
                        change(
                            "RELATIONSHIP_REMOVED",
                            [key, edge],
                            "breaking",
                            a[edge],
                            None,
                            scope="catalog_evidence",
                        )
                    )
                for edge in sorted(b.keys() - a.keys()):
                    value = b[edge]
                    additive = (
                        isinstance(value, dict)
                        and value.get("type") == "contains"
                        and isinstance(value.get("target_asset_id"), int)
                        and isinstance(value.get("source_asset_id"), int)
                        and value.get("target_asset_id") in added_ids
                        and (value.get("source_asset_id"), value.get("target_asset_id"))
                        in containments
                        and value.get("metadata") in (None, {})
                        and value.keys()
                        <= {"type", "source_asset_id", "target_asset_id", "metadata"}
                    )
                    changes.append(
                        change(
                            "RELATIONSHIP_ADDED",
                            [key, edge],
                            "additive" if additive else "breaking",
                            None,
                            value,
                            scope="catalog_evidence",
                        )
                    )
        if old_document is not None and new_document is not None:
            changes.extend(document_changes(old_document, new_document))
    if (
        old_owner_id is not None
        and new_owner_id is not None
        and old_owner_id != new_owner_id
    ):
        # A different accountable human is a minor metadata change, not a breaking physical interface.
        changes.append(
            change(
                "OWNER_CHANGED",
                ["team", "members"],
                "additive",
                old_owner_id,
                new_owner_id,
                scope="product_metadata",
            )
        )
    warnings = list({(issue.code, issue.path): issue for issue in warnings}.values())
    changes.sort(
        key=lambda item: (
            item.path,
            item.code,
            canonical(item.before),
            canonical(item.after),
        )
    )
    warnings.sort(key=lambda item: (item.path, item.code))
    breaking = any(item.category == "breaking" for item in changes)
    additive = any(item.category == "additive" for item in changes)
    unknown = bool(warnings) or any(item.category == "unknown" for item in changes)
    warnings.append(
        DeclarationIssue(
            code="PHYSICAL_RUNTIME_UNVERIFIED",
            path="/",
            message="Immutable snapshots and catalog evidence do not prove physical runtime compatibility or detect unscanned platform changes",
        )
    )
    initial = compared is None
    minimum: Literal["initial", "patch", "minor", "major", "unproven"] = (
        "initial"
        if initial
        else "major"
        if breaking
        else "unproven"
        if unknown
        else "minor"
        if additive
        else "patch"
    )
    requested_parts = semantic_version(requested)
    if old is None or compared is not None:
        blockers.extend(version_progression_issues(requested, compared))
    if compared is not None:
        old_parts = semantic_version(compared.version)
        major = requested_parts[0] != old_parts[0]
        if not major and (
            breaking or (additive and requested_parts[1] == old_parts[1])
        ):
            blockers.append(
                DeclarationIssue(
                    code="VERSION_COMPATIBILITY",
                    path="/version",
                    message="Requested version does not cover the classified interface changes",
                )
            )
        if not major and unknown:
            blockers.append(
                DeclarationIssue(
                    code="COMPATIBILITY_UNPROVEN",
                    path="/version",
                    message="Relevant immutable or live schema metadata is incomplete",
                )
            )
    return CompatibilityReport(
        compared_release=compared,
        requested_release=requested,
        changes=changes,
        minimum_version_category=minimum,
        interface_compatibility="initial"
        if initial
        else "breaking"
        if breaking
        else "unproven"
        if unknown
        else "catalog_proven",
        permitted=not blockers,
        blockers=blockers,
        warnings=warnings,
    )


def connector_schema_facts(
    metadata: dict[str, JsonValue], kind: str
) -> dict[str, JsonValue]:
    """Schema facts a connector sync recorded under `_source_sync`, in release-evidence shape."""
    sync = metadata.get("_source_sync")
    if not isinstance(sync, dict):
        return {}
    properties, attributes = sync.get("properties"), sync.get("attributes")
    facts = {
        **(properties if isinstance(properties, dict) else {}),
        **(attributes if isinstance(attributes, dict) else {}),
    }
    if sync.get("connector_type") == "unity_catalog":
        # Unity's persisted discovery contract does not observe these key populations.
        facts = {
            key: value
            for key, value in facts.items()
            if key
            not in {
                *TABLE_FACTS,
                "column_key",
                "unique_constraints",
                "check_constraints",
            }
        }
    # Connector evidence is copied verbatim; only the combined constraint list is derived.
    evidence: dict[str, JsonValue] = {
        key: value
        for key, value in facts.items()
        if key in SCHEMA_METADATA | SCHEMA_ATTRIBUTES
    }
    if "ordinal_position" not in evidence and "position" in facts:
        evidence["ordinal_position"] = facts["position"]
    constraints: list[JsonValue] = []
    if kind in ("table", "view", "collection"):
        primary, keys, indexes = (
            facts.get("primary_key"),
            facts.get("foreign_keys"),
            facts.get("indexes"),
        )
        if isinstance(primary, dict):
            constraints.append({"type": "PRIMARY KEY", **primary})
        for key in keys if isinstance(keys, list) else []:
            if isinstance(key, dict):
                constraints.append(
                    {
                        "type": "FOREIGN KEY",
                        "name": key.get("name"),
                        "columns": key.get("columns"),
                    }
                )
        for index in indexes if isinstance(indexes, list) else []:
            if (
                isinstance(index, dict)
                and index.get("unique")
                and index.get("name") != "PRIMARY"
            ):
                columns = index.get("columns")
                constraints.append(
                    {
                        "type": "UNIQUE",
                        "name": index.get("name"),
                        "columns": [
                            column.get("name")
                            for column in (columns if isinstance(columns, list) else [])
                            if isinstance(column, dict)
                        ],
                    }
                )
    elif kind == "column":
        # MySQL reports single-column keys through column_key (PRI / UNI).
        column_key = facts.get("column_key")
        if column_key == "PRI":
            constraints.append({"type": "PRIMARY KEY"})
        elif column_key == "UNI":
            constraints.append({"type": "UNIQUE"})
    # Unsupported discovery is unknown, not an observed empty key/constraint population.
    if "constraints" not in evidence and (
        kind in ("table", "view", "collection")
        and all(known_fact(evidence, key) for key in TABLE_FACTS[:3])
        or kind == "column"
        and isinstance(facts.get("column_key"), str)
    ):
        evidence["constraints"] = constraints
    return evidence
