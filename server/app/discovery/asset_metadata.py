"""Public Asset cards expose their recorded metadata, not scanner internals or source records."""

from pydantic import JsonValue


def overview_metadata(
    metadata: dict[str, JsonValue] | None,
) -> dict[str, JsonValue] | None:
    # Only the collected facts used by overview cards cross this boundary; arbitrary extension payloads do not.
    source = (metadata or {}).get("_source_sync")
    if not isinstance(source, dict) or not isinstance(source.get("properties"), dict):
        return None
    properties = source["properties"]
    assert isinstance(properties, dict)
    keys = {
        "view_definition",
        "structure_complete",
        "path",
        "validation_level",
        "validation_action",
        "sample_strategy",
        "sample_size",
        "limitations",
        "view_source",
        "view_pipeline",
    }
    result = {key: value for key, value in properties.items() if key in keys}
    # The card reports that a validator was collected, without exposing its unrendered raw body.
    if isinstance(properties.get("validator"), dict) and properties["validator"]:
        result["validator"] = {"collected": True}
    for kind, fields in {
        "declared": {"types", "required"},
        "observed": {
            "types",
            "observed_at",
            "presence_basis",
            "occurrences",
            "presence_denominator",
            "sample_size",
            "null_observations",
            "declared_observed_disagreement",
        },
    }.items():
        evidence = properties.get(kind)
        if isinstance(evidence, dict):
            result[kind] = {
                key: value for key, value in evidence.items() if key in fields
            }
    return {"_source_sync": {"properties": result}} if result else None
