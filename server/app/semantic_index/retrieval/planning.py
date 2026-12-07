import hashlib
import re

from app.semantic_index.model import PUBLIC_ENTITY_TYPES

from .errors import Code, RetrievalError
from .schemas import (
    AuthorizedRetrievalFilters,
    NormalizedRetrievalQuery,
    RetrievalContext,
    RetrievalPlan,
    RetrievalRequest,
)
from .settings import RetrievalSettings

STATUSES = {
    "published",
    "draft",
    "archived",
    "active",
    "proposed",
    "retired",
    "ideation",
    "design",
    "build",
    "contained",
}


def normalize_query(query: str, maximum: int) -> NormalizedRetrievalQuery:
    """Collapse incidental spacing outside quotes without changing business wording."""
    if len(query) > maximum or any(0xD800 <= ord(char) <= 0xDFFF for char in query):
        raise RetrievalError(Code.INPUT)
    parts = re.split(
        r'("(?:[^"\\]|\\.)*")', query.replace("\r\n", "\n").replace("\r", "\n")
    )
    normalized = "".join(
        part if index % 2 else re.sub(r"\s+", " ", part)
        for index, part in enumerate(parts)
    ).strip()
    if not normalized:
        raise RetrievalError(Code.INPUT)
    return NormalizedRetrievalQuery(
        original=query,
        normalized=normalized,
        query_hash=hashlib.sha256(normalized.encode()).hexdigest(),
    )


def plan(
    request: RetrievalRequest, context: RetrievalContext, settings: RetrievalSettings
) -> RetrievalPlan:
    """Intersect trusted scope with requested filters; empty intersections stay empty."""
    if request.classifications or context.allowed_classifications:
        # Marketplace has no authoritative classification or tenancy on these entities.
        raise RetrievalError(Code.AUTHORIZATION)
    if request.statuses and not set(request.statuses) <= STATUSES:
        raise RetrievalError(Code.INPUT)
    if (
        request.limit or settings.default_limit
    ) > settings.max_limit or request.offset > settings.max_offset:
        raise RetrievalError(Code.INPUT)
    domains = set(request.domain_ids) if request.domain_ids else None
    if context.authorized_domain_ids is not None:
        domains = (
            set(context.authorized_domain_ids)
            if domains is None
            else domains & context.authorized_domain_ids
        )
    types = (
        set(
            request.entity_types
            if request.entity_types is not None
            else PUBLIC_ENTITY_TYPES
        )
        & context.allowed_entity_types
    )
    statuses = {"published", "active"}
    if context.include_drafts:
        statuses |= {"draft", "ideation", "design", "build", "proposed"}
    if context.include_archived:
        statuses |= {"archived", "contained", "retired"}
    if request.statuses:
        statuses &= set(request.statuses)
    expand = (
        request.include_relationship_expansion
        and request.relationship_depth
        and settings.enable_relationship_expansion
        and settings.relationship_depth
    )
    return RetrievalPlan(
        mode=request.search_mode or settings.default_mode,
        vector_candidate_limit=settings.vector_candidate_limit,
        keyword_candidate_limit=settings.keyword_candidate_limit,
        relationship_seed_limit=settings.relationship_seed_limit if expand else 0,
        relationship_candidate_limit=settings.relationship_candidate_limit
        if expand
        else 0,
        final_limit=request.limit or settings.default_limit,
        filters=AuthorizedRetrievalFilters(
            entity_types=tuple(sorted(types)),
            domain_ids=tuple(sorted(domains)) if domains is not None else None,
            statuses=tuple(sorted(statuses)),
            include_drafts=context.include_drafts,
            include_archived=context.include_archived,
        ),
        embedding_types=tuple(sorted(set(request.embedding_types))),
    )
