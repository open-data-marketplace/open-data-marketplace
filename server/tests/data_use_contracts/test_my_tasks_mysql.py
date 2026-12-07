"""Owner-scoped approval queue, summary and immutable decisions on MySQL."""

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException
from sqlalchemy import event, update

from app.core.dependencies import get_current_user
from app.data_use_contracts import service
from app.data_use_contracts.models import DataUseContractDataProduct
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.data_use_contracts import (
    test_data_use_contract_overview_mysql as overview_tests,
)
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence_tests

client = overview_tests.client
world = persistence_tests.world
pytestmark = persistence_tests.pytestmark
QUEUE = "/data-use-contracts/pending-reviews/me"
SUMMARY = "/data-use-contracts/reviews/me/summary"
COMPLETED = "/data-use-contracts/completed-reviews/me"


def test_queue_is_per_association_and_owner_with_authoritative_metadata(client, world):
    world.contract.created_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(
        days=3
    )
    world.products[0].icon = "database"
    world.db.commit()
    app.dependency_overrides[get_current_user] = lambda: world.owner
    body = client.get(QUEUE).json()
    assert body["total"] == 1
    task = body["items"][0]
    assert task["approval_id"] == world.contract.data_products[0].id
    assert task["task_type"] == "data-use-contract-approval"
    assert task["approval_status"] == "pending"
    assert task["data_product"]["id"] == world.products[0].id
    assert task["data_product"]["domain"]["id"] == world.case.domain_id
    assert task["data_product"]["icon"] == "database"
    assert task["purpose"] == world.contract.purpose
    assert task["justification"] == world.contract.justification
    assert task["days_pending"] == 3
    assert task["submitted_by"]["id"] == world.requester.id
    world.contract.data_products[1].data_product_owner_id = world.owner.id
    world.db.commit()
    body = client.get(QUEUE, params={"page_size": 1}).json()
    assert body["total"] == 2
    assert body["total_pages"] == 2
    second = client.get(QUEUE, params={"page_size": 1, "page": 2}).json()
    assert second["items"][0]["approval_id"] != body["items"][0]["approval_id"]


@pytest.mark.parametrize("state", ["approved", "rejected"])
def test_decided_items_excluded_and_summary_is_assigned_all_time(client, world, state):
    app.dependency_overrides[get_current_user] = lambda: world.owner
    world.contract.data_products[0].approval_status = state
    world.db.commit()
    assert client.get(QUEUE).json()["items"] == []
    counts = client.get(SUMMARY).json()
    assert counts == {
        "pending": 0,
        "approved": int(state == "approved"),
        "rejected": int(state == "rejected"),
        "completed_by_me": 0,
    }
    app.dependency_overrides[get_current_user] = lambda: User(
        id=2147483647, role="admin"
    )
    assert client.get(QUEUE).json()["total"] == 0
    assert client.get(SUMMARY).json() == {
        "pending": 0,
        "approved": 0,
        "rejected": 0,
        "completed_by_me": 0,
    }


def test_completed_reviews_require_the_current_users_individual_decision(client, world):
    app.dependency_overrides[get_current_user] = lambda: world.owner
    own_decision = world.contract.data_products[0]
    own_decision.approval_status = "approved"
    own_decision.decision_actor_user_id = world.owner.id
    own_decision.approved_or_rejected_at = datetime.now(UTC).replace(tzinfo=None)
    other_decision = world.contract.data_products[1]
    other_decision.approval_status = "rejected"
    other_decision.decision_actor_user_id = world.requester.id
    other_decision.approved_or_rejected_at = datetime.now(UTC).replace(tzinfo=None)
    world.db.commit()

    response = client.get(COMPLETED)
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["approval_id"] == own_decision.id
    assert response.json()["items"][0]["approval_status"] == "approved"
    assert response.json()["items"][0]["decision_date"] is not None
    assert client.get(SUMMARY).json()["completed_by_me"] == 1


def test_implemented_contracts_are_not_actionable(client, world):
    world.contract.status = "implemented"
    world.db.commit()
    assert client.get(QUEUE).json()["total"] == 0
    assert client.get(SUMMARY).json()["pending"] == 0


@pytest.mark.parametrize(
    "field", ["reference", "use_case", "product", "requester", "fullname"]
)
def test_search_and_domain_are_server_scoped(client, world, field):
    world.requester.firstname = "Alex"
    world.requester.lastname = "Example"
    world.db.commit()
    terms = {
        "reference": f"DUC-{world.contract.id:04d}",
        "use_case": world.case.name,
        "product": world.products[1].name,
        "requester": world.requester.username,
        "fullname": "Alex Example",
    }
    assert (
        client.get(
            QUEUE, params={"search": terms[field], "domain_id": world.case.domain_id}
        ).json()["total"]
        == 1
    )
    assert client.get(QUEUE, params={"domain_id": 2147483647}).json()["total"] == 0
    assert client.get(QUEUE, params={"search": "%_"}).json()["total"] == 0
    assert client.get(QUEUE, params={"search": "DUC-" + "9" * 240}).json()["total"] == 0


def test_sorting_and_query_count_are_constant_read_only(client, world):
    # Task labels must stay cheap even when the requester has several domain roles.
    world.db.add_all(
        UserDomainResponsibility(
            user_id=world.requester.id, domain_id=world.case.domain_id, role=role
        )
        for role in ("steward", "lead_data_steward")
    )
    second = overview_tests.create_contract(world)
    second.created_at = datetime(2020, 1, 1, tzinfo=UTC).replace(tzinfo=None)
    world.db.commit()
    statements = []
    connection = world.db.connection()

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        for size in (1, 100):
            world.db.expunge_all()
            statements.clear()
            response = client.get(QUEUE, params={"page_size": size})
            assert response.status_code == 200, response.text
            assert response.json()["items"][0]["contract_id"] == second.id
            assert len(statements) == 2
            assert all("user_domain_responsibility" not in sql for sql in statements)
            assert all(sql.lstrip().upper().startswith("SELECT") for sql in statements)
        statements.clear()
        assert client.get(SUMMARY).status_code == 200
        assert len(statements) == 1
    finally:
        event.remove(connection, "before_cursor_execute", record)
    descending = client.get(QUEUE, params={"sort_direction": "desc"}).json()
    assert descending["items"][0]["contract_id"] == world.contract.id


@pytest.mark.parametrize("decision", ["approve", "reject"])
@pytest.mark.parametrize("prior", ["approved", "rejected"])
def test_stale_decision_cannot_overwrite_newer_state(client, world, decision, prior):
    approval = world.contract.data_products[1]
    approval.approval_status = prior
    approval.approval_comment = "Already decided elsewhere"
    world.db.commit()
    response = client.post(
        f"/data-use-contracts/{world.contract.id}/data-products/{approval.data_product_id}/{decision}",
        json={"approval_comment": "Stale browser"},
    )
    assert response.status_code == 409
    world.db.refresh(approval)
    assert approval.approval_status == prior
    assert approval.approval_comment == "Already decided elsewhere"
    assert approval.approved_or_rejected_at is None


def test_pending_owner_can_finish_after_another_owner_rejects(client, world):
    service.reject_data_product(
        world.contract.id, world.products[0].id, world.db, world.owner, "Not suitable"
    )
    response = client.post(
        f"/data-use-contracts/{world.contract.id}/data-products/{world.products[1].id}/approve",
        json={},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert client.get(QUEUE).json()["total"] == 0
    assert client.get(SUMMARY).json()["approved"] == 1


def test_each_same_owner_task_is_decided_independently(client, world):
    for approval in world.contract.data_products:
        approval.data_product_owner_id = world.requester.id
    world.db.commit()
    assert client.get(QUEUE).json()["total"] == 2
    for index, product in enumerate(world.products):
        response = client.post(
            f"/data-use-contracts/{world.contract.id}/data-products/{product.id}/approve",
            json={},
        )
        assert response.status_code == 200
        assert response.json()["status"] == ("proposed" if index == 0 else "approved")
        assert client.get(QUEUE).json()["total"] == 1 - index
        assert client.get(SUMMARY).json()["approved"] == 1 + index


def test_locking_read_replaces_stale_identity_map_before_decision(world):
    approval = world.contract.data_products[0]
    world.db.execute(
        update(DataUseContractDataProduct)
        .where(DataUseContractDataProduct.id == approval.id)
        .values(approval_status="rejected", approval_comment="Newer decision")
        .execution_options(synchronize_session=False)
    )
    world.db.commit()
    assert approval.approval_status == "pending"
    with pytest.raises(HTTPException) as error:
        service.approve_data_product(
            world.contract.id, approval.data_product_id, world.db, world.owner
        )
    assert error.value.status_code == 409
    world.db.refresh(approval)
    assert approval.approval_status == "rejected"
    assert approval.approval_comment == "Newer decision"


@pytest.mark.parametrize(
    "params",
    [
        {"sort_by": "unsafe"},
        {"sort_direction": "unsafe"},
        {"page": 0},
        {"page_size": 101},
        {"domain_id": -1},
        {"search": "x" * 256},
    ],
)
def test_query_validation(client, params):
    assert client.get(QUEUE, params=params).status_code == 422


def test_authentication_required(client):
    app.dependency_overrides.pop(get_current_user)
    assert client.get(QUEUE).status_code == 401
    assert client.get(SUMMARY).status_code == 401
