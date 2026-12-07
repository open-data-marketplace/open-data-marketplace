"""Use Case portfolio facts, visibility, financial completeness and canonical DQ on MySQL."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.business_values.model import BusinessValue
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProductAsset, DataProductUseCase
from app.data_products.schemas import DataProductCreate
from app.data_quality.model import DataQualityCheck
from app.data_quality.schemas import DataQualityExecutionCreate
from app.data_quality.scoring import product_quality_projection
from app.data_quality.service import create_seed_execution, read_product_assessments
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.model import Domain
from app.main import app
from app.use_cases.model import UseCase, UseCaseActivity
from app.use_cases.overview import overview
from app.use_cases.overview_schemas import OverviewFilters
from app.users.model import User
from scripts.ui_product_fixtures import create_ui_product

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL *_test database",
)


def add_result(
    db,
    asset_id,
    outcome,
    *,
    weight="1",
    severity="medium",
    age=0,
    enabled=True,
    run_status="completed",
):
    # Real current pointers and executions exercise canonical freshness and execution-state semantics.
    check = DataQualityCheck(
        asset_id=asset_id,
        name=f"Portfolio check {uuid4().hex}",
        provider="local",
        weight=Decimal(weight),
        severity=severity,
        status="active" if enabled else "inactive",
        freshness_interval_hours=24,
    )
    db.add(check)
    db.flush()
    if outcome is not None:
        when = datetime.now(UTC) - timedelta(hours=age)
        create_seed_execution(
            db,
            DataQualityExecutionCreate.model_validate(
                {
                    "provider": "local",
                    "execution_status": run_status,
                    "started_at": when,
                    "completed_at": when,
                    "results": [
                        {"check_id": check.id, "outcome": outcome, "executed_at": when}
                    ],
                }
            ),
        )
    return check


@pytest.fixture
def world(mysql_catalogue):
    # A module-owned migrated schema and savepoints keep application/development data untouched.
    owned, _ = mysql_catalogue
    with (
        owned.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        prefix = uuid4().hex
        actor = User(
            username=prefix,
            password="unused",
            email=f"{prefix}@example.test",
            firstname="Portfolio",
            lastname="Owner",
            role="admin",
        )
        db.add(actor)
        db.flush()
        domain = Domain(
            name=f"Portfolio {prefix}",
            description="Test strategy",
            functional_owner_id=actor.id,
        )
        db.add(domain)
        db.flush()
        cases = []
        for index in range(7):
            case = UseCase(
                name=f"{chr(65 + index)} Portfolio",
                description="Governed business outcome",
                business_objective="Improve outcomes",
                type="defensive" if index % 2 else "offensive",
                status="active",
                use_case_owner_id=actor.id,
                domain_id=domain.id,
                strategic_importance="critical"
                if index == 0
                else "high"
                if index == 1
                else None,
                strategic_justification="Enterprise obligation" if index < 2 else None,
            )
            db.add(case)
            cases.append(case)
        db.flush()
        products = []
        assets = []
        for index in range(4):
            product = create_ui_product(
                DataProductCreate.model_validate(
                    {
                        "name": f"{prefix}-{index}",
                        "definition": "Governed dependency",
                        "type": "subject-oriented",
                        "update_frequency": "daily",
                        "data_product_owner_id": actor.id,
                        "domain_id": domain.id,
                        "certification_status": False,
                        "status": "published",
                    }
                ),
                db,
                actor,
                actor,
            )
            products.append(product)
            asset_id = db.scalar(
                select(DataProductAsset.asset_id).where(
                    DataProductAsset.data_product_id == product.id
                )
            )
            assets.append(asset_id)
        add_result(db, assets[0], "fail", severity="critical")
        add_result(db, assets[1], "warn")
        add_result(db, assets[1], "pass", weight="4")
        add_result(db, assets[2], "pass")
        for index, linked in enumerate([[0, 3], [1], [2], [], [3], [2, 3], [0]]):
            db.add_all(
                DataProductUseCase(
                    use_case_id=cases[index].id, data_product_id=products[product].id
                )
                for product in linked
            )
        for index, amount in enumerate(["800000.00", "1200000.00", "450000.00"]):
            db.add(
                BusinessValue(
                    use_case_id=cases[index].id,
                    name="Annual savings",
                    value_type="QUANTITATIVE",
                    category="COST_REDUCTION",
                    estimated_value=Decimal(amount),
                    unit="EUR",
                    frequency="RECURRING",
                    recurrence_period="YEARLY",
                    impact="HIGH",
                    source="MANUAL",
                )
            )
        db.add(
            BusinessValue(
                use_case_id=cases[3].id,
                name="Improved customer experience",
                value_type="QUALITATIVE",
                category="CUSTOMER_EXPERIENCE",
                frequency="ONE_OFF",
                impact="MEDIUM",
                source="MANUAL",
            )
        )
        db.flush()
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_current_user] = lambda: actor
        try:
            yield db, actor, domain, cases, products, assets, TestClient(app)
        finally:
            app.dependency_overrides.clear()
            db.close()
            transaction.rollback()


def test_portfolio_kpis_quality_and_distinct_dependencies(world):
    # Product reuse never duplicates Cases/benefits, and a Red dependency retains its unmonitored gap.
    _, _, _, cases, _, _, client = world
    response = client.get("/use-cases/overview")
    assert response.status_code == 200, response.text
    body = response.json()
    summary = body["summary"]
    assert body["total"] == 7 and len(body["items"]) == 6
    assert (
        summary["total_use_cases"] == 7
        and summary["critical_use_cases"] == 1
        and summary["critical_with_dq_risks"] == 1
    )
    assert summary["expected_annual_value"]["amount"] == "2450000.00"
    assert summary["expected_annual_value"]["complete"] is False
    expected = [
        "at_risk",
        "attention",
        "healthy",
        "no_data_products",
        "not_monitored",
        "not_monitored",
    ]
    assert [row["data_quality_exposure"]["status"] for row in body["items"]] == expected
    first = body["items"][0]["data_quality_exposure"]
    assert (
        first["red_products"] == 1
        and first["unmonitored_products"] == 1
        and first["monitoring_gap_products"] == 1
    )
    for row in body["items"]:
        quality = row["data_quality_exposure"]
        assert (
            sum(
                quality[key]
                for key in [
                    "red_products",
                    "amber_products",
                    "green_products",
                    "unmonitored_products",
                ]
            )
            == quality["total_data_products"]
        )
        assert row["linked_data_product_count"] == 0
    assert body["items"][0]["id"] == cases[0].id
    assert (
        body["items"][3]["business_value_summary"]["name"]
        == "Improved customer experience"
    )
    assert body["items"][4]["business_value_summary"]["type"] == "unregistered"


def test_combined_filtering_and_page_independent_kpis(world):
    # OR within a dimension and AND across dimensions apply before both metrics and pagination.
    _, _, domain, cases, _, _, client = world
    response = client.get(
        "/use-cases/overview",
        params=[
            ("domain_ids", domain.id),
            ("statuses", "active"),
            ("strategic_importances", "critical"),
            ("strategic_importances", "high"),
            ("quality_statuses", "at_risk"),
            ("limit", 1),
        ],
    )
    assert response.status_code == 200, response.text
    assert (
        response.json()["total"] == 1
        and response.json()["items"][0]["id"] == cases[0].id
    )
    first = client.get("/use-cases/overview", params={"limit": 1}).json()
    second = client.get("/use-cases/overview", params={"offset": 1, "limit": 1}).json()
    assert first["summary"] == second["summary"]
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert (
        client.get(
            "/use-cases/overview", params={"business_values": "unregistered"}
        ).json()["total"]
        == 3
    )
    assert (
        client.get("/use-cases/overview", params={"search": "Annual savings"}).json()[
            "total"
        ]
        == 3
    )
    assert (
        client.get("/use-cases/overview", params={"search": "Portfolio Owner"}).json()[
            "total"
        ]
        == 7
    )
    assert (
        client.get("/use-cases/overview", params={"search": "%"}).json()["total"] == 0
    )


@pytest.mark.parametrize("role", ["admin", "guest"])
@pytest.mark.parametrize("status", ["proposed", "approved", "rejected", "implemented"])
def test_product_count_matches_contract_detail_not_direct_links(world, role, status):
    # Repeated contract membership counts once; discovery-only links do not imply governed usage.
    db, actor, _, cases, products, _, client = world
    actor.role = role
    # Each governed usage has its own Activity, even when Product memberships overlap.
    for linked in ([0, 1, 2], [0]):
        db.add(
            DataUseContract(
                use_case_activity=UseCaseActivity(
                    use_case=cases[0],
                    name=f"Contract scope {uuid4().hex}",
                    description="Use data in this scenario",
                ),
                requested_by_user_id=actor.id,
                purpose="Customer insight",
                justification="Use Case product count regression",
                start_date=date(2026, 1, 1),
                status=status,
                data_products=[
                    DataUseContractDataProduct(
                        data_product_id=products[index].id,
                        data_product_owner_id=actor.id,
                    )
                    for index in linked
                ],
            )
        )
    db.flush()
    overview = client.get("/use-cases/overview", params={"limit": 1}).json()
    item = overview["items"][0]
    detail = client.get(f"/use-cases/{cases[0].id}/contract-data-products").json()
    assert item["linked_data_product_count"] == detail["total"] == 3
    assert {product["id"] for product in detail["items"]} == {
        product.id for product in products[:3]
    }
    assert item["data_quality_exposure"]["total_data_products"] == 2
    # Counts stay accurate on subsequent pages and public reads reveal no governed usage.
    second = client.get("/use-cases/overview", params={"offset": 1, "limit": 1}).json()[
        "items"
    ][0]
    assert second["linked_data_product_count"] == 0
    public = client.get("/public/use-cases/overview", params={"limit": 1}).json()
    assert public["items"][0]["linked_data_product_count"] == 0
    assert (
        client.get(f"/public/use-cases/{cases[0].id}/contract-data-products").json()[
            "total"
        ]
        == 0
    )


@pytest.mark.parametrize(
    "sort,first",
    [
        ("name-asc", 0),
        ("name-desc", 6),
        ("importance", 0),
        ("annual-value", 1),
        ("quality", 0),
    ],
)
def test_global_sorting_and_null_order(world, sort, first):
    # Derived sorts operate on all seven Cases, not whichever records fit the first page.
    _, _, _, cases, _, _, client = world
    body = client.get("/use-cases/overview", params={"sort": sort, "limit": 1}).json()
    assert body["items"][0]["id"] == cases[first].id


def test_financial_eligibility_currency_and_primary_value(world):
    # One-off, monthly and qualitative benefits never enter the yearly currency total.
    db, _, _, cases, _, _, client = world
    additions = [
        ("USD", "YEARLY", "100.00"),
        ("EUR", "MONTHLY", "999.00"),
        ("EUR", None, "500.00"),
    ]
    for unit, period, amount in additions:
        db.add(
            BusinessValue(
                use_case_id=cases[0].id,
                name=f"Extra {unit} {period}",
                value_type="QUANTITATIVE",
                category="OTHER",
                estimated_value=Decimal(amount),
                unit=unit,
                frequency="RECURRING" if period else "ONE_OFF",
                recurrence_period=period,
                impact="LOW",
                source="MANUAL",
            )
        )
    db.flush()
    body = client.get("/use-cases/overview").json()
    assert body["summary"]["expected_annual_value"]["amount"] is None
    assert "currencies" in body["summary"]["expected_annual_value"]["reason"]
    assert body["summary"]["expected_annual_value"]["eligible_benefits"] == 4
    primary = body["items"][0]["business_value_summary"]
    assert primary["amount"] == "800000.00" and primary["additional_benefits"] == 3


def test_zero_is_registered_and_not_missing(world):
    # Explicit zero remains a valid quantitative estimate, unlike an absent record.
    db, _, _, cases, _, _, client = world
    value = db.scalar(
        select(BusinessValue).where(BusinessValue.use_case_id == cases[0].id)
    )
    value.estimated_value = Decimal("0")
    db.flush()
    body = client.get(
        "/use-cases/overview", params={"strategic_importances": "critical"}
    ).json()
    assert Decimal(body["items"][0]["business_value_summary"]["amount"]) == 0
    assert body["summary"]["expected_annual_value"]["amount"] == "0.00"
    assert body["summary"]["expected_annual_value"]["complete"] is True


def test_canonical_product_projection_parity_and_missing_results(world):
    # The read-only SQL Product policy agrees with canonical detail calculations over current evidence.
    db, _, _, _, products, assets, client = world
    canonical = read_product_assessments(db, [product.id for product in products])
    projected = {
        row.product_id: row
        for row in db.execute(
            select(product_quality_projection(datetime.now(UTC).replace(tzinfo=None)))
        )
    }
    for product in products:
        row = projected[product.id]
        assert (
            row.score == canonical[product.id].score
            and row.rag_status == canonical[product.id].rag_status
        )
    add_result(db, assets[2], None)
    db.flush()
    response = client.get(
        "/use-cases/overview", params={"search": "C Portfolio"}
    ).json()
    assert response["items"][0]["data_quality_exposure"]["status"] == "not_monitored"


@pytest.mark.parametrize("change", ["stale", "disabled", "failed"])
def test_current_evidence_failures_are_never_green(world, change):
    # Old, disabled and failed-execution evidence never establishes a healthy dependency.
    db, _, _, _, _, assets, client = world
    check = db.scalar(
        select(DataQualityCheck).where(DataQualityCheck.asset_id == assets[2])
    )
    check.status = "inactive"
    if change == "stale":
        add_result(db, assets[2], "pass", age=25)
    elif change == "disabled":
        add_result(db, assets[2], "pass", enabled=False)
    else:
        add_result(db, assets[2], "pass", run_status="failed")
    db.flush()
    body = client.get("/use-cases/overview", params={"search": "C Portfolio"}).json()
    assert body["items"][0]["data_quality_exposure"]["status"] == "not_monitored"


def test_visibility_unique_links_and_read_permissions(world):
    # Anonymous aggregation excludes non-Published dependencies; authenticated readers retain all lifecycle links.
    db, actor, _, cases, products, _, client = world
    products[3].status = "contained"
    db.flush()
    public = client.get(
        "/public/use-cases/overview", params={"search": "A Portfolio"}
    ).json()["items"][0]
    signed = client.get("/use-cases/overview", params={"search": "A Portfolio"}).json()[
        "items"
    ][0]
    assert (
        public["data_quality_exposure"]["total_data_products"] == 1
        and signed["data_quality_exposure"]["total_data_products"] == 2
    )
    assert (
        public["linked_data_product_count"] == signed["linked_data_product_count"] == 0
    )
    actor.role = "guest"
    assert client.get("/use-cases/overview").status_code == 200
    with pytest.raises(IntegrityError), db.begin_nested():
        db.add(
            DataProductUseCase(use_case_id=cases[0].id, data_product_id=products[0].id)
        )
        db.flush()


@pytest.mark.parametrize(
    "params",
    [
        {"strategic_importances": "urgent"},
        {"strategic_drivers": "arbitrary"},
        {"quality_statuses": "green"},
        {"sort": "unknown"},
        {"limit": 101},
        {"offset": -1},
    ],
)
def test_invalid_overview_filters(world, params):
    # Reject unsupported dimensions rather than silently broadening the catalogue selection.
    *_, client = world
    assert client.get("/use-cases/overview", params=params).status_code == 422


def test_bounded_read_only_queries(world):
    # Page size changes neither query count nor the full-scope KPI calculations.
    db, _, _, _, _, _, _ = world
    statements = []
    connection = db.connection()

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        # Capture reads and mutations to prove the overview never rewrites assessments.
        statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        counts = []
        for size in (1, 6):
            db.expire_all()
            statements.clear()
            page = overview(db, OverviewFilters(limit=size))
            assert page.total == 7
            counts.append(len(statements))
            assert all(sql.lstrip().startswith("SELECT") for sql in statements)
        assert counts[1] <= counts[0] <= 12
    finally:
        event.remove(connection, "before_cursor_execute", record)


def test_thousand_case_portfolio_query_budget(world):
    # A large, shared dependency portfolio must retain constant reads and one contribution per benefit.
    import json
    from time import perf_counter

    from sqlalchemy import insert

    from app.use_cases.overview import overview_selection

    db, actor, domain, _, products, _, _ = world
    db.connection().execute(
        insert(UseCase),
        [
            {
                "name": f"Scale {index:04d}",
                "description": "Scale verification",
                "business_objective": "Governed outcomes",
                "type": "offensive",
                "status": "active",
                "use_case_owner_id": actor.id,
                "domain_id": domain.id,
            }
            for index in range(1000)
        ],
    )
    ids = list(db.scalars(select(UseCase.id).where(UseCase.name.like("Scale %"))))
    db.connection().execute(
        insert(DataProductUseCase),
        [
            {"use_case_id": identity, "data_product_id": products[2].id}
            for identity in ids
        ],
    )
    db.connection().execute(
        insert(BusinessValue),
        [
            {
                "use_case_id": identity,
                "name": "Eligible annual estimate",
                "value_type": "QUANTITATIVE",
                "category": "OTHER",
                "estimated_value": Decimal("100"),
                "unit": "EUR",
                "frequency": "RECURRING",
                "recurrence_period": "YEARLY",
                "impact": "LOW",
                "source": "MANUAL",
            }
            for identity in ids
        ],
    )
    db.flush()
    statements = []

    def record(_connection, _cursor, statement, _parameters, _context, _many):
        # Count SQL reads rather than inferring performance from response shape.
        statements.append(statement)

    connection = db.connection()
    event.listen(connection, "before_cursor_execute", record)
    measurements = []
    baseline = {}
    try:
        from app.use_cases.service import list_use_cases

        # The basic list is a baseline cost only: it does not return the new dependency/KPI facts.
        db.expire_all()
        statements.clear()
        started = perf_counter()
        original = list_use_cases(db, actor, limit=6)
        baseline = {
            "page_size": 6,
            "queries": len(statements),
            "elapsed_ms": round((perf_counter() - started) * 1000, 2),
            "total": original.total,
        }
        for size in (6, 100):
            db.expire_all()
            statements.clear()
            started = perf_counter()
            page = overview(db, OverviewFilters(limit=size))
            elapsed = (perf_counter() - started) * 1000
            assert page.total == 1007 and len(page.items) == size
            assert page.summary.expected_annual_value.amount == Decimal("2550000.00")
            measurements.append(
                {
                    "page_size": size,
                    "queries": len(statements),
                    "elapsed_ms": round(elapsed, 2),
                    "total": page.total,
                }
            )
        assert measurements[1]["queries"] <= measurements[0]["queries"] <= 12
    finally:
        event.remove(connection, "before_cursor_execute", record)
    selection = overview_selection(OverviewFilters())
    query = select(selection).order_by(selection.c.name, selection.c.id).limit(6)
    # Preserve the real timestamp parameter type when PostgreSQL plans interval-based freshness checks.
    compiled = query.compile(
        dialect=db.get_bind().dialect, compile_kwargs={"render_postcompile": True}
    )
    connection = db.connection()
    plan = connection.exec_driver_sql(
        "EXPLAIN (FORMAT JSON) " + str(compiled), compiled.params
    ).scalar_one()
    analysis = (
        connection.exec_driver_sql("EXPLAIN ANALYZE " + str(compiled), compiled.params)
        .scalars()
        .all()
    )
    assert plan and analysis
    print(
        "PORTFOLIO_PROFILE="
        + json.dumps(
            {
                "baseline_basic_list": baseline,
                "measurements": measurements,
                "sql": str(compiled),
                "explain": plan,
                "analyze": analysis,
            },
            default=str,
        )
    )


def test_green_product_with_partial_asset_monitoring_is_not_healthy(world):
    # Canonical Green may tolerate 90% coverage; exposure must still disclose the unmonitored tenth Asset.
    from app.assets.model import Asset
    from app.data_products.model import DataProduct

    db, actor, domain, cases, _, asset_ids, client = world
    existing = db.get(Asset, asset_ids[2])
    product = DataProduct(
        name="Partially monitored Build",
        definition="Working dependency",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=actor.id,
        domain_id=domain.id,
        certification_status=False,
        status="build",
    )
    db.add(product)
    db.flush()
    for index in range(10):
        asset = Asset(
            name=f"Monitoring {index}",
            asset_type_id=existing.asset_type_id,
            product_family_id=product.family_id,
            data_owner_id=actor.id,
        )
        db.add(asset)
        db.flush()
        db.add(
            DataProductAsset(
                data_product_id=product.id,
                asset_id=asset.id,
                family_id=product.family_id,
            )
        )
        if index < 9:
            add_result(db, asset.id, "pass")
    db.add(DataProductUseCase(use_case_id=cases[3].id, data_product_id=product.id))
    db.flush()
    canonical = read_product_assessments(db, [product.id])[product.id]
    assert canonical.rag_status == "green" and canonical.asset_coverage == Decimal(
        "90.00"
    )
    body = client.get("/use-cases/overview", params={"search": "D Portfolio"}).json()[
        "items"
    ][0]
    assert body["data_quality_exposure"]["status"] == "not_monitored"
    assert body["data_quality_exposure"]["green_products"] == 0
    assert body["data_quality_exposure"]["unmonitored_products"] == 1
    assert body["data_quality_exposure"]["monitoring_gap_products"] == 1
    assert body["data_quality_products"][0]["rag_status"] == "green"


def test_financial_currency_units_require_exact_supported_codes(world):
    # MySQL's default case/padding comparisons must not turn free-text units into recognized currency codes.
    db, _, _, cases, _, _, client = world
    for unit in ("eur", "EUR ", "€", "$", "hours"):
        db.add(
            BusinessValue(
                use_case_id=cases[0].id,
                name=f"Unsupported unit {unit!r}",
                value_type="QUANTITATIVE",
                category="OTHER",
                estimated_value=Decimal("100"),
                unit=unit,
                frequency="RECURRING",
                recurrence_period="YEARLY",
                impact="LOW",
                source="MANUAL",
            )
        )
    db.flush()
    annual = client.get("/use-cases/overview").json()["summary"][
        "expected_annual_value"
    ]
    assert annual["amount"] == "2450000.00"
    assert annual["eligible_benefits"] == 3
    assert annual["excluded_benefits"] == 6
