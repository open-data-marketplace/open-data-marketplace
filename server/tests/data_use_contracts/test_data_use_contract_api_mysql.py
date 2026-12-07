from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.main import app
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


def payload(world: World) -> dict[str, object]:
    # New consumer submissions resolve real technical scope; historical fixture contracts remain revision-free.
    from tests.duc_catalogue_fixtures import ensure_product_metadata

    ensure_product_metadata(world.db, world.products)
    return {
        "use_case_activity_id": world.contract.use_case_activity_id,
        "data_product_ids": [product.id for product in world.products],
        "purpose": "API contract",
        "justification": "Analyze risk",
        "start_date": "2026-01-01",
        "end_date": "2026-12-31",
    }


def path(world: World) -> str:
    return f"/data-use-contracts/{world.contract.id}"


def test_create_and_full_detail(client: TestClient, world: World) -> None:
    response = client.post("/data-use-contracts", json=payload(world))
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["status"] == "proposed"
    assert body["requested_by"]["id"] == world.requester.id
    assert body["use_case"]["id"] == world.case.id
    assert body["purpose"] == "API contract"
    assert body["justification"] == "Analyze risk"
    assert body["start_date"] == "2026-01-01"
    assert body["end_date"] == "2026-12-31"
    assert body["created_at"] and body["updated_at"]
    assert len(body["data_products"]) == 2
    for row in body["data_products"]:
        assert row["data_product"]["id"] == row["data_product_id"]
        assert row["data_product_owner"]["id"] == row["data_product_owner_id"]
        assert row["approval_status"] == "pending"
        assert row["approval_comment"] is None
        assert row["approved_or_rejected_at"] is None
        assert row["decision_actor_user_id"] is None
        assert row["is_admin_override"] is False
    assert "password" not in response.text
    detail = client.get(f"/data-use-contracts/{body['id']}").json()
    assert {
        key: value
        for key, value in detail.items()
        if key not in ("approval_summary", "data_products")
    } == {key: value for key, value in body.items() if key != "data_products"}
    assert detail["approval_summary"] == {
        "total": 2,
        "pending": 2,
        "approved": 0,
        "rejected": 0,
    }
    for approval in detail["data_products"]:
        assert approval["domain"]["id"] == world.case.domain_id
        assert approval["domain"]["name"] == world.case.name


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_owner_decision_returns_full_updated_contract(
    client: TestClient, world: World, decision: str
) -> None:
    app.dependency_overrides[get_current_user] = lambda: world.owner
    response = client.post(
        f"{path(world)}/data-products/{world.products[0].id}/{decision}",
        json={"approval_comment": "Owner decision"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == ("proposed" if decision == "approve" else "rejected")
    target = next(
        row
        for row in body["data_products"]
        if row["data_product_id"] == world.products[0].id
    )
    assert target["approval_status"] == (
        "approved" if decision == "approve" else "rejected"
    )
    assert target["approval_comment"] == "Owner decision"
    assert target["approved_or_rejected_at"]
    other = next(row for row in body["data_products"] if row["id"] != target["id"])
    assert other["approval_status"] == "pending"


def test_all_approvals_transition_contract(client: TestClient, world: World) -> None:
    app.dependency_overrides[get_current_user] = lambda: world.owner
    assert (
        client.post(
            f"{path(world)}/data-products/{world.products[0].id}/approve", json={}
        ).status_code
        == 200
    )
    app.dependency_overrides[get_current_user] = lambda: world.requester
    response = client.post(
        f"{path(world)}/data-products/{world.products[1].id}/approve", json={}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "approved"


def test_admin_override_records_actor_and_recalculates_contract_status(
    client: TestClient, world: World
) -> None:
    world.requester.role = "admin"
    world.db.commit()
    response = client.post(
        f"{path(world)}/data-products/{world.products[0].id}/admin-approve",
        json={"approval_comment": "Governance reviewed the pending request"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "proposed"
    target = next(
        row
        for row in body["data_products"]
        if row["data_product_id"] == world.products[0].id
    )
    assert target["approval_status"] == "approved"
    assert target["data_product_owner_id"] == world.owner.id
    assert target["decision_actor_user_id"] == world.requester.id
    assert target["decision_actor"]["id"] == world.requester.id
    assert target["is_admin_override"] is True
    assert target["approval_comment"] == "Governance reviewed the pending request"
    assert target["approved_or_rejected_at"]


def test_non_admin_cannot_use_admin_override(client: TestClient, world: World) -> None:
    response = client.post(
        f"{path(world)}/data-products/{world.products[0].id}/admin-approve",
        json={"approval_comment": "Should not be allowed"},
    )
    assert response.status_code == 403
    world.db.expire_all()
    assert all(row.approval_status == "pending" for row in world.contract.data_products)


@pytest.mark.parametrize("decision", ["approve", "reject"])
@pytest.mark.parametrize("admin", [False, True])
def test_requester_and_admin_cannot_decide_for_other_owner(
    client: TestClient, world: World, decision: str, admin: bool
) -> None:
    if admin:
        world.requester.role = "admin"
        world.db.commit()
    response = client.post(
        f"{path(world)}/data-products/{world.products[0].id}/{decision}",
        json={"approval_comment": "Unauthorized"},
    )
    assert response.status_code == 403
    world.db.expire_all()
    assert world.contract.status == "proposed"
    assert all(row.approval_status == "pending" for row in world.contract.data_products)


def test_visibility_for_requester_owner_admin_and_unrelated(
    client: TestClient, world: World
) -> None:
    # Reading the catalogue is independent of requester, approver and administrator duties.
    current_actor = [world.requester]
    app.dependency_overrides[get_current_user] = lambda: current_actor[0]
    for actor in (
        world.requester,
        world.owner,
        User(id=2147483647, role="admin"),
        User(id=2147483647, role="guest"),
    ):
        current_actor[0] = actor
        assert client.get(path(world)).status_code == 200
        assert world.contract.id in {
            row["id"] for row in client.get("/data-use-contracts").json()["items"]
        }


def test_filters_pagination_and_pending_owner_scope(
    client: TestClient, world: World
) -> None:
    created = client.post("/data-use-contracts", json=payload(world)).json()
    filters = {
        "requested_by_me": "true",
        "pending_my_approval": "true",
        "use_case_id": world.case.id,
        "data_product_id": world.products[0].id,
    }
    response = client.get("/data-use-contracts", params={**filters, "page_size": 1})
    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert len(response.json()["items"]) == 1
    second = client.get(
        "/data-use-contracts", params={**filters, "page_size": 1, "page": 2}
    ).json()
    assert second["items"][0]["id"] != response.json()["items"][0]["id"]
    assert (
        client.get("/data-use-contracts", params={"use_case_id": 2147483647}).json()[
            "total"
        ]
        == 0
    )
    app.dependency_overrides[get_current_user] = lambda: world.owner
    assert (
        client.get("/data-use-contracts", params={"requested_by_me": "true"}).json()[
            "total"
        ]
        == 0
    )
    client.post(f"{path(world)}/data-products/{world.products[0].id}/approve", json={})
    pending = client.get(
        "/data-use-contracts", params={"pending_my_approval": "true"}
    ).json()
    assert {row["id"] for row in pending["items"]} == {created["id"]}


def test_patch_edit_permissions_and_restrictions(
    client: TestClient, world: World
) -> None:
    data = {
        key: value
        for key, value in payload(world).items()
        if key not in {"use_case_activity_id", "data_product_ids"}
    }
    data["purpose"] = "Updated purpose"
    response = client.patch(path(world), json=data)
    assert response.status_code == 200, response.text
    assert response.json()["purpose"] == "Updated purpose"
    app.dependency_overrides[get_current_user] = lambda: world.owner
    assert client.patch(path(world), json=data).status_code == 403
    world.owner.role = "admin"
    world.db.commit()
    assert client.patch(path(world), json=data).status_code == 200
    client.post(f"{path(world)}/data-products/{world.products[0].id}/approve", json={})
    assert client.patch(path(world), json=data).status_code == 409


@pytest.mark.parametrize(
    "method,suffix,body",
    [
        ("post", "", {}),
        ("get", "", None),
        ("get", "/1", None),
        ("patch", "/1", {}),
        ("post", "/1/data-products/1/approve", {}),
        ("post", "/1/data-products/1/admin-approve", {"approval_comment": "Reason"}),
        ("post", "/1/data-products/1/reject", {"approval_comment": "No"}),
    ],
)
def test_all_routes_require_authentication(client, method, suffix, body) -> None:
    app.dependency_overrides.pop(get_current_user)
    assert (
        client.request(method, f"/data-use-contracts{suffix}", json=body).status_code
        == 401
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"data_product_ids": []},
        {"data_product_ids": [1, 1]},
        {"use_case_activity_id": 2147483647},
        {"data_product_ids": [2147483647]},
        {"purpose": " \n"},
        {"end_date": "2025-01-01"},
        {"status": "approved"},
    ],
)
def test_create_validation(client, world, changes) -> None:
    assert (
        client.post(
            "/data-use-contracts", json={**payload(world), **changes}
        ).status_code
        == 422
    )


def test_reject_comment_validation_and_missing_targets(client, world) -> None:
    base = f"{path(world)}/data-products/{world.products[0].id}"
    for body in ({}, {"approval_comment": " \n"}, {"approval_status": "approved"}):
        assert client.post(f"{base}/reject", json=body).status_code == 422
    assert client.get("/data-use-contracts/2147483647").status_code == 404
    assert (
        client.post(
            f"{path(world)}/data-products/2147483647/approve", json={}
        ).status_code
        == 404
    )
    world.contract.status = "implemented"
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: world.owner
    assert client.post(f"{base}/approve", json={}).status_code == 409
    assert (
        client.post(f"{base}/reject", json={"approval_comment": "No"}).status_code
        == 409
    )


def test_eager_loading_query_count_does_not_grow_per_contract(client, world) -> None:
    for _ in range(3):
        assert (
            client.post("/data-use-contracts", json=payload(world)).status_code == 201
        )
    world.db.expunge_all()
    statements: list[str] = []
    connection = world.db.connection()

    def count_selects(
        conn, cursor, statement, parameters, context, executemany
    ) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(connection, "before_cursor_execute", count_selects)
    try:
        response = client.get("/data-use-contracts", params={"page_size": 100})
        assert response.status_code == 200, response.text
        assert response.json()["total"] == 4
        # Asset types, ODCS revision pointers and revision activity are batched for the entire page.
        assert len(statements) == 6
        statements.clear()
        world.db.expunge_all()
        single = client.get("/data-use-contracts", params={"page_size": 1})
        assert single.status_code == 200, single.text
        assert len(single.json()["items"]) == 1
        # A one-Contract page and a four-Contract page use the same bounded batch budget.
        assert len(statements) == 6
        statements.clear()
        identifier = response.json()["items"][0]["id"]
        world.db.expunge_all()
        assert client.get(f"/data-use-contracts/{identifier}").status_code == 200
        # Detail also reads Product domains and the committed review-state evidence once each.
        assert len(statements) == 5
    finally:
        event.remove(connection, "before_cursor_execute", count_selects)


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "approved"},
        {"approval_status": "approved"},
        {"data_product_ids": [1]},
        {"use_case_id": 1},
        {"purpose": " \t"},
        {"end_date": "2025-01-01"},
    ],
)
def test_patch_rejects_invalid_or_immutable_fields(client, world, changes) -> None:
    data = {
        "purpose": "Updated",
        "justification": "Still needed",
        "start_date": "2026-01-01",
    }
    response = client.patch(path(world), json={**data, **changes})
    assert response.status_code == 422
    assert world.contract.purpose == "Assess risk"


def test_patch_replaces_editable_information_and_clears_end_date(client, world) -> None:
    data = {
        "purpose": "Updated",
        "justification": "Still needed",
        "start_date": "2026-01-01",
        "end_date": "2026-12-31",
    }
    assert client.patch(path(world), json=data).json()["end_date"] == "2026-12-31"
    data.pop("end_date")
    response = client.patch(path(world), json=data)
    assert response.status_code == 200
    assert response.json()["end_date"] is None
    assert (
        client.patch(path(world), json={"purpose": "Only purpose"}).status_code == 422
    )


def test_pending_filter_excludes_implemented_and_has_no_duplicate_contracts(
    client, world
) -> None:
    for approval in world.contract.data_products:
        approval.data_product_owner_id = world.owner.id
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: world.owner
    response = client.get("/data-use-contracts", params={"pending_my_approval": True})
    assert response.json()["total"] == 1
    assert len(response.json()["items"]) == 1
    world.contract.status = "implemented"
    world.db.commit()
    assert (
        client.get("/data-use-contracts", params={"pending_my_approval": True}).json()[
            "total"
        ]
        == 0
    )


def test_patch_commit_failure_rolls_back_information(
    client, world, monkeypatch
) -> None:
    from sqlalchemy.exc import IntegrityError

    def fail_commit() -> None:
        world.db.flush()
        raise IntegrityError("commit", {}, ValueError("private details"))

    monkeypatch.setattr(world.db, "commit", fail_commit)
    response = client.patch(
        path(world),
        json={
            "purpose": "Must roll back",
            "justification": "Test",
            "start_date": "2026-01-01",
        },
    )
    assert response.status_code == 409
    assert "private details" not in response.text
    world.db.expire_all()
    assert world.contract.purpose == "Assess risk"
