"""Governed Use Case products are aggregated only through readable DUCs."""

from datetime import date
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.core.database.session import engine
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct, DataProductUseCase
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.main import app
from app.use_cases.model import UseCase, UseCaseActivity
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.data_use_contracts import (
    test_data_use_contract_overview_mysql as overview_tests,
)
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence_tests
from tests.data_use_contracts.test_data_use_contracts_mysql import World

# Keep fixture resolution local; other test plugins also define "world".
client = overview_tests.client
world = persistence_tests.world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


def other_case(world: World) -> UseCase:
    case = UseCase(
        name=f"Unrelated {world.case.id}",
        description="",
        business_objective="Other objective",
        type="offensive",
        use_case_owner_id=world.requester.id,
        domain_id=world.case.domain_id,
    )
    world.db.add(case)
    world.db.flush()
    return case


def add_contract(
    world: World,
    *,
    case: UseCase | None = None,
    products: list[DataProduct] | None = None,
    requester: User | None = None,
) -> DataUseContract:
    # Each governed usage needs a distinct Activity within its Use Case.
    contract = DataUseContract(
        use_case_activity=UseCaseActivity(
            use_case=case or world.case,
            name=f"Contract scope {uuid4().hex}",
            description="Use data in this scenario",
        ),
        requested_by=requester or world.requester,
        purpose="Another governed usage",
        justification="Integration test",
        start_date=date(2026, 1, 1),
        data_products=[
            DataUseContractDataProduct(
                data_product=product,
                data_product_owner_id=product.data_product_owner_id,
            )
            for product in (products if products is not None else world.products[:1])
        ],
    )
    world.db.add(contract)
    world.db.commit()
    return contract


def test_distinct_products_count_contracts_and_exclude_other_use_cases(
    client: TestClient, world: World
) -> None:
    second = add_contract(world)
    unrelated = other_case(world)
    unrelated_product = DataProduct(
        name=f"Unrelated product {world.case.id}",
        definition="Not governed by the selected Use Case",
        type="subject-oriented",
        update_frequency="monthly",
        domain_id=world.case.domain_id,
        data_product_owner_id=world.owner.id,
        certification_status=False,
    )
    world.db.add(unrelated_product)
    world.db.flush()
    add_contract(world, case=unrelated, products=[world.products[0], unrelated_product])
    response = client.get(f"/use-cases/{world.case.id}/contract-data-products")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total"] == 2
    assert len(body["items"]) == 2
    assert "password" not in response.text
    products = {product["id"]: product for product in body["items"]}
    assert products[world.products[0].id]["contract_count"] == 2
    assert products[world.products[1].id]["contract_count"] == 1
    product = products[world.products[0].id]
    assert product["domain"]["id"] == world.case.domain_id
    assert product["owner"]["id"] == world.owner.id
    assert product["type"] == "subject-oriented"
    assert product["update_frequency"] == "daily"
    assert product["status"] == "ideation"
    contracts = client.get(
        "/data-use-contracts", params={"use_case_id": world.case.id, "page_size": 5}
    ).json()
    assert contracts["total"] == 2
    assert {item["id"] for item in contracts["items"]} == {
        world.contract.id,
        second.id,
    }
    assert all(item["use_case"]["id"] == world.case.id for item in contracts["items"])
    assert (
        len(
            next(
                item for item in contracts["items"] if item["id"] == world.contract.id
            )["data_products"]
        )
        == 2
    )
    assert all(item["purpose"] for item in contracts["items"])


def test_legacy_direct_links_do_not_appear_and_empty_case_is_valid(client, world):
    empty = other_case(world)
    world.db.add(
        DataProductUseCase(
            use_case_id=empty.id,
            data_product_id=world.products[0].id,
        )
    )
    world.db.commit()
    assert client.get(f"/use-cases/{empty.id}/contract-data-products").json() == {
        "items": [],
        "total": 0,
    }
    assert (
        client.get("/data-use-contracts", params={"use_case_id": empty.id}).json()[
            "total"
        ]
        == 0
    )


def test_shared_usage_reads_do_not_depend_on_contract_approval_ownership(client, world):
    # Approval ownership remains snapshotted, but all people can inspect this extra contract's usage.
    private = add_contract(world)
    private.data_products[0].data_product_owner_id = world.requester.id
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: world.owner
    visible = client.get(f"/use-cases/{world.case.id}/contract-data-products").json()
    assert {item["contract_count"] for item in visible["items"]} == {1, 2}
    app.dependency_overrides[get_current_user] = lambda: User(
        id=2147483647, role="guest"
    )
    assert (
        client.get(f"/use-cases/{world.case.id}/contract-data-products").json()
        == visible
    )
    assert private.data_products[0].data_product_owner_id == world.requester.id
    app.dependency_overrides[get_current_user] = lambda: User(
        id=2147483647, role="admin"
    )
    counts = client.get(f"/use-cases/{world.case.id}/contract-data-products").json()
    assert max(item["contract_count"] for item in counts["items"]) == 2


def test_product_metadata_uses_current_owner_without_changing_approval_owner(
    client, world
):
    world.products[0].data_product_owner_id = world.requester.id
    world.db.commit()
    body = client.get(f"/use-cases/{world.case.id}/contract-data-products").json()
    product = next(item for item in body["items"] if item["id"] == world.products[0].id)
    assert product["owner"]["id"] == world.requester.id
    assert world.contract.data_products[0].data_product_owner_id == world.owner.id


def test_pagination_is_bounded_sorted_and_retains_distinct_total(client, world):
    path = f"/use-cases/{world.case.id}/contract-data-products"
    first = client.get(path, params={"limit": 1}).json()
    second = client.get(path, params={"limit": 1, "offset": 1}).json()
    assert first["total"] == second["total"] == 2
    assert first["items"][0]["name"] < second["items"][0]["name"]
    assert first["items"][0]["id"] != second["items"][0]["id"]
    assert client.get(path, params={"offset": 100}).json() == {"items": [], "total": 2}


def test_missing_case_and_login(client, world):
    assert client.get("/use-cases/2147483647/contract-data-products").status_code == 404
    app.dependency_overrides.pop(get_current_user)
    assert (
        client.get(f"/use-cases/{world.case.id}/contract-data-products").status_code
        == 401
    )


@pytest.mark.parametrize("query", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
def test_invalid_pagination(client, world, query):
    assert (
        client.get(
            f"/use-cases/{world.case.id}/contract-data-products", params=query
        ).status_code
        == 422
    )


def test_product_read_query_count_is_constant_and_read_only(client, world):
    # Owners with several assignments must not duplicate products or shrink a paginated response.
    roles = {"steward", "lead_data_steward"}
    for person in (world.requester, world.owner):
        world.db.add_all(
            UserDomainResponsibility(
                user_id=person.id, domain_id=world.case.domain_id, role=role
            )
            for role in roles
        )
    world.db.commit()
    for _ in range(5):
        add_contract(world)
    statements = []
    connection = world.db.connection()

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        for limit in (1, 100):
            world.db.expunge_all()
            statements.clear()
            response = client.get(
                f"/use-cases/{world.case.id}/contract-data-products",
                params={"limit": limit},
            )
            assert response.status_code == 200, response.text
            assert len(statements) == 3
            body = response.json()
            assert body["total"] == 2
            assert len(body["items"]) == min(limit, 2)
            assert len({product["id"] for product in body["items"]}) == len(
                body["items"]
            )
            assert all(
                set(product["owner"]) == {"id", "username", "firstname", "lastname"}
                for product in body["items"]
            )
            assert all(
                statement.lstrip().upper().startswith("SELECT")
                for statement in statements
            )
    finally:
        event.remove(connection, "before_cursor_execute", record)


@pytest.mark.parametrize("status", ["proposed", "approved", "rejected", "implemented"])
def test_governed_usage_does_not_imply_approved_access(client, world, status):
    world.contract.status = status
    world.db.commit()
    response = client.get(f"/use-cases/{world.case.id}/contract-data-products")
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 2
    assert all(item["contract_count"] == 1 for item in response.json()["items"])
