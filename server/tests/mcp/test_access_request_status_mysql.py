"""Real MySQL ownership predicates constrain both request lookup and pagination."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core.database.session import engine
from app.data_use_contracts import access_request_service, service
from app.data_use_contracts.models import DataUseContractDataProduct
from app.mcp.access_status import GetAccessRequestStatusInput, get_access_request_status
from tests.data_use_contracts.test_access_requests_mysql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database",
)


def test_own_status_counts_approvals_and_cannot_read_others_even_as_admin(world):
    # Two users submit the same scope; owner and administrator visibility must not widen this tool.
    contracts = []
    for actor in (world.actor, world.owner):
        key = uuid4()
        access_request_service.prepare(world.data, key, world.db, actor)
        result = access_request_service.submit(key, world.db, actor)
        contracts.append(result.contract_id)
    mine, theirs = contracts
    data = GetAccessRequestStatusInput(limit=1)
    page = get_access_request_status(data, world.db, world.actor)
    assert page.total == 1 and len(page.items) == 1 and not page.has_more
    item = page.items[0]
    assert item.contract_id == mine and item.reference == f"DUC-{mine:04d}"
    assert (
        item.approval_summary.pending == 1
        and item.approvals[0].owner.user_id == world.owner.id
    )
    assert item.status == "proposed" and not item.access_provisioned
    assert (
        get_access_request_status(
            GetAccessRequestStatusInput(offset=1), world.db, world.actor
        ).items
        == []
    )
    assert (
        get_access_request_status(
            GetAccessRequestStatusInput(status="approved"), world.db, world.actor
        ).total
        == 0
    )

    # Live decisions and comments are visible to the requester without performing any decision write.
    contract = service.read_data_use_contract(mine, world.db, world.actor)
    approval: DataUseContractDataProduct = contract.data_products[0]
    approval.approval_status = "rejected"
    approval.approval_comment = "Purpose needs clarification"
    approval.approved_or_rejected_at = datetime.now(UTC).replace(tzinfo=None)
    approval.decision_actor_user_id = world.owner.id
    contract.status = "rejected"
    world.db.commit()
    latest = get_access_request_status(
        GetAccessRequestStatusInput(contract_id=mine), world.db, world.actor
    ).items[0]
    assert (
        latest.approval_summary.rejected == 1
        and latest.approvals[0].comment == "Purpose needs clarification"
    )
    assert latest.approvals[0].decision_actor is not None
    assert latest.approvals[0].decision_actor.user_id == world.owner.id

    # Admin privilege and being the product approver do not grant another requester's history.
    world.actor.role = "admin"
    world.db.commit()
    for actor, identifier in ((world.actor, theirs), (world.owner, mine)):
        with pytest.raises(HTTPException) as error:
            get_access_request_status(
                GetAccessRequestStatusInput(contract_id=identifier), world.db, actor
            )
        assert error.value.status_code == 404
    assert get_access_request_status(data, world.db, world.actor).total == 1


def test_http_cookie_and_bearer_status_are_isolated_and_audited(world):
    # An authenticated agent remains independent even when its issuer's browser cookie is also present.
    import json

    from fastapi.testclient import TestClient
    from sqlalchemy import delete, select

    from app.core.dependencies import SESSION_COOKIE
    from app.core.security import create_session_token
    from app.external_agents import service as credentials
    from app.external_agents.model import AgentInvocation, ExternalAgent
    from app.external_agents.schemas import AgentConfiguration, ExternalAgentTokenCreate
    from app.mcp.tools import mcp

    key = uuid4()
    access_request_service.prepare(world.data, key, world.db, world.actor)
    receipt = access_request_service.submit(key, world.db, world.actor)
    world.actor.role = "admin"
    world.db.commit()
    token, secret = credentials.create_token(
        world.db,
        world.actor,
        ExternalAgentTokenCreate(
            name="Status reader",
            description="Own request history",
            domain_id=world.case.domain_id,
            permissions=["data_product_list_access_requests"],
        ),
    )
    try:
        with TestClient(mcp.http_app(path="/"), base_url="http://localhost") as client:
            headers = {"Accept": "application/json, text/event-stream"}
            initialized = client.post(
                "/",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "status-test", "version": "1"},
                    },
                },
            )
            headers["Mcp-Session-Id"] = initialized.headers["Mcp-Session-Id"]
            client.post(
                "/",
                headers=headers,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            )

            def call(values):
                # Exercise the registered transport contract rather than calling the service directly.
                response = client.post(
                    "/",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {
                            "name": "data_product_list_access_requests",
                            "arguments": {"input": values},
                        },
                    },
                )
                assert response.status_code == 200
                payload = (
                    response.json()
                    if response.headers.get("content-type", "").startswith(
                        "application/json"
                    )
                    else json.loads(
                        next(
                            line[6:]
                            for line in response.text.splitlines()
                            if line.startswith("data: ")
                        )
                    )
                )
                return payload

            client.cookies.set(
                SESSION_COOKIE,
                create_session_token(
                    world.actor.id, session_version=world.actor.session_version
                ),
            )
            own = call({})["result"]
            assert (
                own["structuredContent"]["items"][0]["contract_id"]
                == receipt.contract_id
            )
            headers["Authorization"] = f"Bearer {secret}"
            agent = call({})["result"]
            assert agent["structuredContent"]["total"] == 0
            assert call({"contract_id": receipt.contract_id})["result"]["isError"]
            headers["Authorization"] = "Bearer invalid"
            assert call({})["result"]["isError"]
            headers["Authorization"] = f"Bearer {secret}"
            credentials.configure_agent(
                world.db,
                world.actor,
                token.id,
                AgentConfiguration(
                    name="Status reader",
                    description="Denied",
                    domain_id=world.case.domain_id,
                    permissions=[],
                ),
            )
            # Revocation hides the operation during lookup, before its handler can run.
            assert call({}) == {
                "jsonrpc": "2.0",
                "id": 2,
                "error": {
                    "code": -32602,
                    "message": "Tool not found or not available.",
                },
            }
        world.db.rollback()
        world.db.expire_all()
        logs = list(
            world.db.scalars(
                select(AgentInvocation)
                .where(AgentInvocation.agent_id == token.agent_id)
                .order_by(AgentInvocation.id)
            )
        )
        assert [row.status_code for row in logs] == [200, 404, 403]
        assert all(row.tool_name == "data_product_list_access_requests" for row in logs)
    finally:
        # Isolated test receipts and credentials must not retain references to fixture identities.
        world.db.rollback()
        world.db.execute(
            delete(AgentInvocation).where(
                (AgentInvocation.agent_id == token.agent_id)
                | (AgentInvocation.username == world.actor.username)
            )
        )
        world.db.delete(token)
        world.db.flush()
        world.db.execute(
            delete(ExternalAgent).where(ExternalAgent.id == token.agent_id)
        )
        world.db.commit()
