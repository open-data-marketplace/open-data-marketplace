"""Find earlier Data Issues that resemble a reported or newly described concern.

Meaning comes from the shared semantic index; visibility, lifecycle facts and the
Resolution shown to the caller always come from the authorized database rows.
"""

import logging
from dataclasses import dataclass
from datetime import datetime
from time import perf_counter
from typing import Literal, Protocol

import anyio.from_thread
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.data_issues import service as issues
from app.data_issues.model import DataIssue
from app.data_issues.schemas import Category, IssueStatus, SubjectType
from app.domains.model import Domain
from app.semantic_index.indexing.settings import worker_settings
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.representations.data_issue import (
    SUBJECT_LABELS,
    IssueSemanticSource,
    build_core_text,
    issue_type_label,
    load_source,
)
from app.semantic_index.representations.text import normalize, plain
from app.semantic_index.retrieval.errors import RetrievalError
from app.semantic_index.retrieval.schemas import (
    AuthorizedRetrievalFilters,
    Mode,
    RetrievalPlan,
)
from app.users.model import User

logger = logging.getLogger(__name__)

# Visibility is per participant and cannot be pre-filtered in the vector store, so
# a generous pool is fetched and then authorized against the database.
CANDIDATE_POOL = 100
DESCRIPTION_PREVIEW = 400
RESOLUTION_PREVIEW = 1000
# Score bands are a calibrated reading aid, not a duplicate decision.
VERY_SIMILAR = 0.80
SIMILAR = 0.65
# Context agreement may only reorder close matches, never rescue a weak one.
BOOST_SAME_PRIMARY_SUBJECT = 0.05
BOOST_SAME_DOMAIN = 0.02
BOOST_SAME_CATEGORY = 0.02
BOOST_SAME_QUALITY_DIMENSION = 0.02
BOOST_REUSABLE_RESOLUTION = 0.03
MAX_BOOST = 0.10
ALL_STATUSES: tuple[IssueStatus, ...] = (
    "NEW",
    "TRIAGE",
    "PLANNED",
    "IN_PROGRESS",
    "VERIFICATION",
    "CLOSED",
)

SimilarityLabel = Literal["Very similar", "Similar", "Possibly related"]


class CandidateSearch(Protocol):
    """The vector search the tool needs; the shared retriever satisfies it."""

    async def retrieve(self, query: str, plan: RetrievalPlan) -> tuple: ...


class SimilarIssueInput(BaseModel):
    """Either an existing Data Issue or a free-text description anchors the search."""

    model_config = ConfigDict(extra="forbid")

    issue_id: int | None = Field(
        default=None,
        gt=0,
        description="Existing Data Issue to find look-alikes for. It is never returned as its own match.",
    )
    description: str | None = Field(
        default=None,
        max_length=2000,
        description="Free-text problem description. With issue_id it is treated as supplementary context.",
    )
    title: str | None = Field(default=None, max_length=255)
    observed_outcome: str | None = Field(default=None, max_length=2000)
    expected_outcome: str | None = Field(default=None, max_length=2000)
    business_impact: str | None = Field(default=None, max_length=2000)
    category: Category | None = None
    quality_dimension: str | None = Field(default=None, max_length=64)
    data_domain_id: int | None = Field(default=None, gt=0)
    subject_type: SubjectType | None = None
    subject_id: int | None = Field(default=None, gt=0)
    statuses: list[IssueStatus] | None = Field(default=None, min_length=1)
    include_closed: bool = Field(
        default=True,
        description="Closed issues carry reusable Resolutions; ignored when statuses is supplied.",
    )
    limit: int = Field(default=5, ge=1, le=20)
    minimum_score: float = Field(default=0.4, ge=0, le=1)

    @field_validator(
        "description",
        "title",
        "observed_outcome",
        "expected_outcome",
        "business_impact",
        "quality_dimension",
    )
    @classmethod
    def trim(cls, value: str | None) -> str | None:
        # Whitespace-only text carries no meaning and is treated as absent.
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def require_anchor(self) -> "SimilarIssueInput":
        if self.issue_id is None and self.description is None:
            raise ValueError("issue_id or description is required")
        if (self.subject_id is None) != (self.subject_type is None):
            raise ValueError("subject_type and subject_id must be supplied together")
        return self


class MatchReason(BaseModel):
    """A deterministic, human-readable explanation of why an issue was returned."""

    code: str
    text: str


class IssueDomain(BaseModel):
    id: int
    name: str


class IssueSubjectSummary(BaseModel):
    entity_type: str
    entity_id: int
    name: str


class SimilarIssue(BaseModel):
    id: int
    reference: str
    title: str
    description: str
    status: str
    category: str | None
    quality_dimension: str | None
    severity: str
    priority: str
    data_domain: IssueDomain
    primary_subject: IssueSubjectSummary | None
    similarity_score: float = Field(
        description="Semantic cosine similarity from 0 to 1, excluding ranking boosts."
    )
    similarity_label: SimilarityLabel
    match_reasons: list[MatchReason]
    resolution_summary: str | None = Field(
        default=None, description="Closed issues only: how the concern was resolved."
    )
    closure_outcome: str | None = None
    resolved_at: datetime | None = Field(
        default=None, description="Set when the issue was closed as remediated."
    )
    created_at: datetime
    updated_at: datetime


class SimilarIssuePage(BaseModel):
    mode: Literal["existing_issue", "description"]
    query_summary: str
    returned_count: int
    items: list[SimilarIssue]
    summary: str
    truncated: bool = Field(
        default=False,
        description="The candidate limit was reached; additional authorized matches may exist.",
    )
    warnings: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class _Scored:
    issue: DataIssue
    semantic: float
    boosts: list[MatchReason]
    boost_total: float

    @property
    def ranking_score(self) -> float:
        return self.semantic + self.boost_total


def label_for(score: float) -> SimilarityLabel:
    """Cautious wording: similar issues are leads for review, not confirmed duplicates."""
    if score >= VERY_SIMILAR:
        return "Very similar"
    if score >= SIMILAR:
        return "Similar"
    return "Possibly related"


def _preview(text: str | None, limit: int) -> str:
    # Long narratives are shortened so the answer stays scannable.
    clean = plain(text or "")
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


def _primary_subject(issue: DataIssue) -> tuple[str, int] | None:
    for row in issue.subjects:
        if row.role == "PRIMARY":
            return issues._subject_pair(row)
    return None


def _statuses(data: SimilarIssueInput) -> tuple[IssueStatus, ...]:
    # An explicit status list is authoritative; otherwise Closed can be left out.
    if data.statuses is not None:
        return tuple(dict.fromkeys(data.statuses))
    return ALL_STATUSES if data.include_closed else ALL_STATUSES[:-1]


def _query_source(
    db: Session, base: DataIssue | None, data: SimilarIssueInput
) -> IssueSemanticSource:
    """Describe the concern in the same shape as indexed issues so scores are comparable."""
    if base is not None:
        source, _ = load_source(db, base)
        extra = [
            text
            for text in (
                data.title,
                data.description,
                data.observed_outcome,
                data.expected_outcome,
                data.business_impact,
            )
            if text
        ]
        if not extra:
            return source
        # The reported issue stays the base; extra text only adds supplementary context.
        return IssueSemanticSource(
            **{
                **source.__dict__,
                "description": "\n".join([source.description, *extra]),
            }
        )
    return IssueSemanticSource(
        title=data.title or "",
        description=data.description or "",
        observed_outcome=data.observed_outcome,
        expected_outcome=data.expected_outcome,
        business_impact=data.business_impact,
        category=data.category,
        quality_dimension=data.quality_dimension,
        non_quality_issue_type=None,
        domain_name=None,
        subjects=(),
        remediation_approach=None,
        resolution_summary=None,
        verification_notes=None,
    )


def _matches_filters(issue: DataIssue, data: SimilarIssueInput) -> bool:
    # Explicit filters narrow the authorized candidates; they never widen visibility.
    if data.category and issue.category != data.category:
        return False
    if data.quality_dimension and (
        (issue.quality_dimension or "").lower() != data.quality_dimension.lower()
    ):
        return False
    if data.data_domain_id and issue.data_domain_id != data.data_domain_id:
        return False
    if data.subject_type and data.subject_id:
        return any(
            issues._subject_pair(row) == (data.subject_type, data.subject_id)
            for row in issue.subjects
        )
    return True


def _score(
    issue: DataIssue, semantic: float, base: DataIssue | None, names: dict
) -> _Scored:
    """Add small, explainable boosts so close matches in the same context rank first."""
    reasons: list[MatchReason] = []
    total = 0.0
    if base is not None:
        subject, base_subject = _primary_subject(issue), _primary_subject(base)
        if subject is not None and subject == base_subject:
            total += BOOST_SAME_PRIMARY_SUBJECT
            label = SUBJECT_LABELS.get(subject[0], "entity")
            reasons.append(
                MatchReason(
                    code="same_primary_subject",
                    text=f"Affects the same {label}: {names.get(subject, '')}".rstrip(
                        ": "
                    ),
                )
            )
        if issue.data_domain_id == base.data_domain_id:
            total += BOOST_SAME_DOMAIN
            reasons.append(
                MatchReason(code="same_domain", text="Belongs to the same Data Domain")
            )
        if issue.category and issue.category == base.category:
            total += BOOST_SAME_CATEGORY
            reasons.append(
                MatchReason(
                    code="same_category",
                    text=f"Same issue type: {issue_type_label(issue.category, None, None)}",
                )
            )
        if issue.quality_dimension and (
            issue.quality_dimension == base.quality_dimension
        ):
            total += BOOST_SAME_QUALITY_DIMENSION
            reasons.append(
                MatchReason(
                    code="same_quality_dimension",
                    text=f"Same quality dimension: {issue.quality_dimension}",
                )
            )
    if issue.status == "CLOSED" and plain(issue.resolution_summary or ""):
        total += BOOST_REUSABLE_RESOLUTION
        reasons.append(
            MatchReason(
                code="reusable_resolution",
                text="Closed with a recorded Resolution that may be reusable",
            )
        )
    return _Scored(issue, semantic, reasons, min(total, MAX_BOOST))


def _subject_names(db: Session, pairs: set[tuple[str, int]]) -> dict:
    """Resolve readable names for each distinct subject with one lookup per type."""
    names: dict[tuple[str, int], str] = {}
    by_type: dict[str, list[int]] = {}
    for kind, identity in pairs:
        if kind in SUBJECT_LABELS:
            by_type.setdefault(kind, []).append(identity)
    for kind, identifiers in by_type.items():
        model = issues.TARGET_MODELS[kind]
        for identity, name in db.execute(
            select(model.id, model.name).where(model.id.in_(identifiers))
        ):
            names[(kind, identity)] = name
    return names


def _result(scored: _Scored, domains: dict[int, str], names: dict) -> SimilarIssue:
    issue = scored.issue
    primary = _primary_subject(issue)
    closed = issue.status == "CLOSED"
    reasons = [
        MatchReason(
            code="semantic_similarity",
            text=f"Semantic similarity {scored.semantic:.2f} ({label_for(scored.semantic)})",
        ),
        *scored.boosts,
    ]
    return SimilarIssue(
        id=issue.id,
        reference=issue.reference,
        title=issue.title,
        description=_preview(issue.description, DESCRIPTION_PREVIEW),
        status=issue.status,
        category=issue.category,
        quality_dimension=issue.quality_dimension,
        severity=issue.severity,
        priority=issue.priority,
        data_domain=IssueDomain(
            id=issue.data_domain_id, name=domains.get(issue.data_domain_id, "")
        ),
        primary_subject=IssueSubjectSummary(
            entity_type=primary[0], entity_id=primary[1], name=names.get(primary, "")
        )
        if primary
        else None,
        similarity_score=round(scored.semantic, 4),
        similarity_label=label_for(scored.semantic),
        match_reasons=reasons,
        resolution_summary=(
            _preview(issue.resolution_summary, RESOLUTION_PREVIEW) or None
            if closed
            else None
        ),
        closure_outcome=issue.closure_outcome if closed else None,
        resolved_at=issue.closed_at
        if closed and issue.closure_outcome == "REMEDIATED"
        else None,
        created_at=issue.created_at,
        updated_at=issue.updated_at,
    )


def _summarize(data: SimilarIssueInput, base: DataIssue | None) -> str:
    # Echo what was searched without repeating narrative text from the request.
    if base is not None:
        extra = " plus supplementary text" if data.description else ""
        return f"Issues similar to {base.reference}{extra}"
    return "Issues similar to the supplied description"


def find_similar_issues(
    db: Session,
    actor: User,
    data: SimilarIssueInput,
    retriever: CandidateSearch,
) -> SimilarIssuePage:
    """Rank authorized look-alike issues, most similar first, with reusable Resolutions."""
    started = perf_counter()
    if actor.is_disabled:
        raise HTTPException(403, "An enabled Marketplace user is required")
    # The source issue must itself be readable; hidden and missing issues look identical.
    base = (
        issues.checked_issue(db, actor, data.issue_id)
        if data.issue_id is not None
        else None
    )
    source = _query_source(db, base, data)
    query = normalize(
        build_core_text(source), worker_settings().representation_max_characters
    )
    if not query:
        raise HTTPException(422, "Nothing to compare")
    statuses = _statuses(data)
    plan = RetrievalPlan(
        mode=Mode.VECTOR,
        vector_candidate_limit=CANDIDATE_POOL,
        keyword_candidate_limit=1,
        relationship_seed_limit=1,
        relationship_candidate_limit=1,
        final_limit=data.limit,
        filters=AuthorizedRetrievalFilters(
            entity_types=(Entity.DATA_ISSUE,),
            domain_ids=(data.data_domain_id,) if data.data_domain_id else None,
            statuses=statuses if len(statuses) < len(ALL_STATUSES) else None,
        ),
        embedding_types=(Kind.CORE,),
    )
    # Embedding and vector search failures surface as a retryable outage, never as an empty answer.
    try:
        # The MCP runtime is thread-based; rejoin the loop that owns the shared semantic services.
        candidates, _ = anyio.from_thread.run(retriever.retrieve, query, plan)
    except RetrievalError as error:
        raise HTTPException(503, "Similarity search is unavailable") from error
    scores: dict[int, float] = {}
    for candidate in candidates:
        for match in candidate.vector_matches:
            scores[candidate.entity_id] = max(
                scores.get(candidate.entity_id, 0.0), match.score
            )
    if base is not None:
        scores.pop(base.id, None)
    return _finish(
        db,
        actor,
        data,
        base,
        scores,
        started,
        truncated=len(candidates) >= CANDIDATE_POOL,
    )


def _finish(
    db: Session,
    actor: User,
    data: SimilarIssueInput,
    base: DataIssue | None,
    scores: dict[int, float],
    started: float,
    *,
    truncated: bool,
) -> SimilarIssuePage:
    # Hydrate from MySQL so only currently visible, current issue facts are returned.
    rows = (
        list(
            db.scalars(
                select(DataIssue)
                .where(DataIssue.id.in_(scores), issues.visible_issues(actor))
                .options(selectinload(DataIssue.subjects))
            )
        )
        if scores
        else []
    )
    allowed = set(_statuses(data))
    eligible = [
        row
        for row in rows
        if row.status in allowed
        and _matches_filters(row, data)
        and scores[row.id] >= data.minimum_score
    ]
    pairs = {pair for row in eligible if (pair := _primary_subject(row))}
    if base is not None and (pair := _primary_subject(base)):
        pairs.add(pair)
    names = _subject_names(db, pairs)
    scored = [_score(row, scores[row.id], base, names) for row in eligible]
    # Highest adjusted score first; the issue id keeps equal scores in a stable order.
    scored.sort(key=lambda item: (-item.ranking_score, item.issue.id))
    top = scored[: data.limit]
    domain_ids = {item.issue.data_domain_id for item in top}
    domains = {
        identity: name
        for identity, name in db.execute(
            select(Domain.id, Domain.name).where(Domain.id.in_(domain_ids))
        )
    }
    items = [_result(item, domains, names) for item in top]
    logger.info(
        "Data Issue similarity tool=data_issue_find_similar mode=%s returned=%s duration_ms=%s",
        "existing_issue" if base is not None else "description",
        len(items),
        int((perf_counter() - started) * 1000),
    )
    return SimilarIssuePage(
        mode="existing_issue" if base is not None else "description",
        query_summary=_summarize(data, base),
        returned_count=len(items),
        items=items,
        summary=(
            f"Found {len(items)} similar Data Issue(s); review before treating any as a duplicate."
            if items
            else "No sufficiently similar Data Issues were found in this bounded search; additional matches may exist."
            if truncated
            else "No sufficiently similar Data Issues were found."
        ),
        truncated=truncated,
        warnings=(
            [
                "The similarity search reached its candidate limit; additional matches may exist. "
                "Narrow the Data Domain or lifecycle status and try again."
            ]
            if truncated
            else []
        ),
    )
