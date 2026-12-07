"""Independent requester attribution and owner approvals on real isolated PostgreSQL."""

from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.authorization import policy
from app.authorization.principal import AgentPrincipal
from app.core.database.session import engine
from app.data_use_contracts import access_request_service as requests
from app.data_use_contracts import service as contracts
from app.data_use_contracts.schemas import DataUseContractResponse
from app.external_agents.model import ExternalAgent
from app.external_agents.permissions import REQUEST_ACTIONS, require_tool
from app.mcp.access_status import GetAccessRequestStatusInput, get_access_request_status
from tests.data_use_contracts.test_access_requests_mysql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database",
)


@pytest.fixture
def agent(world):
    # Provision an independent identity without inheriting the issuer's ownership or roles.
    record = ExternalAgent(
        name="Portfolio analysis agent",
        description="Access workflow test",
        domain_id=world.product.domain_id,
        domain_role="reader",
        enabled=True,
        permissions=list(REQUEST_ACTIONS),
    )
    world.db.add(record)
    world.db.commit()
    assert record.domain_id is not None
    principal = AgentPrincipal(
        record.id,
        1,
        record.name,
        record.domain_id,
        "reader",
        frozenset(REQUEST_ACTIONS),
    )
    try:
        yield principal
    finally:
        # Parent fixtures use a dedicated immutable-history schema; retain committed agent attribution with its revisions.
        world.db.rollback()


def test_agent_request_is_confirmed_once_and_reaches_actual_owner(world, agent):
    # Preparing and confirming the same key never duplicates a contract or attributes it to a person.
    key = uuid4()
    preview = requests.prepare(world.data, key, world.db, agent)
    assert preview.state == "review_required" and preview.contract_id is None
    receipt = requests.submit(key, world.db, agent)
    replay = requests.submit(key, world.db, agent)
    assert receipt.contract_id == replay.contract_id and receipt.state == "submitted"
    assert receipt.contract_id is not None
    assert not receipt.access_provisioned
    contract = contracts.read_data_use_contract(
        receipt.contract_id, world.db, world.owner
    )
    assert contract.requested_by_user_id is None and contract.requested_by is None
    assert contract.requested_by_agent_id == agent.agent_id
    assert (
        DataUseContractResponse.model_validate(contract).requested_by_agent_name
        == agent.name
    )
    tasks = contracts.list_my_pending_reviews(world.db, world.owner)
    task = next(t for t in tasks.items if t.contract_id == contract.id)
    assert (
        task.submitted_by.kind == "agent"
        and task.submitted_by.display_name == agent.name
    )
    assert not policy.can_update_data_use_contract(contract, agent)
    assert not policy.can_decide_data_use_contract_approval(
        contract.data_products[0], agent
    )
    # Neither the credential issuer nor another independent identity can replay this review or read its status.
    assert (
        get_access_request_status(
            GetAccessRequestStatusInput(), world.db, world.actor
        ).total
        == 0
    )
    assert (
        get_access_request_status(GetAccessRequestStatusInput(), world.db, agent).total
        == 1
    )
    other = replace(agent, agent_id=agent.agent_id + 100000)
    for stranger in (other, world.actor):
        with pytest.raises(HTTPException, match="404"):
            requests.submit(key, world.db, stranger)
    # The product owner makes the existing governed decision; the agent observes it through its own receipt.
    from app.data_use_contracts.owner_workflow import OwnerWorkflow

    confirmation = OwnerWorkflow(world.db, world.owner).scope(
        contract.id, world.product.id
    )
    contracts.approve_data_product(
        contract.id,
        world.product.id,
        world.db,
        world.owner,
        expected_revision_id=confirmation.revision_id,
        approved_scope_hash=confirmation.scope_hash,
        idempotency_key=uuid4(),
    )
    status = get_access_request_status(
        GetAccessRequestStatusInput(contract_id=contract.id), world.db, agent
    ).items[0]
    assert status.status == "approved" and not status.access_provisioned


def test_missing_grants_and_cross_domain_requests_fail_closed(world, agent):
    # A read-only grant cannot submit, and valid write grants do not widen the assigned domain.
    readonly = replace(agent, permissions=frozenset({"data_product_search"}))
    with pytest.raises(HTTPException, match="403"):
        require_tool(readonly, "data_product_execute_access_request", "submit")
    with pytest.raises(HTTPException, match="403"):
        requests.prepare(world.data, uuid4(), world.db, readonly)
    with pytest.raises(HTTPException, match="403"):
        requests.prepare(
            world.data,
            uuid4(),
            world.db,
            replace(agent, domain_id=agent.domain_id + 100000),
        )
    require_tool(agent, "data_product_execute_access_request", "prepare")
    require_tool(agent, "data_product_execute_access_request", "submit")
    with pytest.raises(HTTPException, match="403"):
        require_tool(agent, "data_product_execute_access_request", "approve")
