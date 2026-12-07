"""Versioned provider observations, distinct from effective steward-managed values."""

import json
from hashlib import sha256

from pydantic import JsonValue, TypeAdapter

VERSION = 1
# Immutable validators are shared across bounded rows rather than rebuilt for every fingerprint.
_JSON_VALUE = TypeAdapter(JsonValue)
_JSON_OBJECT = TypeAdapter(dict[str, JsonValue])
SOURCE_FIELDS = frozenset(
    {
        "asset_type_code",
        "name",
        "description",
        "external_url",
        "attributes",
        "metadata_json",
    }
)


def fingerprint(document: object, *, version: int = VERSION) -> str:
    # Sorted object keys are immaterial; list order, value types and absent keys remain meaningful.
    if version != VERSION:
        raise ValueError("Unsupported Unity fingerprint version")
    encoded = json.dumps(
        {"version": version, "document": document},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return sha256(encoded.encode("utf-8")).hexdigest()


def application_fingerprint(document: object) -> str:
    # The existing importer compares JSON with Python equality: 1, 1.0 and True can represent the same stored receipt.
    def comparable(value: JsonValue) -> JsonValue:
        # Normalize only application comparisons; source observations keep their original JSON scalar types.
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, float) and value.is_integer():
            return int(value)
        if isinstance(value, list):
            return [comparable(item) for item in value]
        if isinstance(value, dict):
            return {key: comparable(item) for key, item in value.items()}
        return value

    return fingerprint(
        {
            "equality": "python-json-v1",
            "state": comparable(_JSON_VALUE.validate_python(document)),
        }
    )


def source_document(
    payload: dict[str, JsonValue],
    availability: list[str],
    lineage: dict[str, JsonValue],
) -> dict[str, JsonValue]:
    # Hash provider observations only: no Asset timestamps, stewardship overrides or Marketplace enrichments.
    return _JSON_OBJECT.validate_python(
        {
            "fields": {
                key: value for key, value in payload.items() if key in SOURCE_FIELDS
            },
            "availability": sorted(availability),
            "collected": lineage,
        }
    )
