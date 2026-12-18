"""Generate physical proposals through the single serialized mapper worker."""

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
from app.glossaries.collection_mapping.context import Target
from app.logical_data_models.ai_mapping.context import (
    PhysicalContext,
    batches,
    build_context,
    require_generation,
)
from app.logical_data_models.ai_mapping.model import (
    PhysicalMappingAnalysis,
    PhysicalMappingSuggestion,
)
from app.logical_data_models.ai_mapping.prompt_v1 import INSTRUCTIONS
from app.logical_data_models.ai_mapping.schemas import (
    PhysicalCandidate,
    PhysicalCandidateBatch,
)
from app.users.model import User

type Pair = tuple[str, int, int]


def validated_candidates(
    result: PhysicalCandidateBatch,
    context: PhysicalContext,
    concepts: set[Target],
    assets: set[int],
    seen: set[Pair],
) -> tuple[list[PhysicalCandidate], bool]:
    valid: list[PhysicalCandidate] = []
    invalid = False
    unique = set(seen)
    for candidate in result.suggestions:
        target = (candidate.logical_kind, candidate.logical_id)
        pair = (*target, candidate.asset_id)
        asset = context.assets.get(candidate.asset_id)
        expected = (
            "column" if candidate.logical_kind == "logical_attribute" else "table"
        )
        if (
            target not in concepts
            or target not in context.concepts
            or candidate.asset_id not in assets
            or asset is None
            or asset["type"] != expected
        ):
            invalid = True
        elif pair not in unique:
            unique.add(pair)
            valid.append(candidate)
    return valid, invalid


def _store(
    db: Session,
    row: PhysicalMappingAnalysis,
    context: PhysicalContext,
    candidates: list[PhysicalCandidate],
) -> None:
    actor = db.get(User, row.requester_id, populate_existing=True)
    if actor is None or actor.is_disabled:
        raise HTTPException(403, "Requester is unavailable")
    current = build_context(db, row.logical_model_id, row.asset_id, actor)
    for candidate in candidates:
        key = (candidate.logical_kind, candidate.logical_id)
        current_asset = current.assets.get(candidate.asset_id)
        if (
            key not in current.concepts
            or current_asset is None
            or current_asset["type"] != context.assets[candidate.asset_id]["type"]
        ):
            continue
        db.add(
            PhysicalMappingSuggestion(
                analysis_id=row.id,
                logical_entity_id=candidate.logical_id
                if candidate.logical_kind == "logical_entity"
                else None,
                logical_attribute_id=candidate.logical_id
                if candidate.logical_kind == "logical_attribute"
                else None,
                asset_id=candidate.asset_id,
                reason=candidate.reason,
                logical_context=context.concepts[key],
                asset_context=context.assets[candidate.asset_id],
                status="pending",
            )
        )


def run_analysis(
    db: Session, row: PhysicalMappingAnalysis, should_stop: Callable[[], bool]
) -> None:
    if not lifecycle.lock_analysis(db, row):
        return
    start_analysis(row)
    settings = agent_settings()
    try:
        actor = db.get(User, row.requester_id, populate_existing=True)
        if actor is None or actor.is_disabled:
            raise HTTPException(403, "Requester is unavailable")
        context = build_context(db, row.logical_model_id, row.asset_id, actor)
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
    row.scope_context = context.selected_asset
    row.concept_count = len(context.concepts)
    row.asset_count = len(context.assets)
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
    for concepts, assets, payload in work:
        if not lifecycle.lock_analysis(db, row):
            return
        if should_stop():
            lifecycle.finish_analysis(db, row, "worker_interrupted")
            return
        try:
            # Settings and requester authority are fresh before each external generation batch.
            db.refresh(actor)
            require_generation(db, row.logical_model_id, actor)
        except HTTPException:
            lifecycle.finish_analysis(db, row, "authorization_changed")
            return
        if not lifecycle.commit_progress(db, row):
            return
        try:
            generated = provider.generate_structured_with_timeout(
                timeout_seconds=remaining_execution_seconds(row),
                instructions=INSTRUCTIONS,
                input=payload,
                text_format=PhysicalCandidateBatch,
                max_output_tokens=8000,
            )
            result = PhysicalCandidateBatch.model_validate(generated)
            candidates, invalid = validated_candidates(
                result, context, set(concepts), set(assets), seen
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
            seen.update((c.logical_kind, c.logical_id, c.asset_id) for c in candidates)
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
