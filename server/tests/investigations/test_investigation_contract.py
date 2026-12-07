"""Deterministic investigation rules that do not require a database reset."""

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import cast
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from agents import Model
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.agent.admission import GenerationAdmission
from app.agent.service import validate_answer
from app.agent.settings import AgentSettings
from app.agent.tools import AgentContext
from app.business_values.enums import (
    BusinessValueSource,
    Category,
    Frequency,
    Impact,
    ValueType,
)
from app.business_values.schemas import BusinessValueCreate
from app.data_management_maturity import assistant
from app.data_management_maturity.assistant import validate_output
from app.data_management_maturity.assistant_schemas import (
    MaturityAssistantRequest,
    MaturityAssistantScope,
    SharedMetricBlock,
)
from app.data_management_maturity.assistant_tools import (
    AssistantIdentity,
    MaturityAgentContext,
)
from app.data_management_maturity.metric_measurement import SharedMetricResult
from app.data_management_maturity.queries import meaningful_business_value
from app.data_management_maturity.schemas import EvaluationMetadata, ResolvedFilters
from app.investigations import service
from app.investigations.contracts import (
    InvestigationContext,
    InvestigationScope,
    NumericClaim,
    SelectedEntity,
)


def metric(
    numerator: int, denominator: int, percentage: str | None
) -> SharedMetricResult:
    """Supply exact counts independently of any model-generated wording."""
    return SharedMetricResult(
        metric_id="data_product.registered_reuse_pct",
        evaluated_at=datetime.now(UTC),
        requested_domain_ids=[1],
        resolved_domain_ids=[1],
        include_enterprise_shared=False,
        include_unassigned=False,
        lifecycle_filters=["published"],
        numerator=numerator,
        denominator=denominator,
        percentage=Decimal(percentage) if percentage is not None else None,
        measurement_status="measured" if denominator else "not_applicable",
        completeness="complete",
        breakdowns={"two_or_more_consumers": numerator},
    )


def test_scope_precedence_and_directory_clarification():
    """A page change cannot erase an established Customer investigation."""
    customer = InvestigationScope(domain_ids=[1])
    finance = InvestigationScope(domain_ids=[2])
    context = InvestigationContext(explicit_scope=customer, page_context=finance)
    assert service.effective_scope(context) == customer
    assert service.effective_scope(context, finance) == finance
    assert (
        service.scope_from_question(
            "Product reuse for Customer", {1: "Customer", 2: "Finance"}
        )
        == customer
    )
    all_domains = service.scope_from_question(
        "Now switch to all domains", {1: "Customer"}
    )
    assert all_domains is not None and all_domains.domain_ids is None
    with pytest.raises(ValueError, match="Which Data Domain"):
        service.scope_from_question("Show reuse in Unknown domain", {1: "Customer"})


def test_exact_numeric_claims_reject_inverted_comparisons():
    """The higher exact ratio wins even if display rounding is identical."""
    higher = metric(2, 3, "66.7")
    lower = metric(1, 2, "50.0")
    claim = NumericClaim(
        evidence_id="left",
        right_evidence_id="right",
        left_key="percentage",
        right_key="percentage",
        operator="lt",
    )
    assert service.validate_claim(claim, higher, lower) is False
    assert (
        service.validate_claim(
            claim.model_copy(update={"operator": "gt"}), higher, lower
        )
        is True
    )
    with pytest.raises(ValueError, match="no percentage|unavailable measurement"):
        service.validate_claim(claim, metric(0, 0, None), lower)


def test_scope_switch_invalidates_selection_and_rejects_stale_revision(monkeypatch):
    """A new enterprise population cannot reuse a Customer Product selection."""
    previous = InvestigationContext(
        explicit_scope=InvestigationScope(domain_ids=[1]),
        selected_entity=SelectedEntity(entity_type="data_product", entity_id=42),
        active_finding_set="finding-old",
        evidence_refs=["evidence-old"],
        continuation_state={"finding-old": 2},
    )
    row = SimpleNamespace(
        revision=3,
        context=previous.model_dump(mode="json"),
        observed_at=None,
        expires_at=None,
    )
    db = MagicMock()
    db.scalar.return_value = row
    manager = MagicMock()
    manager.__enter__.return_value = db
    db.begin.return_value.__enter__.return_value = db
    monkeypatch.setattr(service, "SessionLocal", lambda: manager)
    switched, revision = service.switch_scope(
        "maturity",
        "conversation",
        7,
        3,
        InvestigationScope(
            domain_ids=None, include_enterprise_shared=True, include_unassigned=True
        ),
    )
    assert revision == 4
    assert switched.selected_entity is None and switched.active_finding_set is None
    assert switched.evidence_refs == ["evidence-old"]
    with pytest.raises(HTTPException) as stale:
        service.switch_scope(
            "maturity", "conversation", 7, 3, InvestigationScope(domain_ids=[2])
        )
    assert stale.value.status_code == 409


def test_bounded_evidence_rejected_before_storage():
    """Unrestricted transcripts never reach ordinary application persistence."""
    with pytest.raises(HTTPException) as caught:
        service._save_evidence(
            "maturity", "conversation", 1, "shared_metric", {"text": "x" * 40_000}
        )
    assert caught.value.status_code == 422


def test_expired_or_unknown_evidence_never_returns_saved_payload(monkeypatch):
    """An opaque reference has no contents after expiry or for a foreign owner."""
    from datetime import timedelta

    row = SimpleNamespace(expires_at=service.now() - timedelta(seconds=1))
    db = MagicMock()
    db.scalar.return_value = row
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(service, "SessionLocal", lambda: manager)
    with pytest.raises(HTTPException) as expired:
        service.evidence("maturity", "conversation", "receipt", 7)
    assert expired.value.status_code == 410
    db.scalar.return_value = None
    with pytest.raises(HTTPException) as unknown:
        service.evidence("maturity", "conversation", "receipt", 7)
    assert unknown.value.status_code == 404


def test_permission_revocation_blocks_saved_evidence(monkeypatch):
    """An old receipt cannot bypass the person's current maturity grant."""
    from datetime import timedelta

    db = MagicMock()
    db.scalar.return_value = SimpleNamespace(
        expires_at=service.now() + timedelta(hours=1), source_capability="shared_metric"
    )
    db.get.return_value = SimpleNamespace(id=7)
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(service, "SessionLocal", lambda: manager)

    def revoked(_actor):
        raise HTTPException(403, "Maturity access revoked")

    monkeypatch.setattr(service.maturity_service, "authorize_evaluation", revoked)
    with pytest.raises(HTTPException) as caught:
        service.evidence("maturity", "conversation", "old-receipt", 7)
    assert caught.value.status_code == 403


def test_maturity_and_general_answers_replace_model_numeric_prose():
    """An inverted percentage assertion cannot pass through either renderer."""
    result = metric(2, 3, "66.7")
    block = SharedMetricBlock(data=result, evidence_id="stable-id")
    maturity_state = cast(
        MaturityAgentContext,
        SimpleNamespace(
            failed=False,
            blocks={"evidence-1": block},
            settings=SimpleNamespace(max_answer_characters=20000),
        ),
    )
    output = validate_output(
        {
            "answer": "This is 33.3%, below 50%.",
            "needs_clarification": False,
            "suggested_questions": [],
            "evidence_refs": ["evidence-1"],
        },
        maturity_state,
    )
    assert output.answer == service.metric_summary(result)
    general_state = cast(
        AgentContext,
        SimpleNamespace(
            sources={},
            issue_lookup_attempted=False,
            settings=SimpleNamespace(max_answer_characters=20000),
            metric_evidence=[("stable-id", result)],
        ),
    )
    assert validate_answer(
        "This is 33.3%, below 50%.", general_state
    ) == service.metric_summary(result)


def test_maturity_narrative_failure_keeps_authorized_metric_evidence(monkeypatch):
    """A checked receipt remains visible when final provider generation fails."""
    result = metric(2, 3, "66.7")
    timestamp = datetime.now(UTC)
    filters = ResolvedFilters(
        requested_domain_ids=[1],
        resolved_domain_ids=[1],
        domain_scope="direct",
        include_enterprise_shared=False,
        include_unassigned=False,
        kpi_keys=[],
    )
    evaluation = EvaluationMetadata(
        evaluation_started_at=timestamp,
        evaluation_completed_at=timestamp,
        effective_contract_date=timestamp.date(),
    )
    monkeypatch.setattr(assistant, "initialize", lambda *_: (filters, {}, evaluation))
    monkeypatch.setattr(assistant, "reauthorize", lambda *_: None)
    monkeypatch.setattr(
        service, "load_or_create", lambda *_args, **_kwargs: (InvestigationContext(), 1)
    )
    monkeypatch.setattr(service, "capture_metric", lambda *_: str(uuid4()))
    monkeypatch.setattr(service, "evidence", lambda *_: SimpleNamespace())

    async def immediate_offload(call):
        return call()

    monkeypatch.setattr(assistant, "offload", immediate_offload)
    monkeypatch.setattr(assistant.orchestration, "offload", immediate_offload)

    async def failed_generation(*_args, **kwargs):
        kwargs["context"].register(SharedMetricBlock(data=result))
        raise RuntimeError("provider failed")

    monkeypatch.setattr(assistant.Runner, "run", failed_generation)
    request = MaturityAssistantRequest(
        message="Product reuse", scope=MaturityAssistantScope(domain_ids=[1])
    )
    response = asyncio.run(
        assistant.respond(
            request,
            AssistantIdentity(7, "test-session"),
            AgentSettings(),
            cast(Model, "test-model"),
            cast(GenerationAdmission, SimpleNamespace(remaining_seconds=lambda: 10)),
        )
    )
    assert response.status == "partial"
    assert response.blocks[0].kind == "shared_metric"
    assert service.metric_summary(result) in response.answer
    assert "explanation could not be completed" in response.answer


def test_qualitative_description_needs_no_amount():
    """Ordinary benefit fields may accompany a narrative without imposing a numeric estimate."""
    value = BusinessValueCreate(
        name="Expected business value",
        value_type=ValueType.QUALITATIVE,
        category=Category.OTHER,
        frequency=Frequency.ONE_OFF,
        impact=Impact.MEDIUM,
        source=BusinessValueSource.MANUAL,
        description="Faster decisions for the Customer team",
        estimated_value=None,
        unit=None,
    )
    assert value.description == "Faster decisions for the Customer team"
    assert value.estimated_value is None
    predicate = str(meaningful_business_value().compile(dialect=postgresql.dialect()))
    assert "business_value.description" in predicate
