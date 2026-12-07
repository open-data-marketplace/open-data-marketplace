"""Verify consumption and Business Value findings against isolated PostgreSQL."""

from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.authorization.principal import AgentPrincipal
from app.business_values.model import BusinessValue
from app.core.database.session import engine
from app.data_products.model import DataProduct, DataProductUseCase
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.domains.model import Domain
from app.mcp.value_insights import (
    FindUnusedDataProductsInput,
    FindUseCasesWithoutBusinessValueInput,
    UnusedDataProductItem,
    UseCaseValueItem,
    find_unused_data_products,
    find_use_cases_without_meaningful_business_value,
)
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.model import User
from tests.publication_fixture import publish_fixture

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)

TODAY = datetime.now(UTC).date()


class World:
    """Builds catalogue records inside one rolled-back transaction."""

    def __init__(self, db: Session) -> None:
        self.db = db
        self.prefix = uuid4().hex[:12]
        self.admin = User(
            username=self.prefix,
            password="x",
            email=f"{self.prefix}@example.test",
            role="admin",
        )
        db.add(self.admin)
        db.flush()
        self.domain = Domain(
            name=self.prefix, description="", functional_owner_id=self.admin.id
        )
        db.add(self.domain)
        db.flush()

    def product(self, name: str, status: str = "published") -> DataProduct:
        product = DataProduct(
            name=f"{self.prefix} {name}",
            definition=f"Provide {name} data for consumption evidence.",
            type="subject-oriented",
            update_frequency="daily",
            data_product_owner_id=self.admin.id,
            domain_id=self.domain.id,
            certification_status=False,
            status="build" if status == "published" else status,
        )
        self.db.add(product)
        self.db.flush()
        if status == "published":
            publish_fixture(self.db, product, actor=self.admin)
        return product

    def use_case(self, name: str, status: str = "active") -> UseCase:
        use_case = UseCase(
            name=f"{self.prefix} {name}",
            description="",
            business_objective="",
            type="offensive",
            use_case_owner_id=self.admin.id,
            domain_id=self.domain.id,
            status=status,
        )
        self.db.add(use_case)
        self.db.flush()
        return use_case

    def link(self, product: DataProduct, use_case: UseCase) -> None:
        self.db.add(
            DataProductUseCase(data_product_id=product.id, use_case_id=use_case.id)
        )
        self.db.flush()

    def contract(
        self,
        product: DataProduct,
        use_case: UseCase,
        status: str = "approved",
        approval: str = "approved",
        end_date=None,
    ) -> None:
        # Separate requests may share a Use Case while retaining distinct Activity scopes.
        contract = DataUseContract(
            use_case_activity=UseCaseActivity(
                use_case=use_case,
                name=f"Contract scope {uuid4().hex}",
                description="Use data in this scenario",
            ),
            purpose="Consumption",
            justification="Test",
            start_date=TODAY - timedelta(days=1),
            end_date=end_date,
            status=status,
            requested_by_user_id=self.admin.id,
        )
        self.db.add(contract)
        self.db.flush()
        self.db.add(
            DataUseContractDataProduct(
                data_use_contract_id=contract.id,
                data_product_id=product.id,
                data_product_owner_id=self.admin.id,
                approval_status=approval,
            )
        )
        self.db.flush()

    def value(self, use_case: UseCase, **overrides: object) -> BusinessValue:
        fields: dict[str, object] = {
            "use_case_id": use_case.id,
            "name": "Fewer manual reviews",
            "value_type": "QUALITATIVE",
            "category": "PRODUCTIVITY",
            "frequency": "ONE_OFF",
            "impact": "MEDIUM",
            "source": "MANUAL",
            **overrides,
        }
        value = BusinessValue(**fields)
        self.db.add(value)
        self.db.flush()
        return value

    def unused(self, **options: int) -> dict[str, UnusedDataProductItem]:
        result = find_unused_data_products(
            self.db,
            self.admin,
            FindUnusedDataProductsInput.model_validate(
                {"data_domain_id": self.domain.id, **options}
            ),
        )
        return {
            item.data_product_name.removeprefix(self.prefix + " "): item
            for item in result.items
        }

    def missing_value(self, **options: int) -> dict[str, UseCaseValueItem]:
        result = find_use_cases_without_meaningful_business_value(
            self.db,
            self.admin,
            FindUseCasesWithoutBusinessValueInput.model_validate(
                {"data_domain_id": self.domain.id, **options}
            ),
        )
        return {
            item.use_case_name.removeprefix(self.prefix + " "): item
            for item in result.items
        }


@pytest.fixture
def world() -> Generator[World, None, None]:
    # Savepoints keep every scenario away from the development catalogue.
    with (
        engine.connect() as connection,
        connection.begin() as transaction,
        Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        ) as db,
    ):
        try:
            yield World(db)
        finally:
            transaction.rollback()


def test_zero_evidence_and_limited_consumption_use_the_default_threshold(
    world: World,
) -> None:
    # Default threshold 2: no consumers is "no evidence", one consumer is "limited".
    world.product("Idle")
    limited = world.product("Limited")
    world.link(limited, world.use_case("Consumer"))
    sufficient = world.product("Sufficient")
    world.link(sufficient, world.use_case("First"))
    world.link(sufficient, world.use_case("Second"))

    items = world.unused()

    assert set(items) == {"Idle", "Limited"}
    assert items["Idle"].finding_type == "no_consumption_evidence"
    assert items["Limited"].finding_type == "limited_consumption_evidence"
    assert items["Limited"].consuming_use_case_count == 1
    assert [uc.use_case_name for uc in items["Limited"].consuming_use_cases] == [
        f"{world.prefix} Consumer"
    ]


def test_only_published_products_are_evaluated(world: World) -> None:
    for status in ("ideation", "design", "build", "contained", "retired"):
        world.product(status, status)
    assert world.unused() == {}


@pytest.mark.parametrize(
    ("operation", "input_type"),
    [
        (find_unused_data_products, FindUnusedDataProductsInput),
        (
            find_use_cases_without_meaningful_business_value,
            FindUseCasesWithoutBusinessValueInput,
        ),
    ],
)
def test_multi_domain_scope_filters_before_count_and_pagination(
    world: World, operation, input_type
) -> None:
    """Native dashboard descendants use the same checked queries without page filtering."""
    world.product("First")
    world.product("Second")
    world.use_case("First")
    world.use_case("Second")
    page = operation(
        world.db, world.admin, input_type(domain_ids=[world.domain.id], limit=1)
    )
    assert page.metadata.total == 2
    assert page.metadata.returned == 1
    assert page.metadata.has_more
    assert all(item.data_domain_id == world.domain.id for item in page.items)
    empty = operation(world.db, world.admin, input_type(domain_ids=[]))
    assert empty.metadata.total == empty.metadata.returned == 0
    assert empty.items == []
    assert not empty.metadata.has_more


def test_thresholds_change_the_outcome_and_are_reported(world: World) -> None:
    product = world.product("Threshold")
    world.link(product, world.use_case("One"))
    world.link(product, world.use_case("Two"))

    assert world.unused() == {}
    assert world.unused(minimum_consuming_use_cases=3)["Threshold"]
    result = find_unused_data_products(
        world.db,
        world.admin,
        FindUnusedDataProductsInput(
            data_domain_id=world.domain.id, minimum_consuming_use_cases=3
        ),
    )
    assert result.metadata.threshold_used == 3


def test_approved_contract_counts_but_other_contract_states_do_not(
    world: World,
) -> None:
    approved = world.product("Approved")
    world.contract(approved, world.use_case("Approved consumer"), "implemented")
    world.contract(approved, world.use_case("Second consumer"))
    pending = world.product("Pending")
    world.contract(pending, world.use_case("Pending consumer"), "proposed", "pending")
    rejected = world.product("Rejected")
    world.contract(
        rejected, world.use_case("Rejected consumer"), "rejected", "rejected"
    )
    expired = world.product("Expired")
    world.contract(
        expired,
        world.use_case("Expired consumer"),
        end_date=TODAY - timedelta(days=1),
    )

    items = world.unused()

    assert "Approved" not in items
    for name in ("Pending", "Rejected", "Expired"):
        assert items[name].finding_type == "no_consumption_evidence"
        assert items[name].approved_contract_count == 0


def test_implemented_contract_is_reported_as_access_evidence(world: World) -> None:
    product = world.product("Access")
    world.contract(product, world.use_case("Implemented consumer"), "implemented")

    item = world.unused()["Access"]

    assert item.consuming_use_case_count == 1
    assert item.approved_contract_count == 1
    assert item.implemented_contract_count == 1
    assert item.consuming_use_cases[0].evidence_sources == ["approved_contract"]


def test_overlapping_evidence_is_not_double_counted(world: World) -> None:
    product = world.product("Overlap")
    consumer = world.use_case("Shared consumer")
    world.link(product, consumer)
    world.contract(product, consumer)
    world.contract(product, consumer, "implemented")

    item = world.unused(minimum_consuming_use_cases=2)["Overlap"]

    assert item.consuming_use_case_count == 1
    assert item.linked_active_use_case_count == 1
    assert item.approved_contract_count == 2
    assert item.implemented_contract_count == 1
    assert item.consuming_use_cases[0].evidence_sources == [
        "approved_contract",
        "discovery_link",
    ]


def test_inactive_use_cases_are_not_consumers(world: World) -> None:
    product = world.product("Retired consumer")
    world.link(product, world.use_case("Retired", "retired"))
    world.contract(product, world.use_case("Proposed", "proposed"))

    assert world.unused()["Retired consumer"].consuming_use_case_count == 0


def test_business_value_findings_distinguish_missing_incomplete_and_below_minimum(
    world: World,
) -> None:
    world.use_case("Missing")
    incomplete = world.use_case("Incomplete")
    world.value(incomplete, name="TBD")
    one_meaningful = world.use_case("One meaningful")
    world.value(one_meaningful)
    mature = world.use_case("Mature")
    world.value(mature)
    world.value(mature, name="Lower risk", category="RISK_REDUCTION")

    items = world.missing_value()

    assert set(items) == {"Missing", "Incomplete"}
    assert items["Missing"].finding_type == "no_business_value_evidence"
    assert items["Incomplete"].finding_type == "incomplete_business_value_evidence"
    assert items["Incomplete"].evidence[0].failed_checks == [
        "no_informative_name_or_description"
    ]
    # Raising the minimum exposes the case that meets the policy only once.
    stricter = world.missing_value(minimum_meaningful_business_values=2)
    assert stricter["One meaningful"].finding_type == (
        "below_minimum_meaningful_business_values"
    )
    assert "Mature" not in stricter


def test_boundary_value_exactly_at_threshold_is_not_returned(world: World) -> None:
    use_case = world.use_case("Boundary")
    world.value(use_case)
    world.value(use_case, name="Second benefit")

    assert world.missing_value(minimum_meaningful_business_values=2) == {}
    assert "Boundary" in world.missing_value(minimum_meaningful_business_values=3)


def test_placeholder_unit_is_reported_and_null_description_is_safe(
    world: World,
) -> None:
    # The database rejects structurally invalid rows, so a placeholder unit is the reachable measurement gap.
    use_case = world.use_case("Placeholder unit")
    world.value(
        use_case,
        value_type="QUANTITATIVE",
        estimated_value=Decimal("10.00"),
        unit="n/a",
    )
    world.value(
        use_case,
        name="Recurring",
        frequency="RECURRING",
        recurrence_period="YEARLY",
        description=None,
    )

    item = world.missing_value(minimum_meaningful_business_values=2)["Placeholder unit"]

    assert item.finding_type == "below_minimum_meaningful_business_values"
    assert item.business_value_count == 2
    assert item.meaningful_business_value_count == 1
    assert item.evidence[0].failed_checks == ["invalid_measurement"]
    assert item.evidence[1].meaningful is True


def test_only_active_use_cases_are_evaluated(world: World) -> None:
    world.use_case("Proposed", "proposed")
    world.use_case("Retired", "retired")

    assert world.missing_value() == {}


def test_unknown_domain_filter_and_missing_grants_are_rejected(world: World) -> None:
    with pytest.raises(HTTPException) as unknown:
        find_unused_data_products(
            world.db, world.admin, FindUnusedDataProductsInput(data_domain_id=2**30)
        )
    assert unknown.value.status_code == 404
    guest = User(id=999999, role="guest")
    with pytest.raises(HTTPException) as denied:
        find_use_cases_without_meaningful_business_value(
            world.db, guest, FindUseCasesWithoutBusinessValueInput()
        )
    assert denied.value.status_code == 403
    agent = AgentPrincipal(
        agent_id=1,
        credential_id=1,
        name="Agent",
        domain_id=world.domain.id,
        domain_role="steward",
        permissions=frozenset({"data_management_maturity:read"}),
    )
    with pytest.raises(HTTPException) as no_enterprise_grant:
        find_unused_data_products(world.db, agent, FindUnusedDataProductsInput())
    assert no_enterprise_grant.value.status_code == 403
