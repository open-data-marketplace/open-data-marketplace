"""Cross-domain metadata discovery combines the existing semantic index and shared catalogue projections."""

import asyncio
from collections.abc import Sequence
from typing import Literal, cast

import anyio
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.authorization.principal import AgentPrincipal, Principal
from app.core.database.deadlines import bounded
from app.core.database.session import SessionLocal
from app.mcp.config import settings as mcp_settings
from app.search.schemas import SearchEntityType, SearchResultItem
from app.search.service import ENTITY_TYPES, _statement
from app.semantic_index.embedding.contracts import EmbeddingService
from app.semantic_index.model import PUBLIC_ENTITY_TYPES
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.retrieval.errors import Code, RetrievalError
from app.semantic_index.retrieval.repository import MarketplaceRepository
from app.semantic_index.retrieval.schemas import (
    Id,
    Mode,
    RetrievalContext,
    RetrievalRequest,
    RetrievalResult,
)
from app.semantic_index.retrieval.service import HybridRetrievalService
from app.semantic_index.retrieval.settings import RetrievalSettings, retrieval_settings
from app.semantic_index.vector_store.contracts import SemanticVectorStore
from app.users.model import User


class SearchMarketplaceInput(BaseModel):
    # Filters narrow discovery; private glossaries still require the human caller's read rights.
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=mcp_settings.max_query_length)
    entity_types: list[SearchEntityType] | None = Field(
        default=None, min_length=1, max_length=len(ENTITY_TYPES)
    )
    # Keyword and semantic paths accept the same stored domain identities and configured filter bound.
    domain_ids: list[Id] | None = Field(
        default=None, max_length=mcp_settings.max_filter_list_length
    )
    limit: int = Field(
        default=mcp_settings.default_search_limit,
        ge=1,
        le=mcp_settings.max_search_limit,
    )
    offset: int = Field(default=0, ge=0, le=500)

    @field_validator("query")
    @classmethod
    def nonblank(cls, value: str) -> str:
        # Empty discovery requests never turn into unfiltered catalogue exports.
        if not value.strip():
            raise ValueError("Supply search wording")
        return value.strip()


class MarketplaceMatch(SearchResultItem):
    # Only descriptive catalogue fields enter results; User credentials and source connections are absent.
    score: float
    matched_sources: list[str]
    url: str


class SearchMarketplaceResponse(BaseModel):
    # Coverage and bounded pagination prevent callers from mistaking a candidate window for a complete export.
    query: str
    results: list[MarketplaceMatch]
    scope: Literal["all_domains"] = "all_domains"
    semantic_entity_types: list[SearchEntityType]
    keyword_entity_types: list[SearchEntityType]
    degraded: bool = False
    warnings: list[str] = Field(default_factory=list)
    offset: int
    limit: int
    returned: int
    has_more: bool
    candidates_considered: int
    candidate_limit_reached: bool


class DiscoveryRepository(MarketplaceRepository):
    def __init__(self, principal: Principal | int, settings: RetrievalSettings):
        # This repository serves only the explicitly granted global discovery capability, never detail tools.
        super().__init__(SessionLocal, settings)
        self.principal = principal

    def read_principal(self, db: Session, context: RetrievalContext) -> Principal:
        # Human identity is reloaded in the owning transaction; checked agents retain their own global grant.
        if isinstance(self.principal, int):
            return super().read_principal(db, context)
        return self.principal

    def restrict_glossaries(self, query: Select, actor: Principal) -> Select:
        # Explicit global agent grants stay separate from a human caller's glossary privacy.
        if isinstance(actor, AgentPrincipal):
            return query
        return super().restrict_glossaries(query, actor)


def keyword_candidates(
    data: SearchMarketplaceInput,
    actor: Principal | int,
    types: Sequence[SearchEntityType],
) -> tuple[list[SearchResultItem], bool]:
    # Reuse catalogue field projections in an independent session, outside domain-scoped detail listeners.
    candidates: list[tuple[int, SearchResultItem]] = []
    truncated = False
    with SessionLocal() as db:
        if isinstance(actor, int):
            # Current account state and catalogue visibility remain authoritative in this owned read.
            user = db.get(User, actor)
            if user is None or user.is_disabled:
                raise HTTPException(401, "Not authenticated")
            actor = user
        for kind in types:
            statement = _statement(
                kind,
                data.query,
                actor,
                domain_ids=data.domain_ids,
                include_synonyms=True,
                global_discovery=True,
            )
            if statement is None:
                continue
            projected = statement.subquery()
            query = (
                select(projected)
                .order_by(projected.c.relevance, projected.c.title, projected.c.id)
                .limit(101)
            )
            query = bounded(query, 4000)
            rows = list(db.execute(query).mappings())
            truncated |= len(rows) > 100
            candidates.extend(
                (int(row["relevance"]), SearchResultItem.model_validate(dict(row)))
                for row in rows[:100]
            )
    candidates.sort(
        key=lambda item: (
            item[0],
            item[1].title.casefold(),
            item[1].entity_type,
            item[1].id,
        )
    )
    return [item for _, item in candidates], truncated


_ROUTES = {
    "data_product": "products",
    "use_case": "use-cases",
    "business_term": "business-terms",
    "critical_data_element": "critical-data-elements",
    "domain": "domains",
    "data_asset": "assets",
    "user": "users",
    "glossary": "glossary",
}


def _result_path(item: SearchResultItem) -> str:
    # Discovery opens the exact published concept, including its containing Model.
    if item.entity_type in {"logical_entity", "logical_attribute"}:
        section = "entities" if item.entity_type == "logical_entity" else "attributes"
        return f"logical-data-models/{item.logical_model_id}/{section}/{item.id}"
    if item.entity_type == "logical_data_model":
        return f"logical-data-models/{item.id}/entities"
    if item.entity_type == "business_rule":
        return f"business-rules/{item.id}"
    return f"{_ROUTES[item.entity_type]}/{item.id}"


def combine(
    data: SearchMarketplaceInput,
    keywords: list[SearchResultItem],
    semantic: Sequence[RetrievalResult],
    types: list[SearchEntityType],
    truncated: bool,
    warnings: list[str],
) -> SearchMarketplaceResponse:
    # Fuse two bounded rank lists without comparing keyword relevance to vector similarity scores.
    records: dict[tuple[str, int], SearchResultItem] = {}
    scores: dict[tuple[str, int], float] = {}
    sources: dict[tuple[str, int], set[str]] = {}
    for rank, item in enumerate(keywords, 1):
        key = item.entity_type, item.id
        records[key] = item
        scores[key] = 1 / (60 + rank)
        sources[key] = {"keyword"}
    for rank, item in enumerate(semantic, 1):
        key = item.entity_type.value, item.entity_id
        canonical = SearchResultItem(
            entity_type=cast(SearchEntityType, item.entity_type.value),
            id=item.entity_id,
            title=item.name,
            description=item.description,
            domain_id=item.domain.id if item.domain else None,
            domain_name=item.domain.name if item.domain else None,
            status=item.status,
        )
        records[key] = (
            records[key].model_copy(
                update={
                    "title": canonical.title,
                    "description": canonical.description,
                    "domain_id": canonical.domain_id,
                    "domain_name": canonical.domain_name,
                    "status": canonical.status,
                }
            )
            if key in records
            else canonical
        )
        scores[key] = scores.get(key, 0) + 1 / (60 + rank)
        sources.setdefault(key, set()).update(
            source.value for source in item.explanation.matched_sources
        )
    ordered = sorted(
        records, key=lambda key: (-scores[key], records[key].title.casefold(), key)
    )
    window = ordered[data.offset : data.offset + data.limit]
    return SearchMarketplaceResponse(
        query=data.query,
        results=[
            MarketplaceMatch(
                **records[key].model_dump(),
                score=scores[key],
                matched_sources=sorted(sources[key]),
                url=f"{mcp_settings.marketplace_base_url.rstrip('/')}#{_result_path(records[key])}",
            )
            for key in window
        ],
        semantic_entity_types=[
            kind
            for kind in types
            if kind in {entity.value for entity in PUBLIC_ENTITY_TYPES}
        ],
        keyword_entity_types=types,
        degraded=bool(warnings),
        warnings=warnings,
        offset=data.offset,
        limit=data.limit,
        returned=len(window),
        has_more=data.offset + len(window) < len(ordered),
        candidates_considered=len(ordered),
        candidate_limit_reached=truncated or len(semantic) == 50,
    )


async def search(
    data: SearchMarketplaceInput,
    actor: Principal | int,
    embedding: EmbeddingService | None,
    store: SemanticVectorStore | None,
) -> SearchMarketplaceResponse:
    # Catalogue types are keyword-searchable; only the three existing indexed types use vectors.
    types = list(dict.fromkeys(data.entity_types or ENTITY_TYPES))
    indexed = tuple(
        Entity(kind)
        for kind in types
        if kind in {entity.value for entity in PUBLIC_ENTITY_TYPES}
    )
    semantic: Sequence[RetrievalResult] = ()
    warnings: list[str] = []
    settings = retrieval_settings()
    try:
        async with asyncio.timeout(settings.timeout_seconds):
            keywords, truncated = await anyio.to_thread.run_sync(
                lambda: keyword_candidates(data, actor, types)
            )
            if indexed:
                if embedding is None or store is None:
                    warnings.append("semantic_search_unavailable_keyword_results_only")
                else:
                    retrieval = HybridRetrievalService(
                        settings, DiscoveryRepository(actor, settings), embedding, store
                    )
                    context = RetrievalContext(
                        principal_id=actor.agent_id
                        if isinstance(actor, AgentPrincipal)
                        else actor
                        if isinstance(actor, int)
                        else actor.id,
                        include_drafts=True,
                        include_archived=True,
                    )
                    response = await retrieval.search(
                        RetrievalRequest(
                            query=data.query,
                            entity_types=indexed,
                            domain_ids=tuple(data.domain_ids)
                            if data.domain_ids
                            else None,
                            limit=min(50, settings.max_limit),
                            search_mode=Mode.HYBRID,
                            include_relationship_expansion=False,
                        ),
                        context,
                    )
                    semantic = response.results
                    warnings.extend(response.warnings)
            return combine(data, keywords, semantic, types, truncated, warnings)
    except RetrievalError as error:
        # Discovery may continue with current MySQL matches when semantic infrastructure is unavailable.
        if error.code in {
            Code.CONFIGURATION,
            Code.VECTOR,
            Code.UNAVAILABLE,
            Code.TIMEOUT,
        }:
            return combine(
                data,
                keywords,
                (),
                types,
                truncated,
                ["semantic_search_unavailable_keyword_results_only"],
            )
        raise HTTPException(503, "Marketplace hybrid search unavailable") from error
    except TimeoutError as error:
        raise HTTPException(503, "Marketplace search timed out") from error
