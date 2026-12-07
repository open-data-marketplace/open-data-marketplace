"""Verify bounded Data Quality findings use existing relationships and scoring."""

from datetime import UTC, datetime
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.critical_data_elements.enums import Criticality
from app.data_products.model import DataProduct
from app.data_quality.model import DataQualityRagStatus
from app.data_quality.schemas import (
    AssetReference,
    DataQualityProductAssessment,
    DataQualityProductAsset,
)
from app.data_quality.service import (
    PRODUCT_LOW_QUALITY_SELECTION_POLICY,
    matches_low_quality_product,
)
from app.mcp import data_quality_insights as insights
from app.mcp.data_quality_insights import (
    CDEWithoutChecksInput,
    ProductsWithLowQualityInput,
    ProductsWithoutCoverageInput,
    SourceSystemsWithoutChecksInput,
    UseCasesAtQualityRiskInput,
)
from app.users.model import User

ASSESSED_AT = datetime(2026, 10, 27, 12, 0, tzinfo=UTC)


@pytest.fixture
def low_quality_catalog(monkeypatch):
    """Synthetic current assessments isolate selection from SQL and external providers."""
    rows: list[tuple[int, str, str | None, DataQualityRagStatus, bool, str]] = [
        (1, "Critical numeric", "98", "red", True, "100"),
        (2, "Ordinary Red", "60", "red", False, "100"),
        (3, "Critical unscored", None, "red", True, "100"),
        (4, "Amber high", "88", "amber", False, "100"),
        (5, "Threshold equal", "80", "amber", False, "100"),
        (6, "Unknown numeric", "10", "unknown", False, "100"),
        (7, "Unknown unscored", None, "unknown", False, "100"),
        (8, "Lower coverage", "50", "red", False, "40"),
        (9, "Green", "99", "green", False, "100"),
    ]
    products = [DataProduct(id=row[0], name=row[1], domain_id=1) for row in rows]
    assessments = {
        identifier: product_quality(
            identifier,
            score=score,
            rag_status=rag,
            asset_ids=(identifier,),
            critical_failure=critical,
        ).model_copy(update={"coverage": Decimal(coverage)})
        for identifier, _name, score, rag, critical, coverage in rows
    }
    evidence = {}
    for identifier in (1, 3):
        reference = insights.QualityRelatedEntity(
            entity_type="data_quality_check",
            entity_id=100 + identifier,
            name="Critical check (fail)",
        )
        evidence[identifier] = (
            insights._asset_ref(identifier, "Asset"),
            [reference],
            [reference],
        )
    monkeypatch.setattr(insights, "_products", lambda *_args, **_kwargs: products)
    monkeypatch.setattr(insights, "_owner_labels", lambda *_args: {})
    monkeypatch.setattr(insights, "_domain_names", lambda *_args: {1: "Claims"})
    monkeypatch.setattr(insights, "_product_assessments", lambda *_args: assessments)
    monkeypatch.setattr(
        insights, "_check_counts", lambda *_args: {i: 1 for i in assessments}
    )
    monkeypatch.setattr(insights, "_check_evidence", lambda *_args: evidence)
    return assessments


@pytest.mark.parametrize(
    ("selectors", "expected"),
    [
        ({}, [1, 3, 8, 2]),
        ({"maximum_score": "60"}, [1, 3, 8]),
        ({"maximum_score": "50"}, [1, 3]),
        ({"maximum_score": "90"}, [1, 3, 8, 2, 5, 4]),
        ({"rag_status": "red", "maximum_score": "0"}, [1, 3, 8, 2]),
        ({"rag_status": "amber", "maximum_score": "0"}, [5, 4]),
        ({"rag_status": "green"}, [9]),
        ({"rag_status": "unknown"}, []),
        ({"minimum_coverage": "100"}, [1, 3, 2]),
        ({"minimum_coverage": "40"}, [1, 3, 8, 2]),
        ({"rag_status": "red", "minimum_coverage": "41"}, [1, 3, 2]),
    ],
)
def test_low_quality_selection_policy(low_quality_catalog, selectors, expected):
    """Critical overrides, strict thresholds and explicit selectors share one policy."""
    page = insights.get_data_products_with_low_quality(
        MagicMock(), User(id=1, role="admin"), ProductsWithLowQualityInput(**selectors)
    )
    assert [item.entity_id for item in page.items] == expected
    assert page.pagination.total == len(expected)
    assert page.summary.total_entities_evaluated == len(low_quality_catalog)
    assert page.summary.quality_risks == len(expected)
    assert any(
        PRODUCT_LOW_QUALITY_SELECTION_POLICY in text for text in page.limitations
    )


def test_low_quality_coverage_also_filters_critical_findings(low_quality_catalog):
    """Critical status does not bypass an explicitly requested evidence-coverage floor."""
    low_quality_catalog[1].coverage = Decimal("39")
    low_quality_catalog[3].coverage = Decimal("40")
    page = insights.get_data_products_with_low_quality(
        MagicMock(),
        User(id=1, role="admin"),
        ProductsWithLowQualityInput(minimum_coverage=Decimal("40")),
    )
    assert [item.entity_id for item in page.items] == [3, 8, 2]


def test_low_quality_pages_have_stable_order_and_complete_totals(
    low_quality_catalog, monkeypatch
):
    """Page boundaries never reorder or duplicate equal-score, equal-name findings."""
    low_quality_catalog[2].score = low_quality_catalog[8].score
    # Matching labels exercise the final stable entity-ID tie breaker.
    products = [
        DataProduct(id=i, name="Same", domain_id=1)
        for i in reversed(low_quality_catalog)
    ]
    with monkeypatch.context() as patch:
        patch.setattr(insights, "_products", lambda *_args, **_kwargs: products)
        pages = [
            insights.get_data_products_with_low_quality(
                MagicMock(),
                User(id=1, role="admin"),
                ProductsWithLowQualityInput(limit=2, offset=offset),
            )
            for offset in (0, 2, 4)
        ]
    assert [[item.entity_id for item in page.items] for page in pages] == [
        [1, 3],
        [2, 8],
        [],
    ]
    assert [page.pagination.has_more for page in pages] == [True, False, False]
    assert all(page.pagination.total == page.summary.findings == 4 for page in pages)


@pytest.mark.parametrize(
    ("score", "rag", "critical", "selected"),
    [
        ("98", "red", True, True),
        (None, "red", True, True),
        (None, "red", False, True),
        (None, "amber", False, False),
        ("98", "red", False, False),
        ("79.99", "amber", False, True),
        ("80", "amber", False, False),
        ("10", "unknown", True, False),
    ],
)
def test_shared_low_quality_predicate_null_and_critical_semantics(
    score, rag, critical, selected
):
    """Selection trusts the projection's status and critical flags without scoring again."""
    assessment = product_quality(
        1, score=score, rag_status=rag, asset_ids=(1,), critical_failure=critical
    )
    assert (
        matches_low_quality_product(assessment, maximum_score=Decimal("80")) is selected
    )


def product_quality(
    product_id: int,
    *,
    score: str | None,
    rag_status: DataQualityRagStatus,
    asset_ids: tuple[int, ...] = (),
    critical_failure: bool = False,
    failed_checks: int = 0,
    error_checks: int = 0,
    missing_checks: int = 0,
) -> DataQualityProductAssessment:
    assets = [
        DataQualityProductAsset(
            asset=AssetReference(
                id=asset_id,
                name=f"Asset {asset_id}",
                asset_type_id=1,
                asset_type_name="Table",
                source_system_id=None,
            ),
            score=Decimal(score) if score is not None else None,
            rag_status=rag_status,
            coverage=Decimal("100"),
            critical_failure=critical_failure,
            total_checks=failed_checks + error_checks + missing_checks,
            passed_checks=0,
            warned_checks=0,
            failed_checks=failed_checks,
            error_checks=error_checks,
            missing_checks=missing_checks,
            assessed_at=ASSESSED_AT,
            latest_execution_at=ASSESSED_AT,
        )
        for asset_id in asset_ids
    ]
    return DataQualityProductAssessment(
        product_id=product_id,
        score=Decimal(score) if score is not None else None,
        rag_status=rag_status,
        coverage=Decimal("100") if assets else Decimal("0"),
        asset_coverage=Decimal("100") if assets else Decimal("0"),
        total_assets=len(assets),
        assets_with_valid_assessments=len(assets) if score is not None else 0,
        assets_without_assessments=0,
        assets_with_unknown_assessments=0,
        total_checks=failed_checks + error_checks + missing_checks,
        passed_checks=0,
        warned_checks=0,
        failed_checks=failed_checks,
        error_checks=error_checks,
        missing_checks=missing_checks,
        assessed_at=ASSESSED_AT,
        assets=assets,
        contributing_assets=assets if score is not None else [],
        unknown_assets=[],
    )


def test_cde_follows_published_term_product_asset_relationships(monkeypatch) -> None:
    """Unresolved mappings and Assets without checks remain different findings."""
    cdes = [
        (
            SimpleNamespace(
                id=1,
                criticality=Criticality.CRITICAL,
                data_domain_id=None,
                owner_id=None,
            ),
            SimpleNamespace(id=11, name="Customer identifier"),
        ),
        (
            SimpleNamespace(
                id=2,
                criticality=Criticality.HIGH,
                data_domain_id=None,
                owner_id=None,
            ),
            SimpleNamespace(id=12, name="Account identifier"),
        ),
    ]
    asset = SimpleNamespace(id=22, name="customer_table", display_name=None)
    db = MagicMock()
    db.execute.return_value = [(2, asset)]
    monkeypatch.setattr(insights, "_authorize", lambda _actor: None)
    monkeypatch.setattr(insights, "_cde_rows", lambda *_args: cdes)
    monkeypatch.setattr(insights, "_owner_labels", lambda *_args: {})
    monkeypatch.setattr(insights, "_domain_names", lambda *_args: {})
    monkeypatch.setattr(insights, "_check_counts", lambda *_args: {})

    page = insights.get_cdes_without_quality_checks(
        db, User(id=1, role="admin"), CDEWithoutChecksInput()
    )

    by_id = {item.entity_id: item for item in page.items}
    assert by_id[1].finding_type == "unresolved_asset_mapping"
    assert by_id[1].severity == "critical"
    assert by_id[2].finding_type == "no_active_checks"
    assert by_id[2].associated_assets[0].entity_id == 22
    assert page.summary.entities_without_assets == 1
    statement = db.execute.call_args.args[0]
    assert "data_product_business_term.state" in str(statement)
    assert "published" in statement.compile().params.values()


def test_product_coverage_separates_missing_assets_checks_and_error_results(
    monkeypatch,
) -> None:
    """A completed error result is evidence, not an absent result."""
    products = [
        SimpleNamespace(id=1, name="No Assets", domain_id=1, data_product_owner_id=7),
        SimpleNamespace(id=2, name="No Checks", domain_id=1, data_product_owner_id=7),
        SimpleNamespace(
            id=3, name="Error Result", domain_id=1, data_product_owner_id=7
        ),
        SimpleNamespace(id=4, name="No Results", domain_id=1, data_product_owner_id=7),
    ]
    assessments = {
        1: product_quality(1, score=None, rag_status="unknown"),
        2: product_quality(2, score=None, rag_status="unknown", asset_ids=(20,)),
        3: product_quality(
            3,
            score=None,
            rag_status="unknown",
            asset_ids=(30,),
            error_checks=1,
        ),
        4: product_quality(
            4,
            score=None,
            rag_status="unknown",
            asset_ids=(40,),
            missing_checks=1,
        ),
    }
    db = MagicMock()
    monkeypatch.setattr(insights, "_authorize", lambda _actor: None)
    monkeypatch.setattr(insights, "_products", lambda *_args, **_kwargs: products)
    monkeypatch.setattr(insights, "_owner_labels", lambda *_args: {})
    monkeypatch.setattr(insights, "_domain_names", lambda *_args: {})
    monkeypatch.setattr(
        insights,
        "_product_context",
        lambda *_args: (
            assessments,
            {30: 1, 40: 1},
        ),
    )

    page = insights.get_data_products_without_quality_coverage(
        db, User(id=1, role="admin"), ProductsWithoutCoverageInput()
    )

    assert [item.entity_id for item in page.items] == [2]
    assert page.summary.entities_without_assets == 1
    assert page.summary.entities_with_checks_without_valid_results == 1


def test_low_quality_excludes_unknown_but_keeps_critical_red_null_score(
    monkeypatch,
) -> None:
    """Critical RAG remains actionable even when no numeric score is available."""
    products = [
        SimpleNamespace(id=1, name="Unknown", domain_id=1, data_product_owner_id=7),
        SimpleNamespace(id=2, name="Critical", domain_id=1, data_product_owner_id=7),
    ]
    assessments = {
        1: product_quality(1, score=None, rag_status="unknown", asset_ids=(11,)),
        2: product_quality(
            2,
            score=None,
            rag_status="red",
            asset_ids=(22,),
            critical_failure=True,
            failed_checks=1,
        ),
    }
    asset_ref = insights._asset_ref(22, "Asset 22")
    critical_ref = insights.QualityRelatedEntity(
        entity_type="data_quality_check",
        entity_id=30,
        name="Critical check (fail)",
        url="#data-assets/22",
    )
    db = MagicMock()
    monkeypatch.setattr(insights, "_authorize", lambda _actor: None)
    monkeypatch.setattr(insights, "_products", lambda *_args, **_kwargs: products)
    monkeypatch.setattr(insights, "_owner_labels", lambda *_args: {})
    monkeypatch.setattr(insights, "_domain_names", lambda *_args: {})
    monkeypatch.setattr(
        insights,
        "_product_context",
        lambda *_args: (assessments, {11: 1, 22: 1}),
    )
    monkeypatch.setattr(
        insights,
        "_check_evidence",
        lambda *_args: {22: (asset_ref, [critical_ref], [critical_ref])},
    )

    page = insights.get_data_products_with_low_quality(
        db, User(id=1, role="admin"), ProductsWithLowQualityInput()
    )

    assert [item.entity_id for item in page.items] == [2]
    assert page.items[0].quality_score is None
    assert page.items[0].severity == "critical"
    assert page.items[0].critical_failures == [critical_ref]


def test_low_quality_numeric_threshold_excludes_higher_amber_score(monkeypatch) -> None:
    """A numeric cutoff does not add higher-scoring Products by adverse RAG alone."""
    products = [
        SimpleNamespace(
            id=1, name="Below threshold", domain_id=1, data_product_owner_id=7
        ),
        SimpleNamespace(
            id=2, name="Amber above threshold", domain_id=1, data_product_owner_id=7
        ),
    ]
    assessments = {
        1: product_quality(1, score="71.61", rag_status="red", asset_ids=(11,)),
        2: product_quality(2, score="87.50", rag_status="amber", asset_ids=(22,)),
    }
    db = MagicMock()
    monkeypatch.setattr(insights, "_authorize", lambda _actor: None)
    monkeypatch.setattr(insights, "_products", lambda *_args, **_kwargs: products)
    monkeypatch.setattr(insights, "_owner_labels", lambda *_args: {})
    monkeypatch.setattr(insights, "_domain_names", lambda *_args: {})
    monkeypatch.setattr(
        insights, "_product_context", lambda *_args: (assessments, {11: 1, 22: 1})
    )
    monkeypatch.setattr(insights, "_check_evidence", lambda *_args: {})

    page = insights.get_data_products_with_low_quality(
        db, User(id=1, role="admin"), ProductsWithLowQualityInput()
    )

    assert [item.entity_id for item in page.items] == [1]


def test_source_system_partial_coverage_includes_shared_sources_and_domain_descendants(
    monkeypatch,
) -> None:
    """Source coverage uses direct active Assets and keeps shared attribution clear."""
    systems = [
        SimpleNamespace(
            id=5,
            name="Shared Source",
            data_domain_id=None,
            application_domain_id=7,
            application_owner_id=None,
        ),
        SimpleNamespace(
            id=6,
            name="Empty Source",
            data_domain_id=None,
            application_domain_id=8,
            application_owner_id=None,
        ),
    ]
    assets = [
        (5, SimpleNamespace(id=50, name="checked", display_name=None)),
        (5, SimpleNamespace(id=51, name="unchecked", display_name=None)),
    ]
    db = MagicMock()
    db.get.return_value = SimpleNamespace(id=7)
    db.scalars.return_value = systems
    db.execute.return_value = assets
    monkeypatch.setattr(insights, "_authorize", lambda _actor: None)
    monkeypatch.setattr(insights, "_owner_labels", lambda *_args: {})
    monkeypatch.setattr(insights, "_domain_names", lambda *_args: {})
    monkeypatch.setattr(insights, "_check_counts", lambda *_args: {50: 1})
    monkeypatch.setattr(
        insights.application_domain_scope,
        "descendant_domain_ids",
        lambda *_args: {7, 8},
    )

    page = insights.get_source_systems_without_quality_checks(
        db,
        User(id=1, role="admin"),
        SourceSystemsWithoutChecksInput(application_domain_id=7),
    )

    assert page.items[0].finding_type == "partial_active_check_coverage"
    assert page.items[0].coverage == Decimal("50.00")
    assert page.items[0].data_domain_name == "Enterprise shared"
    assert page.summary.entities_without_assets == 1
    source_query = db.scalars.call_args.args[0]
    assert "application_domain_id" in str(source_query)
    values = source_query.compile().params.values()
    bound_ids = {
        identity
        for value in values
        for identity in (value if isinstance(value, list) else [value])
    }
    assert {7, 8} <= bound_ids


def test_use_case_risk_requires_explicit_product_association(monkeypatch) -> None:
    """Linked Products distinguish measured risk from missing check coverage."""
    use_cases = [
        SimpleNamespace(
            id=1,
            name="Risk and coverage use case",
            domain_id=1,
            use_case_owner_id=9,
        ),
        SimpleNamespace(
            id=2,
            name="Coverage-only use case",
            domain_id=1,
            use_case_owner_id=9,
        ),
        SimpleNamespace(
            id=3,
            name="Unlinked use case",
            domain_id=1,
            use_case_owner_id=9,
        ),
    ]
    product = SimpleNamespace(
        id=22,
        name="Critical product",
        domain_id=1,
        data_product_owner_id=7,
    )
    uncovered_product = SimpleNamespace(
        id=23,
        name="Uncovered product",
        domain_id=1,
        data_product_owner_id=7,
    )
    assessment = product_quality(
        22, score=None, rag_status="red", asset_ids=(220,), critical_failure=True
    )
    uncovered_assessment = product_quality(
        23, score=None, rag_status="unknown", asset_ids=(230,)
    )
    db = MagicMock()
    db.scalars.side_effect = [
        use_cases,
        [
            SimpleNamespace(
                id=9, display_name="Owner", firstname="", lastname="", username="owner"
            )
        ],
    ]
    db.execute.return_value = [
        (1, product),
        (1, uncovered_product),
        (2, uncovered_product),
    ]
    monkeypatch.setattr(insights, "_authorize", lambda _actor: None)
    monkeypatch.setattr(
        insights,
        "_product_context",
        lambda *_args: ({22: assessment, 23: uncovered_assessment}, {220: 1}),
    )
    monkeypatch.setattr(insights, "_domain_names", lambda *_args: {1: "Customer"})
    monkeypatch.setattr(insights, "_check_evidence", lambda *_args: {})

    page = insights.get_use_cases_at_quality_risk(
        db, User(id=1, role="admin"), UseCasesAtQualityRiskInput()
    )

    findings = {item.entity_id: item for item in page.items}
    assert set(findings) == {1, 2}
    assert findings[1].finding_type == "potential_quality_risk"
    assert findings[1].quality_score is None
    assert findings[1].rag_status == "red"
    assert findings[1].associated_products[0].entity_id == 22
    assert findings[1].unassessed_products[0].entity_id == 23
    assert findings[2].finding_type == "unassessed_quality_coverage"
    assert findings[2].quality_score is None
    assert findings[2].associated_products == []
    assert findings[2].unassessed_products[0].entity_id == 23
    assert page.summary.coverage_gaps == 2
    assert page.summary.quality_risks == 1
    relationship_query = db.execute.call_args.args[0]
    assert "data_product_use_case" in str(relationship_query)


def test_insight_evidence_references_are_bounded_with_explicit_limitation() -> None:
    """Large relationship sets cannot overflow a tool response silently."""
    item = insights.DataQualityInsightItem(
        entity_type="data_product",
        entity_id=22,
        name="Product",
        url="#products/22",
        finding_type="low_quality",
        severity="medium",
        reason="Current quality is adverse.",
        recommendation="Review Assets.",
        associated_assets=[
            insights.QualityRelatedEntity(
                entity_type="data_asset",
                entity_id=identity,
                name=f"Asset {identity}",
            )
            for identity in range(11)
        ],
    )

    page = insights._finish([item], evaluated=1, limit=25, offset=0)

    assert len(page.items[0].associated_assets) == 10
    assert page.items[0].related_entities_truncated is True
    assert any("capped at 10" in limitation for limitation in page.limitations)
