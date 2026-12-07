from collections.abc import Callable, Sequence
from typing import Protocol

from .errors import Code
from .repository import Identity, Link
from .schemas import (
    AuthorizedRetrievalFilters,
    Candidate,
    LoadedEntity,
    RelatedEntitiesRequest,
    RelatedEntitiesResponse,
    RetrievalContext,
    RetrievalRequest,
    RetrievalResponse,
    RetrievalServiceInfo,
)


class RetrievalRepository(Protocol):
    def finalize(
        self,
        identities: Sequence[Identity],
        seeds: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        limit: int,
        types: tuple[str, ...] | None = None,
    ) -> tuple[dict[Identity, LoadedEntity], tuple[Link, ...]]: ...
    def keyword(
        self,
        text: str,
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        limit: int,
    ) -> tuple[Candidate, ...]: ...
    def load(
        self,
        identities: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
    ) -> dict[Identity, LoadedEntity]: ...
    def relationships(
        self,
        seeds: Sequence[Identity],
        filters: AuthorizedRetrievalFilters,
        context: RetrievalContext,
        limit: int,
        types: tuple[str, ...] | None = None,
    ) -> tuple[Link, ...]: ...
    def ready(self) -> bool: ...
    async def call[T](self, function: Callable[[], T], code: Code) -> T: ...


class RetrievalService(Protocol):
    async def search(
        self, request: RetrievalRequest, context: RetrievalContext
    ) -> RetrievalResponse: ...
    async def find_related(
        self, request: RelatedEntitiesRequest, context: RetrievalContext
    ) -> RelatedEntitiesResponse: ...
    async def get_info(self) -> RetrievalServiceInfo: ...
    async def is_ready(self) -> bool: ...
