"""Use the existing serialized worker for logical-model generation."""

from collections.abc import Callable

from fastapi import HTTPException
from openai import APIError, APITimeoutError, RateLimitError
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.agent.providers import IncompleteGenerationError, generation_provider
from app.agent.settings import agent_settings
from app.glossaries.ai_mapping import lifecycle
from app.glossaries.ai_mapping.timeouts import (
    remaining_execution_seconds,
    start_analysis,
)
from app.glossaries.collection_mapping.context import (
    CollectionContext,
    Pair,
    Target,
    batches,
    build_context,
    require_generation,
)
from app.glossaries.collection_mapping.model import (
    CollectionMappingAnalysis,
    CollectionMappingSuggestion,
)
from app.glossaries.collection_mapping.prompt_v1 import INSTRUCTIONS
from app.glossaries.collection_mapping.schemas import (
    LogicalCandidate,
    LogicalCandidateBatch,
)
from app.users.model import User


def validated_candidates(
    result: LogicalCandidateBatch,
    context: CollectionContext,
    terms: set[int],
    targets: set[Target],
    seen: set[Pair],
) -> tuple[list[LogicalCandidate], bool]:
    valid: list[LogicalCandidate] = []
    invalid = False
    unique = set(seen)
    for candidate in result.suggestions:
        target = (candidate.logical_kind, candidate.logical_id)
        pair = (candidate.business_term_id, *target)
        term = context.terms.get(candidate.business_term_id)
        expected = (
            "business_attribute"
            if candidate.logical_kind == "logical_attribute"
            else "business_object"
        )
        if (
            candidate.business_term_id not in terms
            or target not in targets
            or term is None
            or term["kind"] != expected
        ):
            invalid = True
        elif pair not in unique:
            unique.add(pair)
            valid.append(candidate)
    return valid, invalid


def _store(
    db: Session,
    row: CollectionMappingAnalysis,
    context: CollectionContext,
    candidates: list[LogicalCandidate],
) -> None:
    # Recheck occupied targets and represented business concepts after the provider returns.
    actor = db.get(User, row.requester_id, populate_existing=True)
    if actor is None or actor.is_disabled:
        raise HTTPException(403, "Requester is unavailable")
    current = build_context(db, row.glossary_id, row.logical_model_id, actor)
    for candidate in candidates:
        target = (candidate.logical_kind, candidate.logical_id)
        if (
            candidate.business_term_id not in current.terms
            or target not in current.concepts
        ):
            continue
        if (
            current.terms[candidate.business_term_id]["kind"]
            != context.terms[candidate.business_term_id]["kind"]
        ):
            continue
        db.add(
            CollectionMappingSuggestion(
                analysis_id=row.id,
                glossary_id=row.glossary_id,
                business_term_id=candidate.business_term_id,
                logical_entity_id=candidate.logical_id
                if candidate.logical_kind == "logical_entity"
                else None,
                logical_attribute_id=candidate.logical_id
                if candidate.logical_kind == "logical_attribute"
                else None,
                reason=candidate.reason,
                term_context=context.terms[candidate.business_term_id],
                logical_context=context.concepts[target],
                status="pending",
            )
        )


def run_analysis(
    db: Session, row: CollectionMappingAnalysis, should_stop: Callable[[], bool]
) -> None:
    if not lifecycle.lock_analysis(db, row):
        return
    start_analysis(row)
    settings = agent_settings()
    try:
        actor = db.get(User, row.requester_id, populate_existing=True)
        if actor is None or actor.is_disabled:
            raise HTTPException(403, "Requester is unavailable")
        context = build_context(db, row.glossary_id, row.logical_model_id, actor)
        work = batches(context, settings.max_context_characters)
    except HTTPException as error:
        lifecycle.finish_analysis(
            db,
            row,
            "authorization_changed"
            if error.status_code in {403, 404}
            else "context_limit",
        )
        return
    row.scope_context = context.model
    row.term_count = len(context.terms)
    row.concept_count = len(context.concepts)
    row.total_batches = len(work)
    if not lifecycle.commit_progress(db, row):
        return
    if not settings.ready:
        lifecycle.finish_analysis(db, row, "provider_unavailable")
        return
    if settings.provider != row.provider:
        lifecycle.finish_analysis(db, row, "provider_configuration_changed")
        return
    provider = generation_provider(
        settings.model_copy(update={"model": row.model_identifier})
    )
    seen: set[Pair] = set()
    for term_ids, targets, payload in work:
        if not lifecycle.lock_analysis(db, row):
            return
        if should_stop():
            lifecycle.finish_analysis(db, row, "worker_interrupted")
            return
        try:
            # Settings and requester authority are fresh before each external generation batch.
            db.refresh(actor)
            require_generation(db, row.glossary_id, row.logical_model_id, actor)
        except HTTPException:
            lifecycle.finish_analysis(db, row, "authorization_changed")
            return
        if not lifecycle.commit_progress(db, row):
            return
        # No catalogue transaction or arbitrary metadata accompanies the provider request.
        try:
            generated = provider.generate_structured_with_timeout(
                timeout_seconds=remaining_execution_seconds(row),
                instructions=INSTRUCTIONS,
                input=payload,
                text_format=LogicalCandidateBatch,
                max_output_tokens=8000,
            )
            result = LogicalCandidateBatch.model_validate(generated)
            candidates, invalid = validated_candidates(
                result, context, set(term_ids), set(targets), seen
            )
        except TimeoutError:
            lifecycle.finish_analysis(db, row, "execution_timeout")
            return
        except APITimeoutError:
            code = "provider_timeout"
        except RateLimitError:
            code = "provider_rate_limit"
        except (IncompleteGenerationError, ValidationError):
            code = "invalid_response"
        except APIError:
            code = "provider_error"
        else:
            if not lifecycle.lock_analysis(db, row):
                return
            try:
                _store(db, row, context, candidates)
            except HTTPException:
                db.rollback()
                if lifecycle.lock_analysis(db, row):
                    lifecycle.finish_analysis(db, row, "authorization_changed")
                return
            seen.update(
                (c.business_term_id, c.logical_kind, c.logical_id) for c in candidates
            )
            row.completed_batches += 1
            if invalid:
                row.failed_batches += 1
                row.failure_code = "invalid_candidate_ids_or_kinds"
            if not lifecycle.commit_progress(db, row):
                return
            continue
        if not lifecycle.lock_analysis(db, row):
            return
        row.failed_batches += 1
        row.failure_code = code
        if not lifecycle.commit_progress(db, row):
            return
    lifecycle.finish_analysis(db, row)
