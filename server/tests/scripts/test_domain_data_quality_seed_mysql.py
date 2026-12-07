"""Exercise DAP quality history, projections, endpoints and reruns on PostgreSQL."""

from collections import Counter
from collections.abc import Generator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401
from tests.scripts.seed_support import seed_policy_administrator

# isort: split
from app.assets.model import Asset, AssetRelationship, AssetRelationshipType, AssetType
from app.core.database.session import engine, get_db
from app.core.dependencies import get_catalogue_reader
from app.data_products.model import DataProduct
from app.data_quality import service
from app.data_quality.hierarchy import read_asset_aggregate
from app.data_quality.model import (
    DataQualityAssessment,
    DataQualityCheck,
    DataQualityExecution,
    DataQualityResult,
)
from app.data_quality.scoring import calculate_asset_quality, load_asset_qualities
from app.domains.model import Domain
from app.main import app
from app.use_cases.model import UseCase
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from scripts.reference_domain_data_products import PRODUCTS
from scripts.reference_domain_data_quality import DOMAIN_DQ_PROFILES
from scripts.reference_use_cases import USE_CASES
from scripts.seed_application_domains_and_daps import seed as seed_daps
from scripts.seed_dap_technical_assets import DOMAIN_ASSETS
from scripts.seed_dap_technical_assets import seed as seed_assets
from scripts.seed_domain_data_products import seed as seed_products
from scripts.seed_domain_data_quality import INSTANCE, PROVIDER, _plan, seed
from scripts.seed_reference_data import DOMAINS, username

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)


@pytest.fixture
def db(mysql_catalogue) -> Generator[Session, None, None]:
    """Keep the entire demo chain and API commits isolated by an outer rollback."""
    isolated, _config = mysql_catalogue
    with isolated.connect() as connection, connection.begin() as transaction:
        with Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
            autoflush=False,
        ) as session:
            try:
                yield session
            finally:
                transaction.rollback()


def _domain_owners(db: Session) -> None:
    """Provide domain ownership without depending on unrelated glossary seeding."""
    with db.begin():
        for definition in DOMAINS:
            people = []
            for position in range(2):
                handle = username(definition, position)
                user = db.scalar(select(User).where(User.username == handle))
                if user is None:
                    first, last = definition.people[position]
                    user = User(
                        username=handle,
                        firstname=first,
                        lastname=last,
                        email=f"{handle}@example.test",
                        password="!",
                    )
                    db.add(user)
                    db.flush()
                people.append(user)
            domain = db.scalar(select(Domain).where(Domain.name == definition.name))
            if domain is None:
                domain = Domain(
                    name=definition.name,
                    description=definition.description,
                    functional_owner_id=people[0].id,
                    parent_domain_id=(
                        db.scalar(
                            select(Domain.id).where(
                                Domain.name
                                == next(
                                    item.name
                                    for item in DOMAINS
                                    if item.key == definition.parent_key
                                )
                            )
                        )
                        if definition.parent_key is not None
                        else None
                    ),
                )
                db.add(domain)
                db.flush()
            assert domain.functional_owner_id == people[0].id
            for index, person in enumerate(people):
                role = "data_domain_owner" if index == 0 else "lead_data_steward"
                if (
                    db.scalar(
                        select(UserDomainResponsibility).where(
                            UserDomainResponsibility.domain_id == domain.id,
                            UserDomainResponsibility.user_id == person.id,
                        )
                    )
                    is None
                ):
                    db.add(
                        UserDomainResponsibility(
                            domain_id=domain.id,
                            user_id=person.id,
                            role=role,
                            created_by_user_id=people[0].id,
                        )
                    )
            db.flush()
            # Operational Products now require their declared consumer scenarios even in the minimal DQ fixture.
            for scenario in USE_CASES[definition.key]:
                if (
                    db.scalar(
                        select(UseCase.id).where(
                            UseCase.domain_id == domain.id,
                            UseCase.name == scenario.name,
                        )
                    )
                    is None
                ):
                    db.add(
                        UseCase(
                            name=scenario.name,
                            description=scenario.description,
                            business_objective=scenario.business_objective,
                            type=scenario.type,
                            use_case_owner_id=people[0].id,
                            domain_id=domain.id,
                            status="active",
                        )
                    )
            db.flush()


def test_domain_seed_history_scoping_rollups_endpoints_and_idempotency(
    db: Session,
) -> None:
    """Verify persisted evidence, not merely requested demo colors or row counts."""
    _domain_owners(db)
    seed_policy_administrator(db)
    seed_daps(db)
    seed_assets(db)
    seed_products(db)

    with db.begin():
        table_type = db.scalar(select(AssetType).where(AssetType.code == "table"))
        assert table_type is not None
        unrelated = Asset(
            name="Independent quality fixture", asset_type_id=table_type.id
        )
        db.add(unrelated)
        db.flush()
        manual = DataQualityCheck(
            asset_id=unrelated.id,
            name="Independent Identifier Must Be Present",
            provider="local",
            status="active",
        )
        db.add(manual)
        db.flush()
        db.refresh(manual)
        preserved = (manual.name, manual.updated_at)
    now = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    report = seed(db, reference_time=now)
    expected_monitored = sum(
        len(profile.check_counts) for profile in DOMAIN_DQ_PROFILES.values()
    )
    assert report["totals"]["monitored_tables"] == expected_monitored
    assert report["totals"]["checks"] == sum(
        sum(profile.check_counts) + 2 for profile in DOMAIN_DQ_PROFILES.values()
    )
    assert report["totals"]["results"] > 1500
    assert report["totals"]["assessments"] > 300
    plans, inventory = _plan(db)
    assert len(plans) == expected_monitored
    assert sum(
        asset.asset_type.code == "table"
        for assets in inventory.values()
        for asset in assets
    ) == sum(len(definition.tables) for definition in DOMAIN_ASSETS)
    ids = [plan.asset.id for plan in plans]
    checks = list(
        db.scalars(
            select(DataQualityCheck).where(
                DataQualityCheck.external_instance == INSTANCE
            )
        )
    )
    assert {check.asset_id for check in checks} == set(ids)
    assert all(check.provider == PROVIDER for check in checks)
    assert {check.status for check in checks} == {"active", "inactive", "deprecated"}
    assert Counter(check.asset_id for check in checks).most_common(1)[0][1] >= 10
    results = list(
        db.scalars(
            select(DataQualityResult).where(
                DataQualityResult.check_id.in_([check.id for check in checks])
            )
        )
    )
    assert {result.outcome for result in results} == {"pass", "warn", "fail", "error"}
    currents = Counter(
        result.check_id for result in results if result.record_status == "current"
    )
    assert max(currents.values()) == 1
    for check_id in currents:
        history = [result for result in results if result.check_id == check_id]
        assert max(history, key=lambda row: row.executed_at).record_status == "current"
    assert any(
        check.status == "active" and check.id not in currents for check in checks
    )
    states = load_asset_qualities(db, ids, now)
    assert {state.rag_status for state in states.values()} == {
        "green",
        "amber",
        "red",
        "unknown",
    }
    assert any(state.critical_failure for state in states.values())
    assert any(
        state.critical_failure and state.score is not None and state.score >= 80
        for state in states.values()
    )
    snapshots = list(
        db.scalars(
            select(DataQualityAssessment).where(DataQualityAssessment.asset_id.in_(ids))
        )
    )
    assert (
        len([row for row in snapshots if row.record_status == "current"])
        == expected_monitored
    )
    # Reconstruct each historical snapshot from evidence available at that time.
    executions = {
        row.id: row
        for row in db.scalars(
            select(DataQualityExecution).where(
                DataQualityExecution.external_instance == INSTANCE
            )
        )
    }
    for snapshot in snapshots:
        active = [
            check
            for check in checks
            if check.asset_id == snapshot.asset_id and check.status == "active"
        ]
        historical_results = {}
        for check in active:
            candidates = [
                result
                for result in results
                if result.check_id == check.id
                and result.executed_at <= snapshot.assessed_at
            ]
            if candidates:
                latest = max(
                    candidates,
                    key=lambda result: (result.executed_at, result.execution_id),
                )
                historical_results[check.id] = (latest, executions[latest.execution_id])
        state = calculate_asset_quality(
            active, historical_results, snapshot.assessed_at
        )
        assert (snapshot.score, snapshot.coverage, snapshot.rag_status) == (
            state.score,
            state.coverage,
            state.rag_status,
        )
    for scenario in ("improving", "declining"):
        sample = next(plan for plan in plans if plan.scenario == scenario)
        history = sorted(
            [row for row in snapshots if row.asset_id == sample.asset.id],
            key=lambda row: row.assessed_at,
        )
        assert len(history) >= 5
        initial, final = history[0].score, history[-1].score
        assert initial is not None and final is not None
        if scenario == "improving":
            assert initial < final
        else:
            assert initial > final
    db.commit()
    rerun = seed(db, reference_time=now)
    assert set(rerun["created"].values()) == {0}
    db.refresh(manual)
    assert (manual.name, manual.updated_at) == preserved
    domains = service.read_domain_quality_overview(db)
    by_name = {item.domain_name: item for item in domains.items}
    assert (
        by_name["Finance"].total_active_checks
        > by_name["Human Resources"].total_active_checks
    )
    products = list(
        db.scalars(
            select(DataProduct).where(
                DataProduct.name.in_(
                    (
                        "General Ledger & Reconciliation",
                        "Workforce Overview",
                    )
                )
            )
        )
    )
    assert len(products) == 2
    product_quality = {
        product.name: service.read_product_assessment(db, product.id)
        for product in products
    }
    assert (
        product_quality["General Ledger & Reconciliation"].asset_coverage
        > product_quality["Workforce Overview"].asset_coverage
    )
    all_products = list(
        db.scalars(
            select(DataProduct).where(
                DataProduct.name.in_([definition.name for definition in PRODUCTS]),
            )
        )
    )
    # Quality rollups cover the whole declared portfolio, including country Products.
    assert Counter(product.name for product in all_products) == Counter(
        definition.name for definition in PRODUCTS
    )
    rollups = [
        service.read_product_assessment(db, product.id) for product in all_products
    ]
    assert any(rollup.rag_status == "red" for rollup in rollups)
    assert any(
        len({asset.rag_status for asset in rollup.assets}) > 1 for rollup in rollups
    )
    database = next(
        asset for asset in inventory["finance"] if asset.asset_type.code == "catalog"
    )
    aggregate = read_asset_aggregate(db, database.id, now=now)
    assert aggregate.aggregation_type == "aggregated"
    assert aggregate.contributing_descendant_assets == 11
    sample = next(plan for plan in plans if plan.scenario == "improving")
    for days in (30, 60, 90):
        trend = service.read_quality_trend(db, asset_id=sample.asset.id, days=days)
        assert len(trend.points) == days
        assert sum(point.average_score is not None for point in trend.points) > 1
    assert sample.asset.source_system is not None
    domain_trend = service.read_quality_trend(
        db, data_domain_id=sample.asset.effective_domain_id, days=90
    )
    assert (
        len(
            {
                point.average_score
                for point in domain_trend.points
                if point.average_score is not None
            }
        )
        > 1
    )

    def override_db():
        """Serve the rollback-scoped database through real API serializers."""
        yield db

    user = db.scalar(select(User).where(User.is_disabled.is_(False)))
    previous_overrides = app.dependency_overrides.copy()
    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_catalogue_reader] = lambda: user
    try:
        client = TestClient(app)
        check = checks[0]
        paths = [
            f"/data-quality/checks?asset_id={sample.asset.id}",
            f"/data-quality/checks?source_system_id={sample.asset.source_system_id}",
            "/data-quality/checks?latest_outcome=fail",
            f"/data-quality/checks/{check.id}/results",
            f"/data-quality/assets/{sample.asset.id}/assessment",
            f"/data-quality/assets/{sample.asset.id}/history",
            f"/assets/{sample.asset.id}/data-quality",
            f"/assets/{database.id}/data-quality/aggregate",
            f"/data-quality/products/{products[0].id}/assessment",
            "/data-quality/domains/overview",
            "/data-quality/overview",
            f"/data-quality/trend?asset_id={sample.asset.id}&days=90",
            "/data-quality/summary",
        ]
        for path in paths:
            response = client.get(path)
            assert response.status_code == 200, (path, response.text)
        searched = client.get("/data-quality/checks", params={"search": check.name})
        assert searched.status_code == 200
        assert any(row["name"] == check.name for row in searched.json()["items"])
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)
    contains = db.scalar(
        select(AssetRelationshipType).where(AssetRelationshipType.code == "contains")
    )
    assert contains is not None
    cross_domain_parent = db.begin_nested()
    db.add(
        AssetRelationship(
            relationship_type_id=contains.id,
            source_asset_id=database.id,
            target_asset_id=sample.asset.id,
        )
    )
    db.flush()
    with pytest.raises(RuntimeError, match="conflicting hierarchy"):
        _plan(db)
    cross_domain_parent.rollback()
    db.commit()
    later = seed(db, reference_time=now + timedelta(days=1))
    assert later["created"]["checks"] == 0
    assert later["created"]["executions"] > 0
    assert later["created"]["results"] > 0
    with pytest.raises(ValueError, match="precedes existing"):
        seed(db, reference_time=now)
    checks[0].name = "Manually curated quality rule"
    db.commit()
    with pytest.raises(RuntimeError, match="was curated"):
        seed(db, reference_time=now + timedelta(days=1))
    db.refresh(checks[0])
    assert checks[0].name == "Manually curated quality rule"
