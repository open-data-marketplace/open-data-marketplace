"""Approved synthetic observations, not substitutes for checked database calculations."""

from datetime import UTC, datetime
from decimal import Decimal

from app.critical_data_elements.enums import CDEStatus, Criticality
from app.data_management_maturity.metric_catalogue import BY_ID
from app.mcp import data_quality_insights as insights
from app.mcp import navigation as nav
from app.mcp import runtime, schemas
from app.mcp.maturity_schemas import (
    MaturityExplanationResponse,
    MaturityOverviewResponse,
)
from tests.data_management_maturity.test_maturity_assistant import (
    explanation,
    overview,
    records,
)
from tests.investigations.test_investigation_contract import metric
from tests.mcp.test_mcp_quality_issue_navigation import check, result

NOW = datetime(2026, 1, 1, tzinfo=UTC)
OWNER = schemas.OwnerSummary(user_id=7, display_name="Synthetic owner")


def reference(kind, identity, name="Synthetic"):
    # Fixture IDs are intentionally different across entity types to catch accidental reuse.
    return schemas.EntityReference(
        id=identity, entity_type=kind, name=name, url=f"/{kind}/{identity}"
    )


def meta(partial=False):
    # Hidden existence is never encoded in the authorized relationship total.
    return schemas.RelationshipMetadata(
        included=True,
        complete=not partial,
        returned=1,
        total=2 if partial else 1,
        offset=0,
        limit=1,
        has_more=partial,
        next_offset=1 if partial else None,
        authorization_filtered=True,
        inaccessible_records="not_disclosed",
    )


def product(partial=False):
    # A Product can support navigation without expanding its children's histories.
    return schemas.DataProductDetail(
        id=42,
        name="Customer 360",
        url="/data-products/42",
        domain_id=1,
        status="published",
        product_type="subject-oriented",
        owner=OWNER,
        update_frequency="daily",
        certification_status=False,
        linked_data_assets=[reference("data_asset", 10)],
        linked_data_assets_meta=meta(partial),
        linked_use_cases=[reference("use_case", 70)],
        linked_use_cases_meta=meta(),
    )


def search():
    # Identical labels require stable identities and explicit disambiguation.
    products: list[schemas.DataProductSummary] = [
        product().model_copy(
            update={
                "id": i,
                "domain_id": d,
                "name": "Customer",
                "url": f"/data-products/{i}",
            }
        )
        for i, d in ((42, 1), (43, 2))
    ]
    return schemas.SearchDataProductsResponse(
        query="Customer",
        items=products,
        pagination=schemas.PaginationMetadata(
            offset=0, limit=20, returned=2, total=2, has_more=False
        ),
        filters_applied={},
    )


def cdes():
    # One mapped and one unmapped approved CDE belong in the headline denominator.
    return schemas.SearchCriticalDataElementsResponse(
        query="Claims",
        items=[
            schemas.CriticalDataElementSearchItem(
                id=80 + i,
                business_term_name="Customer",
                business_term_id=60 if i == 0 else None,
                scope="DOMAIN",
                domain_id=1,
                domain_name="Claims",
                criticality=Criticality.HIGH,
                status=CDEStatus.APPROVED,
                justification="Regulatory",
                owner=None,
                updated_at=NOW,
                url=f"/critical-data-elements/{80 + i}",
            )
            for i in range(2)
        ],
        pagination=schemas.PaginationMetadata(
            offset=0, limit=20, returned=2, total=2, has_more=False
        ),
        filters_applied={"statuses": ["APPROVED"]},
    )


def term():
    # Explicit Term mappings are distinct from Product-derived legacy coverage.
    return schemas.BusinessTermDetail(
        id=60,
        name="Customer",
        url="/business-terms/60",
        glossary_id=90,
        glossary_name="Approved",
        status="published",
        owner=OWNER,
        definition="Approved definition",
        archived=False,
        version=1,
        created_at=NOW,
        updated_at=NOW,
        mapped_assets=[
            schemas.MappedAssetReference(
                asset_id=10,
                name="Customer table",
                status="active",
                has_active_check=True,
            )
        ],
        mapped_assets_meta=meta(),
        mapping_basis="explicit_business_term_asset_mapping",
        mapped_assets_with_active_checks=1,
    )


def shared(domain=1):
    # The test oracle fixes exact ratios independently of the scripted provider.
    item = metric(
        1 if domain == 1 else 3,
        2 if domain == 1 else 4,
        "50.0" if domain == 1 else "75.0",
    )
    identity = "cde.configured_quality_coverage_pct"
    return schemas.SharedMetricDetail(
        **(
            item.model_dump()
            | {
                "metric_id": identity,
                "requested_domain_ids": [domain],
                "resolved_domain_ids": [domain],
                "lifecycle_filters": ["APPROVED"],
                "breakdowns": {},
                "definition": BY_ID[identity],
            }
        )
    )


def checks():
    # Outcome comes from measured evidence even though the check's name says 'always passes'.
    data = nav.QualityChecksInput(data_asset_id=10)
    return nav.QualityChecksPage(
        items=[check()],
        **nav._page(
            "data_quality_list_checks",
            data,
            1,
            1,
            [nav.reference("data_quality_check", 20)],
        ),
    )


def history():
    # Execution context never contains sibling results or internal diagnostic messages.
    data = nav.QualityHistoryInput(data_quality_check_id=20)
    return nav.QualityHistoryPage(
        check=check(),
        items=[result()],
        executions=[
            nav.ExecutionContext(
                id=30,
                execution_status="completed",
                started_at=NOW,
                completed_at=NOW,
            )
        ],
        **nav._page(
            "data_quality_get_check_history",
            data,
            1,
            1,
            [nav.reference("data_quality_result", 40)],
        ),
    )


def low_quality():
    # The approved critical override fixture is high-scoring Red, not high-scoring Amber.
    return insights.DataQualityInsightPage(
        summary=insights.DataQualityInsightSummary(
            total_entities_evaluated=2, findings=1, coverage_gaps=0, quality_risks=1
        ),
        items=[
            insights.DataQualityInsightItem(
                entity_type="data_product",
                entity_id=42,
                name="Customer 360",
                url="/data-products/42",
                finding_type="low_quality",
                severity="critical",
                quality_score=Decimal(95),
                rag_status="red",
                reason="Critical failed check",
                recommendation="Inspect measured results",
            )
        ],
        pagination=insights.DataQualityInsightPagination(
            limit=25, offset=0, total=1, has_more=False
        ),
        limitations=[
            "Critical Red overrides numeric selection; current observations only."
        ],
    )


def issue_detail():
    # Issue lifecycle and authorized linked identities are independent of Product permission.
    data = nav.IssueGetInput(data_issue_id=50)
    issue = nav.IssueSummary(
        id=50,
        reference="ISS-50",
        title="Recorded concern",
        status="IN_PROGRESS",
        severity="critical",
        data_domain_id=1,
        version=3,
        updated_at=NOW,
    )
    return nav.IssueDetailPage(
        issue=issue,
        description="Recorded concern",
        business_impact="Potential interruption",
        root_cause=None,
        resolution_summary=None,
        subjects=[
            nav.IssueSubject(
                entity_type="data_product",
                entity_id=42,
                source_reference="data_product:42",
                name="Customer 360",
                role="AFFECTED",
            )
        ],
        **nav._page("data_issue_get", data, 1, 1, [nav.reference("data_issue", 50)]),
    )


def observations(partial=False):
    # Every returned fixture is validated against the adapter's actual response type in the gate.
    detail = issue_detail()
    ownership_key = "data_assets_without_effective_data_owner"
    owner_page = records(ownership_key).model_copy(
        update={
            "records": [
                records(ownership_key)
                .records[0]
                .model_copy(
                    update={
                        "id": 10,
                        "status": "active",
                        "reason": "No effective enabled Data Owner.",
                    }
                )
            ]
        }
    )
    owner_explanation = explanation().model_copy(
        update={
            "definition": owner_page.definition,
            "entity": explanation().entity.model_copy(
                update={
                    "entity_type": "data_asset",
                    "entity_id": 10,
                    "canonical_url": "/assets/10",
                    "status": "active",
                }
            ),
            "caveats": [
                "Effective ownership includes established inheritance; missing direct assignment alone is insufficient."
            ],
        }
    )
    return {
        "data_product_search": search(),
        "data_product_list_low_quality": low_quality(),
        "data_product_get": product(partial),
        "cde_search": cdes(),
        "business_term_get": term(),
        "data_management_get_metric": shared(),
        "data_quality_list_checks": checks(),
        "data_quality_get_check_history": history(),
        "use_case_get": schemas.UseCaseDetail(
            id=70,
            name="Claims settlement",
            url="/use-cases/70",
            business_objective="Settle claims",
            status="active",
            owner=OWNER,
            type="defensive",
            created_at=NOW,
            updated_at=NOW,
        ),
        "data_issue_search": nav.IssueSearchPage(
            items=[detail.issue],
            **nav._page(
                "data_issue_search",
                nav.IssueSearchInput(severity="critical"),
                1,
                1,
                [nav.reference("data_issue", 50)],
            ),
        ),
        "data_issue_get": detail,
        "data_management_get_maturity": MaturityOverviewResponse(
            overview=overview(kpi_keys=[ownership_key]).model_copy(
                update={"summary": [owner_page.metric]}
            ),
            limitations=runtime._maturity_limitations(),
        ),
        "data_management_list_maturity_records": runtime._maturity_records_response(
            owner_page, sort_by="display_name", sort_order="asc"
        ),
        "data_management_analyze_maturity_record": MaturityExplanationResponse(
            explanation=owner_explanation, limitations=runtime._maturity_limitations()
        ),
    }
