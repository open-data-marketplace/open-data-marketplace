"""Rollback-only Asset evidence, real MySQL relationships and query/read-only bounds."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, select

from app.assets.model import Asset
from app.business_terms.asset_mapping import BusinessTermAssetMapping
from app.core.database.session import engine
from app.critical_data_elements.enums import CDEStatus, Criticality
from app.critical_data_elements.model import CriticalDataElement
from app.data_issues.model import DataIssue, DataIssueSubject
from app.data_quality import hierarchy
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.mcp.asset_quality import AssetQualityInput, read_asset_quality
from tests.core.test_access_modes_mysql import catalogue as catalogue
from tests.data_quality.test_data_quality_hierarchy_mysql import tree as tree
from tests.investigations.test_unified_native_reads_mysql import (
    native_world as native_world,
)
from tests.mcp.test_mcp_quality_issue_navigation_mysql import (
    quality_world as quality_world,
)
from tests.mcp.test_mcp_quality_issue_navigation_mysql import ready
from tests.mcp.test_mcp_relationships_mysql import term
from tests.mcp.test_mcp_relationships_mysql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database; run sequentially",
)


def make_check(
    db,
    asset,
    outcome: str | None = "pass",
    *,
    critical=False,
    age=0,
    status="active",
    execution_status="completed",
    weight=1,
):
    # Synthetic observations retain ingestion's current marker and explicit execution lifecycle.
    check = DataQualityCheck(
        asset_id=asset.id,
        name="Checked rule",
        severity="critical" if critical else "medium",
        weight=Decimal(weight),
        status=status,
        provider="local",
        freshness_interval_hours=24,
    )
    db.add(check)
    db.flush()
    if outcome is not None:
        at = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=age)
        run = DataQualityExecution(
            execution_status=execution_status,
            started_at=at,
            completed_at=at,
            error_message="PRIVATE_DIAGNOSTIC",
        )
        db.add(run)
        db.flush()
        db.add(
            DataQualityResult(
                check_id=check.id,
                execution_id=run.id,
                outcome=outcome,
                executed_at=at,
                record_status="current",
                measured_value=Decimal(0),
                threshold_json={"minimum": 90},
            )
        )
        db.flush()
    return check


@pytest.fixture
def asset_world(world):
    # Existing schema and rollback isolation are shared with relationship/security regressions.
    ready(
        DataQualityCheck, DataQualityExecution, DataQualityResult, DataQualityAssessment
    )
    asset = Asset(name="Asset evidence", asset_type_id=world.asset_type.id)
    world.db.add(asset)
    world.db.flush()
    return world, asset


@pytest.mark.parametrize(
    "outcome,critical,age,status,execution,score,rag,state",
    [
        (None, False, 0, "active", "completed", None, "unknown", "never_executed"),
        ("pass", False, 0, "active", "completed", 100, "green", "evaluated"),
        ("warn", False, 0, "active", "completed", 50, "red", "evaluated"),
        ("fail", True, 0, "active", "completed", 0, "red", "evaluated"),
        ("error", False, 0, "active", "completed", None, "unknown", "error"),
        ("pass", False, 48, "active", "completed", None, "unknown", "stale"),
        (
            "pass",
            False,
            0,
            "active",
            "running",
            None,
            "unknown",
            "execution_incomplete",
        ),
        ("pass", False, 0, "active", "failed", None, "unknown", "error"),
        (
            "fail",
            True,
            0,
            "inactive",
            "completed",
            None,
            "unknown",
            "evaluated",
        ),
    ],
)
def test_authoritative_states(
    asset_world, outcome, critical, age, status, execution, score, rag, state
):
    w, asset = asset_world
    check = make_check(
        w.db,
        asset,
        outcome,
        critical=critical,
        age=age,
        status=status,
        execution_status=execution,
    )
    result = read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))
    assert result.quality.score == score and result.quality.rag_status == rag
    assert (
        result.quality.model_dump()
        == hierarchy.read_asset_aggregate(w.db, asset.id, limit=20).model_dump()
    )
    assert result.checks.items[0].evidence_state == state
    assert result.checks.items[0].check.id == check.id
    assert result.checks.items[0].source == "direct"
    assert "PRIVATE_DIAGNOSTIC" not in result.model_dump_json()
    assert result.coverage is not None
    assert result.coverage.never_executed_checks == (1 if outcome is None else 0)


def test_high_score_critical_override_and_amber(asset_world):
    # Preserve authoritative RAG rather than inferring health from a high numeric score.
    w, asset = asset_world
    make_check(w.db, asset, "pass", weight=99)
    failing = make_check(w.db, asset, "fail", critical=True)
    result = read_asset_quality(
        w.db, w.admin, AssetQualityInput(asset_id=asset.id, limit=1)
    )
    assert result.quality.score == 99 and result.quality.rag_status == "red"
    assert result.status_reason == "critical_failure"
    assert result.checks.items[0].check.id == failing.id
    assert result.checks.has_more and not result.complete
    failing.severity = "medium"
    failing.weight = Decimal(10)
    w.db.flush()
    assert (
        read_asset_quality(
            w.db, w.admin, AssetQualityInput(asset_id=asset.id)
        ).quality.rag_status
        == "amber"
    )


def test_empty_asset_and_optional_sections(asset_world):
    w, asset = asset_world
    result = read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))
    assert result.quality.score is None and not result.monitored
    assert result.coverage is not None
    assert result.coverage.configured_checks == 0
    assert result.checks.total == 0 and result.history.results.total == 0
    assert result.asset.data_domain_id is None and result.asset.source_system_id is None
    result = read_asset_quality(
        w.db,
        w.admin,
        AssetQualityInput(
            asset_id=asset.id,
            include_checks=False,
            include_history=False,
            include_coverage=False,
            include_issues=False,
        ),
    )
    assert result.coverage is None and result.checks.availability == "not_requested"
    assert (
        result.history.availability == "not_requested" and result.issues.total is None
    )


def test_history_pagination_and_no_sibling_leak(quality_world):
    w, assets, checks, runs, _ = quality_world
    first = read_asset_quality(
        w.db, w.admin, AssetQualityInput(asset_id=assets[0].id, limit=1)
    )
    assert first.history.results.total == 2, first.history.model_dump_json()
    assert first.history.results.next_offset is not None
    second = read_asset_quality(
        w.db,
        w.admin,
        AssetQualityInput(
            asset_id=assets[0].id, limit=1, offset=first.history.results.next_offset
        ),
    )
    assert first.history.results.total == 2 and first.history.results.has_more
    assert (
        second.history.results.items[0].result.id
        != first.history.results.items[0].result.id
    )
    assert {
        r.result.check_id
        for r in first.history.results.items + second.history.results.items
    } == {checks[0].id}
    assert first.checks.items[0].check.latest_result is not None
    assert first.checks.items[0].check.latest_result.execution_id == runs[-1].id
    assert first.history.trend_direction is None
    assert any(
        r.entity_type == "data_quality_execution" for r in first.evidence.references
    )


def test_direct_issues_all_roles_and_indirect_exclusion(asset_world):
    w, asset = asset_world
    ready(DataIssue, DataIssueSubject)
    for role in ("PRIMARY", "AFFECTED", "ROOT_CAUSE"):
        issue = DataIssue(
            title=role,
            description="Direct authorized issue",
            data_domain_id=w.domain.id,
            reporter_id=w.admin.id,
            severity="high",
            priority="high",
            origin="MANUAL",
        )
        w.db.add(issue)
        w.db.flush()
        w.db.add(DataIssueSubject(issue_id=issue.id, asset_id=asset.id, role=role))
    indirect = DataIssue(
        title="Indirect",
        description="Domain alone is not an Asset issue",
        data_domain_id=w.domain.id,
        reporter_id=w.admin.id,
        severity="high",
        priority="high",
        origin="MANUAL",
    )
    w.db.add(indirect)
    w.db.flush()
    result = read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))
    assert result.issues.total == 3
    assert {r.roles[0] for r in result.issues.items} == {
        "PRIMARY",
        "AFFECTED",
        "ROOT_CAUSE",
    }
    assert "Indirect" not in result.model_dump_json()
    denied = read_asset_quality(w.db, w.reader, AssetQualityInput(asset_id=asset.id))
    assert denied.issues.total == 0


def test_explicit_cde_mapping_classification_and_lifecycle(asset_world):
    w, asset = asset_world
    ready(BusinessTermAssetMapping, CriticalDataElement)
    business_term = term(w)
    w.db.add(
        BusinessTermAssetMapping(
            business_term_id=business_term.id,
            asset_id=asset.id,
        )
    )
    cde = CriticalDataElement(
        business_term_id=business_term.id,
        data_domain_id=w.domain.id,
        status=CDEStatus.APPROVED,
        justification="Important",
        criticality=Criticality.HIGH,
        created_by=w.admin.id,
        approved_by=w.admin.id,
        approved_at=datetime.now(UTC).replace(tzinfo=None),
    )
    w.db.add(cde)
    w.db.flush()
    result = read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))
    assert result.business_terms.items[0].id == business_term.id
    row = result.critical_data_elements.items[0]
    assert row.cde_id == cde.id and row.coverage_classification == "no_coverage"
    make_check(w.db, asset, None)
    row = read_asset_quality(
        w.db, w.admin, AssetQualityInput(asset_id=asset.id)
    ).critical_data_elements.items[0]
    assert (
        row.coverage_classification == "full_coverage"
        and row.this_asset_has_active_check
    )
    asset.status = "archived"
    w.db.flush()
    row = read_asset_quality(
        w.db, w.admin, AssetQualityInput(asset_id=asset.id)
    ).critical_data_elements.items[0]
    assert row.coverage_classification == "unmapped" and not row.this_asset_eligible


def test_read_only_and_bounded_query_growth(asset_world, record_property):
    # Query growth is independent of check count; the reader performs no writes, commits or snapshots.
    w, asset = asset_world
    for _ in range(3):
        make_check(w.db, asset)
    statements = []

    def record(_conn, _cursor, statement, _parameters, _context, _many):
        statements.append(statement)

    event.listen(w.db.get_bind(), "before_cursor_execute", record)
    try:
        result = read_asset_quality(
            w.db, w.admin, AssetQualityInput(asset_id=asset.id, limit=2)
        )
        small = len(statements)
        record_property("queries_3_checks", small)
        assert not any(
            s.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE"))
            for s in statements
        )
        assert not w.db.new and not w.db.dirty and not w.db.deleted
        for _ in range(25):
            make_check(w.db, asset)
        statements.clear()
        larger = read_asset_quality(
            w.db, w.admin, AssetQualityInput(asset_id=asset.id, limit=2)
        )
        record_property("queries_28_checks", len(statements))
        record_property("response_bytes", len(larger.model_dump_json().encode()))
        assert len(statements) <= small + 2
        assert len(larger.checks.items) == 2 and larger.checks.total == 28
        assert larger.checks.has_more and not larger.complete
        assert larger.quality.total_checks == 28 and result.quality.total_checks == 3
    finally:
        event.remove(w.db.get_bind(), "before_cursor_execute", record)


@pytest.mark.parametrize("root", ["database", "table", "column", "empty"])
def test_authoritative_containment_and_no_parent_inheritance(tree, root):
    # Physical containment, invalid links and unrelated lineage use the existing hierarchy fixture.
    _client, db, assets, _types, _contains, _flow = tree
    make_check(db, assets["column"], "fail", critical=True)
    make_check(db, assets["table2"], "pass")
    make_check(db, assets["unrelated"], "fail")
    from app.users.model import User

    # The fixture exposes an authenticated catalogue; use its persisted enabled reader directly.
    actor = db.scalar(select(User).where(User.is_disabled.is_(False)))
    assert actor is not None
    result = read_asset_quality(db, actor, AssetQualityInput(asset_id=assets[root].id))
    authoritative = hierarchy.read_asset_aggregate(db, assets[root].id, limit=20)
    assert result.quality.model_dump() == authoritative.model_dump()
    assert {row.id for row in result.asset.parents.items}.issubset(
        {
            ref.entity_id
            for ref in result.evidence.references
            if ref.entity_type == "data_asset"
        }
    )
    assert all(
        row.check.asset_id != assets["unrelated"].id for row in result.checks.items
    )
    assert result.quality.aggregation_type == (
        "aggregated" if root in {"database", "table"} else "direct"
    )
    if root == "table":
        assert result.monitored and result.coverage is not None
        assert assets[root].id in {
            row.id for row in result.coverage.assets_without_direct_checks.items
        }
        assert (
            result.coverage.direct_active_checks == 0
            and result.coverage.descendant_active_checks == 1
        )
        assert result.checks.items[0].source == "descendant"
    if root == "empty":
        assert result.quality.score is None


def test_agent_scope_private_governance_and_restricted_issues(asset_world):
    from fastapi import HTTPException

    from app.authorization.principal import AgentPrincipal
    from app.data_products.model import DataProductAsset

    w, asset = asset_world
    w.db.add(DataProductAsset(data_product_id=w.product.id, asset_id=asset.id))
    linked = term(w)
    w.db.add(BusinessTermAssetMapping(business_term_id=linked.id, asset_id=asset.id))
    w.db.flush()
    # Each Asset has one Product; a hidden parent owned by another Product must not leak through relationship totals or labels.
    from app.assets.model import AssetRelationship, AssetRelationshipType
    from app.data_products.model import DataProduct
    from app.domains.model import Domain

    foreign = Domain(
        name=w.token + " hidden",
        description="Other accountability",
        functional_owner_id=w.admin.id,
    )
    parent = Asset(name="PROTECTED_PARENT", asset_type_id=w.asset_type.id)
    w.db.add_all([foreign, parent])
    w.db.flush()
    product = DataProduct(
        name="PROTECTED_PRODUCT",
        definition="Hidden relation",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=w.admin.id,
        domain_id=foreign.id,
        status="build",
        certification_status=False,
    )
    w.db.add(product)
    w.db.flush()
    contains = w.db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert contains is not None
    w.db.add_all(
        [
            DataProductAsset(data_product_id=product.id, asset_id=parent.id),
            AssetRelationship(
                relationship_type_id=contains.id,
                source_asset_id=parent.id,
                target_asset_id=asset.id,
            ),
        ]
    )
    w.db.flush()
    principal = AgentPrincipal(
        agent_id=1,
        credential_id=2,
        name="Agent",
        domain_id=w.domain.id,
        domain_role="reader",
        permissions=frozenset({"data_quality_get_asset"}),
    )
    result = read_asset_quality(w.db, principal, AssetQualityInput(asset_id=asset.id))
    assert result.issues.availability == "restricted" and result.issues.total is None
    assert result.business_terms.total == 1 and not result.complete
    assert result.asset.products.total == 1 and result.asset.parents.total == 0
    assert "PROTECTED_" not in result.model_dump_json()
    w.glossary.status = "private"
    w.db.flush()
    assert (
        read_asset_quality(
            w.db, principal, AssetQualityInput(asset_id=asset.id)
        ).business_terms.total
        == 0
    )
    outsider = Asset(name="PROTECTED", asset_type_id=w.asset_type.id)
    w.db.add(outsider)
    w.db.flush()
    with pytest.raises(HTTPException) as denied:
        read_asset_quality(w.db, principal, AssetQualityInput(asset_id=outsider.id))
    assert denied.value.status_code == 404 and "PROTECTED" not in str(
        denied.value.detail
    )
    w.admin.is_disabled = True
    w.db.flush()
    with pytest.raises(HTTPException):
        read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))


def test_history_window_truncation_and_oversize_marking(asset_world):
    from sqlalchemy import select

    w, asset = asset_world
    check = make_check(w.db, asset, "fail", age=48)
    check.definition = "x" * 13000
    row = w.db.scalar(
        select(DataQualityResult).where(DataQualityResult.check_id == check.id)
    )
    assert row is not None
    row.message = "x" * 13000
    w.db.flush()
    result = read_asset_quality(
        w.db, w.admin, AssetQualityInput(asset_id=asset.id, history_days=1)
    )
    assert result.history.results.total == 0 and result.history.trend_direction is None
    assert result.checks.items[0].check.definition is None
    assert result.checks.items[0].check.latest_result is not None
    assert result.checks.items[0].check.latest_result.id == row.id
    assert result.checks.items[0].check.latest_result.message is None
    assert any(
        ref.entity_type == "data_quality_result" and ref.entity_id == row.id
        for ref in result.evidence.references
    )
    assert result.omitted_fields and not result.content_complete
    result = read_asset_quality(
        w.db, w.admin, AssetQualityInput(asset_id=asset.id, history_days=90)
    )
    assert result.history.results.total == 1
    assert result.history.results.items[0].result.message is None


def test_native_persisted_receipt_reauthorizes_quality_and_ownership(
    native_world, monkeypatch
):
    import asyncio

    from fastapi import HTTPException

    from app.investigations import service as receipts
    from tests.investigations.test_unified_native_reads_mysql import invoke

    w, assets, checks, _runs, _case, ctx, _sessions = native_world
    from unittest.mock import Mock

    from app.mcp import asset_quality

    reader = Mock(wraps=asset_quality.read_asset_quality)
    monkeypatch.setattr(asset_quality, "read_asset_quality", reader)
    result = asyncio.run(
        invoke(ctx, "data_quality_get_asset", {"input": {"asset_id": assets[0].id}})
    )
    assert reader.call_count == 1
    evidence_id = result["metadata"]["evidence_id"]
    fact = result["metadata"]["asset_quality"]
    direct = read_asset_quality(
        w.db, w.admin, AssetQualityInput(asset_id=assets[0].id, limit=5)
    )
    assert fact["quality"] == direct.quality.model_dump(mode="json")
    assert fact["checks"]["items"][0]["check"]["id"] == checks[0].id
    assert f"data_asset:{assets[0].id}" in ctx.sources
    receipt = receipts.evidence("general", ctx.conversation_id, evidence_id, w.admin.id)
    provenance = receipt.payload["provenance"]
    assert isinstance(provenance, dict)
    assert provenance["source_tool"] == "data_quality_get_asset"
    assert provenance["classification"] == "authoritative_calculation"
    assert provenance["definition_id"] == "data_quality.scoring.calculate_asset_quality"
    assert provenance["definition_version"] == "1"
    selectors = provenance["selectors"]
    assert isinstance(selectors, dict) and selectors["asset_id"] == assets[0].id
    assert "PRIVATE_DIAGNOSTIC" not in str(receipt.payload)
    with pytest.raises(HTTPException):
        receipts.evidence("general", ctx.conversation_id, evidence_id, w.reader.id)
    checks[0].status = "inactive"
    w.db.flush()
    with pytest.raises(HTTPException) as changed:
        receipts.evidence("general", ctx.conversation_id, evidence_id, w.admin.id)
    assert changed.value.status_code == 409


def test_large_history_window_and_recorded_daily_trend(asset_world):
    from app.data_quality import service as quality

    # Recorded observations are bounded independently from unchanged direct daily snapshot semantics.
    w, asset = asset_world
    check = make_check(w.db, asset, None)
    now = datetime.now(UTC).replace(tzinfo=None, microsecond=0)
    # A Check has at most one Result per Execution; each historical observation has its own run.
    for i in range(120):
        at = now - timedelta(minutes=i)
        run = DataQualityExecution(
            execution_status="completed", started_at=at, completed_at=at
        )
        w.db.add(run)
        w.db.flush()
        w.db.add(
            DataQualityResult(
                check_id=check.id,
                execution_id=run.id,
                outcome="pass" if i % 2 else "fail",
                executed_at=at,
                record_status="current" if i == 0 else "archived",
            )
        )
    for days, score, rag in [(3, 100, "green"), (2, 50, "red"), (1, 0, "red")]:
        w.db.add(
            DataQualityAssessment(
                asset_id=asset.id,
                score=score,
                coverage=100,
                rag_status=rag,
                total_checks=1,
                record_status="archived",
                policy_version="1",
                assessed_at=now - timedelta(days=days),
            )
        )
    w.db.flush()
    result = read_asset_quality(
        w.db, w.admin, AssetQualityInput(asset_id=asset.id, limit=2)
    )
    assert result.history.results.total == 120 and result.history.results.returned == 2
    assert result.history.results.has_more and not result.complete
    assert (
        result.history.results.items[0].result.executed_at
        >= result.history.results.items[1].result.executed_at
    )
    assert result.history.direct_asset_daily_trend is not None
    assert (
        result.history.direct_asset_daily_trend.model_dump()
        == quality.read_quality_trend(w.db, asset_id=asset.id, days=30).model_dump()
    )
    assert result.history.trend_direction is None


def test_scope_guard_never_scores_a_truncated_population(asset_world, monkeypatch):
    from fastapi import HTTPException

    from app.mcp import asset_quality

    w, asset = asset_world
    make_check(w.db, asset)
    monkeypatch.setattr(asset_quality, "MAX_SCOPE_CHECKS", 0)
    with pytest.raises(HTTPException) as error:
        read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))
    assert error.value.status_code == 422


def test_current_marker_and_history_timestamp_ties(asset_world):
    # A later archived import must not replace the authoritative current marker; ties sort by Result ID.
    w, asset = asset_world
    check = make_check(w.db, asset, "pass")
    current = w.db.scalar(
        select(DataQualityResult).where(DataQualityResult.check_id == check.id)
    )
    assert current is not None
    run = DataQualityExecution(
        execution_status="completed",
        started_at=current.executed_at,
        completed_at=current.executed_at,
    )
    w.db.add(run)
    w.db.flush()
    archived = DataQualityResult(
        check_id=check.id,
        execution_id=run.id,
        outcome="fail",
        executed_at=current.executed_at,
        record_status="archived",
    )
    w.db.add(archived)
    w.db.flush()
    result = read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))
    assert result.quality.score == 100
    assert result.checks.items[0].check.latest_result is not None
    assert result.checks.items[0].check.latest_result.id == current.id
    assert [item.result.id for item in result.history.results.items] == [
        archived.id,
        current.id,
    ]


def test_partial_cde_coverage_and_non_approved_lifecycle(asset_world):
    # Multiple explicit mappings may create partial configured coverage even when this Asset passes.
    w, asset = asset_world
    business_term = term(w)
    other = Asset(name="Unmonitored mapping", asset_type_id=w.asset_type.id)
    w.db.add(other)
    w.db.flush()
    for identity in (asset.id, other.id):
        w.db.add(
            BusinessTermAssetMapping(
                business_term_id=business_term.id, asset_id=identity
            )
        )
    cde = CriticalDataElement(
        business_term_id=business_term.id,
        data_domain_id=w.domain.id,
        criticality=Criticality.HIGH,
        justification="Approved mapping",
        status=CDEStatus.APPROVED,
        created_by=w.admin.id,
        approved_by=w.admin.id,
        approved_at=datetime.now(UTC).replace(tzinfo=None),
    )
    w.db.add(cde)
    make_check(w.db, asset, "pass")
    w.db.flush()
    result = read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))
    assert (
        result.critical_data_elements.items[0].coverage_classification
        == "partial_coverage"
    )
    cde.status = CDEStatus.RETIRED
    cde.retired_by = w.admin.id
    cde.retired_at = datetime.now(UTC).replace(tzinfo=None)
    w.db.flush()
    result = read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))
    assert not result.critical_data_elements.items[0].eligible_for_headline
    assert result.critical_data_elements.items[0].coverage_classification is None


def test_current_score_and_check_details_share_evaluation_time(
    asset_world, monkeypatch
):
    from app.mcp import asset_quality

    # Crossing a freshness boundary during assembly must not contradict the aggregate with a second clock reading.
    w, asset = asset_world
    make_check(w.db, asset, "pass", age=23)
    initial = datetime.now(UTC)

    class EvaluationClock(datetime):
        calls = 0

        @classmethod
        def now(cls, tz=None):
            cls.calls += 1
            return initial if cls.calls == 1 else initial + timedelta(days=2)

    monkeypatch.setattr(asset_quality, "datetime", EvaluationClock)
    result = read_asset_quality(w.db, w.admin, AssetQualityInput(asset_id=asset.id))
    assert result.quality.score == 100 and result.monitored
    assert result.checks.items[0].check.current_outcome == "pass"
    assert result.checks.items[0].evidence_state == "evaluated"
    assert EvaluationClock.calls == 1
