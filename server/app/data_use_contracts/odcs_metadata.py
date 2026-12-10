"""Extract shared ODCS terms without counting the portable duplicate of typed product policies twice."""

from copy import deepcopy

from fastapi import HTTPException
from pydantic import JsonValue


def shared_document_properties(document: dict[str, JsonValue]) -> dict[str, JsonValue]:
    # Authorization and historical comparisons use the same shared-term boundary.
    result = {
        key: deepcopy(value) for key, value in document.items() if key != "schema"
    }
    entries = result.get("customProperties")
    if document.get("apiVersion") == "v3.2.0" and isinstance(entries, list):
        for entry in entries:
            if (
                isinstance(entry, dict)
                and entry.get("vendor") == "marketplace"
                and entry.get("property") == "contractScope"
            ):
                value = entry.get("value")
                if isinstance(value, dict):
                    value.pop("policies", None)
                    value.pop("filter_previews", None)
                    value.pop("effective_access", None)
                    value.pop("effective_bundles", None)
                    value.pop("bundles", None)
    return result


def without_revision_metadata(properties: dict[str, JsonValue]) -> dict[str, JsonValue]:
    # Version and lifecycle labels are allocated by the server, not shared access obligations signed by owners.
    return {
        key: value
        for key, value in properties.items()
        if key not in {"version", "status"}
    }


def require_unchanged_revision_metadata(
    current: dict[str, JsonValue], proposed: dict[str, JsonValue]
) -> None:
    # Authors submit the metadata they read; only persistence can allocate the next version or mark it active.
    if any(current.get(key) != proposed.get(key) for key in ("version", "status")):
        raise HTTPException(
            403,
            "ODCS version and status are server-managed; retain the current revision metadata",
        )
