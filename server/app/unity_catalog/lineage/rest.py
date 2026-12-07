"""Direct declared dependencies supplied by Unity Catalog, without parsing SQL."""

import re
from collections.abc import Mapping
from time import monotonic
from urllib.parse import unquote

from app.connectors.errors import (
    ConnectorConnectionError,
    ConnectorError,
    ConnectorPermissionError,
)
from app.connectors.lineage import (
    LineageCapability,
    LineageIdentity,
    LineageObservation,
    LineagePage,
    LineageProvider,
)
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.connector.mapping import provider_identity, qualified_name
from app.unity_catalog.connector.mapping import provider_table_name as _provider_name


def _dependency_parts(value: object) -> tuple[str, ...] | None:
    # Quoted namespace parts may contain periods and doubled backticks; preserve exact case.
    if not isinstance(value, str):
        return None
    part = r"(?:`(?:[^`]|``)+`|[^.`\s]+)"
    match = re.fullmatch(rf"({part})\.({part})\.({part})", value)
    if match is None:
        return None
    return tuple(
        p[1:-1].replace("``", "`") if p.startswith("`") else p for p in match.groups()
    )


class UnityDependencyLineageProvider(LineageProvider):
    @property
    def legacy_endpoint_evidence_upgrade(self) -> bool:
        # Earlier Unity dependency observations used mutable locators; upgrade only the verified same endpoint pair.
        return True

    def __init__(
        self,
        client: UnityCatalogRestClient,
        source_code: str,
        metadata: Mapping[str, dict[str, object]],
    ) -> None:
        # Reuse already enumerated metadata; never expand discovery from dependency references.
        self.client, self.source_code, self.metadata = client, source_code, metadata

    @property
    def capability(self):
        # A documented dependency field does not guarantee that this token receives dependency evidence.
        return unity_lineage_capability()

    def fetch(self, identities, *, is_cancelled, timeout_seconds):
        if not identities:
            # An empty eligible query scope has complete empty coverage without contacting the provider.
            yield LineagePage(complete=True)
            return
        deadline = monotonic() + timeout_seconds
        rows = []
        unavailable = False
        reported = False
        for identity in identities:
            if is_cancelled() or monotonic() >= deadline:
                yield LineagePage(
                    observations=rows,
                    status="cancelled" if is_cancelled() else "partial",
                )
                return
            prefix = f"unity_catalog://{self.source_code}/"
            if not identity.qualified_name.startswith(prefix):
                unavailable = True
                continue
            parts = [
                unquote(p) for p in identity.qualified_name[len(prefix) :].split("/")
            ]
            if len(parts) != 3 or any(not p for p in parts):
                unavailable = True
                continue
            value = self.metadata.get(identity.qualified_name, {})
            # Physical objects normally have no registered dependencies and need no extra query.
            if (
                value.get("table_type")
                in {
                    "MANAGED",
                    "EXTERNAL",
                    "FOREIGN",
                    "MANAGED_SHALLOW_CLONE",
                    "EXTERNAL_SHALLOW_CLONE",
                }
                and value.get("view_dependencies") is None
            ):
                continue
            try:
                if "view_dependencies" not in value:
                    for attempt in range(2):
                        # Retry a transient read once, within the same cancellation/deadline budget.
                        try:
                            value = self.client.get_table(_provider_name(parts))
                            break
                        except ConnectorConnectionError:
                            if attempt or is_cancelled() or monotonic() >= deadline:
                                raise
            except ConnectorPermissionError:
                yield LineagePage(observations=rows, status="permission_denied")
                return
            except ConnectorError as error:
                # Keep dependencies already read and expose only the fixed connector error category.
                yield LineagePage(
                    observations=rows, status="unavailable", diagnostic=error.error_code
                )
                return
            metastore = self.metadata.get(identity.qualified_name, {}).get(
                "metastore_id"
            )
            if metastore is not None and value.get("metastore_id") != metastore:
                # Detail evidence must describe the same metastore as the accepted inventory.
                unavailable = True
                continue
            if (
                identity.external_id
                and value.get("table_id")
                and identity.external_id
                not in {
                    value["table_id"],
                    provider_identity("object", str(value["table_id"])),
                }
            ):
                # A recreated provider object at the same name is not reliable evidence for an older identity.
                unavailable = True
                continue
            dependencies = value.get("view_dependencies")
            if dependencies is None:
                # Physical tables without dependencies are normal; views need explicit coverage.
                if value.get("table_type") in {
                    "VIEW",
                    "MATERIALIZED_VIEW",
                    "METRIC_VIEW",
                    "STREAMING_TABLE",
                }:
                    unavailable = True
                continue
            if not isinstance(dependencies, dict) or not isinstance(
                dependencies.get("dependencies"), list
            ):
                unavailable = True
                continue
            reported = True
            for entry in dependencies["dependencies"]:
                # Large dependency lists obey the same bounded deadline as selected-object reads.
                if is_cancelled() or monotonic() >= deadline:
                    yield LineagePage(
                        observations=rows,
                        status="cancelled" if is_cancelled() else "partial",
                    )
                    return
                if not isinstance(entry, dict):
                    unavailable = True
                    continue
                table = entry.get("table")
                # Function dependencies are outside direct table/view lineage granularity.
                if table is None and entry.get("function") is not None:
                    continue
                name = table.get("table_full_name") if isinstance(table, dict) else None
                names = _dependency_parts(name)
                if names is None:
                    unavailable = True
                    continue
                upstream_name = qualified_name(self.source_code, *names)
                upstream = self.metadata.get(upstream_name, {})
                if (
                    metastore is not None
                    and upstream.get("metastore_id") is not None
                    and upstream["metastore_id"] != metastore
                ):
                    unavailable = True
                    continue
                rows.append(
                    LineageObservation(
                        upstream=LineageIdentity(
                            qualified_name=upstream_name,
                            external_id=provider_identity(
                                "object", str(upstream["table_id"])
                            )
                            if upstream.get("table_id") is not None
                            else None,
                        ),
                        downstream=identity,
                        evidence="Unity Catalog declared view dependency; not observed runtime lineage.",
                    )
                )
                if len(rows) == 100:
                    yield LineagePage(observations=rows)
                    rows = []
        status = (
            "partial"
            if unavailable and reported
            else "unavailable"
            if unavailable
            else "success"
            if reported
            else "unavailable"
        )
        yield LineagePage(
            observations=rows, status=status, complete=status == "success"
        )


def unity_lineage_capability() -> LineageCapability:
    # Newer UC table metadata exposes registered dependencies without a separate runtime lineage API.
    return LineageCapability(
        supported=True,
        provider="unity_catalog_dependencies",
        label="Unity Catalog declared dependencies",
        granularity=["table", "view"],
        fixture_available=True,
        reason="Imports provider-reported table/view dependencies through metadata REST when available. This is not captured runtime or Column lineage, or SQL inference. Missing dependency evidence reports unavailable, including on Databricks. An explicit test file is also available.",
    )
