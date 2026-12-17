"""Exercise MCP contracts through registration, JSON transport and bounded discovery."""

import asyncio
import json
from collections.abc import Generator
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import get_type_hints
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient
from fastmcp.tools import FunctionTool
from httpx2 import Response
from jsonschema import Draft202012Validator
from pydantic import BaseModel, ValidationError

from app.business_values.schemas import BusinessValueResponse
from app.mcp import runtime as tools
from app.mcp import service
from app.mcp.marketplace_search import SearchMarketplaceInput
from app.mcp.schemas import RelationshipNode, TraversalDirection, UseCaseDetail
from app.users.model import User
from tests.agent.test_lineage_tools import graph

REGISTERED_TOOLS = asyncio.run(tools.mcp.get_tools())
VALID_INPUTS = {
    "data_quality_create_check": {
        "asset_id": 1,
        "external_check_id": "account-required",
        "name": "Account identifier is required",
        "confirmed": True,
    },
    "data_asset_update_lineage": {
        "source": {"asset_id": 1},
        "target": {"qualified_name": "Finance.reporting.accounts"},
        "confirmed": True,
    },
    "data_asset_delete_lineage": {"edge_id": 1, "confirmed": True},
    "data_issue_list": {},
    "data_issue_get_workspace": {"data_issue_id": 1},
    "data_issue_list_evidence": {"data_issue_id": 1},
    "data_issue_report": {
        "title": "Concern",
        "description": "Reviewed concern",
        "request_key": "dd6060ae-51ba-49e1-934c-13071ad33557",
        "confirmed": True,
    },
    "data_issue_add_evidence": {
        "data_issue_id": 1,
        "expected_version": 1,
        "evidence_type": "LINK",
        "explanation": "Source",
        "external_url": "https://example.test/evidence",
        "confirmed": True,
    },
    "data_issue_update_progress": {
        "data_issue_id": 1,
        "confirmed": True,
        "update": {"action": "start_triage", "expected_version": 1},
    },
    "business_term_get_workspace": {"business_term_id": 1},
    "business_term_update": {
        "business_term_id": 1,
        "expected_row_version": 1,
        "name": "Account",
        "definition": "Reviewed",
        "confirmed": True,
    },
    "business_term_publish": {
        "business_term_id": 1,
        "expected_row_version": 1,
        "revision_id": 1,
        "confirmed": True,
    },
    "glossary_create": {
        "name": "Finance",
        "description": "Vocabulary",
        "glossary_owner_id": 1,
        "confirmed": True,
    },
    "glossary_update": {
        "glossary_id": 1,
        "name": "Finance",
        "description": "Reviewed",
        "confirmed": True,
    },
    "business_term_create_draft": {
        "glossary_id": 1,
        "name": "Account",
        "definition": "An account",
        "business_term_owner_id": 1,
        "confirmed": True,
    },
    "data_domain_list_responsibilities": {},
    "data_asset_update_description": {
        "asset_id": 1,
        "description": "Reviewed",
        "confirmed": True,
    },
    "data_asset_update_ownership": {
        "asset_id": 1,
        "data_owner_id": None,
        "confirmed": True,
    },
    "data_product_create_publication_draft": {
        "declaration": "{}",
        "confirmed": True,
    },
    "data_product_publish": {"declaration": "{}", "confirmed": True},
    "data_product_validate_publication": {"declaration": "{}"},
    "data_product_get_release": {"data_product_id": 1, "version": "1.0.0"},
    "data_product_list_releases": {"data_product_id": 1},
    "data_quality_get_asset": {"asset_id": 1},
    "data_issue_add_comment": {
        "data_issue_id": 1,
        "body": "Explicitly reviewed update",
        "confirmed": True,
        "request_key": "11111111-1111-4111-8111-111111111111",
    },
    "data_issue_create": {
        "title": "Missing identifiers",
        "description": "Checked missing values",
        "data_domain_id": 1,
        "subjects": [{"subject_type": "asset", "subject_id": 1, "role": "PRIMARY"}],
        "confirmed": True,
        "request_key": "11111111-1111-4111-8111-111111111111",
    },
    "data_quality_list_checks": {"data_asset_id": 1},
    "data_quality_get_check_history": {"data_quality_check_id": 1},
    "data_issue_search": {},
    "data_issue_find_similar": {"description": "Missing customer identifiers"},
    "data_issue_get": {"data_issue_id": 1},
    "data_management_get_metric": {"metric_id": "data_product.registered_reuse_pct"},
    "use_case_create": {
        "name": "Customer retention",
        "description": "Identify customers at risk of leaving.",
        "business_objective": "Improve retention.",
        "type": "offensive",
        "domain_id": 2,
        "use_case_owner_id": 7,
    },
    "data_management_list_governance_gaps": {},
    "business_term_get": {"business_term_id": 1},
    "use_case_get": {"use_case_id": 1},
    "data_asset_get": {"asset_id": 1},
    "source_system_get": {"source_system_id": 1},
    "data_management_search": {"query": "Customer"},
    "data_product_search": {"query": "Customer"},
    "data_product_get": {"data_product_id": 1},
    "use_case_search": {"query": "Customer"},
    "business_term_search": {"query": "Customer"},
    "cde_search": {"query": "Customer"},
    "data_management_list_related_entities": {
        "entity_type": "data_product",
        "entity_id": 1,
    },
    "glossary_get_context": {"query": "Customer"},
    "data_management_list_maturity_indicators": {},
    "data_management_get_maturity": {},
    "data_management_list_maturity_records": {
        "kpi_key": "data_products_without_consuming_use_cases",
    },
    "data_management_analyze_maturity_record": {
        "kpi_key": "data_products_without_consuming_use_cases",
        "entity_id": 1,
    },
    "data_management_get_governance_context": {
        "entity_type": "data_product",
        "entity_id": 1,
    },
    "data_management_list_overlapping_gaps": {
        "entity_type": "data_product",
        "kpi_keys": [
            "data_products_without_consuming_use_cases",
            "data_products_without_business_terms",
        ],
    },
    "source_system_analyze_maturity": {},
    "data_product_analyze_contract_coverage": {},
    "data_management_get_responsibilities": {
        "entities": [{"entity_type": "data_product", "entity_id": 1}],
    },
    "data_domain_analyze_maturity": {"domain_id": 1},
    "cde_list_product_quality_gaps": {},
    "data_product_list_quality_gaps": {},
    "data_product_list_low_quality": {},
    "source_system_list_quality_gaps": {},
    "use_case_list_quality_risks": {},
    "source_system_list_disabled_asset_owners": {},
    "data_domain_list_disabled_stewards": {},
    "data_product_list_limited_reuse": {},
    "use_case_list_value_gaps": {},
    "data_asset_get_lineage": {"asset_id": 1},
    "data_asset_search": {"asset_name": "Customer"},
    "source_system_search": {"source_system_name": "Customer"},
    "data_product_execute_access_request": {
        "request_key": "11111111-1111-4111-8111-111111111111",
        "action": "submit",
        "confirmed": True,
    },
    "data_product_list_access_requests": {},
}


def response_body(response: Response) -> dict:
    # MCP may deliver protocol messages as JSON or an event-stream frame.
    assert response.status_code == 200, response.text
    if response.headers.get("content-type", "").startswith("application/json"):
        return response.json()
    return json.loads(
        next(
            line[6:] for line in response.text.splitlines() if line.startswith("data: ")
        )
    )


@pytest.fixture
def mcp_client() -> Generator[TestClient, None, None]:
    # Exercise the real MCP handshake and transport without starting the database-backed API lifespan.
    with TestClient(
        tools.mcp.http_app(path="/"), base_url="http://localhost"
    ) as client:
        client.headers["Accept"] = "application/json, text/event-stream"
        response = client.post(
            "/",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "contract-audit", "version": "1"},
                },
            },
        )
        assert "result" in response_body(response)
        client.headers["Mcp-Session-Id"] = response.headers["Mcp-Session-Id"]
        client.post("/", json={"jsonrpc": "2.0", "method": "notifications/initialized"})
        yield client


def call_envelope(client: TestClient, name: str, value: dict) -> dict:
    # Keep the protocol envelope when a lookup fails before tool execution begins.
    return response_body(
        client.post(
            "/",
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": name, "arguments": {"input": value}},
            },
        )
    )


def call(client: TestClient, name: str, value: dict) -> dict:
    # Successful lookup leaves input/business failures in the existing execution result contract.
    return call_envelope(client, name, value)["result"]


@pytest.mark.parametrize("name", REGISTERED_TOOLS)
def test_all_tools_advertise_their_enforced_extra_field_policy(name: str) -> None:
    # Models reject caller-invented authority fields; the advertised schemas must reject them too.
    tool = REGISTERED_TOOLS[name]
    assert isinstance(tool, FunctionTool)
    input_model = get_type_hints(tool.fn)["input"]
    assert issubclass(input_model, BaseModel)
    assert tool.parameters["additionalProperties"] is False
    assert tool.parameters["properties"]["input"]["additionalProperties"] is False
    assert set(tool.parameters["properties"]) == {"input"}
    assert tool.parameters["required"] == ["input"]
    Draft202012Validator.check_schema(tool.parameters)
    assert tool.output_schema is not None
    Draft202012Validator.check_schema(tool.output_schema)


@pytest.mark.parametrize("name", REGISTERED_TOOLS)
def test_every_mcp_tool_rejects_anonymous_calls_before_opening_database(
    mcp_client: TestClient, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    # Every tool, including the confirmed write workflow, must enter the common authentication boundary.
    factory = MagicMock()
    monkeypatch.setattr(service, "SessionLocal", factory)
    result = call(mcp_client, name, VALID_INPUTS[name])
    assert result["isError"] is True
    assert "Authentication is required" in result["content"][0]["text"]
    factory.assert_not_called()


@pytest.mark.parametrize("domain_id", [0, -1, 2**31, True])
def test_global_search_rejects_domain_filters_outside_semantic_contract(
    domain_id: int,
) -> None:
    # A selector must not succeed in keyword-only mode but fail when the semantic runtime becomes ready.
    with pytest.raises(ValidationError):
        SearchMarketplaceInput(query="Customer", domain_ids=[domain_id])
    property_schema = REGISTERED_TOOLS["data_management_search"].parameters[
        "properties"
    ]["input"]["properties"]["domain_ids"]
    assert property_schema["anyOf"][0]["items"]["maximum"] == 2**31 - 1


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("use_case_create", {"name": "credential-marker", "actor_id": 7}),
        ("data_asset_get_lineage", {"asset_id": "credential-marker"}),
        ("data_asset_get", {"asset_id": 1, "password": "credential-marker"}),
        ("data_asset_search", {"asset_name": [], "token": "credential-marker"}),
        (
            "data_product_execute_access_request",
            {"request_key": "credential-marker", "action": "submit"},
        ),
    ],
)
def test_mcp_validation_never_echoes_rejected_values(
    mcp_client: TestClient, monkeypatch: pytest.MonkeyPatch, name: str, value: dict
) -> None:
    # Invalid tool inputs fail before authentication, SQL or business operations and never echo secrets.
    execute = AsyncMock()
    monkeypatch.setattr(tools, "_execute", execute)
    result = call(mcp_client, name, value)
    assert result["isError"] is True
    assert "credential-marker" not in json.dumps(result)
    assert "invalid" in result["content"][0]["text"]
    execute.assert_not_called()


def test_low_quality_descriptions_explain_selection_on_both_surfaces() -> None:
    # Both agent-visible definitions must explain the same thresholds and exceptions.
    from app.data_management_maturity.assistant_tools import tool_registry

    mcp_tool = REGISTERED_TOOLS["data_product_list_low_quality"]
    native_tool = next(tool for tool in tool_registry() if tool.name == mcp_tool.name)
    for description in (mcp_tool.description, native_tool.description):
        assert description is not None
        for concept in (
            "strictly below",
            "critical Red",
            "null score",
            "High-scoring Amber",
            "unknown",
            "minimum_coverage",
        ):
            assert concept in description


def test_nested_contract_information_keeps_its_extra_field_restriction() -> None:
    # Confirmation cannot smuggle replacement authority or unsupported fields into saved contract information.
    schema = REGISTERED_TOOLS["data_product_execute_access_request"].parameters
    information = schema["properties"]["input"]["properties"]["information"]["anyOf"][0]
    assert information["additionalProperties"] is False


def test_create_use_case_transport_preserves_saved_fields(
    mcp_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Creation advertises a non-idempotent write and returns the persisted identity and link.
    from app.mcp.schemas import CreateUseCaseResponse

    tool = REGISTERED_TOOLS["use_case_create"]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is False
    assert tool.annotations.destructive_hint is False
    assert tool.annotations.idempotent_hint is False
    saved = CreateUseCaseResponse(
        **VALID_INPUTS["use_case_create"],
        id=11,
        status="proposed",
        created_at=datetime(2026, 10, 26, 12),
        updated_at=datetime(2026, 10, 26, 12),
        url="#use-cases/11",
    )
    monkeypatch.setattr(tools, "_execute", AsyncMock(return_value=saved))
    result = call(mcp_client, "use_case_create", VALID_INPUTS["use_case_create"])
    assert not result.get("isError")
    assert result["structuredContent"] == saved.model_dump(mode="json")
    assert tool.output_schema is not None
    Draft202012Validator(tool.output_schema).validate(result["structuredContent"])


def test_mcp_lineage_payload_matches_its_output_schema(
    mcp_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Alias names such as the schema context must survive both structured and text serialization.
    monkeypatch.setattr(tools, "_execute", AsyncMock(return_value=graph()))
    result = call(mcp_client, "data_asset_get_lineage", {"asset_id": 2})
    assert not result.get("isError")
    structured = result["structuredContent"]
    schema = REGISTERED_TOOLS["data_asset_get_lineage"].output_schema
    assert schema is not None
    Draft202012Validator(schema).validate(structured)
    assert "schema" in structured["nodes"][0]
    assert "schema_context" not in structured["nodes"][0]
    assert json.loads(result["content"][0]["text"]) == structured


def test_mcp_business_values_preserve_exact_decimal_output(
    mcp_client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # MCP must not round saved large financial estimates during either response serialization.
    timestamp = "2026-10-23T12:00:00"
    value = BusinessValueResponse.model_validate(
        {
            "id": 1,
            "use_case_id": 7,
            "name": "Licensing savings",
            "value_type": "QUANTITATIVE",
            "category": "COST_REDUCTION",
            "estimated_value": Decimal("9999999999999999.99"),
            "unit": "EUR",
            "frequency": "ONE_OFF",
            "impact": "HIGH",
            "source": "MANUAL",
            "row_version": 1,
            "created_at": timestamp,
            "updated_at": timestamp,
        }
    )
    detail = UseCaseDetail.model_validate(
        {
            "id": 7,
            "name": "Licensing",
            "business_objective": "Lower costs",
            "status": "active",
            "type": "defensive",
            "owner": {"user_id": 1, "display_name": "Owner"},
            "url": "#use-cases/7",
            "business_values": [value],
            "created_at": timestamp,
            "updated_at": timestamp,
        }
    )
    monkeypatch.setattr(tools, "_execute", AsyncMock(return_value=detail))
    result = call(mcp_client, "use_case_get", {"use_case_id": 7})
    assert not result.get("isError")
    structured = result["structuredContent"]
    schema = REGISTERED_TOOLS["use_case_get"].output_schema
    assert schema is not None
    Draft202012Validator(schema).validate(structured)
    assert structured["business_values"][0]["estimated_value"] == "9999999999999999.99"
    assert json.loads(result["content"][0]["text"]) == structured


@pytest.mark.parametrize("total", [1, 2])
def test_glossary_ambiguity_uses_all_authorized_matches(
    monkeypatch: pytest.MonkeyPatch, total: int
) -> None:
    # A one-item response must still flag ambiguous wording when another readable term matches.
    db = MagicMock()
    term = SimpleNamespace(
        id=1, glossary_id=2, name="Customer", definition="A customer"
    )
    glossary = SimpleNamespace(id=2, domain_id=3, name="Customers", description="Terms")
    db.get.return_value = None
    monkeypatch.setattr(
        service.search_service,
        "search_marketplace",
        lambda *_a, **_k: SimpleNamespace(results=[term], total=total),
    )
    monkeypatch.setattr(
        service, "_term_summary", lambda *_a: SimpleNamespace(synonyms=[])
    )
    monkeypatch.setattr(
        service.business_term_service, "readable_term", lambda *_a: term
    )
    monkeypatch.setattr(
        service.glossary_service, "get_readable_glossary", lambda *_a: glossary
    )
    result = service.get_glossary_context(
        "Customer", None, None, False, False, 1, db, User(id=1, role="guest")
    )
    assert result.ambiguous is (total > 1)
    assert bool(result.warnings) is (total > 1)


def node(kind: str, identifier: int) -> RelationshipNode:
    # Stable graph identities keep source and target references testable without persistence.
    return RelationshipNode.model_validate(
        {
            "id": f"{kind}:{identifier}",
            "entity_id": identifier,
            "entity_type": kind,
            "name": f"Entity {identifier}",
            "url": f"#entities/{identifier}",
        }
    )


@pytest.mark.parametrize("total", [1, 2])
def test_relationship_graph_discloses_caps_inside_source_pages(
    monkeypatch: pytest.MonkeyPatch, total: int
) -> None:
    # A paged relationship source can omit edges even when the overall graph remains below its budget.
    db = MagicMock()
    db.scalar.return_value = None
    monkeypatch.setattr(
        service,
        "_entity_metadata",
        lambda kind, identifier, *_a: node(kind, identifier),
    )
    monkeypatch.setattr(
        service.asset_relationship_service,
        "list_asset_relationships",
        lambda *_a, **_k: SimpleNamespace(
            total=total,
            items=[
                SimpleNamespace(
                    id=1,
                    source_asset_id=1,
                    target_asset_id=2,
                    relationship_type=SimpleNamespace(
                        code="data_flow", name="Data Flow"
                    ),
                )
            ],
        ),
    )
    result = service.get_related_entities(
        "data_asset", 1, None, None, "outgoing", 1, 10, 10, db, User(id=1)
    )
    assert len(result.edges) == 1 and len(result.nodes) == 1
    assert result.truncated is (total > 1)
    assert bool(result.warnings) is (total > 1)


@pytest.mark.parametrize("direction", ["incoming", "outgoing"])
def test_term_relationship_direction_is_applied_before_source_limit(
    monkeypatch: pytest.MonkeyPatch, direction: TraversalDirection
) -> None:
    # Opposite-direction relationships must not consume the selected direction's bounded source window.
    db = MagicMock()
    db.scalars.return_value = []
    listing = MagicMock(return_value=[])
    monkeypatch.setattr(
        service.term_relationship_service, "list_relationships", listing
    )
    monkeypatch.setattr(
        service.business_term_service,
        "readable_term",
        lambda *_a: SimpleNamespace(glossary_id=2),
    )
    monkeypatch.setattr(
        service,
        "_entity_metadata",
        lambda kind, identifier, *_a: node(kind, identifier),
    )
    service.get_related_entities(
        "business_term", 1, None, None, direction, 1, 10, 10, db, User(id=1)
    )
    assert listing.call_args.args[2] == direction


def test_hidden_term_links_cannot_make_a_capped_source_look_complete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Visibility filtering may empty the returned page while further source rows remain unchecked.
    db = MagicMock()
    db.scalar.return_value = 201
    monkeypatch.setattr(
        service,
        "_entity_metadata",
        lambda kind, identifier, *_a: node(kind, identifier),
    )
    monkeypatch.setattr(
        service.data_product_service, "list_use_cases", lambda *_a, **_k: []
    )
    monkeypatch.setattr(
        service.data_product_service,
        "list_linked_assets",
        lambda *_a, **_k: SimpleNamespace(items=[], total=0),
    )
    monkeypatch.setattr(
        service.data_product_service, "list_business_term_links", lambda *_a, **_k: []
    )
    result = service.get_related_entities(
        "data_product", 1, None, None, "outgoing", 1, 10, 10, db, User(id=1)
    )
    assert not result.nodes and not result.edges
    assert result.truncated and result.warnings
    statement = db.scalar.call_args.args[0]
    assert statement._offset_clause.value == service.settings.max_traversed_entities
    assert statement._limit_clause.value == 1


def test_cde_search_transport_matches_advertised_schema(mcp_client, monkeypatch):
    # The registered read tool returns the same bounded envelope described to external clients.
    from app.mcp.schemas import PaginationMetadata, SearchCriticalDataElementsResponse

    payload = SearchCriticalDataElementsResponse(
        query="Customer",
        items=[],
        pagination=PaginationMetadata(
            offset=0, limit=10, returned=0, total=0, has_more=False
        ),
        filters_applied={},
    )
    monkeypatch.setattr(tools, "_execute", AsyncMock(return_value=payload))
    result = call(mcp_client, "cde_search", {"query": "Customer"})
    assert not result.get("isError")
    schema = REGISTERED_TOOLS["cde_search"].output_schema
    assert schema is not None
    Draft202012Validator(schema).validate(result["structuredContent"])
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]
