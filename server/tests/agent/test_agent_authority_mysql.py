"""Independent agent authority is enforced before SQL counts, graph traversal and tool execution."""

from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, select

from app.authorization import policy
from app.authorization.principal import AgentPrincipal
from app.core.database.session import engine
from app.domains.model import Domain
from app.external_agents import service as credentials
from app.external_agents.model import AgentInvocation, ExternalAgent, ExternalAgentToken
from app.external_agents.schemas import AgentConfiguration, ExternalAgentTokenCreate
from app.mcp import service
from app.mcp.schemas import (
    GetLineageInput,
    SearchAssetsInput,
    SearchDataProductsInput,
    SearchSourceSystemsInput,
)

# Bind the asset catalogue locally so unrelated suites cannot replace its caller fixture.
from tests.mcp.test_asset_search_mysql import world as world

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL test database",
)


@pytest.fixture
def identity(world):
    # Split the two linked products across domains while preserving recorded cross-domain lineage.
    db = world.db
    world.actor.role = "admin"
    foreign = Domain(
        name=f"Other agent domain {uuid4().hex}",
        description="Hidden",
        functional_owner_id=world.other.id,
    )
    db.add(foreign)
    db.flush()
    original_domain = world.products[1].domain_id
    world.products[1].domain_id = foreign.id
    db.commit()
    config = ExternalAgentTokenCreate(
        name="Scoped discovery agent",
        description="Test independent authority",
        domain_id=original_domain,
        permissions=[
            "data_product_search",
            "data_product_get",
            "data_asset_search",
            "source_system_search",
            "data_asset_get_lineage",
            "data_management_list_related_entities",
        ],
    )
    token, secret = credentials.create_token(db, world.actor, config)
    try:
        yield token, secret, config
    finally:
        db.rollback()
        world.products[1].domain_id = original_domain
        ids = list(
            db.scalars(
                select(ExternalAgentToken.id).where(
                    ExternalAgentToken.agent_id == token.agent_id
                )
            )
        )
        db.execute(
            delete(AgentInvocation).where(AgentInvocation.agent_id == token.agent_id)
        )
        db.execute(delete(ExternalAgentToken).where(ExternalAgentToken.id.in_(ids)))
        db.execute(delete(ExternalAgent).where(ExternalAgent.id == token.agent_id))
        db.delete(foreign)
        db.commit()


def invoke(secret, name, operation, action=None):
    # All tests enter through the same authenticated boundary as real MCP requests.
    return service.run_authenticated(
        None,
        operation,
        f"Bearer {secret}",
        tool_name=name,
        action=action,
        correlation_id="authority-test",
    )


def test_scoped_search_counts_direct_ids_and_lineage(world, identity):
    # Another domain's product and lineage target remain absent even when their IDs are known.
    token, secret, _config = identity
    products = invoke(
        secret,
        "data_product_search",
        lambda db, actor: service.search_data_products(
            SearchDataProductsInput(query=world.product_name), db, actor
        ),
    )
    assert products.pagination.total == 1
    assert [item.id for item in products.items] == [world.products[0].id]
    assets = invoke(
        secret,
        "data_asset_search",
        lambda db, actor: service.search_assets(
            SearchAssetsInput(source_system_id=world.sources[0].id), db, actor
        ),
    )
    assert assets.pagination.total == 2
    assert {item.id for item in assets.items} == {
        world.assets[0].id,
        world.assets[2].id,
    }
    sources = invoke(
        secret,
        "source_system_search",
        lambda db, actor: service.search_source_systems(
            SearchSourceSystemsInput(source_system_name=world.sources[0].name),
            db,
            actor,
        ),
    )
    assert sources.items[0].asset_count == 2
    with pytest.raises(HTTPException) as denied:
        invoke(
            secret,
            "data_product_get",
            lambda db, actor: service.get_data_product(
                world.products[1].id, 10, True, True, True, True, db, actor
            ),
        )
    assert denied.value.status_code == 404
    graph = invoke(
        secret,
        "data_asset_get_lineage",
        lambda db, actor: service.get_lineage(
            GetLineageInput(asset_id=world.assets[0].id, direction="downstream"),
            db,
            actor,
        ),
    )
    assert graph.scope_limited and graph.scope_domain_id == world.products[0].domain_id
    assert not graph.edges and {node.id for node in graph.nodes} == {world.assets[0].id}
    world.db.rollback()
    audit = list(
        world.db.scalars(
            select(AgentInvocation)
            .where(AgentInvocation.agent_id == token.agent_id)
            .order_by(AgentInvocation.id)
        )
    )
    assert [row.status_code for row in audit] == [200, 200, 200, 404, 200]
    assert all(
        row.agent_name == "Scoped discovery agent"
        and row.correlation_id == "authority-test"
        for row in audit
    )


def test_grants_disable_rotation_and_default_deny(world, identity):
    # Current configuration is reloaded on each invocation and grants cannot introduce arbitrary tools.
    token, secret, config = identity
    for name, action in [
        ("business_term_search", None),
        ("new_tool", None),
        ("data_product_execute_access_request", "submit"),
    ]:
        with pytest.raises(HTTPException) as denied:
            invoke(
                secret,
                name,
                lambda *_: pytest.fail("denied operation executed"),
                action,
            )
        assert denied.value.status_code == 403
    credentials.configure_agent(
        world.db,
        world.actor,
        token.id,
        AgentConfiguration(
            **config.model_dump(exclude={"expires_at"}),
        ).model_copy(update={"permissions": []}),
    )
    with pytest.raises(HTTPException):
        invoke(
            secret,
            "data_asset_search",
            lambda *_: pytest.fail("ungranted operation executed"),
        )
    credentials.configure_agent(
        world.db,
        world.actor,
        token.id,
        AgentConfiguration(**config.model_dump(exclude={"expires_at"})),
    )
    replacement, new_secret = credentials.rotate_token(world.db, world.actor, token.id)
    assert replacement.agent_id == token.agent_id and new_secret != secret
    with pytest.raises(HTTPException):
        invoke(secret, "data_asset_search", lambda *_: None)
    principal = credentials.authenticate_token(world.db, f"Bearer {new_secret}")
    assert isinstance(principal, AgentPrincipal) and not policy.is_admin(principal)
    credentials.configure_agent(
        world.db,
        world.actor,
        replacement.id,
        AgentConfiguration(**config.model_dump(exclude={"expires_at"})).model_copy(
            update={"enabled": False}
        ),
    )
    with pytest.raises(HTTPException) as disabled:
        invoke(
            new_secret,
            "data_asset_search",
            lambda *_: pytest.fail("disabled agent executed"),
        )
    assert disabled.value.status_code == 401


@pytest.mark.parametrize(
    "role, manage, publish",
    [
        ("reader", False, False),
        ("steward", True, False),
        ("lead_data_steward", True, True),
    ],
)
def test_roles_reuse_exact_domain_rules(world, identity, role, manage, publish):
    # Roles share human policy semantics without acquiring global administration or personal ownership.
    token, secret, config = identity
    credentials.configure_agent(
        world.db,
        world.actor,
        token.id,
        AgentConfiguration(**config.model_dump(exclude={"expires_at"})).model_copy(
            update={"domain_role": role}
        ),
    )
    principal = credentials.authenticate_token(world.db, f"Bearer {secret}")
    assert (
        policy.can_manage_data_product(world.db, world.products[0], principal) == manage
    )
    assert not policy.can_manage_data_product(world.db, world.products[1], principal)
    assert (
        policy.has_domain_responsibility(
            world.db,
            principal,
            config.domain_id,
            ("lead_data_steward", "data_domain_owner"),
        )
        == publish
    )
    assert not policy.can_submit_data_use_contract(principal)


def test_public_glossary_and_use_case_scopes_preserve_human_ownership(world, identity):
    # An issuing administrator's private glossary never becomes visible to their agent.
    from app.business_terms.models.term import BusinessTerm
    from app.glossaries.model import Glossary
    from app.glossaries.service import get_readable_glossary
    from app.mcp.schemas import SearchBusinessTermsInput, SearchUseCasesInput
    from app.use_cases.model import UseCase

    token, secret, config = identity
    db = world.db
    key = uuid4().hex
    glossaries = [
        Glossary(
            name=f"agent-glossary-{key}-{state}",
            description="Scope tests",
            domain_id=config.domain_id,
            glossary_owner_id=world.actor.id,
            status=state,
        )
        for state in ("public", "private")
    ]
    db.add_all(glossaries)
    db.flush()
    terms = [
        BusinessTerm(
            name=f"Agent term {key} {index}",
            definition="Controlled definition",
            glossary_id=glossary.id,
            business_term_owner_id=world.actor.id,
        )
        for index, glossary in enumerate(glossaries)
    ]
    cases = [
        UseCase(
            name=f"Agent case {key} {index}",
            description="Controlled scope",
            type="defensive",
            domain_id=domain,
            use_case_owner_id=world.actor.id,
            business_objective="Test scopes",
            status="active",
        )
        for index, domain in enumerate((config.domain_id, world.products[1].domain_id))
    ]
    db.add_all([*terms, *cases])
    db.commit()
    credentials.configure_agent(
        db,
        world.actor,
        token.id,
        AgentConfiguration(**config.model_dump(exclude={"expires_at"})).model_copy(
            update={"permissions": ["business_term_search", "use_case_search"]}
        ),
    )
    try:
        assert (
            get_readable_glossary(db, glossaries[1].id, world.actor).id
            == glossaries[1].id
        )
        found = invoke(
            secret,
            "business_term_search",
            lambda session, principal: service.search_business_terms(
                SearchBusinessTermsInput(query=key), session, principal
            ),
        )
        assert found.pagination.total == 1 and found.items[0].id == terms[0].id
        cases_found = invoke(
            secret,
            "use_case_search",
            lambda session, principal: service.search_use_cases(
                SearchUseCasesInput(query=key), session, principal
            ),
        )
        assert (
            cases_found.pagination.total == 1 and cases_found.items[0].id == cases[0].id
        )
    finally:
        db.rollback()
        for row in [*terms, *cases]:
            db.delete(row)
        db.flush()
        for row in glossaries:
            db.delete(row)
        db.commit()


def test_http_bearer_calls_use_the_same_grants_scope_and_audit(world, identity):
    # Real MCP transport supplies the tool name and credential to the shared authorization boundary.
    import json

    from fastapi.testclient import TestClient

    from app.mcp.tools import mcp

    token, secret, _config = identity

    def body(response):
        # MCP responses use either JSON or an SSE envelope depending on transport negotiation.
        assert response.status_code == 200, response.text
        if response.headers.get("content-type", "").startswith("application/json"):
            return response.json()
        return json.loads(
            next(
                line[6:]
                for line in response.text.splitlines()
                if line.startswith("data: ")
            )
        )

    with TestClient(mcp.http_app(path="/"), base_url="http://localhost") as client:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {secret}",
        }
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
                    "clientInfo": {"name": "agent-authority-test", "version": "1"},
                },
            },
        )
        body(initialized)
        headers["Mcp-Session-Id"] = initialized.headers["Mcp-Session-Id"]
        client.post(
            "/",
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )
        found = body(
            client.post(
                "/",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "data_asset_search",
                        "arguments": {
                            "input": {"source_system_id": world.sources[0].id}
                        },
                    },
                },
            )
        )
        assert not found["result"].get("isError"), found
        assert found["result"]["structuredContent"]["pagination"]["total"] == 2
        denied = body(
            client.post(
                "/",
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "business_term_search",
                        "arguments": {"input": {"query": "customer"}},
                    },
                },
            )
        )
        # A registered tool hidden by the current grant uses the same lookup error as an unknown name.
        assert denied == {
            "jsonrpc": "2.0",
            "id": 3,
            "error": {"code": -32602, "message": "Tool not found or not available."},
        }
        # Discovery advertises exactly the granted tools to this agent credential.
        listed = body(
            client.post(
                "/",
                headers=headers,
                json={"jsonrpc": "2.0", "id": 4, "method": "tools/list"},
            )
        )
        assert sorted(tool["name"] for tool in listed["result"]["tools"]) == sorted(
            _config.permissions
        )
        # An inactive credential discovers nothing and receives only a generic message.
        headers["Authorization"] = "Bearer mkt_" + "A" * 43
        rejected = body(
            client.post(
                "/",
                headers=headers,
                json={"jsonrpc": "2.0", "id": 5, "method": "tools/list"},
            )
        )
        assert rejected["error"] == {
            "code": -32600,
            "message": "Authentication is required to use Marketplace discovery.",
        }
    world.db.rollback()
    receipts = list(
        world.db.scalars(
            select(AgentInvocation)
            .where(AgentInvocation.agent_id == token.agent_id)
            .order_by(AgentInvocation.id)
        )
    )
    assert [(row.tool_name, row.status_code) for row in receipts] == [
        ("data_asset_search", 200),
        ("business_term_search", 403),
    ]
