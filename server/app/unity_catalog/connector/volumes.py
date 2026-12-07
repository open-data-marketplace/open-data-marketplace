"""Map Unity volume metadata and enumerate explicitly shared OSS storage."""

import os
import stat
from contextlib import ExitStack
from hashlib import sha256
from heapq import nsmallest
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from pydantic import JsonValue

from app.connectors.errors import ConnectorDiscoveryError, ConnectorPermissionError
from app.connectors.models import DiscoveredAsset
from app.unity_catalog.connector.mapping import (
    VOLUME_MARKER,
    _Description,
    provider_identity,
    qualified_name,
)

ENTRY_TYPES = ("directory", "file")
PAGE_SIZE = 100
# Loopback catalogs can register only files in the server-owned shared volume directory.
LOCAL_VOLUME_ROOT = Path(__file__).resolve().parents[3] / "var" / "unity-volumes"


def path_component(name: object) -> str:
    # Provider entries must identify a direct child, never redirect the traversal.
    if (
        not isinstance(name, str)
        or not name
        or name in {".", ".."}
        or "/" in name
        or "\0" in name
    ):
        raise ConnectorDiscoveryError()
    return name


def volume_asset(
    source: str,
    catalog: str,
    schema: str,
    row: dict[str, object],
    *,
    relationships: bool,
) -> DiscoveredAsset:
    # Volume locators have a reserved marker so equal table and volume names can coexist.
    name = path_component(row.get("name"))
    if (
        row.get("catalog_name", catalog) != catalog
        or row.get("schema_name", schema) != schema
    ):
        raise ConnectorDiscoveryError()
    parent = qualified_name(source, catalog, schema)
    locator = parent + "/" + VOLUME_MARKER + quote(name, safe="")
    identifier = row.get("volume_id")
    metadata: dict[str, JsonValue] = {}
    for key in ("volume_id", "volume_type"):
        if isinstance(value := row.get(key), str):
            metadata[key] = value
    description: _Description = {}
    comment = row.get("comment")
    if "comment" in row and (comment is None or isinstance(comment, str)):
        description["description"] = comment
    return DiscoveredAsset(
        asset_type_code="volume",
        name=name,
        external_qualified_name=locator,
        external_id=provider_identity("volume", identifier)
        if isinstance(identifier, str)
        else "uc:volume:name:" + sha256(locator.encode()).hexdigest(),
        parent_external_qualified_name=parent if relationships else None,
        metadata_json=metadata,
        **description,
    )


def entry_asset(
    parent: str, row: dict[str, object], *, relationships: bool
) -> DiscoveredAsset:
    # File identity is relative to its volume path; no content is read or stored.
    name = path_component(row.get("name"))
    directory = row.get("is_directory")
    if not isinstance(directory, bool):
        raise ConnectorDiscoveryError()
    kind = "directory" if directory else "file"
    locator = parent + "/" + quote(name, safe="")
    metadata: dict[str, JsonValue] = {}
    for key in ("file_size", "last_modified"):
        if (
            isinstance(value := row.get(key), int)
            and not isinstance(value, bool)
            and value >= 0
        ):
            metadata[key] = value
    return DiscoveredAsset(
        asset_type_code=kind,
        name=name,
        external_qualified_name=locator,
        external_id=f"uc:{kind}:name:" + sha256(locator.encode()).hexdigest(),
        parent_external_qualified_name=parent if relationships else None,
        metadata_json=metadata,
    )


def volume_path(locator: str) -> tuple[str, ...]:
    # Decode each canonical locator segment independently for the provider's path API.
    parts = locator.split("://", 1)[1].split("/")[1:]
    if len(parts) < 3 or not parts[2].startswith(VOLUME_MARKER):
        raise ConnectorDiscoveryError()
    parts[2] = parts[2].removeprefix(VOLUME_MARKER)
    return tuple(path_component(unquote(part)) for part in parts)


def local_directory_page(
    root: Path, location: object, path: tuple[str, ...], token: str | None
) -> tuple[list[dict[str, object]], str | None]:
    # A provider can select only a directory beneath the operator's dedicated shared root.
    if not isinstance(location, str):
        raise ConnectorDiscoveryError()
    url = urlsplit(location)
    if url.scheme != "file" or url.netloc or url.query or url.fragment:
        raise ConnectorDiscoveryError()
    try:
        relative = Path(unquote(url.path)).relative_to(root)
    except ValueError:
        raise ConnectorPermissionError() from None
    parts = (*relative.parts, *path)
    if not relative.parts or any(part in {".", ".."} for part in parts):
        raise ConnectorPermissionError()
    # Open each component relative to its parent without following symlinks, including during renames.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        with ExitStack() as stack:
            descriptor = os.open(root, flags)
            stack.callback(os.close, descriptor)
            for part in parts:
                descriptor = os.open(part, flags, dir_fd=descriptor)
                stack.callback(os.close, descriptor)
            with os.scandir(descriptor) as entries:
                selected = nsmallest(
                    PAGE_SIZE + 1,
                    (
                        entry
                        for entry in entries
                        if (token is None or entry.name > token)
                        and (
                            entry.is_dir(follow_symlinks=False)
                            or entry.is_file(follow_symlinks=False)
                        )
                    ),
                    key=lambda entry: entry.name,
                )
            rows: list[dict[str, object]] = []
            for entry in selected[:PAGE_SIZE]:
                info = os.stat(entry.name, dir_fd=descriptor, follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    rows.append({"name": entry.name, "is_directory": True})
                elif stat.S_ISREG(info.st_mode):
                    rows.append(
                        {
                            "name": entry.name,
                            "is_directory": False,
                            "file_size": info.st_size,
                            "last_modified": info.st_mtime_ns // 1_000_000,
                        }
                    )
            return rows, selected[PAGE_SIZE - 1].name if len(
                selected
            ) > PAGE_SIZE else None
    except (OSError, ValueError):
        raise ConnectorDiscoveryError() from None
