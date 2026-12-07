"""Ownership requests follow the current assignment in the isolated PostgreSQL catalogue."""

from app.core.dependencies import get_current_user
from app.data_products import service
from app.data_products.model import DataProductOwnershipTask
from app.data_products.schemas import DataProductUpdate, DataProductWrite
from app.main import app
from tests.data_use_contracts import (
    test_data_use_contract_overview_mysql as overview_tests,
)
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence_tests

client = overview_tests.client
world = persistence_tests.world
pytestmark = persistence_tests.pytestmark
QUEUE = "/data-products/ownership-tasks/me"
ACKNOWLEDGE = "/data-products/{}/acknowledge-ownership"
MOTIVATION = {"motivation": "I maintain this product."}


def legacy_product_snapshot(record: dict[str, object]) -> dict[str, object]:
    # Earlier ownership revisions cannot retain publication fields; their migration has dedicated coverage.
    return {
        name: value
        for name, value in record.items()
        if name
        not in {
            "family_id",
            "major_version",
            "predecessor_id",
            "publication_method",
            "current_published_version",
            "environment",
            "creation_method_known",
            "legacy_baseline",
            "publication_proposal",
            "pending_data_product_owner_id",
            "pending_owner_acknowledged",
        }
    }


def test_ownership_queue_and_acceptance_follow_current_owner(client, world):
    # An administrator assigns ownership; only the proposed owner can accept it.
    world.requester.role = "admin"
    # The existing fixture products also need their pending ownership requests.
    world.db.add_all(
        DataProductOwnershipTask(
            data_product_id=product.id,
            data_product_owner_id=product.data_product_owner_id,
            assigned_at=product.created_at,
        )
        for product in world.products
    )
    world.db.commit()
    data = DataProductWrite(
        name="Customer ownership test",
        status="build",
        definition="Customer insight",
        type="subject-oriented",
        update_frequency="daily",
        data_product_owner_id=world.owner.id,
        domain_id=world.case.domain_id,
        certification_status=False,
    )
    product = service.create_data_product(data, world.db, world.requester)
    assert product.ownership_acknowledged is False
    assert (
        client.post(ACKNOWLEDGE.format(product.id), json=MOTIVATION).status_code == 403
    )
    app.dependency_overrides[get_current_user] = lambda: world.owner
    body = client.get(QUEUE).json()
    assert product.id in [item["id"] for item in body["items"]]
    page = client.get(QUEUE, params={"limit": 1, "offset": 1}).json()
    assert len(page["items"]) == 1
    assert page["total"] == body["total"]
    # The owner must explain their acceptance; blank or missing motivations are rejected.
    for body in ({}, {"motivation": "   "}, {"motivation": "x" * 2001}):
        assert client.post(ACKNOWLEDGE.format(product.id), json=body).status_code == 422
    assert product.ownership_acknowledged is False
    response = client.post(
        ACKNOWLEDGE.format(product.id), json={"motivation": "  I run this data.  "}
    )
    assert response.status_code == 200
    assert response.json()["ownership_acknowledgement_motivation"] == "I run this data."
    world.db.refresh(product)
    assert product.ownership_acknowledged is True
    assert product.ownership_acknowledgement_motivation == "I run this data."
    assert product.id not in [item["id"] for item in client.get(QUEUE).json()["items"]]
    completed = client.get(QUEUE, params={"status": "completed"}).json()
    product_history = [item for item in completed["items"] if item["id"] == product.id]
    assert len(product_history) == 1
    assert product_history[0]["status"] == "completed"
    assert product_history[0]["assigned_at"] is not None
    assert product_history[0]["completed_at"] is not None
    assert (
        client.get("/data-products/ownership-tasks/me/summary").json()["completed"] >= 1
    )
    assert (
        client.post(ACKNOWLEDGE.format(product.id), json=MOTIVATION).status_code == 409
    )
    # Every reassignment needs explicit acceptance, including a transfer to the administrator.
    self_data = data.model_copy(update={"data_product_owner_id": world.requester.id})
    service.update_data_product(
        product.id,
        DataProductUpdate(**self_data.model_dump()),
        world.db,
        world.requester,
    )
    assert product.ownership_acknowledged is False
    assert product.ownership_acknowledgement_motivation is None
    service.update_data_product(
        product.id, DataProductUpdate(**data.model_dump()), world.db, world.requester
    )
    assert product.ownership_acknowledged is False
    app.dependency_overrides[get_current_user] = lambda: world.owner
    assert product.id in [
        item["id"]
        for item in client.get(QUEUE, params={"status": "completed"}).json()["items"]
    ]
    app.dependency_overrides[get_current_user] = lambda: world.requester
    assert product.id not in [
        item["id"]
        for item in client.get(QUEUE, params={"status": "completed"}).json()["items"]
    ]
    assert (
        client.get(QUEUE).json()["total"] == 1
    )  # The requester's other existing product only.
    assert (
        client.post(ACKNOWLEDGE.format(product.id), json=MOTIVATION).status_code == 403
    )
