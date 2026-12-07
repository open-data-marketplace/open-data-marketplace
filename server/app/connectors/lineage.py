"""Provider-neutral direct lineage observations; collection never creates Assets."""

import re
from abc import ABC, abstractmethod
from collections.abc import Callable, Generator
from hashlib import sha256
from time import monotonic
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class LineageIdentity(BaseModel):
    # A complete connector identity is required; a bare table name cannot resolve an endpoint.
    model_config = ConfigDict(extra="forbid", frozen=True)
    qualified_name: str = Field(min_length=1, max_length=700)
    external_id: str | None = Field(default=None, max_length=255)

    @field_validator("qualified_name")
    @classmethod
    def qualified(cls, value: str) -> str:
        # URI structure keeps source boundaries explicit without reflecting names in diagnostics.
        scheme, separator, remainder = value.partition("://")
        parsed = urlsplit("https://" + remainder)
        if (
            separator != "://"
            or not re.fullmatch(r"[a-z][a-z0-9_+.-]*", scheme)
            or not parsed.netloc
            or not parsed.path.strip("/")
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            raise ValueError("A fully qualified connector URI is required")
        return value


class LineageObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    upstream: LineageIdentity
    downstream: LineageIdentity
    observation_id: str | None = Field(default=None, min_length=1, max_length=200)
    evidence: str | None = Field(default=None, max_length=500)

    def key(self) -> str:
        # Stable provider observations may independently support one canonical directional edge.
        value = [
            self.observation_id,
            self.upstream.model_dump_json(),
            self.downstream.model_dump_json(),
        ]
        return sha256(str(value).encode()).hexdigest()


class LineageFile(BaseModel):
    # This is an explicit development upload, never a claim of native provider capture.
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    provider_id: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    complete: bool = True
    observations: list[LineageObservation] = Field(max_length=2000)


class LineageCapability(BaseModel):
    supported: bool = False
    provider: str = "unsupported"
    label: str = "Unavailable"
    granularity: list[Literal["table", "view", "collection"]] = Field(
        default_factory=list
    )
    reason: str = "This connector does not expose direct lineage collection."
    fixture_available: bool = False


class LineagePage(BaseModel):
    # Providers report whether their bounded query completed, including successful empty results.
    observations: list[LineageObservation] = Field(default_factory=list, max_length=100)
    status: Literal[
        "success",
        "partial",
        "unsupported",
        "unavailable",
        "permission_denied",
        "cancelled",
    ] = "success"
    complete: bool = False
    next_cursor: str | None = None
    diagnostic: str | None = Field(default=None, max_length=100)


class LineageProvider(ABC):
    @property
    def query_asset_types(self) -> tuple[str, ...]:
        # Providers may query consumers only while still resolving both endpoint kinds through shared eligibility.
        return tuple(self.capability.granularity)

    @property
    def legacy_endpoint_evidence_upgrade(self) -> bool:
        # Evidence keys normally remain distinct; an adapter may explicitly upgrade its older endpoint-only format.
        return False

    @property
    @abstractmethod
    def capability(self) -> LineageCapability:
        """Describe provider support without assuming metadata APIs imply lineage APIs."""

    @abstractmethod
    def fetch(
        self,
        identities: tuple[LineageIdentity, ...],
        *,
        is_cancelled: Callable[[], bool],
        timeout_seconds: int,
    ) -> Generator[LineagePage, None, None]:
        """Fetch direct observations only; adapters own pagination, retries and provider semantics."""


class UnsupportedLineageProvider(LineageProvider):
    def __init__(self, capability: LineageCapability | None = None) -> None:
        # Unsupported is distinct from a successful query that happens to return no lineage.
        self._capability = capability or LineageCapability()

    @property
    def capability(self) -> LineageCapability:
        # Connector support is explicit and safe to expose in configuration screens.
        return self._capability

    def fetch(self, identities, *, is_cancelled, timeout_seconds):
        # No guessed HTTP endpoint is invoked when the configured REST interface lacks lineage.
        yield LineagePage(
            status="unsupported", complete=False, diagnostic="unsupported"
        )


class FileLineageProvider(LineageProvider):
    def __init__(self, document: LineageFile) -> None:
        # Snapshotting this validated document avoids filesystem paths and mutable-file races.
        self.document = document.model_copy(deep=True)

    @property
    def capability(self) -> LineageCapability:
        # The label remains visible in graph provenance and scan results.
        return LineageCapability(
            supported=True,
            provider="fixture_file:" + self.document.provider_id,
            label="Imported test lineage",
            granularity=["table", "view"],
            reason="Explicit uploaded development lineage; not native Unity Catalog lineage.",
            fixture_available=True,
        )

    def fetch(self, identities, *, is_cancelled, timeout_seconds):
        # Local uploads have no network retries; bounded pages, deadline and cancellation still apply.
        selected = {item.qualified_name for item in identities}
        deadline = monotonic() + timeout_seconds
        rows = []
        for observation in self.document.observations:
            if is_cancelled() or monotonic() >= deadline:
                yield LineagePage(
                    status="cancelled" if is_cancelled() else "unavailable",
                    diagnostic="collection_interrupted",
                )
                return
            if (
                observation.upstream.qualified_name not in selected
                and observation.downstream.qualified_name not in selected
            ):
                continue
            rows.append(observation)
            if len(rows) == 100:
                yield LineagePage(
                    observations=rows,
                    next_cursor=str(self.document.observations.index(observation) + 1),
                )
                rows = []
        yield LineagePage(
            observations=rows,
            complete=self.document.complete,
            status="success" if self.document.complete else "partial",
        )
