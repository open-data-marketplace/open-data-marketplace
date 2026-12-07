"""Own compact assistant state, durable receipts, and checked continuation."""

import json
import re
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from typing import Literal, cast
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select

from app.agent.model import AgentConversation
from app.agent.settings import agent_settings
from app.audit.context import AuditContext, bind_audit_context
from app.core.database.session import SessionLocal
from app.data_issues import service as issue_service
from app.data_issues.schemas import IssueDetail
from app.data_management_maturity import service as maturity_service
from app.data_management_maturity.metric_measurement import (
    SharedMetricRecordPage,
    SharedMetricResult,
    list_metric_records,
)
from app.data_management_maturity.schemas import DrilldownPage
from app.users.model import User

from .contracts import (
    AssistantPageContext,
    ContinuationPage,
    EvidenceEnvelope,
    FindingDescriptor,
    InvestigationContext,
    InvestigationScope,
    InvestigationView,
    NumericClaim,
    SelectedEntity,
    SharedMetricFindingDescriptor,
)
from .model import Investigation, InvestigationEvidence, InvestigationFindingSet

MAX_EVIDENCE_BYTES = 32_768
MAX_EVIDENCE_PER_CONVERSATION = 32


def now() -> datetime:
    """Use the naive UTC convention of MySQL application timestamps."""
    return datetime.now(UTC).replace(tzinfo=None)


def expiry() -> datetime:
    """Keep evidence long enough for a working-day follow-up or reload."""
    return now() + timedelta(hours=agent_settings().evidence_ttl_hours)


def _owned(
    db, kind: str, conversation_id: str, owner_id: int, *, lock: bool = False
) -> Investigation:
    """A foreign or guessed conversation always has the same public result."""
    kinds = (kind, "general") if kind == "maturity" else (kind,)
    query = select(Investigation).where(
        Investigation.assistant_kind.in_(kinds),
        Investigation.conversation_id == conversation_id,
        Investigation.owner_id == owner_id,
    )
    row = db.scalar(query.with_for_update() if lock else query)
    if row is None:
        raise HTTPException(404, "Investigation not found")
    return row


def _general_conversation_owned(db, conversation_id: str, owner_id: int) -> None:
    """The existing general conversation remains the ownership authority."""
    if (
        db.scalar(
            select(AgentConversation.id).where(
                AgentConversation.id == conversation_id,
                AgentConversation.owner_id == owner_id,
            )
        )
        is None
    ):
        raise HTTPException(404, "Investigation not found")


def load_or_create(
    kind: str,
    conversation_id: str,
    owner_id: int,
    page: InvestigationScope | None = None,
    page_details: AssistantPageContext | None = None,
) -> tuple[InvestigationContext, int]:
    """Initialize old conversations lazily and retain explicit scope across page changes."""
    with SessionLocal() as db, db.begin():
        # The investigation belongs to, and is changed on behalf of, its authenticated owner.
        bind_audit_context(db, AuditContext.for_user_id(owner_id))
        if kind == "general":
            _general_conversation_owned(db, conversation_id, owner_id)
        query = (
            select(Investigation)
            .where(
                Investigation.assistant_kind.in_(
                    (kind, "general") if kind == "maturity" else (kind,)
                ),
                Investigation.conversation_id == conversation_id,
            )
            .with_for_update()
        )
        row = db.scalar(query)
        if row is None:
            context = InvestigationContext(
                page_context=page_details.scope if page_details else page,
                page_origin=page_details.origin if page_details else None,
                page_metric_id=page_details.metric_id if page_details else None,
                observed_at=now(),
                expires_at=expiry(),
            )
            row = Investigation(
                id=str(uuid4()),
                assistant_kind=kind,
                conversation_id=conversation_id,
                owner_id=owner_id,
                context=context.model_dump(mode="json"),
                revision=1,
                observed_at=now(),
                expires_at=expiry(),
            )
            db.add(row)
            db.flush()
            return context, row.revision
        if row.owner_id != owner_id:
            raise HTTPException(404, "Investigation not found")
        if row.expires_at <= now():
            context = InvestigationContext(
                page_context=page_details.scope if page_details else page,
                page_origin=page_details.origin if page_details else None,
                page_metric_id=page_details.metric_id if page_details else None,
                observed_at=now(),
                expires_at=expiry(),
            )
            row.context = context.model_dump(mode="json")
            row.revision += 1
            row.observed_at = now()
            row.expires_at = expiry()
            return context, row.revision
        context = InvestigationContext.model_validate(row.context)
        suggested = page_details.scope if page_details else page
        if page_details is not None and (
            context.page_context != suggested
            or context.page_origin != page_details.origin
            or context.page_metric_id != page_details.metric_id
        ):
            context.page_context = suggested
            context.page_origin = page_details.origin
            context.page_metric_id = page_details.metric_id
            row.context = context.model_dump(mode="json")
            row.revision += 1
        elif page is not None and context.page_context != page:
            context.page_context = page
            row.context = context.model_dump(mode="json")
            row.revision += 1
        return context, row.revision


def effective_scope(
    context: InvestigationContext, current_instruction: InvestigationScope | None = None
) -> InvestigationScope:
    """Explicit current intent outranks saved intent, which outranks the page."""
    return (
        current_instruction
        or context.explicit_scope
        or context.page_context
        or InvestigationScope()
    )


def scope_from_question(
    question: str, domains: dict[int, str]
) -> InvestigationScope | None:
    """Resolve explicit scope only against the live Domain directory; ambiguity asks for clarification."""
    lowered = question.casefold()
    if re.search(
        r"\b(?:switch to|across|for|in|within)\s+(?:all|every)\s+(?:data\s+)?domains?\b",
        lowered,
    ):
        return InvestigationScope(
            domain_ids=None, include_enterprise_shared=True, include_unassigned=True
        )
    identity = re.search(r"\b(?:data\s+)?domain\s+(?:id\s+)?(\d+)\b", lowered)
    if identity:
        value = int(identity.group(1))
        if value not in domains:
            raise ValueError("Which Data Domain do you mean?")
        return InvestigationScope(domain_ids=[value])
    matches = [
        identifier
        for identifier, name in domains.items()
        if re.search(
            rf"\b(?:for|in|within|of)\s+(?:the\s+)?{re.escape(name.casefold())}(?:\s+(?:data\s+)?domain)?\b",
            lowered,
        )
    ]
    if len(matches) > 1:
        raise ValueError("Which Data Domain do you mean?")
    if matches:
        return InvestigationScope(domain_ids=matches)
    if re.search(r"\b(?:for|in|within)\s+[^?.]{1,60}\s+(?:data\s+)?domain\b", lowered):
        raise ValueError("Which Data Domain do you mean?")
    return None


def switch_scope(
    kind: str,
    conversation_id: str,
    owner_id: int,
    expected_revision: int,
    scope: InvestigationScope,
) -> tuple[InvestigationContext, int]:
    """A scope switch invalidates active selections but preserves earlier evidence."""
    with SessionLocal() as db, db.begin():
        bind_audit_context(db, AuditContext.for_user_id(owner_id))
        row = _owned(db, kind, conversation_id, owner_id, lock=True)
        if row.revision != expected_revision:
            raise HTTPException(409, "Investigation changed; reload before updating")
        context = InvestigationContext.model_validate(row.context)
        if context.explicit_scope != scope:
            context.explicit_scope = scope
            context.selected_entity = None
            context.active_finding_set = None
            context.continuation_state = {}
        context.observed_at = now()
        context.expires_at = expiry()
        row.context = context.model_dump(mode="json")
        row.revision += 1
        row.observed_at = now()
        row.expires_at = expiry()
        return context, row.revision


def select_entity(
    kind: str,
    conversation_id: str,
    owner_id: int,
    expected_revision: int,
    entity: SelectedEntity,
) -> int:
    """Record one checked Product or other finding as the follow-up referent."""
    with SessionLocal() as db, db.begin():
        bind_audit_context(db, AuditContext.for_user_id(owner_id))
        row = _owned(db, kind, conversation_id, owner_id, lock=True)
        if row.revision != expected_revision:
            raise HTTPException(409, "Investigation changed; reload before updating")
        context = InvestigationContext.model_validate(row.context)
        context.selected_entity = entity
        row.context = context.model_dump(mode="json")
        row.revision += 1
        return row.revision


def select_from_evidence(
    conversation_id: str, owner_id: int, evidence_id: str, entity_id: int
) -> SelectedEntity:
    """Bind a browser-selected record to one currently authorized checked finding page."""
    receipt = evidence("general", conversation_id, evidence_id, owner_id)
    if receipt.source_capability != "shared_metric_records":
        raise HTTPException(404, "Record not found in evidence")
    page = SharedMetricRecordPage.model_validate(receipt.payload["block"])
    if entity_id not in {record.entity_id for record in page.records}:
        raise HTTPException(404, "Record not found in evidence")
    kind: Literal["data_product", "use_case", "critical_data_element"] = (
        "data_product"
        if page.metric_id == "data_product.registered_reuse_pct"
        else "use_case"
        if page.metric_id == "use_case.missing_recorded_business_value_pct"
        else "critical_data_element"
    )
    selected = SelectedEntity(entity_type=kind, entity_id=entity_id)
    current = read_context("general", conversation_id, owner_id)
    select_entity("general", conversation_id, owner_id, current.revision, selected)
    return selected


def read_context(kind: str, conversation_id: str, owner_id: int) -> InvestigationView:
    """Restore compact state without trusting browser history or another conversation."""
    with SessionLocal() as db:
        if kind == "general":
            _general_conversation_owned(db, conversation_id, owner_id)
        row = _owned(db, kind, conversation_id, owner_id)
        context = InvestigationContext.model_validate(row.context)
        if context.selected_metric_id is not None:
            actor = db.get(User, owner_id)
            if actor is None:
                raise HTTPException(404, "Investigation not found")
            maturity_service.authorize_evaluation(actor)
        return InvestigationView(
            context=context,
            revision=row.revision,
        )


def _save_evidence(
    kind: str,
    conversation_id: str,
    owner_id: int,
    capability: str,
    payload: dict[str, object],
    metric: SharedMetricResult | None = None,
    finding: FindingDescriptor | SharedMetricFindingDescriptor | None = None,
    next_page: int | None = None,
    parent_evidence_refs: tuple[str, ...] = (),
) -> tuple[str, str | None]:
    """Commit a bounded checked receipt before narrative generation can fail."""
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    if len(encoded.encode("utf-8")) > MAX_EVIDENCE_BYTES:
        raise HTTPException(422, "Evidence exceeds the configured bound")
    from .composition import Provenance, legacy_provenance

    if len(parent_evidence_refs) > 8 or len(set(parent_evidence_refs)) != len(
        parent_evidence_refs
    ):
        raise HTTPException(422, "Invalid evidence composition")
    payload = dict(payload)
    metadata = (
        Provenance.model_validate(payload["provenance"])
        if "provenance" in payload
        else legacy_provenance(capability, payload, now())
    )
    if metadata is not None:
        metadata.parent_evidence_refs = list(parent_evidence_refs)
        payload["provenance"] = metadata.model_dump(mode="json")
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    if len(encoded.encode("utf-8")) > MAX_EVIDENCE_BYTES:
        raise HTTPException(422, "Evidence exceeds the configured bound")
    with SessionLocal() as db, db.begin():
        bind_audit_context(db, AuditContext.for_user_id(owner_id))
        row = _owned(db, kind, conversation_id, owner_id, lock=True)
        context = InvestigationContext.model_validate(row.context)
        expires_at = expiry()
        if metadata is not None and any(
            ref.entity_type == "critical_data_element"
            for ref in metadata.produced_entities
        ):
            from .composition import reauthorize_references

            actor = db.get(User, owner_id)
            if actor is None or actor.is_disabled:
                raise HTTPException(404, "Evidence not found")
            reauthorize_references(db, actor, metadata)
        if parent_evidence_refs:
            if not set(parent_evidence_refs).issubset(context.evidence_refs):
                raise HTTPException(404, "Evidence not found")
            parents = list(
                db.scalars(
                    select(InvestigationEvidence).where(
                        InvestigationEvidence.id.in_(parent_evidence_refs),
                        InvestigationEvidence.owner_id == owner_id,
                        InvestigationEvidence.investigation_id == row.id,
                    )
                )
            )
            if len(parents) != len(parent_evidence_refs) or any(
                parent.expires_at <= now() for parent in parents
            ):
                raise HTTPException(404, "Evidence not found")
            expires_at = min(expires_at, *(parent.expires_at for parent in parents))
            if metadata is not None and any(
                "provenance" not in parent.payload
                or Provenance.model_validate(parent.payload["provenance"]).completeness
                != "complete"
                for parent in parents
            ):
                metadata.completeness = "partial"
                payload["provenance"] = metadata.model_dump(mode="json")
        if len(context.evidence_refs) >= MAX_EVIDENCE_PER_CONVERSATION:
            raise HTTPException(
                422, "Investigation evidence limit reached; start a new conversation"
            )
        evidence_id = str(uuid4())
        db.add(
            InvestigationEvidence(
                id=evidence_id,
                investigation_id=row.id,
                owner_id=owner_id,
                source_capability=capability,
                payload=payload,
                observed_at=now(),
                expires_at=expires_at,
            )
        )
        finding_id = None
        if finding is not None and next_page is not None:
            finding_id = str(uuid4())
            db.add(
                InvestigationFindingSet(
                    id=finding_id,
                    investigation_id=row.id,
                    owner_id=owner_id,
                    descriptor=finding.model_dump(mode="json"),
                    next_page=next_page,
                    observed_at=now(),
                    expires_at=expiry(),
                )
            )
            context.active_finding_set = finding_id
        context.evidence_refs.append(evidence_id)
        if metric is not None:
            context.selected_metric_id = metric.metric_id
            context.definition_version = metric.definition_version
        context.observed_at = now()
        context.expires_at = expiry()
        row.context = context.model_dump(mode="json")
        row.revision += 1
        row.observed_at = now()
        row.expires_at = expiry()
        return evidence_id, finding_id


def capture_metric(
    kind: str, conversation_id: str, owner_id: int, result: SharedMetricResult
) -> str:
    """Save only the checked numeric contract, never a provider transcript."""
    evidence_id, _ = _save_evidence(
        kind,
        conversation_id,
        owner_id,
        "shared_metric",
        {"kind": "shared_metric", "result": result.model_dump(mode="json")},
        metric=result,
    )
    return evidence_id


def capture_records(
    kind: str, conversation_id: str, owner_id: int, page: DrilldownPage
) -> tuple[str, str | None]:
    """Preserve the exact filters and ordering behind a bounded record page."""
    scope = page.applied_scope
    descriptor = FindingDescriptor(
        kpi_key=page.definition.key,
        population=page.population,
        domain_ids=scope.resolved_domain_ids,
        domain_scope="direct",
        include_enterprise_shared=scope.include_enterprise_shared,
        include_unassigned=scope.include_unassigned,
        domain_id=scope.domain_id,
        bucket=cast(Literal["enterprise_shared", "unassigned"], scope.kind)
        if scope.kind in {"enterprise_shared", "unassigned"}
        else None,
        page_size=page.page_size,
        source_system_ids=page.source_system_ids,
        source_unassigned=page.source_unassigned,
    )
    next_page = page.page + 1 if page.page * page.page_size < page.total else None
    return _save_evidence(
        kind,
        conversation_id,
        owner_id,
        "maturity_records",
        {"kind": "maturity_records", "page": page.model_dump(mode="json")},
        finding=descriptor if next_page else None,
        next_page=next_page,
    )


def capture_checked_block(
    kind: str,
    conversation_id: str,
    owner_id: int,
    capability: str,
    block: dict[str, object],
) -> str:
    """Save a bounded typed explanation after its checked service has returned."""
    evidence_id, _ = _save_evidence(
        kind,
        conversation_id,
        owner_id,
        capability,
        {"kind": capability, "block": block},
    )
    return evidence_id


def issue_snapshot(issue: IssueDetail) -> dict[str, object]:
    """Retain checked issue facts, excluding executable action suggestions."""
    return {**issue.model_dump(mode="json"), "allowed_actions": []}


def capture_issue(
    conversation_id: str,
    owner_id: int,
    issue: IssueDetail,
    comment: object | None = None,
) -> str:
    """Recheck a read before giving it a durable identity in the existing receipt store."""
    with SessionLocal() as db:
        actor = db.get(User, owner_id)
        if actor is None:
            raise HTTPException(404, "Evidence not found")
        current = issue_service.read_issue(db, actor, issue.id)
        if issue_snapshot(current) != issue_snapshot(issue):
            raise HTTPException(409, "Evidence changed; refresh this investigation")
    if comment is not None:
        from app.comments.schemas import CommentResponse
        from app.comments.service import read_comment

        saved = CommentResponse.model_validate(comment)
        with SessionLocal() as db:
            actor = db.get(User, owner_id)
            if actor is None:
                raise HTTPException(404, "Evidence not found")
            current = read_comment(db, actor, saved.id)
            if (
                current.entity_type != "data_issue"
                or current.entity_id != issue.id
                or current.deleted_at is not None
                or current != saved
            ):
                raise HTTPException(409, "Comment evidence changed")
        evidence_id, _ = _save_evidence(
            "general",
            conversation_id,
            owner_id,
            "data_issue",
            {
                "kind": "data_issue",
                "block": issue_snapshot(issue),
                "comment": saved.model_dump(mode="json"),
            },
        )
        return evidence_id
    return capture_checked_block(
        "general", conversation_id, owner_id, "data_issue", issue_snapshot(issue)
    )


def capture_shared_metric_records(
    conversation_id: str, owner_id: int, page: SharedMetricRecordPage
) -> tuple[str, str | None]:
    """Save the checked numerator page and the exact filters needed for its next page."""
    finding = SharedMetricFindingDescriptor(
        metric_id=page.metric_id,
        domain_ids=page.requested_domain_ids or None,
        include_enterprise_shared=page.include_enterprise_shared,
        include_unassigned=page.include_unassigned,
        page_size=page.limit,
    )
    next_page = page.offset // page.limit + 2 if page.has_more else None
    return _save_evidence(
        "general",
        conversation_id,
        owner_id,
        "shared_metric_records",
        {"kind": "shared_metric_records", "block": page.model_dump(mode="json")},
        finding=finding if next_page else None,
        next_page=next_page,
    )


def evidence(
    kind: str,
    conversation_id: str,
    evidence_id: str,
    owner_id: int,
    *,
    _ancestors: frozenset[str] = frozenset(),
    _cache: dict[str, EvidenceEnvelope] | None = None,
) -> EvidenceEnvelope:
    """Reauthorize each receipt with the policy belonging to its resource capability."""
    if evidence_id in _ancestors or len(_ancestors) >= 16:
        raise HTTPException(409, "Invalid evidence ancestry")
    cache = {} if _cache is None else _cache
    if evidence_id in cache:
        return cache[evidence_id]
    with SessionLocal() as db:
        row = db.scalar(
            select(InvestigationEvidence)
            .join(
                Investigation,
                Investigation.id == InvestigationEvidence.investigation_id,
            )
            .where(
                InvestigationEvidence.id == evidence_id,
                InvestigationEvidence.owner_id == owner_id,
                Investigation.owner_id == owner_id,
                Investigation.assistant_kind.in_(
                    (kind, "general") if kind == "maturity" else (kind,)
                ),
                Investigation.conversation_id == conversation_id,
            )
        )
        if row is None:
            raise HTTPException(404, "Evidence not found")
        if row.expires_at <= now():
            raise HTTPException(410, "Evidence expired; refresh this investigation")
        actor = db.get(User, owner_id)
        if actor is None:
            raise HTTPException(404, "Evidence not found")
        if row.source_capability not in {
            "data_issue",
            "navigation_observation",
            "catalogue_observation",
            "composed_evidence",
        }:
            maturity_service.authorize_evaluation(actor)
        if kind == "general":
            _general_conversation_owned(db, conversation_id, owner_id)
        parents = []
        if "provenance" not in row.payload:
            from .composition import legacy_provenance, reauthorize_references

            # Typed historical IDs can be checked without inventing or persisting historical provenance.
            observed = legacy_provenance(
                row.source_capability, row.payload, row.observed_at
            )
            if observed is not None:
                reauthorize_references(db, actor, observed)
        if "provenance" in row.payload:
            from .composition import Provenance, reauthorize_references

            metadata = Provenance.model_validate(row.payload["provenance"])
            reauthorize_references(db, actor, metadata)
            parents = [
                evidence(
                    kind,
                    conversation_id,
                    parent,
                    owner_id,
                    _ancestors=_ancestors | {evidence_id},
                    _cache=cache,
                )
                for parent in metadata.parent_evidence_refs
            ]
            if metadata.completeness == "complete" and any(
                "provenance" not in parent.payload
                or Provenance.model_validate(parent.payload["provenance"]).completeness
                != "complete"
                for parent in parents
            ):
                raise HTTPException(409, "Incomplete supporting evidence")
        if row.source_capability in {"navigation_observation", "composed_evidence"}:
            from .composition import reauthorize_navigation, validate_comparison

            if actor.is_disabled:
                raise HTTPException(404, "Evidence not found")
            if row.source_capability == "navigation_observation":
                summary = reauthorize_navigation(db, actor, row.payload)
            else:
                claim = row.payload.get("comparison")
                if claim is not None and validate_comparison(
                    parents, NumericClaim.model_validate(claim)
                ) != row.payload.get("comparison_result"):
                    raise HTTPException(
                        409, "Evidence changed; refresh this investigation"
                    )
                summary = "Authorized composed supporting evidence; interpretations are not retrieved facts or verified business impact."
        elif row.source_capability == "catalogue_observation":
            from app.agent.catalogue_evidence import reauthorize

            summary = reauthorize(db, actor, row.payload)
        elif row.source_capability == "analysis_observation":
            from .composition import reauthorize_analysis

            summary = reauthorize_analysis(db, actor, row.payload)
        elif row.source_capability == "data_issue":
            # Private subjects and revoked participation must invalidate the saved payload itself.
            saved = IssueDetail.model_validate(row.payload["block"])
            try:
                current = issue_service.read_issue(db, actor, saved.id)
            except HTTPException as error:
                if error.status_code in {401, 403, 404}:
                    raise HTTPException(404, "Evidence not found") from None
                raise
            if issue_snapshot(current) != issue_snapshot(saved):
                raise HTTPException(409, "Evidence changed; refresh this investigation")
            if "comment" in row.payload:
                from app.comments.schemas import CommentResponse
                from app.comments.service import read_comment

                saved_comment = CommentResponse.model_validate(row.payload["comment"])
                current_comment = read_comment(db, actor, saved_comment.id)
                if (
                    current_comment.entity_type != "data_issue"
                    or current_comment.entity_id != saved.id
                    or current_comment.deleted_at is not None
                    or current_comment.body != saved_comment.body
                    or current_comment.author != saved_comment.author
                    or current_comment.row_version != saved_comment.row_version
                ):
                    raise HTTPException(409, "Comment evidence changed")
            summary = "Checked current Data Issue evidence is available."
        elif row.source_capability == "shared_metric":
            result = SharedMetricResult.model_validate(row.payload["result"])
            summary = metric_summary(result)
        elif row.source_capability == "maturity_records":
            page = DrilldownPage.model_validate(row.payload["page"])
            scope = page.applied_scope
            current = maturity_service.get_records(
                db,
                actor,
                page.definition.key,
                population=page.population,
                domain_ids=scope.resolved_domain_ids,
                domain_scope="direct",
                include_enterprise_shared=scope.include_enterprise_shared,
                include_unassigned=scope.include_unassigned,
                domain_id=scope.domain_id,
                bucket=cast(Literal["enterprise_shared", "unassigned"], scope.kind)
                if scope.kind in {"enterprise_shared", "unassigned"}
                else None,
                page=page.page,
                page_size=page.page_size,
                source_system_ids=page.source_system_ids,
                source_unassigned=page.source_unassigned,
            )
            if current.model_dump(exclude={"evaluation"}) != page.model_dump(
                exclude={"evaluation"}
            ):
                raise HTTPException(409, "Evidence changed; refresh this investigation")
            summary = f"{page.total} eligible records; page {page.page} contains {len(page.records)} records."
        elif row.source_capability == "maturity_explanation":
            from app.data_management_maturity import analysis
            from app.data_management_maturity.assistant_schemas import ExplanationBlock

            saved = ExplanationBlock.model_validate(row.payload["block"]).data
            current = analysis.explain_record(
                db,
                actor,
                saved.definition.key,
                saved.entity.entity_id,
                offset=saved.evidence_pagination.offset,
                limit=saved.evidence_pagination.limit,
            )
            if current.model_dump(exclude={"evaluation"}) != saved.model_dump(
                exclude={"evaluation"}
            ):
                raise HTTPException(409, "Evidence changed; refresh this investigation")
            summary = f"Checked explanation for {saved.entity.entity_type} {saved.entity.entity_id}."
        elif row.source_capability == "shared_metric_records":
            saved_page = SharedMetricRecordPage.model_validate(row.payload["block"])
            current = list_metric_records(
                db,
                actor,
                saved_page.metric_id,
                domain_ids=saved_page.requested_domain_ids or None,
                include_enterprise_shared=saved_page.include_enterprise_shared,
                include_unassigned=saved_page.include_unassigned,
                offset=saved_page.offset,
                limit=saved_page.limit,
            )
            if current.model_dump(exclude={"evaluated_at"}) != saved_page.model_dump(
                exclude={"evaluated_at"}
            ):
                raise HTTPException(409, "Evidence changed; refresh this investigation")
            summary = (
                f"{saved_page.total} matching records; {len(saved_page.records)} shown."
            )
        else:
            summary = "Checked investigation evidence is available."
        envelope = EvidenceEnvelope(
            evidence_id=row.id,
            source_capability=row.source_capability,
            observed_at=row.observed_at,
            expires_at=row.expires_at,
            payload=row.payload,
            summary=summary,
        )
        cache[evidence_id] = envelope
        return envelope


def continue_records(
    conversation_id: str, reference: str, owner_id: int, kind: str = "maturity"
) -> ContinuationPage:
    """Advance one live checked query with an opaque, owner-bound cursor."""
    with SessionLocal() as db, db.begin():
        row = db.scalar(
            select(InvestigationFindingSet)
            .join(
                Investigation,
                Investigation.id == InvestigationFindingSet.investigation_id,
            )
            .where(
                InvestigationFindingSet.id == reference,
                InvestigationFindingSet.owner_id == owner_id,
                Investigation.owner_id == owner_id,
                Investigation.assistant_kind.in_(
                    (kind, "general") if kind == "maturity" else (kind,)
                ),
                Investigation.conversation_id == conversation_id,
            )
            .with_for_update()
        )
        if row is None:
            raise HTTPException(404, "Continuation not found")
        if row.expires_at <= now():
            raise HTTPException(410, "Continuation expired; refresh this investigation")
        actor = db.get(User, owner_id)
        if actor is None:
            raise HTTPException(404, "Continuation not found")
        maturity_service.authorize_evaluation(actor)
        if row.descriptor.get("kind") == "shared_metric_records":
            if kind != "general":
                raise HTTPException(404, "Continuation not found")
            metric_descriptor = SharedMetricFindingDescriptor.model_validate(
                row.descriptor
            )
            page = list_metric_records(
                db,
                actor,
                metric_descriptor.metric_id,
                domain_ids=metric_descriptor.domain_ids,
                include_enterprise_shared=metric_descriptor.include_enterprise_shared,
                include_unassigned=metric_descriptor.include_unassigned,
                offset=(row.next_page - 1) * metric_descriptor.page_size,
                limit=metric_descriptor.page_size,
            )
            more = page.has_more
        else:
            descriptor = FindingDescriptor.model_validate(row.descriptor)
            page = maturity_service.get_records(
                db,
                actor,
                descriptor.kpi_key,
                **descriptor.model_dump(exclude={"kind", "kpi_key"}),
                page=row.next_page,
            )
            more = page.page * page.page_size < page.total
        row.next_page += 1
        return ContinuationPage(
            page=page,
            continuation_ref=reference if more else None,
        )


def validate_claim(
    claim: NumericClaim,
    result: SharedMetricResult,
    right_result: SharedMetricResult | None = None,
) -> bool:
    """Compare exact counts or exact ratios, never rounded display percentages."""

    def operands(measurement: SharedMetricResult) -> dict[str, int | Fraction]:
        values: dict[str, int | Fraction] = {
            "numerator": measurement.numerator,
            "denominator": measurement.denominator,
            **measurement.breakdowns,
        }
        if measurement.denominator:
            values["percentage"] = Fraction(
                measurement.numerator * 100, measurement.denominator
            )
        return values

    left_values = operands(result)
    right_values = operands(right_result or result)
    if claim.left_key not in left_values or claim.right_key not in right_values:
        raise ValueError("Claim references unavailable measurement")
    left, right = left_values[claim.left_key], right_values[claim.right_key]
    return {
        "gt": left > right,
        "gte": left >= right,
        "eq": left == right,
        "lte": left <= right,
        "lt": left < right,
    }[claim.operator]


def validate_stored_claim(
    kind: str, conversation_id: str, owner_id: int, claim: NumericClaim
) -> bool:
    """Bind a comparison to a currently authorized, unexpired evidence ID."""
    receipt = evidence(kind, conversation_id, claim.evidence_id, owner_id)
    if receipt.source_capability != "shared_metric":
        raise ValueError("Claim must reference a checked shared metric")
    result = SharedMetricResult.model_validate(receipt.payload["result"])
    right_result = None
    if claim.right_evidence_id is not None:
        right = evidence(kind, conversation_id, claim.right_evidence_id, owner_id)
        if right.source_capability != "shared_metric":
            raise ValueError("Claim must reference a checked shared metric")
        right_result = SharedMetricResult.model_validate(right.payload["result"])
    return validate_claim(claim, result, right_result)


def metric_summary(result: SharedMetricResult) -> str:
    """Render exact metric facts independently of model arithmetic."""
    from app.data_management_maturity.metric_catalogue import BY_ID

    name = BY_ID[result.metric_id].display_name
    value = (
        "Not applicable — no eligible entities"
        if result.denominator == 0
        else f"{result.percentage}%"
    )
    return f"{name}: {result.numerator} of {result.denominator} eligible entities; {value}."
