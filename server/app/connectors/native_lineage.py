"""Bounded paging for adapter-owned native dependency readers; no SQL or source credentials live here."""

from collections.abc import Callable, Generator, Iterator
from time import monotonic
from typing import Literal
from urllib.parse import quote, unquote, urlsplit

from app.connectors.errors import (
    ConnectorCancelledError,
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

DependencyReader = Callable[
    [tuple[LineageIdentity, ...], Callable[[], bool], float],
    Iterator[LineageObservation],
]


class DependencyCoverageError(Exception):
    def __init__(
        self,
        status: Literal[
            "partial", "unsupported", "unavailable", "permission_denied", "cancelled"
        ],
        diagnostic: str,
    ):
        # Only adapter-owned fixed codes belong in diagnostics, never database errors, definitions or names.
        self.status: Literal[
            "partial", "unsupported", "unavailable", "permission_denied", "cancelled"
        ] = status
        self.diagnostic = diagnostic
        super().__init__(diagnostic)


def identity_parts(
    identity: LineageIdentity, scheme: str, source: str, depth: int
) -> tuple[str, ...]:
    # A canonical fully qualified identity, not a dotted name, determines every metadata query boundary.
    value = urlsplit(identity.qualified_name)
    parts = tuple(unquote(part) for part in value.path.removeprefix("/").split("/"))
    canonical = (
        scheme + "://" + "/".join(quote(part, safe="") for part in (source, *parts))
    )
    if (
        value.scheme != scheme
        or value.netloc != source
        or len(parts) != depth
        or canonical != identity.qualified_name
    ):
        raise DependencyCoverageError("unavailable", "invalid_dependency_identity")
    return parts


def checkpoint(cancelled: Callable[[], bool], deadline: float) -> None:
    # Cancellation and time budgets apply between source requests and every returned observation.
    if cancelled():
        raise DependencyCoverageError("cancelled", "dependency_collection_cancelled")
    if monotonic() >= deadline:
        raise DependencyCoverageError("partial", "dependency_collection_timeout")


class NativeDependencyProvider(LineageProvider):
    def __init__(self, capability: LineageCapability, reader: DependencyReader):
        # Adapters own reads and normalization; this helper only bounds and deduplicates normalized observations.
        self._capability = capability
        self.reader = reader

    @property
    def capability(self) -> LineageCapability:
        # Capability discovery is explicit and does not query business data.
        return self._capability

    @property
    def query_asset_types(self) -> tuple[str, ...]:
        # View definitions are the declared consumers; base datasets are resolved independently as upstream endpoints.
        return ("view",)

    def fetch(
        self, identities, *, is_cancelled, timeout_seconds
    ) -> Generator[LineagePage, None, None]:
        # Keep a final full page buffered so exact page boundaries still get a complete terminal marker.
        rows: list[LineageObservation] = []
        seen: set[str] = set()
        deadline = monotonic() + min(120, max(1, timeout_seconds))
        try:
            checkpoint(is_cancelled, deadline)
            for observation in self.reader(identities, is_cancelled, deadline):
                checkpoint(is_cancelled, deadline)
                key = observation.key()
                if key in seen:
                    continue
                if len(seen) >= 10000:
                    raise DependencyCoverageError(
                        "partial", "dependency_observation_limit"
                    )
                if len(rows) == 100:
                    yield LineagePage(observations=rows)
                    rows = []
                seen.add(key)
                rows.append(observation)
            checkpoint(is_cancelled, deadline)
            yield LineagePage(observations=rows, complete=True)
        except DependencyCoverageError as error:
            yield LineagePage(
                observations=rows, status=error.status, diagnostic=error.diagnostic
            )
        except (ConnectorCancelledError, ConnectorPermissionError) as error:
            yield LineagePage(
                observations=rows,
                status="cancelled"
                if isinstance(error, ConnectorCancelledError)
                else "permission_denied",
                diagnostic="dependency_access_unavailable",
            )
        except ConnectorError:
            yield LineagePage(
                observations=rows,
                status="unavailable",
                diagnostic="dependency_metadata_unavailable",
            )
