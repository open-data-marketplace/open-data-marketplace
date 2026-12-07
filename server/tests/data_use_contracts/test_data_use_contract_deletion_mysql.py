"""Administrator deletion removes a complete aggregate on real MySQL."""

from collections.abc import Generator
from typing import Literal

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.audit.model import AuditRecord
from app.core.database.session import engine, get_db
from app.core.dependencies import get_current_user
from app.data_products.model import DataProduct
from app.data_use_contracts.access_request_model import AccessRequestReview
from app.data_use_contracts.models import (
    DataUseContract,
    DataUseContractDataProduct,
    DataUseContractRevision,
)
from app.data_use_contracts.policies import AccessPolicies, Author
from app.data_use_contracts.revisions import append_revision
from app.data_use_contracts.service import delete_data_use_contract
from app.main import app
from app.use_cases.model import UseCase
from app.users.model import User
from tests.data_use_contracts import test_data_use_contracts_mysql as legacy
from tests.data_use_contracts.test_data_use_contracts_mysql import World

world = legacy.world
pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database ending in _test",
)


@pytest.fixture
def client(world: World) -> Generator[TestClient, None, None]:
    # Keep HTTP and service writes in the fixture-owned, rollback-isolated catalogue.
    world.requester.role = "admin"
    world.db.commit()
    app.dependency_overrides[get_db] = lambda: world.db
    app.dependency_overrides[get_current_user] = lambda: world.requester
    try:
        with TestClient(app) as api:
            yield api
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)


def history(world: World, count: int) -> list[int]:
    # Long histories exceed MySQL's recursive cascade limit, so deletion must be iterative.
    ids = []
    for number in range(count):
        revision = append_revision(
            world.db,
            world.contract.id,
            revision_type="requested" if not ids else "addendum",
            parent_revision_id=ids[-1] if ids else None,
            odcs_api_version="v3.1.0",
            odcs_document={"name": "Deletion test", "schema": []},
            policies=AccessPolicies(),
            author=Author(user_id=world.requester.id),
            change_summary=f"Revision {number + 1}",
        )
        ids.append(revision.id)
    world.db.commit()
    return ids


@pytest.mark.parametrize("revision_count", [0, 25])
def test_delete_complete_contract(
    client: TestClient, world: World, revision_count: int
) -> None:
    identifier = world.contract.id
    revision_ids = history(world, revision_count)
    if revision_ids:
        world.contract.effective_revision_id = revision_ids[-1]
        world.contract.implemented_revision_id = revision_ids[-1]
        world.contract.data_products[0].decision_revision_id = revision_ids[-1]
        world.contract.status = "implemented"
    review = AccessRequestReview(
        requester_id=world.requester.id,
        request_key="00000000-0000-0000-0000-000000000001",
        information={},
        summary={},
        contract_id=identifier,
        submitted_at=world.contract.created_at,
    )
    world.db.add(review)
    world.db.commit()
    response = client.delete(f"/data-use-contracts/{identifier}")
    assert response.status_code == 204, response.text
    assert not response.content
    world.db.expire_all()
    assert world.db.get(DataUseContract, identifier) is None
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataUseContractRevision)
            .where(DataUseContractRevision.data_use_contract_id == identifier)
        )
        == 0
    )
    assert (
        world.db.scalar(
            select(func.count())
            .select_from(DataUseContractDataProduct)
            .where(DataUseContractDataProduct.data_use_contract_id == identifier)
        )
        == 0
    )
    assert world.db.get(UseCase, world.case.id) is not None
    assert all(
        world.db.get(DataProduct, product.id) is not None for product in world.products
    )
    assert review.contract_id is None and review.submitted_at is not None
    assert world.db.scalar(
        select(func.count())
        .select_from(AuditRecord)
        .where(
            AuditRecord.operation == "delete",
            AuditRecord.subject_type == "data_use_contract",
            AuditRecord.subject_id == str(identifier),
        )
    )
    assert client.get(f"/data-use-contracts/{identifier}").status_code == 404
    assert client.delete(f"/data-use-contracts/{identifier}").status_code == 404


@pytest.mark.parametrize("role", ["guest", "central_data_steward"])
def test_non_administrators_cannot_delete(
    client: TestClient, world: World, role: Literal["guest", "central_data_steward"]
) -> None:
    world.requester.role = role
    world.db.commit()
    assert client.delete(f"/data-use-contracts/{world.contract.id}").status_code == 403
    assert world.db.get(DataUseContract, world.contract.id) is not None


def test_disabled_administrator_cannot_call_service(world: World) -> None:
    # Direct service entry points retain the same enabled-human boundary as HTTP.
    with pytest.raises(HTTPException) as error:
        delete_data_use_contract(
            world.contract.id,
            world.db,
            User(id=world.requester.id, role="admin", is_disabled=True),
        )
    assert error.value.status_code == 403


def test_failed_delete_rolls_back_evidence(client: TestClient, world: World) -> None:
    revision_ids = history(world, 2)
    identifier = world.contract.id

    def reject_contract_delete(_conn, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("DELETE FROM data_use_contract WHERE"):
            raise IntegrityError(statement, {}, Exception("Referenced contract"))

    # A final FK rejection must restore approvals, history, pointers and the deletion marker.
    connection = world.db.connection()
    event.listen(connection, "before_cursor_execute", reject_contract_delete)
    try:
        response = client.delete(f"/data-use-contracts/{identifier}")
    finally:
        event.remove(connection, "before_cursor_execute", reject_contract_delete)
    assert response.status_code == 409, response.text
    world.db.expire_all()
    assert world.contract.current_revision_id == revision_ids[-1]
    assert world.contract.deletion_pending is False
    assert len(world.contract.data_products) == 2
    assert all(world.db.get(DataUseContractRevision, rid) for rid in revision_ids)


def test_individual_revisions_remain_immutable(
    client: TestClient, world: World
) -> None:
    revision_id = history(world, 1)[0]
    # The migration adds only an aggregate-deletion exception, not revision editing.
    with pytest.raises(DBAPIError), world.db.begin_nested():
        world.db.execute(
            delete(DataUseContractRevision).where(
                DataUseContractRevision.id == revision_id
            )
        )
