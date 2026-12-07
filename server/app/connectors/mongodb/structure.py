"""Bounded field evidence. Documents and observed values never leave this transient parser."""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import cast

from bson import Binary, Decimal128, Int64, ObjectId, Regex, Timestamp
from pydantic import JsonValue

type Path = tuple[str | None, ...]


def canonical(path: Path) -> str:
    # Null tokens represent array elements, distinct from every literal MongoDB key, including dots and brackets.
    return json.dumps(path, ensure_ascii=False, separators=(",", ":"))


def display(path: Path) -> str:
    # Literal punctuation remains visibly quoted instead of masquerading as a nested object path.
    result = ""
    for token in path:
        if token is None:
            result += "[]"
        elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", token):
            result += ("." if result else "") + token
        else:
            result += "[" + json.dumps(token, ensure_ascii=False) + "]"
    return result


def bson_type(value: object) -> str:
    # Python bool/int inheritance and BSON Int64 require ordered checks to retain native BSON semantics.
    if value is None:
        return "null"
    if isinstance(value, str):
        return "string"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, ObjectId):
        return "objectId"
    if isinstance(value, Int64):
        return "long"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "double"
    if isinstance(value, Decimal128):
        return "decimal"
    if isinstance(value, datetime):
        return "date"
    if isinstance(value, Binary | bytes):
        return "binData"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, Regex):
        return "regex"
    if isinstance(value, Timestamp):
        return "timestamp"
    return "unsupported"


@dataclass
class Evidence:
    # Declared guarantees and observed evidence coexist; neither overwrites the other.
    path: Path
    declared: set[str] = field(default_factory=set)
    observed: set[str] = field(default_factory=set)
    required: bool | None = None
    description: str | None = None
    constraints: dict[str, JsonValue] = field(default_factory=dict)
    occurrences: int = 0
    nulls: int = 0
    documents: set[int] = field(default_factory=set)


class Structure:
    def __init__(self, *, max_depth: int, max_fields: int, array_elements: int) -> None:
        # One bounded accumulator per collection limits dynamic-key growth independently of document count.
        self.depth = max_depth
        self.limit = max_fields
        self.elements = array_elements
        self.fields: dict[Path, Evidence] = {}
        self.limits: set[str] = set()
        self.document_count = 0
        self.parent_occurrences: Counter[Path] = Counter()

    def entry(self, path: Path) -> Evidence | None:
        # Over-limit structure is diagnosed, not silently presented as a complete schema.
        if len(path) > self.depth:
            self.limits.add("maximum_depth")
            return None
        if path not in self.fields and len(self.fields) >= self.limit:
            self.limits.add("maximum_fields")
            return None
        return self.fields.setdefault(path, Evidence(path))

    def declare(
        self, schema: object, path: Path = (), required: bool | None = None
    ) -> None:
        # Parse only supported JSON Schema structure; unsupported clauses retain a limitation rather than invented guarantees.
        if not isinstance(schema, dict):
            self.limits.add("unsupported_validator")
            return
        current = self.entry(path) if path else None
        types = schema.get("bsonType", schema.get("type"))
        declared = (
            [types]
            if isinstance(types, str)
            else types
            if isinstance(types, list)
            else []
        )
        if current:
            current.declared.update(t for t in declared if isinstance(t, str))
            current.required = required
            if isinstance(schema.get("description"), str):
                current.description = schema["description"]
            current.constraints = {
                key: value
                for key, value in schema.items()
                if key
                in {
                    "minimum",
                    "maximum",
                    "minLength",
                    "maxLength",
                    "minItems",
                    "maxItems",
                    "enum",
                    "pattern",
                    "additionalProperties",
                }
            }
        if any(
            key
            not in {
                "bsonType",
                "type",
                "properties",
                "required",
                "description",
                "items",
                "title",
                "minimum",
                "maximum",
                "minLength",
                "maxLength",
                "minItems",
                "maxItems",
                "enum",
                "pattern",
                "additionalProperties",
            }
            for key in schema
        ):
            self.limits.add("unsupported_validator_clause")
        properties = schema.get("properties", {})
        required_names = schema.get("required", [])
        if isinstance(properties, dict):
            self.parent_occurrences.setdefault(path, 0)
            for name, definition in properties.items():
                if isinstance(name, str) and (not path or current is not None):
                    self.declare(
                        definition,
                        (*path, name),
                        name in required_names
                        if isinstance(required_names, list)
                        else None,
                    )
        items = schema.get("items")
        if isinstance(items, dict) and current is not None:
            self.declare(items, (*path, None))
        elif items is not None:
            self.limits.add("unsupported_array_items")

    def observe(self, document: dict[str, object]) -> None:
        # Raw document values are visited transiently; only type names and aggregate presence survive this call.
        index = self.document_count
        self.document_count += 1
        self.parent_occurrences[()] += 1
        for name, value in document.items():
            self._value(value, (name,), index)

    def _value(self, value: object, path: Path, index: int) -> None:
        # Array indices never enter paths. Array-element occurrences and document presence are separate denominators.
        entry = self.entry(path)
        if entry is None:
            return
        kind = bson_type(value)
        entry.observed.add(kind)
        entry.occurrences += 1
        entry.documents.add(index)
        entry.nulls += int(value is None)
        if isinstance(value, dict):
            self.parent_occurrences[path] += 1
            for name, child in value.items():
                if isinstance(name, str):
                    self._value(child, (*path, name), index)
        elif isinstance(value, list):
            if len(value) > self.elements:
                self.limits.add("array_elements_truncated")
            self.parent_occurrences[path] += min(len(value), self.elements)
            for child in value[: self.elements]:
                self._value(child, (*path, None), index)

    def metadata(self, entry: Evidence) -> dict[str, JsonValue]:
        # Nested/array evidence is explicitly scoped to eligible parent occurrences, never collection-wide quality.
        parent = entry.path[:-1]
        item = self.fields.get((*entry.path, None))
        missing_types = entry.observed - entry.declared if entry.declared else set()
        return cast(
            dict[str, JsonValue],
            {
                "path": list(entry.path),
                "parent_path": list(parent) if parent else None,
                "discovery_source": "both"
                if entry.declared and entry.observed
                else "declared"
                if entry.declared or entry.required is not None
                else "observed",
                "declared_types": sorted(entry.declared),
                "observed_types": sorted(entry.observed),
                "required": entry.required,
                "constraints": entry.constraints,
                "sample_size": self.document_count,
                "documents_containing": len(entry.documents),
                "occurrences": entry.occurrences,
                "null_observations": entry.nulls,
                "presence_denominator": self.parent_occurrences[parent],
                "presence_basis": "sampled_documents"
                if not parent
                else "array_elements"
                if None in parent or entry.path[-1] is None
                else "parent_object_occurrences",
                "array_item_types": sorted(item.observed | item.declared)
                if item
                else [],
                "declared_observed_disagreement": bool(missing_types),
                "limitations": sorted(self.limits),
                "sampling_exhaustive": False,
            },
        )
