"""Similar Data Issue search: input rules, semantic documents, ranking and authorization."""

import asyncio
from dataclasses import replace
from functools import partial

import anyio
import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app.data_issues import indexing as issue_indexing
from app.data_issues.model import DataIssue, DataIssueSubject
from app.data_issues.similarity import (
    CANDIDATE_POOL,
    SimilarIssueInput,
    find_similar_issues,
    label_for,
)
from app.semantic_index.indexing.settings import worker_settings
from app.semantic_index.model import PUBLIC_ENTITY_TYPES, SemanticIndexJob
from app.semantic_index.model import SemanticEmbeddingType as Kind
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.model import SemanticIndexJobReason as Reason
from app.semantic_index.representations.builder import MarketplaceRepresentationBuilder
from app.semantic_index.representations.data_issue import (
    IssueSemanticSource,
    IssueSubjectLabel,
    build_context_text,
    build_core_text,
)
from app.semantic_index.retrieval.errors import Code, RetrievalError
from app.semantic_index.retrieval.schemas import Candidate, VectorEvidence
from tests.data_issues.test_data_issue_api_mysql import World
from tests.data_issues.test_data_issue_api_mysql import world as world


def source(**changes: str | None) -> IssueSemanticSource:
    base = IssueSemanticSource(
        title="Duplicate customer identifiers",
        description="  Customer ids  appear twice. ",
        observed_outcome="Two rows share one id",
        expected_outcome="Every id is unique",
        business_impact=None,
        category="QUALITY",
        quality_dimension="UNIQUENESS",
        non_quality_issue_type=None,
        domain_name="Customer",
        subjects=(IssueSubjectLabel("PRIMARY", "asset", "Customer table"),),
        remediation_approach=None,
        resolution_summary=None,
        verification_notes=None,
    )
    return replace(base, **changes)


def test_input_requires_an_anchor_and_trims_text() -> None:
    # A search needs either an existing issue or meaningful text.
    with pytest.raises(ValidationError):
        SimilarIssueInput()
    with pytest.raises(ValidationError):
        SimilarIssueInput(description="   ")
    assert SimilarIssueInput(description="  late files ").description == "late files"
    assert SimilarIssueInput(issue_id=4, description="  ").description is None


def test_input_bounds_and_subject_pairing() -> None:
    # Limits are bounded and a subject id is never accepted without its type.
    with pytest.raises(ValidationError):
        SimilarIssueInput(description="x", limit=21)
    with pytest.raises(ValidationError):
        SimilarIssueInput(description="x", subject_id=3)
    with pytest.raises(ValidationError):
        SimilarIssueInput(description="x", unknown=True)  # type: ignore[call-arg]


def test_labels_are_cautious_bands() -> None:
    assert label_for(0.9) == "Very similar"
    assert label_for(0.7) == "Similar"
    assert label_for(0.5) == "Possibly related"


def test_core_text_has_stable_headings_and_omits_empty_sections() -> None:
    # Identical meaning must produce an identical document, without identities or empty headings.
    text = build_core_text(source())
    assert text.splitlines()[0] == "Data Issue: Duplicate customer identifiers"
    assert "Problem:\nCustomer ids appear twice." in text
    assert "Affected entity:\nData Asset: Customer table" in text
    assert "Issue type:\nData quality, Uniqueness" in text
    assert "Business impact" not in text and "Resolution" not in text
    assert "Resolution:\nRows merged" in build_core_text(
        source(resolution_summary="Rows merged")
    )
    assert "Customer table" in build_context_text(source())


def test_public_discovery_never_includes_data_issues() -> None:
    assert Entity.DATA_ISSUE not in PUBLIC_ENTITY_TYPES


class FakeRetriever:
    """Stands in for the vector store with fixed scores and records the query."""

    def __init__(self, scores: dict[int, float] | None = None, fail: bool = False):
        self.scores, self.fail, self.plans, self.queries = scores or {}, fail, [], []

    async def retrieve(self, query, plan):
        self.queries.append(query)
        self.plans.append(plan)
        if self.fail:
            raise RetrievalError(Code.VECTOR)
        return tuple(
            Candidate(
                entity_type=Entity.DATA_ISSUE,
                entity_id=identity,
                vector_matches=(
                    VectorEvidence(
                        embedding_type=Kind.CORE,
                        rank=rank,
                        score=score,
                        point_id=f"p{identity}",
                        content_hash="0" * 64,
                    ),
                ),
            )
            for rank, (identity, score) in enumerate(
                list(self.scores.items())[: plan.vector_candidate_limit], 1
            )
        ), None


def search(world: World, actor, data: SimilarIssueInput, retriever: FakeRetriever):
    # The tool runs in a worker thread and rejoins the loop only for vector search.
    async def run():
        return await anyio.to_thread.run_sync(
            partial(find_similar_issues, world.db, actor, data, retriever)
        )

    return asyncio.run(run())


def new_issue(
    world: World, title: str, *, category: str = "QUALITY", closed: bool = False
) -> int:
    response = world.client.post(
        "/data-issues",
        json={
            "title": title,
            "description": f"{title} was observed",
            "category": category,
            "data_domain_id": world.domain.id,
            "subjects": [
                {
                    "subject_type": "data_product",
                    "subject_id": world.product.id,
                    "role": "PRIMARY",
                }
            ],
        },
    )
    assert response.status_code == 201, response.text
    identity = response.json()["id"]
    if closed:
        issue = world.db.get(DataIssue, identity)
        assert issue is not None
        issue.status, issue.closure_outcome = "CLOSED", "REMEDIATED"
        issue.resolution_summary = "Deduplicated the load"
        issue.closed_at = issue.updated_at
        world.db.commit()
    return identity


def test_existing_issue_search_ranks_authorizes_and_explains(world: World) -> None:
    source_id = new_issue(world, "Duplicate customers")
    open_id = new_issue(world, "Repeated customer rows")
    closed_id = new_issue(world, "Customer duplicates in load", closed=True)
    weak_id = new_issue(world, "Slow dashboard")
    retriever = FakeRetriever(
        {source_id: 0.99, open_id: 0.84, closed_id: 0.83, weak_id: 0.2, 999999: 0.9}
    )
    page = search(
        world, world.reporter, SimilarIssueInput(issue_id=source_id), retriever
    )
    ids = [item.id for item in page.items]
    # The source, a below-threshold match and an unknown id are never returned.
    assert ids == [open_id, closed_id] and page.mode == "existing_issue"
    closed = page.items[1]
    assert closed.resolution_summary == "Deduplicated the load"
    assert closed.resolved_at is not None and closed.similarity_label == "Very similar"
    assert page.items[0].resolution_summary is None
    codes = {reason.code for reason in closed.match_reasons}
    assert {"semantic_similarity", "same_primary_subject", "reusable_resolution"} <= (
        codes
    )
    # The query is the indexed document shape, not raw identifiers.
    assert retriever.queries[0].startswith("Data Issue: Duplicate customers")
    assert retriever.plans[0].filters.entity_types == (Entity.DATA_ISSUE,)


def test_filters_status_and_limit_apply_to_authorized_candidates(world: World) -> None:
    first = new_issue(world, "Missing policy data", category="COVERAGE")
    second = new_issue(world, "Policy data gaps", closed=True)
    retriever = FakeRetriever({first: 0.9, second: 0.8})
    only_open = search(
        world,
        world.reporter,
        SimilarIssueInput(description="policy data", include_closed=False),
        retriever,
    )
    assert [item.id for item in only_open.items] == [first]
    assert retriever.plans[-1].filters.statuses is not None
    assert "CLOSED" not in retriever.plans[-1].filters.statuses
    by_category = search(
        world,
        world.reporter,
        SimilarIssueInput(description="policy data", category="QUALITY"),
        retriever,
    )
    assert [item.id for item in by_category.items] == [second]
    limited = search(
        world,
        world.reporter,
        SimilarIssueInput(description="policy data", limit=1),
        retriever,
    )
    assert limited.returned_count == 1 and limited.items[0].id == first
    # Explicit statuses override include_closed.
    explicit = search(
        world,
        world.reporter,
        SimilarIssueInput(
            description="policy data", statuses=["CLOSED"], include_closed=False
        ),
        retriever,
    )
    assert [item.id for item in explicit.items] == [second]


def test_invisible_issues_and_sources_are_concealed(world: World) -> None:
    identity = new_issue(world, "Private reporter issue")
    retriever = FakeRetriever({identity: 0.95})
    empty = search(
        world, world.outsider, SimilarIssueInput(description="private"), retriever
    )
    assert empty.items == [] and "No sufficiently similar" in empty.summary
    assert not empty.truncated and not empty.warnings
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as denied:
        search(world, world.outsider, SimilarIssueInput(issue_id=identity), retriever)
    assert denied.value.status_code == 404


@pytest.mark.parametrize("visible_match", [False, True])
def test_exhausted_candidate_pool_reports_incomplete_results(
    world: World, visible_match: bool
) -> None:
    # Hidden or stale vectors must not turn a bounded search into proof that no match exists.
    identity = new_issue(world, "Duplicate customers")
    scores = {identity: 0.95} if visible_match else {}
    scores.update({10_000_000 + i: 0.9 for i in range(CANDIDATE_POOL - len(scores))})
    page = search(
        world,
        world.reporter,
        SimilarIssueInput(description="Duplicate customers"),
        FakeRetriever(scores),
    )
    assert page.returned_count == int(visible_match)
    assert page.truncated
    assert page.warnings and "additional matches may exist" in page.warnings[0]
    if not visible_match:
        assert "bounded search" in page.summary
        assert "additional matches may exist" in page.summary


def test_vector_outage_is_an_error_not_an_empty_answer(world: World) -> None:
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as outage:
        search(
            world,
            world.reporter,
            SimilarIssueInput(description="anything"),
            FakeRetriever(fail=True),
        )
    assert outage.value.status_code == 503


def test_issue_with_supplementary_text_stays_the_base(world: World) -> None:
    identity = new_issue(world, "Duplicate customers")
    retriever = FakeRetriever()
    search(
        world,
        world.reporter,
        SimilarIssueInput(issue_id=identity, description="Happens after midnight"),
        retriever,
    )
    assert retriever.queries[0].startswith("Data Issue: Duplicate customers")
    assert "Happens after midnight" in retriever.queries[0]


def test_builder_indexes_issue_with_filter_metadata_only(world: World) -> None:
    identity = new_issue(world, "Duplicate customers", closed=True)
    snapshot = MarketplaceRepresentationBuilder(worker_settings()).build(
        world.db, Entity.DATA_ISSUE, identity, {Kind.CORE, Kind.CONTEXT}
    )
    core = next(
        item for item in snapshot.representations if item.embedding_type == Kind.CORE
    )
    assert core.payload == {"domain_id": world.domain.id, "status": "CLOSED"}
    assert "Resolution:\nDeduplicated the load" in core.text
    assert world.product.name in core.text and str(identity) not in core.text
    assert world.db.get(DataIssue, 0) is None
    missing = MarketplaceRepresentationBuilder(worker_settings()).build(
        world.db, Entity.DATA_ISSUE, 999999, {Kind.CORE}
    )
    assert missing.representations == ()


def test_issue_changes_queue_indexing_and_rollbacks_do_not(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[list, bool]] = []
    monkeypatch.setattr(
        issue_indexing.catalogue,
        "entities_changed",
        lambda _db, identities, *, deleted=False: calls.append(
            (list(identities), deleted)
        ),
    )
    identity = new_issue(world, "Duplicate customers")
    assert ([(Entity.DATA_ISSUE, identity)], False) in calls
    calls.clear()
    issue = world.db.get(DataIssue, identity)
    assert issue is not None
    issue.title = "Changed"
    world.db.flush()
    world.db.rollback()
    world.db.commit()
    assert calls == []


def test_unflushed_issue_and_subject_changes_queue_jobs_in_the_same_commit(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Committing a new issue must also persist its indexing job without an explicit flush.
    monkeypatch.setenv("SEMANTIC_INDEXING_ENABLED", "true")
    issue = DataIssue(
        title="Duplicate customers",
        description="Repeated rows in the customer load",
        data_domain_id=world.domain.id,
        reporter_id=world.reporter.id,
        category="QUALITY",
        severity="medium",
        priority="medium",
        origin="MANUAL",
    )
    world.db.add(issue)
    world.db.commit()

    def reasons() -> list[Reason]:
        # Inspect actual outbox rows, not just listener calls.
        return list(
            world.db.scalars(
                select(SemanticIndexJob.reason)
                .where(
                    SemanticIndexJob.entity_type == Entity.DATA_ISSUE,
                    SemanticIndexJob.entity_id == issue.id,
                )
                .order_by(SemanticIndexJob.id)
            )
        )

    assert reasons() == [Reason.ENTITY_UPDATED]
    world.db.commit()
    assert reasons() == [Reason.ENTITY_UPDATED]

    # Updates and membership changes must not wait for a later, unrelated commit either.
    issue.title = "Customer identifiers repeated"
    world.db.commit()
    assert reasons() == [Reason.ENTITY_UPDATED] * 2
    subject = DataIssueSubject(
        issue_id=issue.id, role="PRIMARY", data_product_id=world.product.id
    )
    world.db.add(subject)
    world.db.commit()
    assert reasons() == [Reason.ENTITY_UPDATED] * 3
    world.db.delete(subject)
    world.db.commit()
    assert reasons() == [Reason.ENTITY_UPDATED] * 4
    world.db.delete(issue)
    world.db.commit()
    assert reasons() == [Reason.ENTITY_UPDATED] * 4 + [Reason.DELETE_ENTITY]
