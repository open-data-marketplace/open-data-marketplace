"""Global MCP discovery contracts and fusion remain separate from domain-bound detail policy."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.authorization.principal import AgentPrincipal
from app.external_agents.permissions import require_tool
from app.mcp import marketplace_search as search
from app.search.schemas import SearchResultItem
from app.search.service import _statement
from app.semantic_index.model import SemanticEntityType as Entity
from app.semantic_index.retrieval.errors import Code, RetrievalError
from app.semantic_index.retrieval.schemas import Explanation, RetrievalResult, Source
from app.users.model import User


def actor(granted=True):
    # Grants are explicit even though the discovery result is global.
    return AgentPrincipal(
        1,
        2,
        "Discovery",
        3,
        "reader",
        frozenset({"data_management_search"}) if granted else frozenset(),
    )


@pytest.mark.parametrize(
    "values",
    [
        {"query": " "},
        {"query": "x", "entity_types": []},
        {"query": "x", "entity_types": ["password"]},
        {"query": "x", "domain_ids": [0]},
        {"query": "x", "limit": 51},
        {"query": "x", "offset": 501},
        {"query": "x", "role": "admin"},
    ],
)
def test_search_contract_rejects_invalid_or_authority_inputs(values):
    # Search filters cannot supply caller authority or request an unbounded export.
    with pytest.raises(ValidationError):
        search.SearchMarketplaceInput.model_validate(values)


def test_global_grant_is_default_deny():
    # Adding discovery to the catalogue does not grant existing agents a new capability automatically.
    require_tool(actor(), "data_management_search", None)
    with pytest.raises(HTTPException):
        require_tool(actor(False), "data_management_search", None)


def test_global_sql_differs_from_existing_private_and_user_policies():
    # Independent agent credentials still need explicit global discovery, unlike signed-in human readers.
    caller = actor()
    normal = _statement("glossary", "customer", caller)
    broad = _statement("glossary", "customer", caller, global_discovery=True)

    def sql(query):
        return str(
            query.compile(
                dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
            )
        )

    assert "glossary.status = 'public'" in sql(normal)
    assert "glossary.status = 'public'" not in sql(broad)
    assert _statement("user", "customer", caller) is None
    users = sql(_statement("user", "customer", caller, global_discovery=True))
    assert (
        "password" not in users
        and "session_version" not in users
        and "token" not in users
    )


def test_hybrid_fusion_reuses_real_evidence_and_preserves_owner(monkeypatch):
    # The semantic stream can add a non-literal match and strengthen an existing keyword result.
    rows = [
        SearchResultItem(
            entity_type="data_product",
            id=1,
            title="Customer",
            owner_id=5,
            owner_name="Owner",
        ),
        SearchResultItem(entity_type="domain", id=9, title="Customer domain"),
    ]
    semantic = RetrievalResult(
        entity_type=Entity.DATA_PRODUCT,
        entity_id=1,
        name="Customer",
        description="Canonical",
        domain=None,
        status="published",
        url=None,
        score=0.5,
        score_breakdown=None,
        explanation=Explanation(
            matched_sources=(Source.CORE,),
            matched_embedding_types=(),
            exact_match_fields=(),
            matched_relationships=(),
            summary_reasons=("Semantic match",),
        ),
        matched_embedding_types=(),
        relationship_only=False,
    )
    service = Mock()
    service.search = AsyncMock(return_value=Mock(results=(semantic,), warnings=()))
    monkeypatch.setattr(search, "HybridRetrievalService", lambda *_: service)
    monkeypatch.setattr(search, "keyword_candidates", lambda *_: (rows, False))
    result = asyncio.run(
        search.search(
            search.SearchMarketplaceInput(query="Customer"), actor(), Mock(), Mock()
        )
    )
    assert result.results[0].matched_sources == ["keyword", "vector_core"]
    assert result.results[0].owner_name == "Owner"
    assert result.scope == "all_domains" and not result.degraded
    request, context = service.search.call_args.args
    assert context.authorized_domain_ids is None and not context.is_administrator
    assert request.search_mode.value == "hybrid"
    principal = search.DiscoveryRepository(
        actor(), search.retrieval_settings()
    ).read_principal(Mock(), context)
    assert isinstance(principal, AgentPrincipal) and principal.agent_id == 1


@pytest.mark.parametrize(
    "code, allowed",
    [
        (Code.VECTOR, True),
        (Code.CONFIGURATION, True),
        (Code.AUTHORIZATION, False),
        (Code.LOAD, False),
    ],
)
def test_degradation_never_hides_authorization_or_final_load_errors(
    monkeypatch, code, allowed
):
    # An unavailable vector service can degrade to MySQL; failing metadata authority remains fatal.
    service = Mock()
    service.search = AsyncMock(side_effect=RetrievalError(code))
    monkeypatch.setattr(search, "HybridRetrievalService", lambda *_: service)
    monkeypatch.setattr(search, "keyword_candidates", lambda *_: ([], False))

    def call():
        return asyncio.run(
            search.search(
                search.SearchMarketplaceInput(query="Customer"), actor(), Mock(), Mock()
            )
        )

    if allowed:
        assert call().degraded
    else:
        with pytest.raises(HTTPException):
            call()


def test_nonindexed_types_use_keywords_without_inventing_semantic_coverage(monkeypatch):
    # Domain, asset, user and glossary searches do not require the vector runtime to be online.
    monkeypatch.setattr(
        search,
        "keyword_candidates",
        lambda *_: (
            [SearchResultItem(entity_type="user", id=1, title="Customer owner")],
            True,
        ),
    )
    result = asyncio.run(
        search.search(
            search.SearchMarketplaceInput(query="Customer", entity_types=["user"]),
            User(id=2),
            None,
            None,
        )
    )
    assert not result.degraded and result.semantic_entity_types == []
    assert result.keyword_entity_types == ["user"] and result.candidate_limit_reached


def test_marketplace_search_returns_keyword_matches_without_semantic_services(
    monkeypatch,
):
    # External discovery keeps returning current catalogue matches when vectors are absent.
    monkeypatch.setattr(
        search,
        "keyword_candidates",
        lambda *_: (
            [SearchResultItem(entity_type="data_product", id=42, title="Customer 360")],
            False,
        ),
    )

    result = asyncio.run(
        search.search(
            search.SearchMarketplaceInput(
                query="customer", entity_types=["data_product"]
            ),
            actor(),
            None,
            None,
        )
    )

    assert [item.title for item in result.results] == ["Customer 360"]
    assert result.degraded
    assert result.warnings == ["semantic_search_unavailable_keyword_results_only"]
    assert result.keyword_entity_types == ["data_product"]


def test_mcp_http_bridge_uses_parent_runtime_and_shared_authenticated_boundary(
    monkeypatch,
):
    # Mounted MCP applications must use the parent's loaded runtime instead of silently running keyword-only.
    from types import SimpleNamespace

    from fastmcp.tools import FunctionTool
    from starlette.requests import Request

    from app.mcp import service, tools

    tool = asyncio.run(tools.mcp.get_tools())["data_management_search"]
    assert isinstance(tool, FunctionTool)
    assert tool.annotations is not None and tool.annotations.read_only_hint
    embedding, store = Mock(), Mock()
    parent = SimpleNamespace(embedding_service=embedding, semantic_vector_store=store)
    request = Request(
        {
            "type": "http",
            "headers": [],
            "app": SimpleNamespace(state=SimpleNamespace(marketplace_state=parent)),
        }
    )
    data = search.SearchMarketplaceInput(query="Customer")
    response = search.combine(data, [], (), list(search.ENTITY_TYPES), False, [])
    operation = AsyncMock(return_value=response)
    monkeypatch.setattr(search, "search", operation)
    caller = actor()
    monkeypatch.setattr(
        service,
        "authenticate_independent_read",
        lambda *_auth, **_context: service.ReadAuthentication(
            caller, service.snapshot(caller)
        ),
    )
    monkeypatch.setattr("app.mcp.audit.SessionLocal", MagicMock())
    result = asyncio.run(tool.fn(data, request))
    assert result == response
    operation.assert_awaited_once_with(data, caller, embedding, store)


@pytest.mark.parametrize(
    "name, field",
    [
        ("business_term_get", "business_term_id"),
        ("use_case_get", "use_case_id"),
        ("data_asset_get", "asset_id"),
        ("source_system_get", "source_system_id"),
    ],
)
def test_direct_metadata_tools_are_read_only_and_individually_granted(name, field):
    # Each capability has one positive stable ID input and its own explicit grant.
    from app.mcp.tools import mcp

    tool = asyncio.run(mcp.get_tools())[name]
    assert tool.annotations is not None and tool.annotations.read_only_hint is True
    schema = tool.parameters["properties"]["input"]
    expected = {field}
    if name == "business_term_get":
        expected |= {
            "include_mapped_assets",
            "mapped_assets_offset",
            "mapped_assets_limit",
        }
        assert schema["properties"]["include_mapped_assets"]["default"] is False
        assert schema["properties"]["mapped_assets_offset"]["default"] == 0
    if name == "data_asset_get":
        expected.add("product_relationships")
        projection = schema["properties"]["product_relationships"]
        assert projection["type"] == "object"
        assert projection["properties"]["limit"]["default"] == 25
        assert "anyOf" not in projection
    assert set(schema["properties"]) == expected
    assert schema["required"] == [field]
    assert schema["properties"][field]["exclusiveMinimum"] == 0
    from app.mcp import schemas

    # FastMCP simplifies its advertised schema; Pydantic still rejects extra authority inputs at execution.
    model = {
        "business_term_get": schemas.GetBusinessTermInput,
        "use_case_get": schemas.GetUseCaseInput,
        "data_asset_get": schemas.GetAssetProjectionInput,
        "source_system_get": schemas.GetSourceSystemInput,
    }[name]
    with pytest.raises(ValidationError):
        model.model_validate({field: 1, "role": "admin"})
    allowed = AgentPrincipal(1, 2, "Reader", 3, "reader", frozenset({name}))
    require_tool(allowed, name, None)
    with pytest.raises(HTTPException):
        require_tool(actor(False), name, None)


def test_cde_matches_have_detail_routes_and_all_catalogue_types_are_accepted():
    # Adding a catalogue projection must not break general MCP discovery or its advertised filter list.
    data = search.SearchMarketplaceInput(
        query="Policy", entity_types=list(search.ENTITY_TYPES)
    )
    result = search.combine(
        data,
        [
            SearchResultItem(
                entity_type="critical_data_element", id=42, title="Policy Number"
            )
        ],
        [],
        list(search.ENTITY_TYPES),
        False,
        [],
    )
    assert result.results[0].url.endswith("#critical-data-elements/42")
    assert result.results[0].matched_sources == ["keyword"]
    assert "critical_data_element" in result.keyword_entity_types
    assert "critical_data_element" not in result.semantic_entity_types


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        ("logical_data_model", "logical-data-models/42/entities"),
        ("logical_entity", "logical-data-models/7/entities/42"),
        ("logical_attribute", "logical-data-models/7/attributes/42"),
        ("business_rule", "business-rules/42"),
    ],
)
def test_extended_keyword_discovery_links_open_exact_concepts(kind, expected):
    # The shared keyword corpus must remain navigable when consumed through MCP discovery.
    item = SearchResultItem(
        entity_type=kind, id=42, title="Customer", logical_model_id=7
    )
    result = search.combine(
        search.SearchMarketplaceInput(query="Customer"), [item], [], [kind], False, []
    )
    assert result.results[0].url.endswith("#" + expected)
