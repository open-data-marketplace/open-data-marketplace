"""Owner-bound composition, resource replay and safe receipt metadata (no database required)."""

import asyncio
import json
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.investigations import composition, orchestration, service
from app.investigations.contracts import InvestigationContext, NumericClaim
from app.investigations.model import Investigation, InvestigationEvidence
from app.users.model import User
from tests.investigations.test_investigation_contract import metric
from tests.mcp.test_mcp_data_quality_insights import (
    low_quality_catalog as low_quality_catalog,
)
from tests.mcp.test_mcp_quality_issue_navigation import check


@pytest.fixture
def receipts(monkeypatch):
    """Fake only storage; retain source authorization, capture, limits and ancestry validation."""
    owner = User(id=7, role="admin", is_disabled=False)
    root = SimpleNamespace(
        id="investigation",
        owner_id=7,
        conversation_id="conversation",
        assistant_kind="maturity",
        context=InvestigationContext().model_dump(mode="json"),
        revision=1,
    )
    rows = {}
    db = MagicMock()

    def scalar(statement):
        # Enforce the actual query's owner/conversation filters rather than return every saved row.
        params = statement.compile().params
        entity = statement.column_descriptions[0].get("entity")
        if entity is Investigation:
            return (
                root
                if params.get("owner_id_1") == 7
                and params.get("conversation_id_1") == "conversation"
                else None
            )
        if entity is InvestigationEvidence:
            assert params["owner_id_1"] == params["owner_id_2"]
            row = rows.get(params["id_1"])
            return (
                row
                if row
                and row.owner_id == params["owner_id_1"]
                and params["conversation_id_1"] == "conversation"
                else None
            )
        return 10

    def scalars(statement):
        # Parent persistence also binds every ancestor to the same owning investigation.
        params = statement.compile().params
        assert params["owner_id_1"] == 7 and params["investigation_id_1"] == root.id
        return [
            rows[key]
            for key in params["id_1"]
            if key in rows
            and rows[key].owner_id == 7
            and rows[key].investigation_id == root.id
        ]

    db.scalar.side_effect = scalar
    db.scalars.side_effect = scalars
    db.get.return_value = owner
    db.add.side_effect = lambda row: rows.__setitem__(row.id, row)
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(service, "SessionLocal", lambda: manager)
    return SimpleNamespace(rows=rows, db=db, owner=owner, investigation=root)


def capture(value=None):
    """Existing metric capture remains the authoritative numeric receipt entry point."""
    return service.capture_metric(
        "maturity", "conversation", 7, value or metric(1, 2, "50.0")
    )


def test_metadata_preserves_existing_result_and_definition(receipts):
    result = metric(1, 2, "50.0")
    ref = capture(result)
    payload = receipts.rows[ref].payload
    assert payload["result"] == result.model_dump(mode="json")
    meta = composition.Provenance.model_validate(payload["provenance"])
    assert (meta.source_tool, meta.definition_id, meta.definition_version) == (
        "data_management_get_metric",
        result.metric_id,
        result.definition_version,
    )
    assert (
        meta.classification == "authoritative_calculation"
        and meta.selectors.domain_ids == [1]
    )
    assert meta.completeness == "complete" and meta.same_snapshot is False


def test_parent_links_inherit_expiry_and_are_reauthorized(receipts):
    left, right = capture(), capture(metric(2, 2, "100.0"))
    receipts.rows[left].expires_at = service.now() + timedelta(minutes=2)
    child = composition.compose("maturity", "conversation", 7, [left, right])
    row = receipts.rows[child]
    assert row.expires_at <= receipts.rows[left].expires_at
    meta = composition.Provenance.model_validate(row.payload["provenance"])
    assert (
        meta.parent_evidence_refs == [left, right]
        and meta.coverage_scope == "supporting_evidence_only"
    )
    assert child in receipts.investigation.context["evidence_refs"]
    assert service.evidence("maturity", "conversation", child, 7).evidence_id == child


@pytest.mark.parametrize("partial", ["partial", "unknown"])
def test_partial_evidence_cannot_be_promoted_to_complete(receipts, partial):
    first = capture(metric(1, 2, "50.0").model_copy(update={"completeness": partial}))
    child = composition.compose("maturity", "conversation", 7, [first, capture()])
    assert receipts.rows[child].payload["provenance"]["completeness"] == "partial"
    receipts.rows[child].payload["provenance"]["completeness"] = "complete"
    with pytest.raises(HTTPException, match="Incomplete"):
        service.evidence("maturity", "conversation", child, 7)


def test_legacy_history_is_not_backfilled(receipts):
    first = capture()
    receipts.rows[first].payload.pop("provenance")
    child = composition.compose("maturity", "conversation", 7, [first, capture()])
    assert "provenance" not in receipts.rows[first].payload
    assert receipts.rows[child].payload["provenance"]["completeness"] == "partial"


@pytest.mark.parametrize("mode", ["owner", "conversation", "unknown"])
def test_foreign_or_guessed_parent_is_rejected_before_writing(receipts, mode):
    parent = capture()
    if mode == "owner":
        receipts.rows[parent].owner_id = 8
    if mode == "unknown":
        parent = str(uuid4())
    before = set(receipts.rows)
    with pytest.raises(HTTPException) as caught:
        composition.compose(
            "maturity",
            "foreign" if mode == "conversation" else "conversation",
            7,
            [parent],
        )
    assert caught.value.status_code == 404 and set(receipts.rows) == before


def test_duplicate_excessive_and_detached_parents_are_rejected(receipts):
    parent = capture()
    for refs in ([parent, parent], [str(uuid4()) for _ in range(9)], []):
        with pytest.raises(HTTPException) as caught:
            composition.compose("maturity", "conversation", 7, refs)
        assert caught.value.status_code == 422
    receipts.investigation.context["evidence_refs"] = []
    with pytest.raises(HTTPException):
        composition.compose("maturity", "conversation", 7, [parent])


@pytest.mark.parametrize("change", ["expired", "revoked", "cycle"])
def test_parent_expiry_revocation_and_cycle_invalidate_child(
    receipts, monkeypatch, change
):
    parent = capture()
    child = composition.compose("maturity", "conversation", 7, [parent])
    if change == "expired":
        receipts.rows[parent].expires_at = service.now() - timedelta(seconds=1)
    elif change == "revoked":

        def deny(_actor):
            raise HTTPException(403, "Private diagnostic")

        monkeypatch.setattr(service.maturity_service, "authorize_evaluation", deny)
    else:
        receipts.rows[parent].payload["provenance"]["parent_evidence_refs"] = [child]
    with pytest.raises(HTTPException):
        service.evidence("maturity", "conversation", child, 7)


def test_exact_comparison_and_self_reference_guard(receipts):
    left, right = capture(metric(1, 3, "33.3")), capture(metric(1, 2, "50.0"))
    claim = NumericClaim(
        evidence_id=left,
        right_evidence_id=right,
        left_key="percentage",
        right_key="percentage",
        operator="lt",
    )
    child = composition.compose(
        "maturity", "conversation", 7, [left, right], comparison=claim
    )
    assert receipts.rows[child].payload["comparison_result"] is True
    assert service.evidence("maturity", "conversation", child, 7)
    receipts.rows[child].payload["comparison"]["evidence_id"] = child
    with pytest.raises(HTTPException):
        service.evidence("maturity", "conversation", child, 7)


def test_incompatible_versions_types_and_units_fail(receipts):
    first = capture()
    version = capture(
        metric(1, 2, "50.0").model_copy(update={"definition_version": "2.0.0"})
    )
    with pytest.raises(HTTPException, match="Incompatible"):
        composition.compose("maturity", "conversation", 7, [first, version])
    other = capture(
        metric(1, 2, "50.0").model_copy(
            update={"metric_id": "cde.configured_quality_coverage_pct"}
        )
    )
    claim = NumericClaim(
        evidence_id=first,
        right_evidence_id=other,
        left_key="percentage",
        right_key="percentage",
        operator="eq",
    )
    with pytest.raises(HTTPException, match="Incompatible"):
        composition.compose(
            "maturity", "conversation", 7, [first, other], comparison=claim
        )
    second = capture()
    claim = claim.model_copy(
        update={"right_evidence_id": second, "left_key": "numerator"}
    )
    with pytest.raises(HTTPException, match="units"):
        composition.compose(
            "maturity", "conversation", 7, [first, second], comparison=claim
        )


def test_mixed_scope_and_interpretation_are_not_complete_facts(receipts):
    first = capture()
    second = capture(
        metric(1, 2, "50.0").model_copy(update={"resolved_domain_ids": [2]})
    )
    child = composition.compose(
        "maturity",
        "conversation",
        7,
        [first, second],
        interpretation="cross_domain_comparison",
    )
    payload = receipts.rows[child].payload
    assert payload["provenance"]["classification"] == "agent_interpretation"
    assert payload["provenance"]["completeness"] == "partial"
    assert (
        payload["interpretation_code"] == "cross_domain_comparison"
        and "text" not in payload
    )


def test_existing_store_byte_and_count_limits_remain_enforced(receipts):
    with pytest.raises(HTTPException):
        service._save_evidence(
            "maturity", "conversation", 7, "untrusted", {"raw": "x" * 40_000}
        )
    receipts.investigation.context = InvestigationContext(
        evidence_refs=[str(uuid4()) for _ in range(32)]
    ).model_dump(mode="json")
    with pytest.raises(HTTPException, match="limit reached"):
        capture()
    assert not receipts.rows


def test_navigation_fingerprint_retains_no_raw_content_and_detects_change(
    receipts, monkeypatch
):
    from app.mcp import navigation

    checked = check(name="PRIVATE_SOURCE_TEXT", definition="PRIVATE_RULE")
    listing = MagicMock(return_value=SimpleNamespace(items=[checked], total=1))
    monkeypatch.setattr(navigation.quality, "list_checks", listing)
    ref = composition.capture_navigation(
        "maturity",
        "conversation",
        7,
        "data_quality_list_checks",
        composition.Selectors(data_asset_id=10),
    )
    payload = receipts.rows[ref].payload
    assert "PRIVATE_SOURCE_TEXT" not in json.dumps(
        payload
    ) and "PRIVATE_RULE" not in json.dumps(payload)
    assert "items" not in payload and payload["provenance"]["selectors"]["limit"] == 20
    assert service.evidence("maturity", "conversation", ref, 7)
    listing.return_value = SimpleNamespace(
        items=[checked.model_copy(update={"name": "Changed"})], total=1
    )
    with pytest.raises(HTTPException, match="changed"):
        service.evidence("maturity", "conversation", ref, 7)


def test_navigation_parent_must_produce_requested_identity(receipts, monkeypatch):
    from app.mcp import navigation

    monkeypatch.setattr(
        navigation.quality,
        "list_checks",
        lambda *_a, **_k: SimpleNamespace(items=[], total=0),
    )
    with pytest.raises(HTTPException, match="does not produce"):
        composition.capture_navigation(
            "maturity",
            "conversation",
            7,
            "data_quality_list_checks",
            composition.Selectors(data_asset_id=10),
            parents=[capture()],
        )


def test_secret_arguments_are_rejected_and_scope_is_normalized():
    for field in ("query", "token", "authorization", "prompt", "sql", "actor_id"):
        with pytest.raises(ValidationError):
            composition.Selectors.model_validate({field: "SECRET"})
    assert composition.Selectors(domain_ids=[2, 1, 2]).domain_ids == [1, 2]


def test_final_disclosure_reauthorizes_and_composes_selected_receipts(receipts):
    first, second = capture(), capture()
    child = asyncio.run(
        orchestration.finalize_receipts(
            "maturity", "conversation", 7, [first, second, first]
        )
    )
    assert child in receipts.rows
    assert receipts.rows[child].payload["provenance"]["parent_evidence_refs"] == [
        first,
        second,
    ]
    receipts.rows[first].expires_at = service.now() - timedelta(seconds=1)
    with pytest.raises(HTTPException):
        asyncio.run(
            orchestration.finalize_receipts(
                "maturity", "conversation", 7, [first, second]
            )
        )


def test_quality_observation_reuses_actual_query_and_detects_changed_facts(
    receipts, low_quality_catalog
):
    from app.mcp import data_quality_insights as insights

    data = insights.ProductsWithLowQualityInput(domain_ids=[1], limit=1)
    page = insights.get_data_products_with_low_quality(
        receipts.db, receipts.owner, data
    )
    ref = composition.capture_analysis(
        "maturity", "conversation", 7, "data_product_list_low_quality", data, page
    )
    payload = receipts.rows[ref].payload
    assert payload["provenance"]["completeness"] == "partial"
    assert payload["read_selector"]["maximum_score"] == "80"
    assert "Critical numeric" not in json.dumps(payload)
    assert service.evidence("maturity", "conversation", ref, 7)
    low_quality_catalog[1].score = 1
    with pytest.raises(HTTPException, match="changed"):
        service.evidence("maturity", "conversation", ref, 7)


def test_context_observation_records_root_identity_and_rechecks_policy(
    receipts, monkeypatch
):
    from app.data_management_maturity import analysis
    from app.data_management_maturity.schemas import GovernanceContext
    from app.mcp.maturity_schemas import GetGovernanceContextInput
    from tests.data_management_maturity.test_maturity_assistant import (
        attributed,
        evaluation,
        explanation,
    )

    result = GovernanceContext(
        entity=explanation().entity,
        authorization_scope="enterprise",
        applied_scope=attributed(),
        evaluation=evaluation(),
        sections=[],
    )
    request = GetGovernanceContextInput(entity_type="data_product", entity_id=42)
    ref = composition.capture_analysis(
        "maturity",
        "conversation",
        7,
        "data_management_get_governance_context",
        request,
        result,
    )
    monkeypatch.setattr(analysis, "get_governance_context", lambda *_a, **_k: result)
    receipt = service.evidence("maturity", "conversation", ref, 7)
    meta = composition.Provenance.model_validate(receipt.payload["provenance"])
    assert meta.classification == "retrieved_fact" and meta.completeness == "partial"
    assert [(r.entity_type, r.entity_id) for r in meta.produced_entities] == [
        ("data_product", 42)
    ]

    def revoked(*_a, **_k):
        raise HTTPException(404, "hidden")

    monkeypatch.setattr(analysis, "get_governance_context", revoked)
    with pytest.raises(HTTPException):
        service.evidence("maturity", "conversation", ref, 7)
