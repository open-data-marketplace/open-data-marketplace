"""Durable mapper jobs using the synchronization worker's process conventions."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from openai import APIError, APITimeoutError, RateLimitError
from pydantic import ValidationError
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.agent.providers import IncompleteGenerationError, generation_provider
from app.agent.settings import agent_settings
from app.audit.context import AuditContext, bind_audit_context
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.core.database.locks import AdvisoryLock
from app.core.database.session import SessionLocal, engine
from app.glossaries.ai_mapping.context import (
    MappingContext,
    batches,
    build_context,
    require_generation,
)
from app.glossaries.ai_mapping.model import MappingAnalysis, MappingSuggestion
from app.glossaries.ai_mapping.prompt_v1 import INSTRUCTIONS
from app.glossaries.ai_mapping.schemas import Candidate, CandidateBatch
from app.glossaries.ai_mapping.timeouts import (
    ANALYSIS_MODELS,
    QUEUE_WAIT_SECONDS,
    expire_if_due,
    remaining_execution_seconds,
    start_analysis,
    timeout_code,
    utc_now,
)
from app.glossaries.collection_mapping.model import CollectionMappingAnalysis
from app.logical_data_models.ai_mapping.model import PhysicalMappingAnalysis
from app.users.model import User


def validated_candidates(
    result: CandidateBatch,
    terms: set[int],
    assets: set[int],
    existing: set[tuple[int, int]],
) -> tuple[list[Candidate], bool]:
    # Fabricated or out-of-batch IDs are never actionable; duplicates are harmless.
    valid: list[Candidate] = []
    invalid = False
    seen = set(existing)
    for candidate in result.suggestions:
        pair = (candidate.business_term_id, candidate.asset_id)
        if pair[0] not in terms or pair[1] not in assets:
            invalid = True
        elif pair not in seen:
            seen.add(pair)
            valid.append(candidate)
    return valid, invalid


def _lock_analysis(
    db: Session,
    row: MappingAnalysis | CollectionMappingAnalysis | PhysicalMappingAnalysis,
) -> bool:
    # Clearing a run wins before the next provider call or progress write.
    exists = db.scalar(
        select(type(row))
        .where(type(row).id == row.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if exists is None:
        db.rollback()
        return False
    if expire_if_due(row):
        db.commit()
        return False
    if row.status not in {"queued", "running"}:
        db.rollback()
        return False
    return True


def _finish(
    db: Session,
    row: MappingAnalysis | CollectionMappingAnalysis | PhysicalMappingAnalysis,
    code: str | None = None,
) -> None:
    # Only successful traversal of every batch can be reported as completed.
    if not _lock_analysis(db, row):
        return
    if code:
        row.failure_code = code
    row.status = (
        ("incomplete" if row.completed_batches else "failed")
        if row.failure_code or row.failed_batches
        else "completed"
    )
    row.completed_at = datetime.now(UTC).replace(tzinfo=None)
    db.commit()


def _commit_progress(
    db: Session,
    row: MappingAnalysis | CollectionMappingAnalysis | PhysicalMappingAnalysis,
) -> bool:
    # Scope construction and proposal validation also consume the execution budget.
    if timeout_code(row) is not None:
        db.rollback()
        _finish(db, row, "execution_timeout")
        return False
    db.commit()
    return True


def run_analysis(
    db: Session, row: MappingAnalysis, should_stop: Callable[[], bool]
) -> None:
    # Read and authorize catalogue context in a short transaction before any provider call.
    if not _lock_analysis(db, row):
        return
    start_analysis(row)
    settings = agent_settings()
    try:
        actor = db.get(User, row.requester_id, populate_existing=True)
        if actor is None or actor.is_disabled:
            raise HTTPException(403, "Requester is unavailable")
        context = build_context(db, row.glossary_id, row.asset_id, actor)
        work = batches(context, settings.max_context_characters)
    except HTTPException as error:
        _finish(
            db,
            row,
            "authorization_changed"
            if error.status_code in {403, 404}
            else "context_limit",
        )
        return
    row.scope_context = context.selected_asset
    row.term_count = len(context.terms)
    row.asset_count = len(context.assets)
    row.total_batches = len(work)
    if not _commit_progress(db, row):
        return
    if not settings.ready:
        _finish(db, row, "provider_unavailable")
        return
    # Freeze the queued model identity even when defaults change while jobs wait.
    settings = settings.model_copy(update={"model": row.model_identifier})
    if settings.provider != row.provider:
        _finish(db, row, "provider_configuration_changed")
        return
    provider = generation_provider(settings)
    seen = set(context.existing)
    for term_ids, asset_ids, payload in work:
        if not _lock_analysis(db, row):
            return
        if should_stop():
            _finish(db, row, "worker_interrupted")
            return
        try:
            # Settings and requester authority are fresh before each external generation batch.
            db.refresh(actor)
            require_generation(db, row.glossary_id, actor)
        except HTTPException:
            _finish(db, row, "authorization_changed")
            return
        if not _commit_progress(db, row):
            return
        # Provider calls run with no active Session transaction and only allowlisted metadata.
        try:
            generated = provider.generate_structured_with_timeout(
                timeout_seconds=remaining_execution_seconds(row),
                instructions=INSTRUCTIONS,
                input=payload,
                text_format=CandidateBatch,
                max_output_tokens=8000,
            )
            generated = CandidateBatch.model_validate(generated)
            candidates, invalid = validated_candidates(
                generated, set(term_ids), set(asset_ids), seen
            )
        except TimeoutError:
            _finish(db, row, "execution_timeout")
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
            if not _lock_analysis(db, row):
                return
            try:
                _store(db, row, context, candidates)
            except HTTPException:
                db.rollback()
                if _lock_analysis(db, row):
                    _finish(db, row, "authorization_changed")
                return
            seen.update((c.business_term_id, c.asset_id) for c in candidates)
            row.completed_batches += 1
            if invalid:
                row.failed_batches += 1
                row.failure_code = "invalid_candidate_ids"
            if not _commit_progress(db, row):
                return
            continue
        if not _lock_analysis(db, row):
            return
        row.failed_batches += 1
        row.failure_code = code
        if not _commit_progress(db, row):
            return
    _finish(db, row)


def _store(
    db: Session,
    row: MappingAnalysis,
    context: MappingContext,
    candidates: list[Candidate],
) -> None:
    # Rebuild current authority and contribution scopes after the provider call, holding them through commit.
    actor = db.get(User, row.requester_id, populate_existing=True)
    if actor is None or actor.is_disabled:
        raise HTTPException(403, "Requester is unavailable")
    current = build_context(db, row.glossary_id, row.asset_id, actor)
    # Recheck links created while generation was in flight before storing actionable proposals.
    existing = (
        {
            (term_id, asset_id)
            for term_id, asset_id in db.execute(
                select(
                    BusinessTermAssetMapping.business_term_id,
                    BusinessTermAssetMapping.asset_id,
                ).where(
                    BusinessTermAssetMapping.business_term_id.in_(
                        [c.business_term_id for c in candidates]
                    ),
                    BusinessTermAssetMapping.asset_id.in_(
                        [c.asset_id for c in candidates]
                    ),
                )
            )
        }
        if candidates
        else set()
    )
    # Only explicit acceptance can create canonical relationships.
    for candidate in candidates:
        if (
            candidate.business_term_id not in current.terms
            or candidate.asset_id not in current.assets
        ):
            continue
        if (candidate.business_term_id, candidate.asset_id) in existing:
            continue
        db.add(
            MappingSuggestion(
                analysis_id=row.id,
                glossary_id=row.glossary_id,
                business_term_id=candidate.business_term_id,
                asset_id=candidate.asset_id,
                reason=candidate.reason,
                term_context=context.terms[candidate.business_term_id],
                asset_context=context.assets[candidate.asset_id],
                status="pending",
            )
        )


def process_next_mapping(*, should_stop: Callable[[], bool] | None = None) -> bool:
    # A connection-scoped advisory lock bounds all mapper workers to one provider call.
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        lock = AdvisoryLock.acquire(connection, "marketplace-ai-mapping-worker")
        if lock is None:
            return False
        try:
            with SessionLocal() as db:

                def fence_commit(session: Session) -> None:
                    # Provider work may outlast its connection; never commit after losing global capacity.
                    if not lock.owned():
                        raise RuntimeError("Mapping execution lock was lost")

                event.listen(db, "before_commit", fence_commit)
                bind_audit_context(db, AuditContext.for_system("background-worker"))
                from app.glossaries.collection_mapping.jobs import (
                    run_analysis as run_collection,
                )
                from app.logical_data_models.ai_mapping.jobs import (
                    run_analysis as run_physical,
                )

                queued: list[
                    MappingAnalysis
                    | CollectionMappingAnalysis
                    | PhysicalMappingAnalysis
                ] = []
                # All queues share capacity by age; the global lock proves running jobs were orphaned.
                for model in ANALYSIS_MODELS:
                    for orphan in db.scalars(
                        select(model).where(model.status == "running")
                    ).all():
                        _finish(db, orphan, "worker_lost")
                    now = utc_now()
                    expired = db.scalars(
                        select(model)
                        .where(
                            model.status == "queued",
                            model.created_at
                            <= now - timedelta(seconds=QUEUE_WAIT_SECONDS),
                        )
                        .with_for_update(skip_locked=True)
                    ).all()
                    for waiting in expired:
                        expire_if_due(waiting, now)
                    if expired:
                        db.commit()
                    candidate = db.scalar(
                        select(model)
                        .where(model.status == "queued")
                        .order_by(model.created_at, model.id)
                        .limit(1)
                        .with_for_update(skip_locked=True)
                    )
                    if candidate is not None:
                        if expire_if_due(candidate):
                            db.commit()
                            continue
                        queued.append(candidate)
                if not queued:
                    db.rollback()
                    return False
                row = min(queued, key=lambda item: item.created_at)
                if not _lock_analysis(db, row):
                    return True
                start_analysis(row)
                db.commit()
                stop = should_stop or (lambda: False)
                if isinstance(row, CollectionMappingAnalysis):
                    run_collection(db, row, stop)
                elif isinstance(row, PhysicalMappingAnalysis):
                    run_physical(db, row, stop)
                else:
                    run_analysis(db, row, stop)
                return True
        finally:
            lock.release()
