from collections.abc import Generator
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select

from app.assets.model import Asset, AssetType
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct, DataProductAsset
from app.data_use_contracts import service
from app.data_use_contracts.models import DataUseContract, DataUseContractDataProduct
from app.data_use_contracts.schemas import (
    DataUseContractCreate,
    DataUseContractOverviewQuery,
)
from app.data_use_contracts.status import DataUseContractStatus
from app.domains.model import Domain
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.data_use_contracts.test_data_use_contracts_mysql import World

pytest_plugins = ["tests.data_use_contracts.test_data_use_contracts_mysql"]
pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


@pytest.fixture
def client(world: World) -> Generator[TestClient, None, None]:
    world.db.commit()
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.requester
    try:
        with TestClient(app) as api:
            yield api
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def create_contract(world: World) -> DataUseContract:
    # Successful submissions include real scope metadata rather than fabricating an empty initial contract.
    from tests.duc_catalogue_fixtures import ensure_product_metadata

    ensure_product_metadata(world.db, world.products)
    return service.create_data_use_contract(
        DataUseContractCreate(
            use_case_activity_id=world.contract.use_case_activity_id,
            data_product_ids=[product.id for product in world.products],
            purpose="Overview testing",
            justification="Test multiple products",
            start_date=date(2026, 11, 1),
        ),
        world.db,
        world.requester,
    )


def add_third_product(world: World) -> DataProduct:
    domain = Domain(
        name=f"Insurance-{world.case.id}",
        description="Other domain",
        functional_owner_id=world.owner.id,
    )
    world.db.add(domain)
    world.db.flush()
    product = DataProduct(
        name=f"Claims-{world.case.id}",
        definition="Third product",
        type="subject-oriented",
        update_frequency="daily",
        domain_id=domain.id,
        data_product_owner_id=world.owner.id,
        certification_status=False,
    )
    world.db.add(product)
    world.db.flush()
    world.contract.data_products.append(
        DataUseContractDataProduct(
            data_product=product, data_product_owner_id=world.owner.id
        )
    )
    world.db.commit()
    return product


def test_overview_single_contract_shape_and_submission_time(client, world) -> None:
    world.requester.firstname = "Alex"
    world.requester.lastname = "Example"
    world.contract.created_at = datetime(2026, 10, 16, 8, 52, tzinfo=UTC).replace(
        tzinfo=None
    )
    world.db.commit()
    response = client.get("/data-use-contracts")
    assert response.status_code == 200, response.text
    body = response.json()
    assert {key: value for key, value in body.items() if key != "items"} == {
        "total": 1,
        "page": 1,
        "page_size": 25,
        "total_pages": 1,
    }
    item = body["items"][0]
    assert item["id"] == world.contract.id
    assert item["reference"] == f"DUC-{world.contract.id:04d}"
    assert item["status"] == "proposed"
    assert item["submitted_at"] == "2026-10-16T08:52:00Z"
    assert item["submitted_by"] == {
        "kind": "user",
        "id": world.requester.id,
        "display_name": "Alex Example",
    }
    assert item["use_case"] == {
        "id": world.case.id,
        "name": world.case.name,
        "description": "",
    }
    assert item["start_date"] == "2026-01-01"
    assert item["end_date"] is None
    assert len(item["data_products"]) == 2
    assert item["data_products"][0] == {
        "id": world.products[0].id,
        "name": world.products[0].name,
        "description": world.products[0].definition,
        "domain": {"id": world.products[0].domain_id, "name": world.case.name},
        "asset_overview": [],
    }
    assert item["approval_summary"] == {
        "total": 2,
        "pending": 2,
        "approved": 0,
        "rejected": 0,
    }
    assert (
        item["pending_reviews"][0]["data_product_owner"]["display_name"]
        == world.owner.username
    )
    assert "password" not in response.text
    assert "email" not in response.text
    assert item["purpose"] == "Assess risk"
    assert (
        client.get(f"/data-use-contracts/{world.contract.id}").json()["purpose"]
        == "Assess risk"
    )


def test_overview_groups_linked_assets_by_type_and_metamodel_order(
    client, world
) -> None:
    # Reuse migrated metamodel types instead of colliding with their unique codes.
    database = world.db.scalars(
        select(AssetType).where(AssetType.code == "database")
    ).one()
    table = world.db.scalars(select(AssetType).where(AssetType.code == "table")).one()
    database.sort_order = 5
    table.sort_order = 10
    assets = [
        Asset(
            name=f"asset-{index}",
            asset_type=asset_type,
            status="active",
            origin="manual",
        )
        for index, asset_type in enumerate((table, database, table))
    ]
    world.db.add_all([database, table, *assets])
    world.db.flush()
    world.db.add_all(
        [
            DataProductAsset(data_product=world.products[0], asset=asset)
            for asset in assets
        ]
    )
    world.db.flush()

    response = client.get("/data-use-contracts")
    assert response.status_code == 200, response.text
    products = response.json()["items"][0]["data_products"]
    overview = next(item for item in products if item["id"] == world.products[0].id)
    assert overview["asset_overview"] == [
        {"asset_type": "database", "label": "Database", "count": 1},
        {"asset_type": "table", "label": "Table", "count": 2},
    ]


def test_unrelated_guest_reads_catalogue_but_has_no_personal_approvals(
    client, world
) -> None:
    app.dependency_overrides[get_current_user] = lambda: User(
        id=2147483647, role="guest"
    )
    # Shared read access does not put another person's approval tasks in the guest's personal queue.
    catalogue = client.get("/data-use-contracts").json()
    assert catalogue["total"] == 1
    assert catalogue["items"][0]["id"] == world.contract.id
    assert client.get("/data-use-contracts/summary").json() == {
        "total": 1,
        "my_reviews": 0,
        "my_requests": 0,
        "proposed": 1,
        "approved": 0,
        "rejected": 0,
        "implemented": 0,
    }
    assert client.get("/data-use-contracts/pending-reviews/me").json()["total"] == 0


def test_created_sort_pagination_ties_and_out_of_range(client, world) -> None:
    second, third = create_contract(world), create_contract(world)
    for contract, created_at in (
        (world.contract, datetime(2026, 1, 1, tzinfo=UTC).replace(tzinfo=None)),
        (second, datetime(2026, 1, 2, tzinfo=UTC).replace(tzinfo=None)),
        (third, datetime(2026, 1, 2, tzinfo=UTC).replace(tzinfo=None)),
    ):
        contract.created_at = created_at
    world.db.commit()
    first = client.get("/data-use-contracts", params={"page_size": 2}).json()
    assert [item["id"] for item in first["items"]] == [third.id, second.id]
    assert first["total"] == 3
    assert first["total_pages"] == 2
    second_page = client.get(
        "/data-use-contracts", params={"page": 2, "page_size": 2}
    ).json()
    assert [item["id"] for item in second_page["items"]] == [world.contract.id]
    assert second_page["page"] == 2
    empty = client.get(
        "/data-use-contracts", params={"page": 99, "page_size": 2}
    ).json()
    assert empty["items"] == []
    assert empty["total"] == 3
    assert empty["total_pages"] == 2


@pytest.mark.parametrize(
    "field", ["start_date", "end_date", "created_at", "submitted_at"]
)
@pytest.mark.parametrize("direction", ["asc", "desc"])
def test_sort_fields(client, world, field, direction) -> None:
    second = create_contract(world)
    world.contract.start_date = date(2026, 1, 1)
    world.contract.end_date = date(2026, 3, 1)
    world.contract.created_at = datetime(2026, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    second.start_date = date(2027, 1, 1)
    second.end_date = date(2027, 3, 1)
    second.created_at = datetime(2027, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    world.db.commit()
    body = client.get(
        "/data-use-contracts", params={"sort_by": field, "sort_direction": direction}
    ).json()
    expected = [world.contract.id, second.id]
    assert [item["id"] for item in body["items"]] == (
        expected if direction == "asc" else expected[::-1]
    )


def test_nullable_end_date_sorting(client, world) -> None:
    second = create_contract(world)
    second.end_date = date(2027, 1, 1)
    world.db.commit()
    for direction, first_id in (("asc", world.contract.id), ("desc", second.id)):
        items = client.get(
            "/data-use-contracts",
            params={"sort_by": "end_date", "sort_direction": direction},
        ).json()["items"]
        assert items[0]["id"] == first_id


def test_all_status_filters_summary_and_status_sort(client, world) -> None:
    contracts = [world.contract, *(create_contract(world) for _ in range(3))]
    statuses: list[DataUseContractStatus] = [
        "proposed",
        "approved",
        "rejected",
        "implemented",
    ]
    for contract, status in zip(contracts, statuses, strict=True):
        contract.status = status
    world.db.commit()
    for contract in contracts:
        items = client.get(
            "/data-use-contracts", params={"status": contract.status}
        ).json()["items"]
        assert [item["id"] for item in items] == [contract.id]
    for direction in ("asc", "desc"):
        body = client.get(
            "/data-use-contracts",
            params={"sort_by": "status", "sort_direction": direction},
        ).json()
        expected = statuses if direction == "asc" else statuses[::-1]
        assert [item["status"] for item in body["items"]] == expected
    summary = client.get("/data-use-contracts/summary").json()
    assert summary == {
        "total": 4,
        "my_reviews": 2,
        "my_requests": 4,
        **dict.fromkeys(statuses, 1),
    }
    assert summary["total"] == sum(summary[status] for status in statuses)


@pytest.mark.parametrize(
    "search_field", ["use_case", "product", "reference", "lower_reference", "id"]
)
def test_search_contract_entities(client, world, search_field) -> None:
    term = {
        "use_case": world.case.name,
        "product": world.products[0].name,
        "reference": f"DUC-{world.contract.id:04d}",
        "lower_reference": f"duc-{world.contract.id:04d}",
        "id": str(world.contract.id),
    }[search_field]
    body = client.get("/data-use-contracts", params={"search": f"  {term}  "}).json()
    assert body["total"] == 1
    assert [item["id"] for item in body["items"]] == [world.contract.id]
    assert len(body["items"][0]["data_products"]) == 2


@pytest.mark.parametrize(
    "term", ["absent-contract", "%", "_", "DUC-invalid", "9" * 255]
)
def test_search_escapes_wildcards_and_handles_invalid_references(client, term) -> None:
    response = client.get("/data-use-contracts", params={"search": term})
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 0


def test_domain_filter_returns_all_products_and_unique_contracts(client, world) -> None:
    third = add_third_product(world)
    for domain_id in (world.products[0].domain_id, third.domain_id):
        body = client.get(
            "/data-use-contracts", params={"domain_id": domain_id, "page_size": 1}
        ).json()
        assert body["total"] == 1
        assert len(body["items"]) == 1
        assert {product["id"] for product in body["items"][0]["data_products"]} == {
            *(product.id for product in world.products),
            third.id,
        }
    assert (
        client.get("/data-use-contracts", params={"domain_id": 2147483647}).json()[
            "total"
        ]
        == 0
    )


def test_requester_use_case_product_and_filters_combine_with_and(client, world) -> None:
    filters = {
        "submitted_by_user_id": world.requester.id,
        "use_case_id": world.case.id,
        "data_product_id": world.products[0].id,
        "domain_id": world.products[0].domain_id,
        "status": "proposed",
        "search": world.case.name,
        "requested_by_me": True,
        "pending_my_approval": True,
    }
    assert client.get("/data-use-contracts", params=filters).json()["total"] == 1
    for key in ("submitted_by_user_id", "use_case_id", "data_product_id"):
        assert (
            client.get(
                "/data-use-contracts", params={**filters, key: 2147483647}
            ).json()["total"]
            == 0
        )
    assert (
        client.get(
            "/data-use-contracts", params={**filters, "status": "approved"}
        ).json()["total"]
        == 0
    )


def test_approval_counts_are_actual_association_states(client, world) -> None:
    third = add_third_product(world)
    # Database relationship order must not decide which Product receives each review.
    approvals = {row.data_product_id: row for row in world.contract.data_products}
    approvals[world.products[0].id].approval_status = "approved"
    world.db.commit()
    item = client.get("/data-use-contracts").json()["items"][0]
    assert item["approval_summary"] == {
        "total": 3,
        "approved": 1,
        "pending": 2,
        "rejected": 0,
    }
    assert {review["data_product_id"] for review in item["pending_reviews"]} == {
        world.products[1].id,
        third.id,
    }
    assert {
        review["data_product_owner"]["id"] for review in item["pending_reviews"]
    } == {world.owner.id, world.requester.id}
    world.contract.status = "rejected"
    approvals[world.products[1].id].approval_status = "rejected"
    world.db.commit()
    rejected = client.get("/data-use-contracts").json()["items"][0]
    assert rejected["approval_summary"] == {
        "total": 3,
        "approved": 1,
        "pending": 1,
        "rejected": 1,
    }
    assert [review["data_product_id"] for review in rejected["pending_reviews"]] == [
        third.id
    ]
    for approval in world.contract.data_products:
        approval.approval_status = "approved"
    world.contract.status = "approved"
    world.db.commit()
    approved = client.get("/data-use-contracts").json()["items"][0]
    assert approved["pending_reviews"] == []
    assert approved["approval_summary"] == {
        "total": 3,
        "approved": 3,
        "pending": 0,
        "rejected": 0,
    }


def test_pending_me_is_owner_snapshot_scoped_and_paginated(client, world) -> None:
    third = add_third_product(world)
    world.products[0].data_product_owner_id = world.requester.id
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: world.owner
    body = client.get(
        "/data-use-contracts/pending-reviews/me", params={"page_size": 1}
    ).json()
    assert body["total"] == 2
    assert body["total_pages"] == 2
    item = body["items"][0]
    assert item["contract_id"] == world.contract.id
    assert item["reference"] == f"DUC-{world.contract.id:04d}"
    assert item["data_product"]["id"] == world.products[0].id
    assert item["data_product"]["domain"]["id"] == world.case.domain_id
    assert item["use_case"]["id"] == world.case.id
    assert item["submitted_by"]["id"] == world.requester.id
    assert item["submitted_at"].endswith("Z")
    assert item["start_date"] == "2026-01-01"
    page2 = client.get(
        "/data-use-contracts/pending-reviews/me", params={"page_size": 1, "page": 2}
    ).json()
    assert page2["items"][0]["data_product"]["id"] == third.id
    world.contract.data_products[0].approval_status = "approved"
    world.db.commit()
    assert client.get("/data-use-contracts/pending-reviews/me").json()["total"] == 1
    app.dependency_overrides[get_current_user] = lambda: world.requester
    mine = client.get(
        "/data-use-contracts/pending-reviews/me", params={"user_id": world.owner.id}
    ).json()
    assert [row["data_product"]["id"] for row in mine["items"]] == [
        world.products[1].id
    ]
    world.requester.role = "admin"
    world.db.commit()
    assert client.get("/data-use-contracts/pending-reviews/me").json()["total"] == 1


def test_snapshot_visibility_and_summary_are_identical_to_detail(client, world) -> None:
    world.products[0].data_product_owner_id = world.requester.id
    world.db.commit()
    # Authenticated Users are dependency results, not defaults for FastAPI request parameters.
    current_user = [world.owner]
    app.dependency_overrides[get_current_user] = lambda: current_user[0]
    for user, expected in ((world.owner, 1), (User(id=2147483647, role="guest"), 1)):
        current_user[0] = user
        assert client.get("/data-use-contracts").json()["total"] == expected
        assert client.get("/data-use-contracts/summary").json()["total"] == expected
        assert client.get(f"/data-use-contracts/{world.contract.id}").status_code == (
            200 if expected else 404
        )


def test_overview_and_summary_include_other_requesters_contracts(client, world) -> None:
    # Only this creating scenario needs technical scope; historical overview fixtures remain unchanged.
    from tests.duc_catalogue_fixtures import ensure_product_metadata

    ensure_product_metadata(world.db, world.products)
    hidden = service.create_data_use_contract(
        DataUseContractCreate(
            use_case_activity_id=world.contract.use_case_activity_id,
            data_product_ids=[world.products[0].id],
            purpose="Other requester",
            justification="Owned product only",
            start_date=date(2026, 11, 1),
        ),
        world.db,
        world.owner,
    )
    assert client.get("/data-use-contracts/summary").json()["total"] == 2
    assert (
        client.get(
            "/data-use-contracts", params={"search": f"DUC-{hidden.id:04d}"}
        ).json()["total"]
        == 1
    )
    assert (
        client.get(
            "/data-use-contracts", params={"submitted_by_user_id": world.owner.id}
        ).json()["total"]
        == 1
    )
    app.dependency_overrides[get_current_user] = lambda: world.owner
    assert client.get("/data-use-contracts/summary").json()["total"] == 2
    app.dependency_overrides[get_current_user] = lambda: User(
        id=2147483647, role="admin"
    )
    assert client.get("/data-use-contracts/summary").json()["total"] == 2
    assert client.get("/data-use-contracts").json()["total"] == 2


def test_summary_requested_by_me_uses_authenticated_requester(client, world) -> None:
    # Preserve existing requester filtering while exercising automatic initial revision creation.
    from tests.duc_catalogue_fixtures import ensure_product_metadata

    ensure_product_metadata(world.db, world.products)
    service.create_data_use_contract(
        DataUseContractCreate(
            use_case_activity_id=world.contract.use_case_activity_id,
            data_product_ids=[world.products[0].id],
            purpose="Owner request",
            justification="Test current-user statistics",
            start_date=date(2026, 11, 1),
        ),
        world.db,
        world.owner,
    )
    app.dependency_overrides[get_current_user] = lambda: world.owner
    assert client.get("/data-use-contracts/summary").json()["total"] == 2
    scoped = client.get(
        "/data-use-contracts/summary",
        params={
            "requested_by_me": True,
            "submitted_by_user_id": world.requester.id,
        },
    ).json()
    assert scoped == {
        "total": 1,
        "my_reviews": 1,
        "my_requests": 1,
        "proposed": 1,
        "approved": 0,
        "rejected": 0,
        "implemented": 0,
    }
    world.owner.role = "admin"
    world.db.commit()
    assert (
        client.get(
            "/data-use-contracts/summary", params={"requested_by_me": True}
        ).json()["total"]
        == 1
    )


def test_pending_me_excludes_non_actionable_implemented_contract(client, world) -> None:
    world.contract.status = "implemented"
    world.db.commit()
    body = client.get("/data-use-contracts/pending-reviews/me").json()
    assert body["total"] == 0
    assert body["items"] == []
    # The existing collection filter still describes actionable approvals.
    assert (
        client.get("/data-use-contracts", params={"pending_my_approval": True}).json()[
            "total"
        ]
        == 0
    )


@pytest.mark.parametrize("params", [{"page": 0}, {"page_size": 0}, {"page_size": 101}])
def test_pending_me_pagination_validation(client, params) -> None:
    assert (
        client.get("/data-use-contracts/pending-reviews/me", params=params).status_code
        == 422
    )


@pytest.mark.parametrize(
    "params",
    [
        {"status": "pending"},
        {"page": 0},
        {"page_size": 101},
        {"page_size": 0},
        {"sort_by": "purpose"},
        {"sort_direction": "other"},
        {"domain_id": -1},
        {"submitted_by_user_id": 0},
        {"use_case_id": 0},
        {"search": "x" * 256},
        {"offset": 0},
        {"limit": 25},
        {"page": 2, "offset": 0},
        {"page_size": 10, "limit": 10},
    ],
)
def test_overview_query_validation(client, params) -> None:
    assert client.get("/data-use-contracts", params=params).status_code == 422


@pytest.mark.parametrize(
    "path", ["/data-use-contracts/summary", "/data-use-contracts/pending-reviews/me"]
)
def test_static_routes_require_authentication(client, path) -> None:
    app.dependency_overrides.pop(get_current_user)
    assert client.get(path).status_code == 401


def test_service_queries_are_bounded_and_read_only(world) -> None:
    # Real assignments must not be fetched merely to label requesters and reviewers.
    requester_id = world.requester.id
    world.db.add_all(
        UserDomainResponsibility(
            user_id=user.id, domain_id=world.case.domain_id, role=role
        )
        for user in (world.requester, world.owner)
        for role in ("steward", "lead_data_steward")
    )
    world.db.commit()
    create_contract(world)
    create_contract(world)
    actor = world.owner
    world.db.expunge_all()
    statements = []
    connection = world.db.connection()

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        for size in (1, 100):
            # Each page starts without cached users or responsibility collections.
            world.db.expunge_all()
            statements.clear()
            page = service.list_data_use_contracts(
                world.db, actor, DataUseContractOverviewQuery(page_size=size)
            )
            assert page.total == 3
            assert len(page.items) == min(size, page.total)
            assert len(statements) == 6, "\n".join(statements)
            assert all(sql.lstrip().upper().startswith("SELECT") for sql in statements)
            assert all("user_domain_responsibility" not in sql for sql in statements)
        statements.clear()
        summary = service.summarize_data_use_contracts(world.db, actor)
        assert summary.proposed == 3
        assert len(statements) == 1
        world.db.expunge_all()
        statements.clear()
        pending = service.list_my_pending_reviews(world.db, actor)
        assert pending.total == 3
        assert len(statements) == 2
        assert all(sql.lstrip().upper().startswith("SELECT") for sql in statements)
        assert all("user_domain_responsibility" not in sql for sql in statements)
    finally:
        event.remove(connection, "before_cursor_execute", record)
    # Responsibility data remains available when another operation actually needs it.
    requester = world.db.get(User, requester_id)
    assert requester is not None
    assert {assignment.role for assignment in requester.domain_responsibilities} == {
        "steward",
        "lead_data_steward",
    }


def test_openapi_overview_contract(client) -> None:
    schema = client.get("/openapi.json").json()
    operation = schema["paths"]["/data-use-contracts"]["get"]
    parameters = {item["name"]: item["schema"] for item in operation["parameters"]}
    assert parameters["page"]["default"] == 1
    assert parameters["page_size"]["default"] == 25
    assert parameters["page_size"]["maximum"] == 100
    assert parameters["sort_by"]["enum"] == [
        "created_at",
        "submitted_at",
        "start_date",
        "end_date",
        "status",
        "last_activity_at",
    ]
    assert parameters["sort_direction"]["enum"] == ["asc", "desc"]
    status_schema = next(
        item for item in parameters["status"]["anyOf"] if "enum" in item
    )
    assert status_schema["enum"] == ["proposed", "approved", "rejected", "implemented"]
    assert operation["responses"]["200"]["content"]["application/json"]["schema"][
        "$ref"
    ].endswith("/DataUseContractOverviewPage")
    assert "422" in operation["responses"]


def test_review_indicator_counts_distinct_contracts_and_owners(client, world) -> None:
    # Several products for one copied owner are one contract requiring that person's review.
    for assignment in world.contract.data_products:
        assignment.data_product_owner_id = world.owner.id
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: world.owner
    summary = client.get("/data-use-contracts/summary").json()
    assert summary["my_reviews"] == 1 and summary["my_requests"] == 0
    page = client.get(
        "/data-use-contracts", params={"pending_my_approval": True}
    ).json()
    row = page["items"][0]
    assert row["requires_my_review"] is True
    assert row["review_data_product_id"] in {product.id for product in world.products}
    assert row["owner_approval_summary"] == {
        "total": 1,
        "pending": 1,
        "approved": 0,
        "rejected": 0,
    }
    assert len(row["approvals"]) == 2
    assert row["last_activity_at"] is not None
    # An unrelated administrator must use the separate explicit override workflow.
    world.requester.role = "admin"
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: world.requester
    assert client.get("/data-use-contracts/summary").json()["my_reviews"] == 0
    assert (
        client.get("/data-use-contracts", params={"pending_my_approval": True}).json()[
            "total"
        ]
        == 0
    )


def test_odcs_filter_draft_and_effective_scope(client, world) -> None:
    # Draft amendments preserve existing authorization and block executable review shortcuts.
    from app.data_use_contracts.models import DataUseContractRevision
    from app.data_use_contracts.policies import AccessPolicies, Author
    from app.data_use_contracts.revisions import append_revision

    contract = create_contract(world)
    current = world.db.get(DataUseContractRevision, contract.current_revision_id)
    assert current is not None
    requested = client.get(
        "/data-use-contracts", params={"odcs_state": "requested"}
    ).json()
    assert [row["id"] for row in requested["items"]] == [contract.id]
    row = requested["items"][0]
    assert row["odcs"]["current"]["validation_status"] == "valid"
    assert row["odcs"]["effective"] is None
    assert row["odcs"]["current"]["table_count"] > 0
    assert row["odcs"]["current"]["projected_column_count"] > 0
    contract.effective_revision_id = current.id
    world.db.flush()
    draft = append_revision(
        world.db,
        contract.id,
        revision_type="addendum",
        revision_status="draft",
        odcs_api_version=current.odcs_api_version,
        odcs_document=current.odcs_document,
        policies=AccessPolicies.model_validate(current.addendums),
        author=Author(user_id=world.requester.id),
        change_summary="Review new terms",
        parent_revision_id=current.id,
    )
    contract.current_revision_id = draft.id
    world.db.commit()
    amended = client.get(
        "/data-use-contracts", params={"odcs_state": "under_amendment"}
    ).json()
    row = next(row for row in amended["items"] if row["id"] == contract.id)
    assert (
        row["odcs"]["current"]["revision_number"]
        > row["odcs"]["effective"]["revision_number"]
    )
    assert row["requires_my_review"] is False
    assert row["odcs"]["addendum_count"] == 0
    # Combined filters retain contract cardinality; unrecognized workflow labels are invalid inputs.
    assert (
        client.get(
            "/data-use-contracts", params={"odcs_state": "fabricated"}
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/data-use-contracts",
            params={
                "odcs_state": "under_amendment",
                "search": f"DUC-{contract.id}",
                "domain_id": world.case.domain_id,
            },
        ).json()["total"]
        == 1
    )


def test_final_rejection_is_not_awaiting_approval(client, world) -> None:
    # Other owners retain independent pending decisions, but a terminal rejection cannot claim outstanding review.
    contract = create_contract(world)
    contract.status = "rejected"
    for assignment in contract.data_products:
        assignment.approval_status = "rejected"
    world.db.commit()
    row = client.get(
        "/data-use-contracts", params={"search": f"DUC-{contract.id}"}
    ).json()["items"][0]
    assert row["odcs"]["workflow_state"] == "rejected"
    assert (
        client.get("/data-use-contracts", params={"odcs_state": "rejected"}).json()[
            "total"
        ]
        == 1
    )
    assert row["requires_my_review"] is False


def test_multiple_domain_scope_deduplicates_contracts_with_products_in_both_domains(
    client, world
) -> None:
    # Matching two Products must never duplicate their Contract or change its complete Product summary.
    third = add_third_product(world)
    response = client.get(
        "/data-use-contracts",
        params={
            "domain_ids": [world.products[0].domain_id, third.domain_id],
            "page_size": 1,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 1
    assert len(response.json()["items"][0]["data_products"]) == 3
    assert (
        client.get("/data-use-contracts", params={"domain_ids": [0]}).status_code == 422
    )
