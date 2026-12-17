"""Global discovery uses real MCP HTTP, PostgreSQL and deterministic semantic providers."""

import asyncio
import json
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text

from app.authorization.principal import AgentPrincipal
from app.business_rules.model import BusinessRule
from app.business_terms.models.term import BusinessTerm
from app.business_values.model import BusinessValue
from app.core.database.session import engine
from app.core.dependencies import SESSION_COOKIE
from app.core.security import create_session_token
from app.domains.model import Domain
from app.external_agents import service as credentials
from app.external_agents.model import AgentInvocation, ExternalAgent
from app.external_agents.schemas import AgentConfiguration, ExternalAgentTokenCreate
from app.glossaries.model import Glossary
from app.logical_data_models.model import (
    LogicalAttribute,
    LogicalDataModel,
    LogicalEntity,
)
from app.mcp import marketplace_search as search
from app.mcp.tools import mcp
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.retrieval.fakes import synthetic_service
from app.semantic_index.retrieval.schemas import DomainSummary, LoadedEntity
from app.source_systems.schemas import SourceSystemUpdate
from app.source_systems.service import update_source_system
from app.use_cases.model import UseCase

# Bind the asset catalogue locally so unrelated suites cannot replace its caller fixture.
from tests.mcp.test_asset_search_mysql import world as world
from tests.publication_fixture import publish_fixture

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires isolated PostgreSQL database",
)


@pytest.fixture
def discovery_world(world):
    # One configured domain and a different domain contain every supported searchable family.
    db = world.db
    world.actor.role = "admin"
    key = world.product_name.split()[-1]
    original = world.products[1].domain_id
    other_domain = Domain(
        name=f"Foreign {key}",
        description="Global discovery",
        functional_owner_id=world.other.id,
    )
    db.add(other_domain)
    db.flush()
    world.products[1].domain_id = other_domain.id
    glossary = Glossary(
        name=f"Private {key}",
        description="Discoverable metadata",
        domain_id=other_domain.id,
        glossary_owner_id=world.other.id,
        status="private",
    )
    case = UseCase(
        name=f"Case {key}",
        description="Global discovery",
        domain_id=other_domain.id,
        use_case_owner_id=world.other.id,
        business_objective="Discover",
        type="defensive",
        status="active",
    )
    db.add_all([glossary, case])
    db.flush()
    # The globally granted parent read includes its saved benefits under the same visibility policy.
    db.add(
        BusinessValue(
            use_case_id=case.id,
            name="Reduced operational risk",
            value_type="QUALITATIVE",
            category="RISK_REDUCTION",
            frequency="ONE_OFF",
            impact="HIGH",
            description="Saved business context.",
            source="MANUAL",
        )
    )
    db.add(
        BusinessValue(
            use_case_id=case.id,
            name="Lower licensing costs",
            value_type="QUANTITATIVE",
            category="COST_REDUCTION",
            estimated_value=Decimal("9999999999999999.99"),
            unit="EUR",
            frequency="RECURRING",
            recurrence_period="YEARLY",
            impact="HIGH",
            source="MANUAL",
        )
    )
    term = BusinessTerm(
        name=f"Term {key}",
        definition="Definition",
        glossary_id=glossary.id,
        business_term_owner_id=world.other.id,
    )
    db.add(term)
    # Published semantic objects exercise the additional governed discovery families too.
    model = LogicalDataModel(
        name=f"Logical model {key}",
        code=f"model-{key}",
        data_domain_id=other_domain.id,
        status="published",
    )
    entity = LogicalEntity(
        name=f"Logical entity {key}",
        code=f"entity-{key}",
        logical_data_model=model,
        status="published",
    )
    attribute = LogicalAttribute(
        name=f"Logical attribute {key}",
        code=f"attribute-{key}",
        logical_entity=entity,
        status="published",
    )
    rule = BusinessRule(
        rule_key=f"rule-{key}",
        version=1,
        name=f"Business rule {key}",
        code=f"rule-{key}",
        rule_type="VALIDATION",
        status="published",
        severity="medium",
        data_domain_id=other_domain.id,
        created_by_id=world.actor.id,
    )
    db.add_all([model, entity, attribute, rule])
    db.commit()
    token, secret = credentials.create_token(
        db,
        world.actor,
        ExternalAgentTokenCreate(
            name="Global discovery",
            description="Read summaries",
            domain_id=original,
            permissions=[
                "data_management_search",
                "business_term_get",
                "use_case_get",
                "data_asset_get",
                "source_system_get",
                "data_product_get",
                "data_product_search",
            ],
        ),
    )
    try:
        yield world, key, token, secret, other_domain.id
    finally:
        db.rollback()
        if world.products[1].current_published_version is not None:
            # Immutable foreign-domain publications are removed by the owned catalogue's teardown.
            assert (db.get_bind().engine.url.database or "").endswith("_test")
            assert str(db.scalar(text("SELECT current_schema()"))).startswith(
                "marketplace_fixture_"
            )
        else:
            world.products[1].domain_id = original
            db.execute(
                delete(AgentInvocation).where(
                    (AgentInvocation.agent_id == token.agent_id)
                    | (AgentInvocation.username == world.other.username)
                )
            )
            db.delete(token)
            db.flush()
            db.execute(delete(ExternalAgent).where(ExternalAgent.id == token.agent_id))
            db.delete(term)
            db.delete(case)
            db.flush()
            db.delete(glossary)
            db.flush()
            for semantic in (attribute, entity, model, rule):
                db.delete(semantic)
                db.flush()
            db.delete(other_domain)
            db.commit()


def body(response):
    # Decode either JSON or Streamable HTTP event frames without relying on an external MCP client.
    assert response.status_code == 200, response.text
    return (
        response.json()
        if response.headers.get("content-type", "").startswith("application/json")
        else json.loads(
            next(
                line[6:]
                for line in response.text.splitlines()
                if line.startswith("data: ")
            )
        )
    )


def test_http_agents_and_users_discover_all_seven_types_without_expanding_details(
    discovery_world,
):
    # The real HTTP boundary enforces explicit grants but exempts only this capability from domain scope.
    world, key, token, secret, foreign = discovery_world
    with TestClient(mcp.http_app(path="/"), base_url="http://localhost") as client:
        headers = {
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {secret}",
        }
        response = client.post(
            "/",
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "global-test", "version": "1"},
                },
            },
        )
        body(response)
        headers["Mcp-Session-Id"] = response.headers["Mcp-Session-Id"]
        client.post(
            "/",
            headers=headers,
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        )

        def call(name, input, *, envelope=False):
            # Tool inputs cannot supply a different caller, role or access policy.
            result = body(
                client.post(
                    "/",
                    headers=headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": 2,
                        "method": "tools/call",
                        "params": {"name": name, "arguments": {"input": input}},
                    },
                )
            )
            return result if envelope else result["result"]

        found = call("data_management_search", {"query": key, "limit": 50})
        assert not found.get("isError"), found
        result = found["structuredContent"]
        assert {item["entity_type"] for item in result["results"]} == set(
            set(search.ENTITY_TYPES) - {"critical_data_element"}
        )
        assert any(item["domain_id"] == foreign for item in result["results"])
        assert any(
            item["id"] == world.assets[1].id
            for item in result["results"]
            if item["entity_type"] == "data_asset"
        )
        assert "not-for-model-context" not in json.dumps(result)
        assert all(
            "password" not in item and "email" not in item for item in result["results"]
        )
        term_id = world.db.scalar(
            select(BusinessTerm.id).where(BusinessTerm.name == f"Term {key}")
        )
        case_id = world.db.scalar(
            select(UseCase.id).where(UseCase.name == f"Case {key}")
        )
        direct = [
            ("business_term_get", {"business_term_id": term_id}, "definition"),
            ("use_case_get", {"use_case_id": case_id}, "business_objective"),
            ("data_asset_get", {"asset_id": world.assets[1].id}, "ownership"),
            (
                "source_system_get",
                {"source_system_id": world.sources[1].id},
                "asset_count",
            ),
        ]
        for name, arguments, field in direct:
            detail = call(name, arguments)
            assert not detail.get("isError"), detail
            assert field in detail["structuredContent"]
            if name == "use_case_get":
                assert "expected_value" not in detail["structuredContent"]
                assert (
                    detail["structuredContent"]["business_values"][0]["name"]
                    == "Reduced operational risk"
                )
                assert (
                    detail["structuredContent"]["business_values"][1]["estimated_value"]
                    == "9999999999999999.99"
                )
                assert detail["structuredContent"]["business_values_truncated"] is False
            assert "not-for-model-context" not in json.dumps(detail)
            assert call(name, {next(iter(arguments)): 2147483640}).get("isError")
        first = call(
            "data_management_search",
            {"query": key, "entity_types": ["data_product"], "limit": 1},
        )["structuredContent"]
        second = call(
            "data_management_search",
            {"query": key, "entity_types": ["data_product"], "limit": 1, "offset": 1},
        )["structuredContent"]
        assert (
            first["has_more"]
            and first["results"][0]["id"] != second["results"][0]["id"]
        )
        assert call("data_product_get", {"data_product_id": world.products[1].id}).get(
            "isError"
        )
        assert (
            call("data_product_search", {"query": key})["structuredContent"][
                "pagination"
            ]["total"]
            == 1
        )
        # The same global read is available to an ordinary signed-in frontend user.
        headers.pop("Authorization")
        client.cookies.set(
            SESSION_COOKIE,
            create_session_token(
                world.other.id, session_version=world.other.session_version
            ),
        )
        users = call("data_management_search", {"query": key, "limit": 50})
        assert not users.get("isError") and len(
            users["structuredContent"]["results"]
        ) == len(result["results"])
        for name, arguments, _field in direct:
            assert not call(name, arguments).get("isError")
        headers["Authorization"] = f"Bearer {secret}"
        credentials.configure_agent(
            world.db,
            world.actor,
            token.id,
            AgentConfiguration(
                name=token.name,
                description=token.description,
                domain_id=token.domain_id,
                permissions=[],
            ),
        )
        assert (
            call("data_management_search", {"query": key}, envelope=True)["error"][
                "code"
            ]
            == -32602
        )
        assert (
            call("use_case_get", {"use_case_id": case_id}, envelope=True)["error"][
                "code"
            ]
            == -32602
        )
    world.db.rollback()
    receipts = list(
        world.db.scalars(
            select(AgentInvocation).where(
                AgentInvocation.tool_name == "data_management_search",
                AgentInvocation.agent_id == token.agent_id,
            )
        )
    )
    assert [item.status_code for item in receipts] == [200, 200, 200, 403]


def test_real_hybrid_uses_foreign_domain_mysql_records_and_drops_fabricated_vector_hits(
    committed_catalogue,
    discovery_world,
):
    # Vector payloads contribute evidence; current cross-domain MySQL records supply every returned identity and definition.
    world, key, token, secret, foreign = discovery_world
    world.assets[1].metadata_json = {
        **world.assets[1].metadata_json,
        "primary_key": None,
        "foreign_keys": [],
        "indexes": [],
        "constraints": [],
    }
    # Foreign-domain discovery uses a genuinely governed publication in that same Data Domain.
    update_source_system(
        world.sources[1].id,
        SourceSystemUpdate(data_domain_id=foreign),
        world.db,
        world.actor,
    )
    publish_fixture(world.db, world.products[1], actor=world.actor)
    world.db.commit()
    principal = credentials.authenticate_token(world.db, f"Bearer {secret}")
    assert isinstance(principal, AgentPrincipal)

    async def scenario():
        # The synthetic providers exercise the production vector/fusion pipeline without model downloads.
        seeded = await synthetic_service(
            [
                LoadedEntity(
                    entity_type=Entity.DATA_PRODUCT,
                    entity_id=identifier,
                    name="Semantic-only finding",
                    description="Meaning",
                    domain=DomainSummary(id=foreign, name="Foreign"),
                    status="published",
                    url=None,
                )
                for identifier in (world.products[1].id, 2147483640)
            ]
        )
        response = await search.search(
            search.SearchMarketplaceInput(
                query="Semantic-only finding", entity_types=["data_product"]
            ),
            principal,
            seeded.vector.embedding,
            seeded.vector.store,
        )
        assert [item.id for item in response.results] == [world.products[1].id]
        assert response.results[0].title == world.product_name
        assert response.results[0].domain_id == foreign
        assert any(
            source.startswith("vector_")
            for source in response.results[0].matched_sources
        )
        assert not response.degraded

    asyncio.run(scenario())
