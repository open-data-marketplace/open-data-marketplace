from collections.abc import Iterable

from app.semantic_index.model import SemanticEmbeddingType as Kind

from .repository import Identity, Link
from .schemas import (
    Candidate,
    Explanation,
    LoadedEntity,
    RetrievalResult,
    ScoreBreakdown,
    Source,
)
from .settings import RetrievalSettings


def merge(candidates: Iterable[Candidate]) -> dict[Identity, Candidate]:
    """One identity per entity type/ID; at most one vote per primary source."""
    merged: dict[Identity, Candidate] = {}
    for candidate in candidates:
        old = merged.get(
            candidate.identity,
            Candidate(entity_type=candidate.entity_type, entity_id=candidate.entity_id),
        )
        vectors = {}
        for item in sorted(
            (*old.vector_matches, *candidate.vector_matches),
            key=lambda item: (item.rank, item.point_id),
        ):
            vectors.setdefault(item.embedding_type, item)
        keywords = sorted(
            (*old.keyword_matches, *candidate.keyword_matches),
            key=lambda item: item.rank,
        )
        links = {
            (
                item.source_entity_type,
                item.source_entity_id,
                item.relationship_type,
                item.direction,
            ): item
            for item in (*old.relationship_matches, *candidate.relationship_matches)
        }
        merged[candidate.identity] = candidate.model_copy(
            update={
                "vector_matches": tuple(vectors[key] for key in sorted(vectors)),
                "keyword_matches": tuple(keywords[:1]),
                "relationship_matches": tuple(links[key] for key in sorted(links))[:10],
            }
        )
    return merged


def add_links(
    candidates: dict[Identity, Candidate], links: Iterable[Link]
) -> dict[Identity, Candidate]:
    related = [
        Candidate(
            entity_type=link.target[0],
            entity_id=link.target[1],
            relationship_matches=(link.evidence,),
        )
        for link in links
    ]
    return merge([*candidates.values(), *related])


def authorized_candidates(
    candidates: dict[Identity, Candidate], entities: dict[Identity, LoadedEntity]
) -> dict[Identity, Candidate]:
    """Discard hidden identities before ranking so their ranks cannot boost visible hits."""
    allowed = {
        identity: value
        for identity, value in candidates.items()
        if identity in entities
    }
    vector_ranks = {}
    for kind in Kind:
        ordered = sorted(
            (item.rank, identity)
            for identity, value in allowed.items()
            for item in value.vector_matches
            if item.embedding_type == kind
        )
        vector_ranks[kind] = {
            identity: rank for rank, (_, identity) in enumerate(ordered, 1)
        }
    keyword_order = sorted(
        (value.keyword_matches[0].rank, identity)
        for identity, value in allowed.items()
        if value.keyword_matches
    )
    keyword_ranks = {
        identity: rank for rank, (_, identity) in enumerate(keyword_order, 1)
    }
    return {
        identity: value.model_copy(
            update={
                "vector_matches": tuple(
                    item.model_copy(
                        update={"rank": vector_ranks[item.embedding_type][identity]}
                    )
                    for item in value.vector_matches
                ),
                "keyword_matches": tuple(
                    item.model_copy(update={"rank": keyword_ranks[identity]})
                    for item in value.keyword_matches
                ),
            }
        )
        for identity, value in allowed.items()
    }


def rank(
    candidates: dict[Identity, Candidate],
    entities: dict[Identity, LoadedEntity],
    query: str,
    requested_domains: tuple[int, ...] | None,
    settings: RetrievalSettings,
    *,
    diagnostics: bool,
) -> tuple[RetrievalResult, ...]:
    """Weighted RRF plus current exact/metadata boosts; scores are not probabilities."""
    ordered: list[tuple[tuple, RetrievalResult]] = []
    for identity, entity in entities.items():
        candidate = candidates.get(identity)
        if candidate is None:
            continue
        vectors = {item.embedding_type: item for item in candidate.vector_matches}
        core = (
            settings.core_weight / (settings.rrf_k + vectors[Kind.CORE].rank)
            if Kind.CORE in vectors
            else 0
        )
        context = (
            settings.context_weight / (settings.rrf_k + vectors[Kind.CONTEXT].rank)
            if Kind.CONTEXT in vectors
            else 0
        )
        keyword = (
            settings.keyword_weight
            / (settings.rrf_k + candidate.keyword_matches[0].rank)
            if candidate.keyword_matches
            else 0
        )
        name_match = (
            bool(query) and " ".join(entity.name.split()).casefold() == query.casefold()
        )
        synonym_match = bool(query) and any(
            " ".join(value.split()).casefold() == query.casefold()
            for value in entity.synonyms
        )
        exact = (
            settings.exact_name_boost
            if name_match
            else settings.exact_synonym_boost
            if synonym_match
            else 0
        )
        domain_match = bool(
            requested_domains
            and entity.domain
            and entity.domain.id in requested_domains
        )
        metadata = settings.domain_match_boost if domain_match else 0
        # Only surviving authorized seeds may be named in relationship evidence.
        links = tuple(
            item
            for item in candidate.relationship_matches
            if (item.source_entity_type, item.source_entity_id) in entities
        )
        relationship = max(
            (
                settings.relationship_weight
                * item.weight
                / (settings.rrf_k + item.seed_rank)
                for item in links
            ),
            default=0,
        )
        total = core + context + keyword + exact + metadata + relationship
        primary = bool(candidate.vector_matches or candidate.keyword_matches)
        if not primary and not links:
            continue
        sources: list[Source] = []
        reasons: list[str] = []
        if Kind.CORE in vectors:
            sources.append(Source.CORE)
            reasons.append("Matched the entity's own description semantically.")
        if Kind.CONTEXT in vectors:
            sources.append(Source.CONTEXT)
            reasons.append("Matched its business context semantically.")
        if candidate.keyword_matches:
            sources.append(Source.KEYWORD)
            reasons.append("Matched approved Marketplace text.")
        if name_match or synonym_match:
            reasons.append(
                "Matched the exact name."
                if name_match
                else "Matched an exact synonym or abbreviation."
            )
        if domain_match:
            reasons.append("Matches the requested domain.")
        if links:
            sources.append(Source.RELATIONSHIP)
            reasons.append("Linked through an approved curated relationship.")
        breakdown = ScoreBreakdown(
            vector_core_contribution=core,
            vector_context_contribution=context,
            keyword_contribution=keyword,
            exact_match_contribution=exact,
            metadata_contribution=metadata,
            relationship_contribution=relationship,
            final_score=total,
            scoring_policy_version=settings.policy_version,
        )
        result = RetrievalResult(
            **entity.model_dump(exclude={"synonyms"}),
            score=total,
            score_breakdown=breakdown if diagnostics else None,
            explanation=Explanation(
                matched_sources=tuple(sources),
                matched_embedding_types=tuple(sorted(vectors)),
                exact_match_fields=("name",)
                if name_match
                else ("synonym",)
                if synonym_match
                else (),
                matched_relationships=links,
                summary_reasons=tuple(reasons[:6]),
            ),
            matched_embedding_types=tuple(sorted(vectors)),
            relationship_only=not primary,
        )
        ranks = [item.rank for item in candidate.vector_matches] + [
            item.rank for item in candidate.keyword_matches
        ]
        key = (
            -total,
            -int(name_match) * 2 - int(synonym_match),
            -len(sources),
            min(ranks, default=10**9),
            entity.name.casefold(),
            *identity,
        )
        ordered.append((key, result))
    return tuple(result for _, result in sorted(ordered, key=lambda pair: pair[0]))
