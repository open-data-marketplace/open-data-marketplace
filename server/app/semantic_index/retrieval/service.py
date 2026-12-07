import asyncio
import logging
from collections.abc import Awaitable, Callable
from time import monotonic

from app.semantic_index.embedding.contracts import EmbeddingService
from app.semantic_index.embedding.errors import EmbeddingServiceError
from app.semantic_index.embedding.schemas import EmbeddingServiceInfo
from app.semantic_index.vector_store.contracts import SemanticVectorStore
from app.semantic_index.vector_store.errors import VectorStoreError

from .contracts import RetrievalRepository
from .errors import Code, RetrievalError
from .fusion import add_links, authorized_candidates, merge, rank
from .planning import normalize_query, plan
from .schemas import (
    AuthorizedRetrievalFilters,
    Candidate,
    Mode,
    RelatedEntitiesRequest,
    RelatedEntitiesResponse,
    RetrievalContext,
    RetrievalRequest,
    RetrievalResponse,
    RetrievalResult,
    RetrievalServiceInfo,
)
from .settings import RetrievalSettings
from .vector import VectorCandidateRetriever

logger = logging.getLogger(__name__)


class HybridRetrievalService:
    def __init__(
        self,
        settings: RetrievalSettings,
        repository: RetrievalRepository,
        embedding: EmbeddingService | None,
        store: SemanticVectorStore | None,
    ):
        self.settings, self.repository = settings, repository
        self.vector = VectorCandidateRetriever(embedding, store)

    async def _stage[T](
        self,
        name: str,
        operation: Callable[[], Awaitable[T]],
        timings: dict[str, float],
    ) -> T:
        started = monotonic()
        try:
            async with asyncio.timeout(self.settings.stage_timeout_seconds):
                return await operation()
        except TimeoutError as error:
            raise RetrievalError(Code.TIMEOUT, transient=True) from error
        finally:
            timings[name] = (monotonic() - started) * 1000

    async def search(
        self, request: RetrievalRequest, context: RetrievalContext
    ) -> RetrievalResponse:
        """Degrade only a transient primary failure; authorization/load failures are fatal."""
        started = monotonic()
        timings: dict[str, float] = {}
        normalized = normalize_query(request.query, self.settings.max_query_characters)
        selected = plan(request, context, self.settings)
        warnings: list[str] = []
        info: EmbeddingServiceInfo | None = None
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                filters = selected.filters
                if (
                    not filters.entity_types
                    or filters.domain_ids == ()
                    or filters.statuses == ()
                ):
                    return self._response(
                        normalized.normalized,
                        selected.mode,
                        (),
                        warnings,
                        None,
                        started,
                        timings,
                        context,
                        0,
                    )
                primary: list[Candidate] = []

                async def vector_stage():
                    return await self._stage(
                        "vector",
                        lambda: self.vector.retrieve(normalized.normalized, selected),
                        timings,
                    )

                async def keyword_stage():
                    return await self._stage(
                        "keyword",
                        lambda: self.repository.call(
                            lambda: self.repository.keyword(
                                normalized.normalized,
                                filters,
                                context,
                                selected.keyword_candidate_limit,
                            ),
                            Code.KEYWORD,
                        ),
                        timings,
                    )

                async def guarded[T](
                    operation: Callable[[], Awaitable[T]],
                ) -> T | RetrievalError:
                    try:
                        return await operation()
                    except RetrievalError as error:
                        return error

                async with asyncio.TaskGroup() as group:
                    vector_task = (
                        group.create_task(guarded(vector_stage))
                        if selected.mode != Mode.KEYWORD
                        else None
                    )
                    keyword_task = (
                        group.create_task(guarded(keyword_stage))
                        if selected.mode != Mode.VECTOR
                        else None
                    )
                outcomes = []
                if vector_task is not None:
                    outcome = vector_task.result()
                    outcomes.append(("vector", outcome))
                    if not isinstance(outcome, RetrievalError):
                        candidates, info = outcome
                        primary.extend(candidates)
                if keyword_task is not None:
                    outcome_keyword = keyword_task.result()
                    outcomes.append(("keyword", outcome_keyword))
                    if not isinstance(outcome_keyword, RetrievalError):
                        primary.extend(outcome_keyword)
                failures = [
                    (name, value)
                    for name, value in outcomes
                    if isinstance(value, RetrievalError)
                ]
                for name, error in failures:
                    if (
                        selected.mode != Mode.HYBRID
                        or not error.transient
                        or len(failures) == len(outcomes)
                    ):
                        raise error
                    warnings.append(f"retrieval_{name}_temporarily_unavailable")
                candidates_by_id = merge(primary)
                entities = await self._stage(
                    "seed_load",
                    lambda: self.repository.call(
                        lambda: self.repository.load(
                            tuple(candidates_by_id), filters, context
                        ),
                        Code.LOAD,
                    ),
                    timings,
                )
                candidates_by_id = authorized_candidates(candidates_by_id, entities)
                fusion_started = monotonic()
                primary_ranked = rank(
                    candidates_by_id,
                    entities,
                    normalized.normalized,
                    request.domain_ids,
                    self.settings,
                    diagnostics=False,
                )
                timings["fusion"] = (monotonic() - fusion_started) * 1000
                primary_ranked = primary_ranked[: self.settings.fusion_candidate_limit]
                candidates_by_id = {
                    (item.entity_type, item.entity_id): candidates_by_id[
                        (item.entity_type, item.entity_id)
                    ]
                    for item in primary_ranked
                }
                seeds = tuple(
                    (item.entity_type, item.entity_id)
                    for item in primary_ranked[: selected.relationship_seed_limit]
                )
                if seeds and selected.relationship_candidate_limit:
                    links = await self._stage(
                        "relationship",
                        lambda: self.repository.call(
                            lambda: self.repository.relationships(
                                seeds,
                                filters,
                                context,
                                selected.relationship_candidate_limit,
                            ),
                            Code.RELATIONSHIP,
                        ),
                        timings,
                    )
                    candidates_by_id = add_links(candidates_by_id, links)
                # Re-read every entity after graph expansion; metadata, not payload, wins.
                entities, current_links = await self._stage(
                    "entity_load",
                    lambda: self.repository.call(
                        lambda: self.repository.finalize(
                            tuple(candidates_by_id),
                            seeds,
                            filters,
                            context,
                            selected.relationship_candidate_limit,
                        ),
                        Code.LOAD,
                    ),
                    timings,
                )
                candidates_by_id = add_links(
                    {
                        identity: value.model_copy(update={"relationship_matches": ()})
                        for identity, value in candidates_by_id.items()
                    },
                    current_links,
                )
                candidates_by_id = authorized_candidates(candidates_by_id, entities)
                fusion_started = monotonic()
                results = rank(
                    candidates_by_id,
                    entities,
                    normalized.normalized,
                    request.domain_ids,
                    self.settings,
                    diagnostics=context.is_administrator,
                )
                timings["fusion"] += (monotonic() - fusion_started) * 1000
                threshold = max(
                    self.settings.minimum_final_score, request.minimum_score or 0
                )
                results = tuple(item for item in results if item.score >= threshold)
                results = results[: self.settings.fusion_candidate_limit]
                return self._response(
                    normalized.normalized,
                    selected.mode,
                    results[request.offset : request.offset + selected.final_limit],
                    warnings,
                    info,
                    started,
                    timings,
                    context,
                    len(entities),
                )
        except TimeoutError as error:
            logger.warning("event=retrieval_failed error_code=%s", Code.TIMEOUT)
            raise RetrievalError(Code.TIMEOUT, transient=True) from error
        except RetrievalError as error:
            logger.warning(
                "event=retrieval_failed mode=%s error_code=%s",
                selected.mode,
                error.code,
            )
            raise

    def _response(
        self,
        query: str,
        mode: Mode,
        results: tuple[RetrievalResult, ...],
        warnings: list[str],
        info: EmbeddingServiceInfo | None,
        started: float,
        timings: dict[str, float],
        context: RetrievalContext,
        considered: int,
    ) -> RetrievalResponse:
        elapsed = (monotonic() - started) * 1000
        logger.info(
            "event=retrieval_completed mode=%s returned_count=%s degraded=%s scoring_policy_version=%s elapsed_ms=%.1f stage_elapsed_ms=%s",
            mode,
            len(results),
            bool(warnings),
            self.settings.policy_version,
            elapsed,
            timings,
        )
        return RetrievalResponse(
            query=query,
            mode=mode,
            results=results,
            returned_count=len(results),
            total_candidates_considered=considered
            if context.is_administrator
            else None,
            degraded=bool(warnings),
            warnings=tuple(warnings),
            scoring_policy_version=self.settings.policy_version,
            model_id=info.model_id if info else None,
            model_revision=info.model_revision if info else None,
            preprocessing_version=info.preprocessing_version if info else None,
            elapsed_ms=elapsed,
            stage_elapsed_ms=timings if context.is_administrator else {},
        )

    async def find_related(
        self, request: RelatedEntitiesRequest, context: RetrievalContext
    ) -> RelatedEntitiesResponse:
        """No vector similarity: read approved one-hop paths with authorized endpoints."""
        if request.limit > self.settings.max_limit:
            raise RetrievalError(Code.INPUT)
        filters = AuthorizedRetrievalFilters(
            entity_types=tuple(sorted(context.allowed_entity_types)),
            domain_ids=tuple(sorted(context.authorized_domain_ids))
            if context.authorized_domain_ids is not None
            else None,
            include_drafts=context.include_drafts,
            include_archived=context.include_archived,
        )
        if context.allowed_classifications:
            raise RetrievalError(Code.AUTHORIZATION)
        source = request.entity_type, request.entity_id

        async def db_call[T](name: str, operation: Callable[[], T], code: Code) -> T:
            return await self._stage(
                name, lambda: self.repository.call(operation, code), {}
            )

        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                entities = await db_call(
                    "source_load",
                    lambda: self.repository.load((source,), filters, context),
                    Code.LOAD,
                )
                if source not in entities:
                    # Missing and unreadable use the same response.
                    raise RetrievalError(Code.AUTHORIZATION)
                targets = filters.model_copy(
                    update={
                        "entity_types": tuple(
                            sorted(
                                set(
                                    request.target_entity_types
                                    if request.target_entity_types is not None
                                    else filters.entity_types
                                )
                                & context.allowed_entity_types
                            )
                        ),
                    }
                )
                links = await db_call(
                    "relationship",
                    lambda: self.repository.relationships(
                        (source,),
                        targets,
                        context,
                        min(request.limit, self.settings.relationship_candidate_limit),
                        request.relationship_types,
                    ),
                    Code.RELATIONSHIP,
                )
                candidates = add_links({}, links)
                entities, current_links = await db_call(
                    "entity_load",
                    lambda: self.repository.finalize(
                        (*candidates, source),
                        (source,),
                        filters,
                        context,
                        min(request.limit, self.settings.relationship_candidate_limit),
                        request.relationship_types,
                    ),
                    Code.LOAD,
                )
                if source not in entities:
                    raise RetrievalError(Code.AUTHORIZATION)
                candidates = add_links({}, current_links)
                results = rank(
                    candidates,
                    entities,
                    "",
                    None,
                    self.settings,
                    diagnostics=context.is_administrator,
                )
                return RelatedEntitiesResponse(
                    results=results[: request.limit],
                    returned_count=min(len(results), request.limit),
                    scoring_policy_version=self.settings.policy_version,
                )
        except TimeoutError as error:
            raise RetrievalError(Code.TIMEOUT, transient=True) from error

    async def get_info(self) -> RetrievalServiceInfo:
        keyword, vector, code = False, False, None
        try:
            async with asyncio.timeout(self.settings.timeout_seconds):
                keyword = await self.repository.call(self.repository.ready, Code.LOAD)
                if self.vector.embedding is not None and self.vector.store is not None:
                    await self.vector.information()
                    vector = (
                        await self.vector.embedding.is_ready()
                        and await self.vector.store.is_ready()
                    )
        except (RetrievalError, EmbeddingServiceError, VectorStoreError, TimeoutError):
            code = Code.UNAVAILABLE.value
        ready = keyword and (self.settings.default_mode == Mode.KEYWORD or vector)
        return RetrievalServiceInfo(
            ready=ready,
            default_mode=self.settings.default_mode,
            vector_available=vector,
            keyword_available=keyword,
            relationship_available=keyword,
            scoring_policy_version=self.settings.policy_version,
            last_error_code=code if code else None if ready else Code.UNAVAILABLE,
            last_error_message=None
            if ready
            else "Retrieval dependencies are not ready.",
        )

    async def is_ready(self) -> bool:
        return (await self.get_info()).ready
