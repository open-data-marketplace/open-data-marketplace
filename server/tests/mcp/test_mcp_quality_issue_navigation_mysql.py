"""Rollback-only quality and issue navigation on isolated PostgreSQL; no resets/migrations."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from fastapi import HTTPException
from sqlalchemy import inspect

from app.assets.model import Asset
from app.authorization.principal import AgentPrincipal
from app.core.database.session import engine
from app.data_issues.model import DataIssue, DataIssueSubject
from app.data_products.model import DataProductAsset, DataProductUseCase
from app.data_quality.model import (
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.mcp import data_quality_insights as insights
from app.mcp import navigation as nav
from app.mcp import service
from app.use_cases.model import UseCase
from tests.mcp.test_mcp_relationships_mysql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL ending in _test; run sequentially",
)


def ready(*models):
    # Refuse stale infrastructure instead of changing it to make a test pass.
    inspector = inspect(engine)
    for model in models:
        table = model.__tablename__
        if not inspector.has_table(table):
            pytest.skip(f"isolated PostgreSQL lacks {table}")
        missing = set(model.__table__.columns.keys()) - {
            c["name"] for c in inspector.get_columns(table)
        }
        if missing:
            pytest.skip(f"isolated PostgreSQL lacks {table} columns: {sorted(missing)}")


@pytest.fixture
def quality_world(world):
    # A shared execution must not expose results from a second unrelated Asset.
    ready(DataQualityCheck, DataQualityExecution, DataQualityResult)
    db = world.db
    now = datetime.now(UTC).replace(tzinfo=None)
    assets = [
        Asset(name=f"{world.token}-{i}", asset_type_id=world.asset_type.id)
        for i in range(2)
    ]
    db.add_all(assets)
    db.flush()
    db.add(DataProductAsset(data_product_id=world.product.id, asset_id=assets[0].id))
    case = UseCase(
        name=world.token,
        description="",
        business_objective="",
        type="offensive",
        status="active",
        use_case_owner_id=world.admin.id,
        domain_id=world.domain.id,
    )
    db.add(case)
    db.flush()
    db.add(DataProductUseCase(data_product_id=world.product.id, use_case_id=case.id))
    checks = [
        DataQualityCheck(
            asset_id=a.id,
            name="always passes",
            provider="local",
            status="active",
            severity="critical",
            weight=Decimal(1),
            definition="Value must exceed 90",
            freshness_interval_hours=24,
        )
        for a in assets
    ]
    db.add_all(checks)
    db.flush()
    runs = []
    for age in (48, 0):
        at = now - timedelta(hours=age)
        run = DataQualityExecution(
            provider="local",
            execution_status="completed",
            started_at=at,
            completed_at=at,
            error_message="INTERNAL_ERROR_MUST_NOT_APPEAR",
        )
        db.add(run)
        db.flush()
        runs.append(run)
        for i, check in enumerate(checks):
            db.add(
                DataQualityResult(
                    check_id=check.id,
                    execution_id=run.id,
                    outcome="fail",
                    record_status="archived" if age else "current",
                    executed_at=at,
                    measured_value=Decimal(23 + i),
                    measured_value_json={"value": 23 + i},
                    threshold_json={"minimum": 90},
                    message="Fact",
                )
            )
        db.flush()
    yield world, assets, checks, runs, case


def test_real_product_quality_history_and_consumers(quality_world):
    # A/C follow actual Product, Asset, Check, Result, Execution and consumer keys.
    w, assets, checks, runs, case = quality_world
    product = service.get_data_product(
        w.product.id, 25, True, False, False, True, w.db, w.admin
    )
    assert product.linked_data_assets[0].id == assets[0].id
    assert product.linked_use_cases[0].id == case.id
    found = nav.list_checks(
        w.db,
        w.admin,
        nav.QualityChecksInput(
            data_asset_id=product.linked_data_assets[0].id, latest_outcome="fail"
        ),
    )
    assert found.total == 1 and found.items[0].id == checks[0].id
    first = nav.check_history(
        w.db,
        w.admin,
        nav.QualityHistoryInput(data_quality_check_id=found.items[0].id, limit=1),
    )
    assert first.has_more and not first.complete and first.items[0].measured_value == 23
    assert first.items[0].threshold_json == {"minimum": 90}
    assert (
        first.executions[0].id == runs[1].id and first.check.current_outcome == "fail"
    )
    assert first.next_offset is not None
    second = nav.check_history(
        w.db,
        w.admin,
        nav.QualityHistoryInput(
            data_quality_check_id=checks[0].id, limit=1, offset=first.next_offset
        ),
    )
    assert not second.has_more and second.items[0].record_status == "archived"
    assert second.items[0].id != first.items[0].id
    assert "INTERNAL_ERROR" not in first.model_dump_json()
    assert all(r.check_id == checks[0].id for r in first.items + second.items)
    assert not hasattr(first.executions[0], "results")


def test_real_agent_scope_blocks_unlinked_sibling(quality_world):
    # Shared execution membership never grants access to the sibling Asset.
    w, assets, checks, _runs, _case = quality_world
    caller = AgentPrincipal(
        1,
        1,
        "Synthetic",
        w.domain.id,
        "reader",
        frozenset({"data_quality_list_checks", "data_quality_get_check_history"}),
    )
    assert (
        nav.list_checks(
            w.db, caller, nav.QualityChecksInput(data_asset_id=assets[0].id)
        ).total
        == 1
    )
    with pytest.raises(HTTPException) as denied:
        nav.check_history(
            w.db, caller, nav.QualityHistoryInput(data_quality_check_id=checks[1].id)
        )
    assert denied.value.status_code == 404


def test_real_stale_result_is_not_current_failure(quality_world):
    # Stale failure remains historical evidence rather than current failure.
    w, assets, checks, _runs, _case = quality_world
    for row in checks[0].results:
        row.executed_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(hours=48)
    w.db.flush()
    found = nav.list_checks(
        w.db,
        w.admin,
        nav.QualityChecksInput(data_asset_id=assets[0].id, latest_outcome="fail"),
    )
    assert found.items == []
    history = nav.check_history(
        w.db, w.admin, nav.QualityHistoryInput(data_quality_check_id=checks[0].id)
    )
    assert (
        history.check.current_outcome == "not_evaluated"
        and history.items[0].outcome == "fail"
    )


def test_real_exact_product_filters_keep_quality_and_consumers_scoped(quality_world):
    # Exact Product filtering narrows evaluation without rebuilding the domain calculation.
    w, _assets, _checks, _runs, case = quality_world
    page = insights.get_data_products_with_low_quality(
        w.db,
        w.admin,
        insights.ProductsWithLowQualityInput(data_product_id=w.product.id),
    )
    assert page.summary.total_entities_evaluated == 1
    assert all(item.entity_id == w.product.id for item in page.items)
    assert set(page.model_dump()) == {"summary", "items", "pagination", "limitations"}
    risk = insights.get_use_cases_at_quality_risk(
        w.db, w.admin, insights.UseCasesAtQualityRiskInput(data_product_id=w.product.id)
    )
    assert risk.summary.total_entities_evaluated == 1
    assert all(item.entity_id == case.id for item in risk.items)
    assert all(
        ref.entity_id == w.product.id
        for item in risk.items
        for ref in item.associated_products
    )
    empty = insights.get_use_cases_at_quality_risk(
        w.db,
        w.admin,
        insights.UseCasesAtQualityRiskInput(data_product_id=w.product.id + 999999),
    )
    assert empty.summary.total_entities_evaluated == 0 and empty.items == []


def test_real_issue_search_detail_and_private_subject(world):
    # D applies real participant and private-Term policy, independently of maturity authority.
    from app.glossaries.model import Glossary
    from tests.mcp.test_mcp_relationships_mysql import term

    ready(DataIssue, DataIssueSubject)
    w = world
    row = DataIssue(
        title=w.token,
        description="Recorded concern",
        status="IN_PROGRESS",
        severity="critical",
        priority="high",
        origin="MANUAL",
        data_domain_id=w.domain.id,
        reporter_id=w.reader.id,
    )
    w.db.add(row)
    w.db.flush()
    w.db.add(
        DataIssueSubject(issue_id=row.id, role="PRIMARY", data_product_id=w.product.id)
    )
    w.db.flush()
    args = nav.IssueSearchInput(
        query=w.token, severity="critical", data_domain_id=w.domain.id
    )
    assert [i.id for i in nav.search_issues(w.db, w.reader, args).items] == [row.id]
    detail = nav.get_issue(w.db, w.reader, nav.IssueGetInput(data_issue_id=row.id))
    assert (
        detail.subjects[0].entity_type == "data_product"
        and detail.subjects[0].entity_id == w.product.id
    )
    private = Glossary(
        name=w.token + "private",
        description="",
        glossary_owner_id=w.admin.id,
        domain_id=w.domain.id,
        status="private",
    )
    w.db.add(private)
    w.db.flush()
    hidden = term(w, glossary=private)
    w.db.add(
        DataIssueSubject(issue_id=row.id, role="AFFECTED", business_term_id=hidden.id)
    )
    w.db.flush()
    assert nav.search_issues(w.db, w.reader, args).items == []
    with pytest.raises(HTTPException) as denied:
        nav.get_issue(w.db, w.reader, nav.IssueGetInput(data_issue_id=row.id))
    assert denied.value.status_code == 404
