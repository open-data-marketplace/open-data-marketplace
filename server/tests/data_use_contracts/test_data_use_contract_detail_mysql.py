"""Canonical submitted-contract details retain owner snapshots and bounded reads."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from sqlalchemy import event

from app.core.dependencies import get_current_user
from app.main import app
from app.users.domain_responsibility import UserDomainResponsibility
from app.users.model import User
from tests.data_use_contracts import test_data_use_contract_api_mysql as api_tests
from tests.data_use_contracts import test_data_use_contracts_mysql as persistence_tests

client = api_tests.client
world = persistence_tests.world
pytestmark = persistence_tests.pytestmark


@pytest.mark.parametrize("decision", ["approved", "rejected"])
def test_detail_contains_persisted_contract_and_real_approval_breakdown(
    client, world, decision
):
    first, second = world.contract.data_products
    first.approval_status = decision
    first.approval_comment = "Persisted owner decision"
    first.approved_or_rejected_at = datetime(2026, 10, 16, 9, 12, tzinfo=UTC).replace(
        tzinfo=None
    )
    world.contract.status = "rejected" if decision == "rejected" else "proposed"
    world.products[0].data_product_owner_id = world.requester.id
    world.db.commit()
    body = client.get(api_tests.path(world)).json()
    assert body["requested_by"]["id"] == world.requester.id
    assert body["created_at"]
    assert body["use_case"]["id"] == world.case.id
    assert body["end_date"] is None
    assert body["approval_summary"] == {
        "total": 2,
        "pending": 1,
        "approved": int(decision == "approved"),
        "rejected": int(decision == "rejected"),
    }
    rows = {row["id"]: row for row in body["data_products"]}
    assert len(rows) == 2
    assert rows[first.id]["data_product_owner"]["id"] == world.owner.id
    assert rows[first.id]["data_product"]["data_product_owner_id"] == world.requester.id
    assert rows[first.id]["approval_status"] == decision
    assert rows[first.id]["approval_comment"] == "Persisted owner decision"
    assert rows[first.id]["approved_or_rejected_at"] == "2026-10-16T09:12:00"
    assert rows[first.id]["domain"] == {
        "id": world.case.domain_id,
        "name": world.case.name,
    }
    assert rows[second.id]["approval_status"] == "pending"
    assert rows[second.id]["approved_or_rejected_at"] is None


def test_detail_auth_and_read_query_count_are_independent_of_product_count(
    client, world
):
    # Multiple assignments must survive identity joins without duplicate products or follow-up queries.
    approver = User(
        username=f"approver-{uuid4().hex}", password="unused", email="a@example.test"
    )
    world.db.add(approver)
    world.db.flush()
    roles = {"steward", "lead_data_steward"}
    for person in (world.requester, world.owner, approver):
        world.db.add_all(
            UserDomainResponsibility(
                user_id=person.id, domain_id=world.case.domain_id, role=role
            )
            for role in roles
        )
    approval = world.contract.data_products[0]
    approval.decision_actor = approver
    approval.approval_status = "approved"
    approval.approved_or_rejected_at = datetime.now(UTC).replace(tzinfo=None)
    world.db.commit()
    statements = []
    connection = world.db.connection()

    def record(conn, cursor, statement, parameters, context, executemany):
        if not statement.lstrip().upper().startswith("SAVEPOINT"):
            statements.append(statement)

    event.listen(connection, "before_cursor_execute", record)
    try:
        for product_count in (2, 1):
            if product_count == 1:
                world.db.delete(world.contract.data_products[1])
                world.db.commit()
            world.db.expunge_all()
            statements.clear()
            response = client.get(api_tests.path(world))
            assert response.status_code == 200, response.text
            body = response.json()
            assert len(body["data_products"]) == product_count
            assert len(statements) == 5
            assert all(sql.lstrip().upper().startswith("SELECT") for sql in statements)
            people = [body["requested_by"]]
            for product in body["data_products"]:
                people.append(product["data_product_owner"])
                if product["decision_actor"] is not None:
                    people.append(product["decision_actor"])
            assert {person["id"] for person in people} >= {
                world.requester.id,
                approver.id,
            }
            assert all(
                set(person) == {"id", "username", "firstname", "lastname"}
                for person in people
            )
    finally:
        event.remove(connection, "before_cursor_execute", record)
    app.dependency_overrides[get_current_user] = lambda: User(
        id=2147483647, role="guest"
    )
    assert client.get(api_tests.path(world)).status_code == 200
    app.dependency_overrides.pop(get_current_user)
    assert client.get(api_tests.path(world)).status_code == 401


@pytest.mark.parametrize(
    ("status", "states", "expected"),
    [
        (
            "proposed",
            ["pending", "pending"],
            {"total": 2, "pending": 2, "approved": 0, "rejected": 0},
        ),
        (
            "approved",
            ["approved", "approved"],
            {"total": 2, "pending": 0, "approved": 2, "rejected": 0},
        ),
        (
            "implemented",
            ["approved", "approved"],
            {"total": 2, "pending": 0, "approved": 2, "rejected": 0},
        ),
    ],
)
def test_detail_summary_preserves_persisted_lifecycle_status(
    client, world, status, states, expected
):
    world.contract.status = status
    for approval, state in zip(world.contract.data_products, states, strict=True):
        approval.approval_status = state
    world.db.commit()
    body = client.get(api_tests.path(world)).json()
    assert body["approval_summary"] == expected
    assert body["status"] == status
    assert world.contract.status == status
