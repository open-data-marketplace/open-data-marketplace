"""Bounded DBML projection of published semantic records, independent of UI layout."""

import os
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import quote

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app.core.environment import environment_value
from app.logical_data_models import diagram_service
from app.logical_data_models.schemas import (
    LogicalDataModelDiagram,
    LogicalDiagramAttribute,
    LogicalDiagramEdge,
)


class DbmlSettings(BaseModel):
    """Operators may lower export bounds within the shared semantic-loader ceilings."""

    model_config = ConfigDict(frozen=True)
    max_entities: int = Field(default=250, ge=1, le=250)
    max_attributes: int = Field(default=5000, ge=1, le=5000)
    max_relationships: int = Field(default=2000, ge=1, le=2000)
    max_output_bytes: int = Field(default=8 * 1024 * 1024, ge=1024, le=32 * 1024 * 1024)
    allow_external: bool = True


def dbml_settings() -> DbmlSettings:
    # Match the existing validated environment settings convention.
    return DbmlSettings.model_validate(
        {
            name: os.environ[f"LOGICAL_DBML_{name.upper()}"]
            for name in DbmlSettings.model_fields
            if environment_value(f"LOGICAL_DBML_{name.upper()}")
        }
    )


@dataclass(frozen=True)
class DbmlExport:
    content: bytes
    content_disposition: str


def _clean(value: str) -> str:
    # Preserve Unicode and readable whitespace; neutralize invisible control characters.
    return "".join(
        char
        if char in "\n\t" or not unicodedata.category(char).startswith("C")
        else " "
        for char in value.replace("\r\n", "\n").replace("\r", "\n")
    )


def _quoted(value: str, delimiter: str = "'") -> str:
    # One escaping boundary protects notes, types and quoted identifiers from declarations.
    escaped = (
        _clean(value)
        .replace("\\", "\\\\")
        .replace(delimiter, f"\\{delimiter}")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )
    return f"{delimiter}{escaped}{delimiter}"


def _comment(value: str) -> str:
    # Each source line remains a line comment, even when metadata contains comment delimiters.
    return "\n".join(f"// {line}" for line in _clean(value).splitlines())


def _names(records: Iterable[tuple[int, str, str]], prefix: str) -> dict[int, str]:
    # Prefer codes, then display names; stable persisted identity resolves all collisions.
    candidates = {}
    for identity, code, name in records:
        candidate = code if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", code) else name
        candidate = re.sub(r"[^A-Za-z0-9_]", "_", candidate).strip("_") or prefix
        if candidate[0].isdigit():
            candidate = f"{prefix}_{candidate}"
        candidates[identity] = candidate
    counts = Counter(name.casefold() for name in candidates.values())
    used: set[str] = set()
    result = {}
    for identity in sorted(candidates):
        candidate = candidates[identity]
        if counts[candidate.casefold()] > 1:
            candidate = f"{candidate}_{identity}"
        while candidate.casefold() in used:
            candidate = f"{candidate}_{identity}"
        used.add(candidate.casefold())
        result[identity] = _quoted(candidate, '"')
    return result


def _too_large() -> HTTPException:
    return HTTPException(413, "Logical Data Model export exceeds the supported size.")


def _invalid() -> HTTPException:
    return HTTPException(409, "Logical Data Model contains invalid export structures.")


def _type(attribute: LogicalDiagramAttribute, warnings: list[str], context: str) -> str:
    # Only stored declarations and dimensions become types; logical names are not SQL constraints.
    declared = attribute.data_type
    if not declared and attribute.logical_data_type:
        declared = attribute.logical_data_type.name
    if not declared or not declared.strip():
        warnings.append(
            f"{context}: unknown datatype; UNKNOWN is a placeholder, not a physical type."
        )
        return "UNKNOWN"
    rendered = diagram_service._display_type(
        declared, attribute.length, attribute.precision, attribute.scale
    )
    if rendered and re.fullmatch(
        r"[A-Za-z_][A-Za-z0-9_]*(?:\(\d+(?:,\d+)?\))?", rendered
    ):
        return rendered
    return _quoted(rendered or "UNKNOWN", '"')


def serialize_dbml(semantic: LogicalDataModelDiagram, settings: DbmlSettings) -> bytes:
    """Serialize the server's published semantic projection, never a Vue Flow graph."""
    nodes = semantic.nodes
    if (
        len(nodes) > settings.max_entities
        or sum(len(node.attributes) for node in nodes) > settings.max_attributes
        or len(semantic.edges) + len(semantic.boundary_references)
        > settings.max_relationships
    ):
        raise _too_large()
    if any(
        warning.code != "hidden_endpoint" for warning in semantic.completeness.warnings
    ):
        raise _invalid()
    if len({node.id for node in nodes}) != len(nodes):
        raise _invalid()

    warnings = [
        "Logical-model projection only; not executable physical database design.",
        "DBML relationship optionality may follow column nullability; stored endpoint bounds are preserved in comments.",
    ]
    if semantic.completeness.warnings:
        warnings.append(
            "Some content is outside the published export; no inaccessible metadata is included."
        )
    if semantic.boundary_references:
        warnings.append(
            "Authorized cross-model relationships omitted by model-only scope; no dangling Refs emitted."
        )
    models = {
        node.logical_data_model_id: (
            node.logical_data_model_code,
            node.logical_data_model_name,
        )
        for node in nodes
    }
    models[semantic.model.id] = (semantic.model.code, semantic.model.name)
    schemas = _names(
        ((identity, *names) for identity, names in models.items()), "model"
    )
    tables = {}
    for model_id in sorted(models):
        tables.update(
            _names(
                (
                    (node.logical_entity_id, node.code, node.name)
                    for node in nodes
                    if node.logical_data_model_id == model_id
                ),
                "entity",
            )
        )
    by_node = {node.id: node for node in nodes}
    columns: dict[str, dict[int, str]] = {}
    global_attributes: set[int] = set()
    lines: list[str] = []
    for node in nodes:
        context = f"Entity {node.name}"
        if any(attribute.id in global_attributes for attribute in node.attributes):
            raise _invalid()
        global_attributes.update(attribute.id for attribute in node.attributes)
        if len({a.id for a in node.attributes}) != len(node.attributes):
            raise _invalid()
        columns[node.id] = _names(
            ((a.id, a.code, a.name) for a in node.attributes), "attribute"
        )
        table = (
            f"{schemas[node.logical_data_model_id]}.{tables[node.logical_entity_id]}"
        )
        primary_count = sum(a.is_primary_identifier for a in node.attributes)
        if primary_count > 1:
            warnings.append(
                f"{context}: ambiguous primary identifier flags; no persisted key grouping, so no PK constraint emitted."
            )
        if not node.attributes:
            warnings.append(
                f"{context}: no published Attributes; DBML requires a column, so the Table is omitted without inventing columns."
            )
            lines.append(
                _comment(
                    f"Entity without columns: {node.name}; code: {node.code}; definition: {node.definition or ''}"
                )
            )
            continue
        lines.append(f"Table {table} {{")
        lines.append(
            f"  Note: {_quoted(f'Entity: {node.name}; original code: {node.code}' + (chr(10) + node.definition if node.definition else ''))}"
        )
        for attribute in node.attributes:
            notes = [f"Attribute: {attribute.name}; original code: {attribute.code}"]
            if attribute.definition:
                notes.append(attribute.definition)
            notes.append(
                f"Stored dimensions: length={attribute.length}; precision={attribute.precision}; scale={attribute.scale}"
            )
            notes.append(
                f"Primary identifier flag: {attribute.is_primary_identifier}; foreign identifier flag: {attribute.is_foreign_identifier}"
            )
            notes.append(
                f"Functional mandatory: {attribute.is_functionally_mandatory} (not a physical NOT NULL constraint)"
            )
            if not attribute.is_mandatory:
                notes.append(
                    "Technical mandatory flag is false; no explicit NOT NULL constraint."
                )
            if attribute.logical_data_type:
                datatype = attribute.logical_data_type
                notes.append(
                    f"Logical Data Type: {datatype.name}; code: {datatype.code}; base: {datatype.base_data_type or 'unknown'}"
                )
            options = []
            if attribute.is_primary_identifier and primary_count == 1:
                options.append("pk")
            if attribute.is_mandatory:
                options.append("not null")
            options.append(f"note: {_quoted(chr(10).join(notes))}")
            lines.append(
                f"  {columns[node.id][attribute.id]} {_type(attribute, warnings, f'{context}, Attribute {attribute.name}')} [{', '.join(options)}]"
            )
        lines.append("}\n")

    groups: dict[int, list[LogicalDiagramEdge]] = defaultdict(list)
    for edge in semantic.edges:
        groups[edge.logical_relationship_id].append(edge)
    relationship_names = _names(
        ((identity, "", edges[0].label) for identity, edges in groups.items()),
        "relationship",
    )
    references: list[str] = []
    emitted_endpoints: set[tuple[tuple[str, tuple[int, ...]], ...]] = set()
    for identity in sorted(groups):
        pairs = groups[identity]
        edge = pairs[0]
        source = by_node.get(edge.source_node_id)
        target = by_node.get(edge.target_node_id)
        if source is None or target is None:
            raise _invalid()
        source_ids: list[int] = []
        target_ids: list[int] = []
        for pair in pairs:
            if pair.source_node_id != source.id or pair.target_node_id != target.id:
                raise _invalid()
            if (pair.source_attribute is None) != (pair.target_attribute is None):
                raise _invalid()
            if pair.source_attribute is not None and pair.target_attribute is not None:
                source_id, target_id = (
                    pair.source_attribute.id,
                    pair.target_attribute.id,
                )
                if (
                    source_id not in columns[source.id]
                    or target_id not in columns[target.id]
                ):
                    raise _invalid()
                source_ids.append(source_id)
                target_ids.append(target_id)
        if len(set(source_ids)) != len(source_ids) or len(set(target_ids)) != len(
            target_ids
        ):
            raise _invalid()
        if source_ids and len(source_ids) != len(pairs):
            raise _invalid()
        if len(pairs) > 1 and (
            any(pair.attribute_pair_ordinal is None for pair in pairs)
            or len({pair.attribute_pair_ordinal for pair in pairs}) != len(pairs)
        ):
            raise _invalid()
        pairs.sort(key=lambda pair: pair.attribute_pair_ordinal or 0)
        source_ids = [
            pair.source_attribute.id for pair in pairs if pair.source_attribute
        ]
        target_ids = [
            pair.target_attribute.id for pair in pairs if pair.target_attribute
        ]
        source_form = (
            edge.source_cardinality.value if edge.source_cardinality else "UNSPECIFIED"
        )
        target_form = (
            edge.target_cardinality.value if edge.target_cardinality else "UNSPECIFIED"
        )
        references.append(
            _comment(
                f"Relationship: {edge.label}; identity: {identity}; {source.name} -> {target.name}; source cardinality: {source_form}; target cardinality: {target_form}; identifying: {edge.is_identifying}\n"
                f"Definition: {edge.definition or ''}; inverse: {edge.inverse_label or ''}"
            )
        )
        for pair in pairs:
            if pair.source_attribute and pair.target_attribute:
                references.append(
                    _comment(
                        f"Attribute mapping: {source.name}.{pair.source_attribute.name} -> {target.name}.{pair.target_attribute.name}"
                    )
                )
        if not source_ids:
            warnings.append(
                f"Relationship {edge.label}: Entity-only relationship; no DBML Ref emitted."
            )
            continue
        if "UNSPECIFIED" in (source_form, target_form):
            warnings.append(
                f"Relationship {edge.label}: unknown cardinality; no DBML Ref emitted."
            )
            continue
        endpoint_identity = tuple(
            sorted(
                (
                    (source.id, tuple(sorted(source_ids))),
                    (target.id, tuple(sorted(target_ids))),
                )
            )
        )
        if endpoint_identity in emitted_endpoints:
            warnings.append(
                f"Relationship {edge.label}: DBML forbids duplicate Ref endpoints; this additional relationship remains in comments, not a merged or duplicate Ref."
            )
            continue
        emitted_endpoints.add(endpoint_identity)
        one = {"EXACTLY_ONE", "ZERO_OR_ONE"}
        operator = (
            "-"
            if source_form in one and target_form in one
            else "<"
            if source_form in one
            else ">"
            if target_form in one
            else "<>"
        )
        warnings.append(
            f"Relationship {edge.label}: DBML Ref preserves multiplicity only; exact endpoint bounds and logical direction are recorded in comments."
        )

        def endpoint(node_id: str, ids: list[int]) -> str:
            # Composite pairs are one constraint, in persisted ordinal order.
            node = by_node[node_id]
            names = [columns[node_id][attribute_id] for attribute_id in ids]
            field = names[0] if len(names) == 1 else f"({', '.join(names)})"
            return f"{schemas[node.logical_data_model_id]}.{tables[node.logical_entity_id]}.{field}"

        references.append(
            f"Ref {relationship_names[identity]}: {endpoint(source.id, source_ids)} {operator} {endpoint(target.id, target_ids)}\n"
        )
    for boundary in sorted(
        semantic.boundary_references, key=lambda item: item.logical_relationship_id
    ):
        internal = by_node.get(boundary.internal_node_id)
        if internal is None:
            raise _invalid()
        external = boundary.external_endpoint
        references.append(
            _comment(
                f"Cross-model relationship omitted by scope: {boundary.label}; internal Entity: {internal.name}; "
                f"external {boundary.external_endpoint_role}: {external.logical_data_model_name}.{external.logical_entity_name}"
            )
        )
    project_note = (
        f"Logical-model projection, not executable physical database design.\n"
        f"Model: {semantic.model.name}\nCode: {semantic.model.code}\n"
        f"Marketplace model identity: {semantic.model.id}\nVersion: {semantic.model.version or 'unspecified'}\n"
        f"{semantic.model.description or ''}"
    )
    sections = [
        _comment("Marketplace DBML export - projection warnings and limitations"),
        *(_comment(warning) for warning in warnings),
        f"Project {_quoted(f'model_{semantic.model.id}', chr(34))} {{\n  Note: {_quoted(project_note)}\n}}\n",
        *lines,
        *references,
    ]
    # Bound encoded output before a successful HTTP response can be created.
    total = 0
    chunks = []
    for section in sections:
        chunk = (section + "\n").encode("utf-8")
        total += len(chunk)
        if total > settings.max_output_bytes:
            raise _too_large()
        chunks.append(chunk)
    return b"".join(chunks)


def _disposition(name: str) -> str:
    # RFC 5987 preserves Unicode without putting raw metadata or controls in HTTP headers.
    safe = re.sub(r"[^\w-]+", "-", _clean(name), flags=re.UNICODE).strip("-_")[:100]
    safe = (safe or "logical-data-model") + ".dbml"
    fallback = (
        re.sub(r"[^A-Za-z0-9_-]+", "-", safe[:-5]).strip("-_") or "logical-data-model"
    )
    return f"""attachment; filename="{fallback}.dbml"; filename*=UTF-8''{quote(safe, safe="")}"""


def export_dbml(db: Session, model_id: int, *, include_external: bool) -> DbmlExport:
    """Read one coherent repeatable snapshot using the shared publication and scope rules."""
    settings = dbml_settings()
    if include_external and not settings.allow_external:
        raise HTTPException(
            422, "External model expansion is disabled for DBML export."
        )
    # The request's existing transaction also contains authentication; never commit it mid-read.
    if db.connection().get_isolation_level() != "REPEATABLE READ":
        raise HTTPException(
            503, "DBML export requires a repeatable-read metadata snapshot."
        )
    semantic = diagram_service.get_logical_data_model_diagram(
        db, model_id, include_external=include_external, for_export=True
    )
    content = serialize_dbml(semantic, settings)
    return DbmlExport(content, _disposition(semantic.model.name))
