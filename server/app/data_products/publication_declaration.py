"""Marketplace declaration fields and pointers shared by publication entry points."""

import hashlib

from fastapi import HTTPException
from pydantic import JsonValue

from app.data_products.declaration_errors import declaration_error, pointer


def invalid(
    message: str,
    code: str = "PUBLICATION_PROFILE",
    path: str = "/",
    *,
    status: int = 422,
) -> HTTPException:
    return declaration_error(message, code, path, status=status)


def text(document: dict[str, JsonValue], field: str, *, path: str | None = None) -> str:
    value = document.get(field)
    if not isinstance(value, str) or not value.strip():
        raise invalid(
            f"Required nonempty string: {field}", path=path or pointer([field])
        )
    return value


def extension(
    value: JsonValue, path: str = "/customProperties"
) -> dict[str, JsonValue]:
    # ODPS permits vendor-defined values only inside its standard customProperties container.
    if not isinstance(value, list):
        raise invalid("Use exactly one Marketplace customProperties entry", path=path)
    entries = [
        (index, item)
        for index, item in enumerate(value)
        if isinstance(item, dict)
        and item.get("property") == "marketplace"
        and item.get("vendor") == "marketplace"
    ]
    if len(entries) != 1:
        raise invalid("Use exactly one Marketplace customProperties entry", path=path)
    index, item = entries[0]
    if (
        not isinstance(item, dict)
        or item.get("property") != "marketplace"
        or item.get("vendor") != "marketplace"
    ):
        raise invalid(
            "Marketplace extension requires property and vendor marketplace", path=path
        )
    result = item.get("value")
    if not isinstance(result, dict):
        raise invalid(
            "Marketplace extension value must be an object",
            path=f"{path}/{index}/value",
        )
    return result


def extension_path(value: JsonValue, path: str) -> str:
    if isinstance(value, list):
        for index, item in enumerate(value):
            if (
                isinstance(item, dict)
                and item.get("property") == "marketplace"
                and item.get("vendor") == "marketplace"
            ):
                return f"{path}/{index}/value"
    return path


def qualified_name_key(qualified_name: str) -> str:
    # Port-local keys are derived from exact catalog identity, not author-provided logical labels.
    return "@" + hashlib.sha256(qualified_name.encode("utf-8")).hexdigest()


def mapping_path(
    document: dict[str, JsonValue], name: str, field: str = "outputPorts"
) -> str:
    ports = document.get(field)
    if isinstance(ports, list):
        for index, port in enumerate(ports):
            if isinstance(port, dict) and port.get("name") == name.split("/", 1)[0]:
                path = extension_path(
                    port.get("customProperties"),
                    f"/{field}/{index}/customProperties",
                )
                elements = extension(port.get("customProperties")).get("elements")
                if not isinstance(elements, list):
                    continue
                for element_index, element in enumerate(elements):
                    if not isinstance(element, dict):
                        continue
                    qualified_name = element.get("qualified_name")
                    if element.get("logical_name") == name.split("/", 1)[1] or (
                        isinstance(qualified_name, str)
                        and qualified_name_key(qualified_name) == name.split("/", 1)[1]
                    ):
                        return f"{path}/elements/{element_index}"
    return "/" + field


def set_asset_change_motivation(
    document: dict[str, JsonValue], motivation: str | None
) -> None:
    # Preserve other custom properties while keeping this release's asset-change reason explicit.
    properties = document.get("customProperties")
    if not isinstance(properties, list):
        raise invalid("Declaration custom properties are unavailable")
    remaining: list[JsonValue] = [
        item
        for item in properties
        if not (
            isinstance(item, dict)
            and item.get("property") == "assetChangeMotivation"
            and item.get("vendor") == "marketplace"
        )
    ]
    if motivation is not None:
        remaining.append(
            {
                "property": "assetChangeMotivation",
                "vendor": "marketplace",
                "value": motivation,
            }
        )
    document["customProperties"] = remaining
