"""Exercise production SQL with read-only PostgreSQL CTE fixtures, never resetting data."""

import json
import re
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import event, text
from sqlalchemy.orm import Session

from app.core.database.session import engine
from app.data_management_maturity import advanced, service
from app.data_management_maturity.advanced_schemas import (
    ASSET_GAPS,
    PRODUCT_GAPS,
    BriefingRequest,
    ContractDiagnosticsRequest,
    EntityReference,
    OverlapRequest,
    ResponsibilitiesRequest,
    SourcesRequest,
)
from app.data_management_maturity.assistant_schemas import BriefingBlock
from app.users.model import User
from tests.data_management_maturity.test_maturity_assistant import (
    context as assistant_context,
)

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database ending in _test for read-only SQL fixtures",
)


def _literal(value, column: str) -> str:
    """Encode only developer-owned fixture literals, never application input."""
    if column in {"is_disabled", "is_active", "current", "archived", "scan_eligible"}:
        return "TRUE" if value else "FALSE"
    if value is None:
        # Nullable identity and text populations retain their real PostgreSQL types.
        if column == "id" or column.endswith("_id"):
            return "CAST(NULL AS INTEGER)"
        if column in {
            "start_date",
            "end_date",
            "data_owner_since",
            "approved_or_rejected_at",
        }:
            return "CAST(NULL AS DATE)"
        if column in {"assignment_resolved_at", "marketplace_retired_at"}:
            return "CAST(NULL AS TIMESTAMP)"
        if column == "estimated_value":
            return "CAST(NULL AS NUMERIC)"
        if column == "unit":
            return "CAST(NULL AS TEXT)"
        return "NULL"
    if isinstance(value, int):
        return str(value)
    if hasattr(value, "isoformat"):
        return f"CAST('{value.isoformat()}' AS DATE)"
    return "'" + str(value).replace("'", "''") + "'"


def _table(name: str, columns: str, rows: list[tuple]) -> str:
    """Shadow actual table names inside each SELECT without creating database objects."""
    return (
        f"{name} ({columns}) AS ("
        + " UNION ALL ".join(
            "SELECT "
            + ", ".join(
                _literal(value, column)
                for column, value in zip(columns.split(","), row, strict=True)
            )
            for row in rows
        )
        + ")"
    )


@pytest.fixture
def analytical_db():
    """Every evaluation reads literal CTEs in a server-enforced read-only transaction."""
    today = datetime.now(UTC).date()
    yesterday, tomorrow = today - timedelta(days=1), today + timedelta(days=1)
    tables = [
        _table(
            "domain",
            "id,name,parent_domain_id,functional_owner_id",
            [
                (1, "Finance", None, 10),
                (2, "Finance Child", 1, 11),
                (3, "Consumer", None, 12),
            ],
        ),
        _table(
            "users",
            "id,username,display_name,firstname,lastname,is_disabled",
            [
                (10, "domain-owner", "Domain Owner", "Domain", "Owner", 0),
                (11, "disabled-owner", "Disabled Owner", "Disabled", "Owner", 1),
                (12, "supporting", "Supporting Person", "Supporting", "Person", 0),
            ],
        ),
        _table(
            "source_system",
            "id,name,data_domain_id,application_domain_id,application_owner_id,is_active",
            [
                (1, "Inactive Finance Source", 1, 101, 12, 0),
                (2, "Shared Source", None, None, None, 1),
                (3, "Child Source", 2, 102, None, 1),
                (4, "Empty Finance Source", 1, None, None, 1),
            ],
        ),
        _table(
            "asset",
            "id,name,display_name,status,description,source_system_id,data_owner_id,data_owner_since,"
            "data_domain_id,effective_data_domain_id,assignment_mode,assignment_resolved_at,"
            "resolved_domain_kind,scan_eligible,marketplace_retired_at",
            [
                # Represent current assignment fields while keeping the fixture's inherited Source scope.
                (
                    *row,
                    None,
                    None,
                    "inherited",
                    None,
                    "unassigned"
                    if row[5] is None
                    else "enterprise_shared"
                    if row[5] == 2
                    else "domain",
                    1,
                    None,
                )
                for row in [
                    (1, "Asset 1", None, "active", " ", 1, None, None),
                    (2, "Asset 2", None, "deprecated", "Documented", 1, 11, today),
                    (3, "Asset 3", None, "missing", None, 1, None, None),
                    (4, "Asset 4", None, "active", None, 2, None, None),
                    (5, "Asset 5", None, "active", None, None, None, None),
                    (6, "Asset 6", None, "active", None, 1, None, None),
                    (7, "Asset 7", None, "active", "Documented", 3, None, None),
                    (8, "Asset 8", None, "deleted", None, 1, None, None),
                    (10, "Parent 10", None, "active", "Documented", 3, 11, today),
                    (11, "Parent 11", None, "active", "Documented", 3, 11, today),
                    (12, "Parent 12", None, "active", "Documented", 3, 12, today),
                ]
            ],
        ),
        _table("asset_relationship_type", "id,code", [(1, "contains")]),
        _table(
            "asset_relationship",
            "id,source_asset_id,target_asset_id,relationship_type_id",
            [
                (1, 10, 3, 1),
                (2, 11, 6, 1),
                (3, 12, 6, 1),
            ],
        ),
        _table(
            "application_domain",
            "id,parent_application_domain_id,application_domain_owner_id",
            [
                (100, None, 10),
                (101, 100, 11),
                (102, 100, 12),
            ],
        ),
        _table(
            "user_application_domain_responsibility",
            "id,user_id,application_domain_id,role",
            [
                (1, 12, 100, "data_custodian"),
                (2, 11, 102, "data_custodian"),
            ],
        ),
        _table(
            "user_domain_responsibility",
            "id,user_id,domain_id,role",
            [
                (1, 10, 1, "data_domain_owner"),
                (2, 12, 1, "lead_data_steward"),
                (3, 11, 1, "steward"),
                (4, 10, 2, "steward"),
            ],
        ),
        _table(
            "data_product",
            "id,name,status,domain_id,data_product_owner_id",
            [
                *(
                    (index, f"Product {index}", "published", 1, 10)
                    for index in range(1, 9)
                ),
                (9, "Draft", "draft", 1, 10),
                (10, "Child Product", "published", 2, 11),
            ],
        ),
        _table(
            "business_term",
            "id,name,current,archived,published_revision_id,referenced_business_concept_id",
            [
                (1, "Published Term", 1, 0, 1, None),
            ],
        ),
        _table(
            "data_product_business_term",
            "id,data_product_id,business_term_id,state",
            [(1, 6, 1, "published")],
        ),
        _table(
            "use_case",
            "id,name,status,domain_id,use_case_owner_id",
            [
                (1, "Active cross-domain consumer", "active", 3, 12),
                (2, "Inactive consumer", "retired", 3, 12),
                (3, "Finance Use Case", "active", 1, 10),
            ],
        ),
        _table(
            "business_value",
            "id,use_case_id,name,description,value_type,category,frequency,impact,source,recurrence_period,estimated_value,unit",
            [
                (
                    1,
                    1,
                    "Meaningful value",
                    "A recorded benefit",
                    "QUALITATIVE",
                    "COST",
                    "ONE_OFF",
                    "LOW",
                    "MANUAL",
                    None,
                    None,
                    None,
                )
            ],
        ),
        _table(
            "critical_data_elements",
            "id,business_term_id,data_domain_id,status,steward_id",
            [(1, 1, 1, "APPROVED", 11), (2, 1, 2, "PROPOSED", None)],
        ),
        # Contracts qualify a Use Case through their Activity.
        _table("use_case_activity", "id,use_case_id", [(101, 1), (102, 2)]),
        _table(
            "data_use_contract",
            "id,status,start_date,end_date,use_case_activity_id",
            [
                (21, "proposed", tomorrow, None, 101),
                (22, "approved", tomorrow, None, 101),
                (31, "rejected", yesterday, yesterday, 101),
                (41, "proposed", yesterday, None, 102),
                (51, "implemented", today, today, 101),
                (71, "approved", yesterday, None, 101),
                (81, "proposed", tomorrow, None, 102),
            ],
        ),
        _table(
            "data_use_contract_data_product",
            "id,data_use_contract_id,data_product_id,approval_status,approved_or_rejected_at",
            [
                (1, 21, 2, "pending", None),
                (2, 22, 2, "approved", today),
                (3, 31, 3, "rejected", today),
                (4, 41, 4, "approved", today),
                (5, 51, 5, "approved", today),
                (6, 71, 7, "approved", today),
                (7, 71, 7, "approved", today),
                (8, 81, 8, "pending", None),
                (9, 81, 8, "pending", None),
            ],
        ),
    ]
    fixtures = ", ".join(tables)
    statements = []

    def shadow(_connection, _cursor, statement, parameters, _context, _many):
        """Only SET/SELECT is permitted; all catalogue reads are shadowed by CTEs."""
        normalized = statement.lstrip()
        # Snapshot inspection is read-only and must not be rewritten as a catalogue query.
        if normalized.upper() == "SHOW TRANSACTION_ISOLATION":
            return statement, parameters
        assert re.match(r"(?i)^(SELECT|WITH|SET TRANSACTION)\b", normalized), (
            normalized[:100]
        )
        if (
            normalized.upper().startswith("SET")
            or "transaction_isolation" in normalized
        ):
            return statement, parameters
        statements.append(statement)
        if normalized.upper().startswith("WITH RECURSIVE "):
            return "WITH RECURSIVE " + fixtures + ", " + normalized[15:], parameters
        if normalized.upper().startswith("WITH "):
            return "WITH RECURSIVE " + fixtures + ", " + normalized[5:], parameters
        return "WITH RECURSIVE " + fixtures + " " + statement, parameters

    with engine.connect() as connection:
        event.listen(connection, "before_cursor_execute", shadow, retval=True)
        with Session(bind=connection) as db:
            db.execute(
                text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            )
            yield db, User(id=99, role="admin"), statements
            db.rollback()
        event.remove(connection, "before_cursor_execute", shadow)


def test_mysql_overlaps_exact_totals_union_intersection_and_pages(analytical_db):
    """Multiple contract associations never multiply Product overlap counts."""
    db, actor, _ = analytical_db
    request = OverlapRequest(
        entity_type="data_product",
        kpi_keys=list(PRODUCT_GAPS),
        domain_ids=[1],
        page_size=2,
        sort_order="asc",
    )
    result = advanced.find_overlapping_maturity_gaps(db, actor, request)
    assert (result.eligible_total, result.matching_total) == (8, 5)
    assert [metric.numerator for metric in result.indicators] == [6, 7]
    assert result.percentage == 62.5
    assert len(result.records) == 2 and result.pagination.has_more
    assert all(len(record.matched_kpi_keys) == 2 for record in result.records)
    page2 = advanced.find_overlapping_maturity_gaps(
        db, actor, request.model_copy(update={"page": 2})
    )
    assert not {record.entity.entity_id for record in result.records} & {
        record.entity.entity_id for record in page2.records
    }
    union = advanced.find_overlapping_maturity_gaps(
        db, actor, request.model_copy(update={"match_mode": "any_of"})
    )
    assert union.matching_total == 8
    empty = advanced.find_overlapping_maturity_gaps(
        db, actor, request.model_copy(update={"domain_ids": [3]})
    )
    assert empty.eligible_total == 0 and empty.percentage is None


def test_mysql_sources_attribution_inactive_and_records_agree(analytical_db):
    """Inactive Sources remain eligible and source filtering happens before both counts."""
    db, actor, _ = analytical_db
    result = advanced.summarize_maturity_by_source_system(
        db, actor, SourcesRequest(page_size=1)
    )
    assert result.totals.missing_description is not None
    assert result.totals.missing_owner is not None
    assert result.totals.eligible_total == 10
    assert result.totals.missing_description.numerator == 5
    # Disabled direct and nearest inherited assignees cannot satisfy effective ownership.
    assert result.totals.missing_owner.numerator == 9
    assert result.totals.both_total == 5
    assert result.source_total == 5 and len(result.rows) == 1
    finance = advanced.summarize_maturity_by_source_system(
        db,
        actor,
        SourcesRequest(
            domain_ids=[1],
            source_system_ids=[1],
        ),
    )
    row = finance.rows[0]
    assert row.missing_description is not None
    assert row.missing_owner is not None
    assert row.name == "Inactive Finance Source" and row.attribution.domain_id == 1
    assert (
        row.eligible_total,
        row.missing_description.numerator,
        row.missing_owner.numerator,
        row.both_total,
    ) == (4, 3, 4, 3)
    assert row.missing_owner.percentage == 100
    for key, count in zip(ASSET_GAPS, (3, 4), strict=True):
        records = service.get_records(
            db, actor, key, domain_ids=[1], source_system_ids=[1]
        )
        assert records.total == count and records.metric.denominator == 4
        assert records.source_system_ids == [1]
    unassigned = advanced.summarize_maturity_by_source_system(
        db, actor, SourcesRequest(source_unassigned=True)
    )
    assert unassigned.rows[0].source_system_id is None
    assert unassigned.rows[0].attribution.kind == "unassigned"
    shared = advanced.summarize_maturity_by_source_system(
        db, actor, SourcesRequest(source_system_ids=[2])
    )
    assert shared.rows[0].attribution.kind == "enterprise_shared"
    percentage = advanced.summarize_maturity_by_source_system(
        db,
        actor,
        SourcesRequest(
            sort_by="both",
            sort_metric="percentage",
            page_size=10,
        ),
    )
    assert [row.both_percentage for row in percentage.rows] == [100, 100, 75, 0, None]
    empty = advanced.summarize_maturity_by_source_system(
        db, actor, SourcesRequest(source_system_ids=[4])
    )
    assert empty.source_total == 1 and empty.rows[0].eligible_total == 0
    assert empty.rows[0].both_percentage is None
    assert empty.rows[0].missing_owner is not None
    assert empty.rows[0].missing_owner.percentage_status == "not_applicable"


def test_mysql_source_selection_avoids_unrequested_ownership_queries(analytical_db):
    """Unselected metrics remain absent rather than claiming zero or evaluating unrelated rules."""
    db, actor, statements = analytical_db
    before = len(statements)
    description = advanced.summarize_maturity_by_source_system(
        db,
        actor,
        SourcesRequest(domain_ids=[1], kpi_keys=["data_assets_without_description"]),
    )
    assert description.totals.missing_description is not None
    assert description.totals.missing_description.numerator == 3
    assert description.totals.missing_owner is None
    assert description.totals.both_total is None
    assert description.totals.both_percentage is None
    assert description.applied_scope.kpi_keys == ["data_assets_without_description"]
    assert [definition.key for definition in description.definitions] == [
        "data_assets_without_description"
    ]
    assert all(
        "maturity_owner_paths" not in statement for statement in statements[before:]
    )
    owner = advanced.summarize_maturity_by_source_system(
        db,
        actor,
        SourcesRequest(
            domain_ids=[1], kpi_keys=["data_assets_without_effective_data_owner"]
        ),
    )
    assert owner.request.sort_by == "missing_owner"
    assert owner.totals.missing_description is None
    assert owner.totals.missing_owner is not None
    assert owner.totals.missing_owner.numerator == 4
    assert owner.totals.both_total is None


def test_mysql_contract_categories_are_distinct_non_additive_and_date_inclusive(
    analytical_db,
):
    """Cross-domain inclusive-date approved contracts qualify; evidence categories overlap."""
    db, actor, _ = analytical_db
    request = ContractDiagnosticsRequest(domain_ids=[1], page_size=100)
    result = advanced.summarize_contract_coverage_gaps(db, actor, request)
    assert (result.eligible_total, result.uncovered_total) == (8, 6)
    counts = {category.code: category.product_total for category in result.categories}
    assert counts == {
        "no_contract_associations": 2,
        "future_contract": 2,
        "expired_contract": 1,
        "pending_product_approval": 2,
        "rejected_evidence": 1,
        "proposed_contract": 3,
        "inactive_consuming_use_case": 2,
    }
    assert (
        result.categories_non_additive and sum(counts.values()) > result.uncovered_total
    )
    assert not {5, 7} & {finding.record.entity.entity_id for finding in result.records}
    category = advanced.summarize_contract_coverage_gaps(
        db,
        actor,
        request.model_copy(
            update={"category": "future_contract", "page_size": 1, "evidence_limit": 1},
        ),
    )
    assert category.pagination.total == 2 and category.pagination.has_more
    assert category.records[0].evidence_truncated
    assert category.records[0].evidence[0].details["cross_domain"] is True
    assert "description" not in category.records[0].evidence[0].details


def test_mysql_responsibilities_batch_inheritance_conflicts_and_minimal_people(
    analytical_db,
):
    """Supporting custody never supplies missing accountability or inherits sibling roles."""
    db, actor, statements = analytical_db
    request = ResponsibilitiesRequest(
        domain_ids=[1],
        entities=[
            EntityReference(entity_type="data_asset", entity_id=identity)
            for identity in (1, 2, 3, 6)
        ],
    )
    before = len(statements)
    result = advanced.get_maturity_responsibility_context(db, actor, request)
    batch_queries = len(statements) - before
    by_id = {record.entity.entity_id: record for record in result.records}
    assert (
        by_id[1].ownership_status == "missing"
        and "data_owner" in by_id[1].missing_roles
    )
    assert by_id[2].ownership_status == "assigned"
    owner = next(item for item in by_id[2].assignments if item.role == "data_owner")
    assert owner.person.is_disabled and owner.origin == "direct"
    inherited = next(item for item in by_id[3].assignments if item.role == "data_owner")
    assert inherited.origin == "inherited" and inherited.source_entity_id == 10
    assert by_id[6].ownership_status == "conflicting"
    custodians = [
        item for item in by_id[1].assignments if item.role == "data_custodian"
    ]
    assert [
        (item.person.id, item.source_entity_id, item.origin) for item in custodians
    ] == [(12, 100, "inherited")]
    assert all(item.accountability == "supporting" for item in custodians)
    assert (
        len([item for item in by_id[1].assignments if item.role == "data_domain_owner"])
        == 1
    )
    assert all(
        set(item.person.model_dump()) == {"id", "display_name", "is_disabled"}
        for record in result.records
        for item in record.assignments
    )
    before = len(statements)
    single = advanced.get_maturity_responsibility_context(
        db, actor, request.model_copy(update={"entities": request.entities[:1]})
    )
    assert single.entity_total == 1 and len(statements) - before == batch_queries


def test_mysql_briefing_composes_one_clock_without_shared_buckets_or_model(
    analytical_db,
):
    """Bounded review examples share exact scope/date metadata with all aggregate sections."""
    db, actor, _ = analytical_db
    result = advanced.prepare_domain_maturity_briefing(
        db,
        actor,
        BriefingRequest(
            domain_id=1,
            kpi_keys=[*PRODUCT_GAPS, *ASSET_GAPS],
            example_limit=2,
        ),
    )
    assert result.domain_name == "Finance"
    assert result.applied_scope.resolved_domain_ids == [1]
    assert not result.applied_scope.include_enterprise_shared
    assert not result.applied_scope.include_unassigned
    assert len(result.representative_findings) <= 2
    assert result.contract_diagnostics is not None
    assert result.sources is not None
    assert result.contract_diagnostics.uncovered_total == 6
    assert result.sources.totals.eligible_total == 4
    for section in [
        result.overview,
        *result.overlaps,
        result.sources,
        result.contract_diagnostics,
        result.responsibilities,
    ]:
        assert section.evaluation == result.evaluation
    descendants = advanced.prepare_domain_maturity_briefing(
        db,
        actor,
        BriefingRequest(
            domain_id=1,
            domain_scope="descendants",
            kpi_keys=list(PRODUCT_GAPS),
            example_limit=1,
        ),
    )
    assert descendants.applied_scope.resolved_domain_ids == [1, 2]
    assert descendants.contract_diagnostics is not None
    assert descendants.contract_diagnostics.uncovered_total == 7


def test_mysql_briefing_marks_failed_optional_section_without_fabricated_zeros(
    analytical_db,
    monkeypatch,
):
    """An independent Source failure leaves actual overview and Product evidence usable."""
    db, actor, _ = analytical_db

    def unavailable(*_args, **_kwargs):
        """A deliberate availability failure carries no substitute measurements."""
        raise HTTPException(503, "internal statement must not escape")

    monkeypatch.setattr(advanced, "summarize_maturity_by_source_system", unavailable)
    result = advanced.prepare_domain_maturity_briefing(
        db,
        actor,
        BriefingRequest(domain_id=1, kpi_keys=[*PRODUCT_GAPS, *ASSET_GAPS]),
    )
    assert result.sources is None
    assert result.section_availability["sources"] == "unavailable"
    assert "sources" in result.section_errors
    assert "internal" not in result.section_errors["sources"]
    assert result.contract_diagnostics is not None
    assert result.contract_diagnostics.uncovered_total == 6
    assert any("partial" in limitation for limitation in result.limitations)


def test_mysql_default_briefing_and_mixed_entity_responsibility_batch(analytical_db):
    """All six definitions and mixed lifecycle enums work without a model or per-record reads."""
    db, actor, _ = analytical_db
    briefing = advanced.prepare_domain_maturity_briefing(
        db,
        actor,
        BriefingRequest(domain_id=1),
    )
    assert len(briefing.definitions) == 6
    summary = {metric.kpi_key: metric for metric in briefing.overview.summary}
    assert summary["use_cases_without_meaningful_business_value"].numerator == 1
    assert summary["approved_cdes"].numerator == 1
    mixed = advanced.get_maturity_responsibility_context(
        db,
        actor,
        ResponsibilitiesRequest(
            domain_ids=[1],
            entities=[
                EntityReference(entity_type="data_asset", entity_id=3),
                EntityReference(entity_type="data_product", entity_id=1),
                EntityReference(entity_type="use_case", entity_id=3),
                EntityReference(entity_type="critical_data_element", entity_id=1),
            ],
        ),
    )
    assert mixed.entity_total == 4
    assert [record.entity.status for record in mixed.records] == [
        "missing",
        "published",
        "active",
        "APPROVED",
    ]


def test_mysql_briefing_fits_default_native_tool_context(analytical_db):
    """A real default Domain review must be usable inside the existing assistant budget."""
    db, actor, _ = analytical_db
    briefing = advanced.prepare_domain_maturity_briefing(
        db,
        actor,
        BriefingRequest(domain_id=1, example_limit=1),
    )
    state = assistant_context()
    receipt = state.register(BriefingBlock(data=briefing))
    assert len(receipt) <= state.settings.max_context_characters
    assert state.blocks["evidence-1"].data == briefing
    decoded = json.loads(receipt)
    assert "metadata_projection" in decoded
    assert decoded["block"]["data"]["representative_findings"] == [
        finding.model_dump(mode="json") for finding in briefing.representative_findings
    ]
    assert decoded["block"]["data"]["definitions"]
    assert "definitions" not in decoded["block"]["data"]["overview"]
    assert briefing.overview.definitions
