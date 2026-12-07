"""Keep live quality inventory reads fresh, read-only and bounded on MySQL."""

from datetime import datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, func, select

from app.assets.model import Asset
from app.core.database.session import engine
from app.data_quality import service
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.scoring import (
    load_asset_qualities,
    recalculate_asset_assessments,
)
from app.domains.model import Domain
from app.glossaries.model import Glossary
from app.source_systems.model import SourceSystem
from tests.core.test_access_modes_mysql import catalogue as catalogue
from tests.data_quality.test_data_quality_hierarchy_mysql import NOW, check
from tests.data_quality.test_data_quality_hierarchy_mysql import tree as tree

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)


@pytest.fixture(autouse=True)
def scoring_time(monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.replace(tzinfo=tz)

    monkeypatch.setattr(service, "datetime", FixedDateTime)


def test_live_inventory_matches_canonical_scoring_for_execution_and_freshness_states(
    tree,
):
    _, db, assets, types, _, _ = tree
    prefix = f"live-quality-{assets['table'].id}-"
    records = []
    for outcome in ("pass", "warn", "fail", "error", None):
        for status in ("completed", "failed", "cancelled", "running"):
            for age in (0, 24, 25):
                asset = Asset(
                    name=f"{prefix}{len(records):03d}",
                    asset_type_id=types["table"].id,
                    origin="manual",
                )
                db.add(asset)
                db.flush()
                check(db, asset, outcome, run_status=status, age=age, critical=True)
                records.append(asset)
    mixed = Asset(
        name=f"{prefix}mixed", asset_type_id=types["table"].id, origin="manual"
    )
    empty = Asset(
        name=f"{prefix}empty", asset_type_id=types["table"].id, origin="manual"
    )
    db.add_all([mixed, empty])
    db.flush()
    check(db, mixed, "pass", weight="2")
    check(db, mixed, "warn", weight="1")
    check(db, mixed, "fail", status="inactive", critical=True)
    check(db, mixed, "fail", status="deprecated", critical=True)
    records.extend([mixed, empty])
    expected = load_asset_qualities(db, [row.id for row in records], NOW)

    page = service.list_overview(db, search=prefix, limit=100)

    assert page.total == len(records)
    assert len(page.items) == len(records)
    for item in page.items:
        canonical = expected[item.asset.id]
        for field in (
            "score",
            "coverage",
            "rag_status",
            "total_checks",
            "passed_checks",
            "warned_checks",
            "failed_checks",
            "error_checks",
        ):
            assert getattr(item, field) == getattr(canonical, field), (
                item.asset.name,
                field,
            )
    assert next(item for item in page.items if item.asset.id == mixed.id).score == (
        Decimal("83.33")
    )
    assert page.summary.total_active_checks == 62
    assert page.summary.monitored_assets == 61
    assert page.summary.unknown_assets == sum(
        state.rag_status == "unknown" for state in expected.values()
    )


def test_overview_reads_expired_evidence_without_locks_writes_or_snapshot_reload(
    tree,
):
    client, db, assets, _, _, _ = tree
    table = assets["table"]
    check(db, table, "pass", age=25)
    # Persist a formerly fresh snapshot; browsing must not serve its outdated score.
    recalculate_asset_assessments(db, [table.id], now=NOW - timedelta(hours=2))
    snapshot = db.scalar(
        select(DataQualityAssessment).where(
            DataQualityAssessment.current_asset_id == table.id
        )
    )
    assert snapshot is not None and snapshot.score == Decimal("100")
    before = db.scalar(select(func.count()).select_from(DataQualityAssessment))
    statements = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)
        assert statement.lstrip().upper().startswith("SELECT")
        assert "FOR UPDATE" not in statement.upper()

    event.listen(db.bind, "before_cursor_execute", record)
    try:
        page = service.list_overview(db, search=table.name)
        assert len(statements) == 2
        item = next(row for row in page.items if row.asset.id == table.id)
        assert item.score is None and item.rag_status == "unknown"
        assert item.coverage == 0 and item.active_checks == 1
        assert item.assessed_at == snapshot.assessed_at
        statements.clear()
        service.read_overview_summary(db)
        assert len(statements) == 1
        statements.clear()
        for prefix in ("/api", "/api/public"):
            response = client.get(
                f"{prefix}/data-quality/overview",
                params={"search": table.name, "rag_status": "unknown"},
            )
            assert response.status_code == 200, response.text
            assert any(row["score"] is None for row in response.json()["items"])
    finally:
        event.remove(db.bind, "before_cursor_execute", record)
    assert db.scalar(select(func.count()).select_from(DataQualityAssessment)) == before
    db.refresh(snapshot)
    assert snapshot.score == Decimal("100") and snapshot.record_status == "current"


def test_inventory_pagination_summary_and_query_count_do_not_scale_with_assets(tree):
    _, db, assets, types, _, _ = tree
    prefix = f"paged-quality-{assets['table'].id}-"
    rows = [
        Asset(name=f"{prefix}{index:03d}", asset_type_id=types["table"].id)
        for index in range(125)
    ]
    db.add_all(rows)
    db.flush()
    check(db, rows[0], "pass")
    check(db, rows[1], "fail", critical=True)
    check(db, rows[2], "warn")
    statements = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)
        assert statement.lstrip().upper().startswith("SELECT")
        assert "FOR UPDATE" not in statement.upper()

    event.listen(db.bind, "before_cursor_execute", record)
    try:
        full = service.list_overview(db, search=prefix, limit=100, sort_by="score")
        assert len(statements) == 2
        assert full.total == 125
        assert full.summary.total_assets == 125
        assert full.summary.monitored_assets == 3
        for monitored in (False, True):
            paged = [
                item.asset.id
                for offset in range(3)
                for item in service.list_overview(
                    db,
                    search=prefix,
                    monitored_only=monitored,
                    minimum_score=Decimal("0"),
                    sort_by="score",
                    limit=1,
                    offset=offset,
                ).items
            ]
            assert paged == [row.asset.id for row in full.items[:3]]
        selected = service.list_overview(
            db,
            search=prefix,
            rag_status="red",
            monitored_only=True,
            maximum_score=Decimal("0"),
        )
        assert selected.total == 1 and selected.items[0].asset.id == rows[1].id
        assert selected.summary == full.summary
    finally:
        event.remove(db.bind, "before_cursor_execute", record)


@pytest.mark.parametrize(
    "quality_filter",
    [
        {"monitored_only": True},
        {"rag_status": "green"},
        {"minimum_score": Decimal("100")},
        {"maximum_score": Decimal("100")},
    ],
)
def test_filtered_inventory_counts_assets_with_distinct_source_and_asset_domains(
    tree, quality_filter
):
    # Distinct Source and Asset domains must not create duplicate columns in filtered counts.
    _, db, assets, _, _, _ = tree
    owner = db.scalar(select(Domain.functional_owner_id))
    domains = [
        Domain(name=name, description=name, functional_owner_id=owner)
        for name in ("Quality Source ownership", "Direct Asset ownership")
    ]
    db.add_all(domains)
    db.flush()
    source = SourceSystem(
        name="Filtered quality source",
        code=f"filtered-quality-source-{domains[0].id}",
        source_type="mysql",
        data_domain_id=domains[0].id,
    )
    db.add(source)
    db.flush()
    asset = assets["table"]
    asset.source_system_id = source.id
    asset.data_domain_id = domains[1].id
    check(db, asset, "pass")
    db.flush()

    # Every quality-only filter executes its count query within the requested Source System.
    page = service.list_overview(db, source_system_id=source.id, **quality_filter)
    assert page.total == 1
    assert page.items[0].asset.id == asset.id
    assert page.items[0].asset.source_system_id == source.id


def test_domain_rollup_is_read_only_and_respects_critical_failures_and_expiry(tree):
    _, db, assets, _, _, _ = tree
    owner = db.scalar(select(Domain.functional_owner_id))
    domain = Domain(
        name="Live quality rollup", description="Live scores", functional_owner_id=owner
    )
    db.add(domain)
    db.flush()
    source = SourceSystem(
        name="Live quality source",
        code=f"live-quality-source-{domain.id}",
        source_type="mysql",
        data_domain_id=domain.id,
    )
    db.add(source)
    db.flush()
    for name in ("table", "column", "empty"):
        assets[name].source_system_id = source.id
    check(db, assets["table"], "fail", critical=True)
    for _ in range(4):
        check(db, assets["table"], None)
    check(db, assets["column"], "pass", age=25)
    db.flush()
    statements = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)
        assert statement.lstrip().upper().startswith("SELECT")
        assert "FOR UPDATE" not in statement.upper()

    event.listen(db.bind, "before_cursor_execute", record)
    try:
        page = service.read_domain_quality_overview(db, search=domain.name)
        assert len(statements) == 2
        assert page.total == 1
        item = page.items[0]
        assert item.total_assets == 3
        assert item.score == 0 and item.rag_status == "red"
        assert item.coverage == Decimal("6.67")
        assert item.total_active_checks == 6 and item.missing_checks == 5
    finally:
        event.remove(db.bind, "before_cursor_execute", record)


def test_root_domain_scope_filters_lists_quality_counts_and_pagination(tree):
    # Top-level discovery includes roots without children, but excludes every nested level.
    client, db, _, _, _, _ = tree
    owner = db.scalar(select(Domain.functional_owner_id))
    parent = Domain(name="Root-only parent", description="", functional_owner_id=owner)
    leaf = Domain(name="Root-only leaf", description="", functional_owner_id=owner)
    db.add_all([parent, leaf])
    db.flush()
    child = Domain(
        name="Root-only child",
        description="",
        functional_owner_id=owner,
        parent_domain_id=parent.id,
    )
    db.add(child)
    db.flush()
    grandchild = Domain(
        name="Root-only grandchild",
        description="",
        functional_owner_id=owner,
        parent_domain_id=child.id,
    )
    db.add(grandchild)
    db.flush()
    # Public domain projections redact parents, so they must filter roots before serialization.
    for domain in (parent, leaf, child, grandchild):
        db.add(
            Glossary(
                name=domain.name,
                description="",
                domain_id=domain.id,
                glossary_owner_id=owner,
                status="public",
            )
        )
    db.flush()

    all_domains = service.read_domain_quality_overview(db, search="Root-only")
    assert all_domains.total == 4
    page = service.read_domain_quality_overview(
        db, search="Root-only", root_only=True, offset=1, limit=1
    )
    assert page.total == 2
    assert [item.domain_id for item in page.items] == [parent.id]
    assert page.summary.total_domains == page.summary.unknown_domains == 2
    assert (
        service.read_domain_quality_overview(
            db, search=child.name, root_only=True
        ).total
        == 0
    )
    assert (
        service.read_domain_quality_overview(
            db, search="Root-only", root_only=True, public=True
        ).total
        == 2
    )
    public = client.get("/api/public/domains?root_only=true&limit=100")
    assert public.status_code == 200, public.text
    own_ids = {parent.id, leaf.id, child.id, grandchild.id}
    assert {item["id"] for item in public.json()} & own_ids == {parent.id, leaf.id}


def test_current_result_join_uses_unique_key_not_archived_history(tree):
    _, db, assets, _, _, _ = tree
    row = check(db, assets["table"], "warn")
    for index in range(30):
        execution = DataQualityExecution(
            execution_status="completed", started_at=NOW - timedelta(days=index + 1)
        )
        db.add(execution)
        db.flush()
        db.add(
            DataQualityResult(
                check_id=row.id,
                execution_id=execution.id,
                record_status="archived",
                outcome="fail",
                executed_at=execution.started_at,
            )
        )
    db.flush()
    statements = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(db.bind, "before_cursor_execute", record)
    try:
        page = service.list_checks(db, asset_id=assets["table"].id)
        result = page.items[0].latest_result
        assert result is not None and result.outcome == "warn"
        assert any(
            "data_quality_result.current_check_id = data_quality_check.id" in sql
            for sql in statements
        )
    finally:
        event.remove(db.bind, "before_cursor_execute", record)


def test_unchanged_assessment_batch_does_not_reload_each_snapshot(tree):
    _, db, assets, types, _, _ = tree
    records = [
        Asset(
            name=f"snapshot-batch-{assets['table'].id}-{index}",
            asset_type_id=types["table"].id,
        )
        for index in range(125)
    ]
    db.add_all(records)
    db.flush()
    asset_ids = [row.id for row in records]
    recalculate_asset_assessments(db, asset_ids, commit=False, now=NOW)
    statements = []

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(db.bind, "before_cursor_execute", record)
    try:
        recalculate_asset_assessments(db, asset_ids, now=NOW)
        assert len(statements) == 3
    finally:
        event.remove(db.bind, "before_cursor_execute", record)
