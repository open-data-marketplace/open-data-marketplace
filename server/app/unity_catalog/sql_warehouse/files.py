"""Bounded file inventory using the existing Files API transport and REST Asset identities."""

from collections.abc import Iterator

from app.connectors.models import DiscoveredAsset
from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
from app.unity_catalog.connector.volumes import entry_asset
from app.unity_catalog.sql_warehouse.client import DatabricksSqlError


class DatabricksVolumeFileExtractor:
    def __init__(
        self,
        connector: UnityCatalogMetadataConnector,
        maximum_depth: int,
        maximum_files: int,
    ):
        # The existing REST connector owns authentication, traversal validation, retry and cancellation.
        self.connector = connector
        self.maximum_depth = maximum_depth
        self.maximum_files = maximum_files

    def pages(self, volume: str) -> Iterator[list[DiscoveredAsset]]:
        # No file body is fetched; a safety boundary is reported as limited, never authoritative completion.
        pending = [(volume, 0)]
        count = 0
        while pending:
            parent, depth = pending.pop()
            token = None
            seen = set()
            while True:
                entries, next_token = self.connector.volume_directory_page(
                    parent, token
                )
                items = []
                for row in entries:
                    count += 1
                    if count > self.maximum_files:
                        raise DatabricksSqlError("incomplete_results")
                    item = entry_asset(parent, row, relationships=True)
                    from app.unity_catalog.connector.volumes import volume_path

                    parts = volume_path(item.external_qualified_name)
                    item = item.model_copy(
                        update={
                            "metadata_json": {
                                **(item.metadata_json or {}),
                                "full_path": "/Volumes/" + "/".join(parts),
                                "relative_path": "/".join(parts[3:]),
                                "file_extension": item.name.rsplit(".", 1)[-1]
                                if item.asset_type_code == "file" and "." in item.name
                                else None,
                            }
                        }
                    )
                    items.append(item)
                    if item.asset_type_code == "directory":
                        if depth >= self.maximum_depth:
                            raise DatabricksSqlError("incomplete_results")
                        pending.append((item.external_qualified_name, depth + 1))
                yield items
                if next_token is None:
                    break
                if next_token in seen:
                    raise DatabricksSqlError("incomplete_results")
                seen.add(next_token)
                token = next_token
