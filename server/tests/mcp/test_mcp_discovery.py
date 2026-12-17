import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastmcp.tools import FunctionTool
from sqlalchemy.dialects import postgresql

from app.business_terms.models.term import BusinessTerm
from app.core.database import model_registry  # noqa: F401
from app.mcp import service
from app.mcp.config import McpSettings, settings
from app.mcp.schemas import (
    GetDataProductInput,
    GetRelatedEntitiesInput,
    SearchDataProductsInput,
)
from app.mcp.tools import mcp
from app.search import service as search_service
from app.search.schemas import SearchResultItem
from app.users.model import User


def test_mcp_tools_resolve_http_request_without_exposing_it_as_input() -> None:
    import asyncio

    from app.main import app
    from app.mcp.tools import mcp

    tools = asyncio.run(mcp.get_tools())

    assert len(tools) == 70
    for tool in tools.values():
        assert "request" not in tool.parameters.get("properties", {})
    assert any(getattr(route, "path", None) == settings.path for route in app.routes)


def test_mcp_catalogue_has_one_documented_module_per_tool() -> None:
    # Every public tool has one discoverable implementation and a matching handbook entry.
    from app.mcp import tools as catalogue

    registered = asyncio.run(mcp.get_tools())
    folder = Path(catalogue.__file__).parent
    modules = {path.stem for path in folder.glob("*.py") if path.stem != "__init__"}
    assert len(modules) == 70
    from app.mcp.naming import IMPLEMENTATION_NAMES, TOOL_NAMES

    assert modules == set(TOOL_NAMES) | {
        "data_issue_create",
        "data_issue_find_similar",
        "data_issue_add_comment",
        "data_quality_get_asset",
        "data_product_publish",
        "data_product_validate_publication",
        "data_product_create_publication_draft",
        "data_product_get_release",
        "data_product_list_releases",
    }
    assert set(registered) == set(TOOL_NAMES.values()) | {
        "data_issue_create",
        "data_issue_find_similar",
        "data_issue_add_comment",
        "data_quality_get_asset",
        "data_product_publish",
        "data_product_validate_publication",
        "data_product_create_publication_draft",
        "data_product_get_release",
        "data_product_list_releases",
    }
    readme = (folder / "README.md").read_text()
    for name, tool in registered.items():
        assert isinstance(tool, FunctionTool)
        assert (
            tool.fn.__module__
            == f"app.mcp.tools.{IMPLEMENTATION_NAMES.get(name, name)}"
        )
        assert f"### `{name}`" in readme
        assert getattr(catalogue, IMPLEMENTATION_NAMES.get(name, name)) is tool


def test_mcp_settings_reject_default_search_limit_above_maximum() -> None:
    with pytest.raises(ValueError, match="MCP_DEFAULT_SEARCH_LIMIT"):
        McpSettings(default_search_limit=11, max_search_limit=10)


def test_mcp_search_schema_uses_configured_default_limit() -> None:
    assert SearchDataProductsInput.model_fields["limit"].default == (
        settings.default_search_limit
    )
    assert GetRelatedEntitiesInput.model_fields["max_entities"].default <= (
        settings.max_traversed_entities
    )
    assert GetDataProductInput.model_fields["relationship_limit"].default <= (
        settings.max_returned_relationships
    )


def test_authenticated_discovery_rejects_missing_session_before_opening_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session_factory = MagicMock()
    monkeypatch.setattr(service, "SessionLocal", session_factory)

    with pytest.raises(HTTPException) as error:
        service.run_authenticated(None, lambda _db, _actor: "unreachable")

    assert error.value.status_code == 401
    session_factory.assert_not_called()


def test_related_entity_traversal_rejects_unknown_relationship_filter() -> None:
    db = MagicMock()
    db.scalars.return_value = []

    with pytest.raises(HTTPException) as error:
        service.get_related_entities(
            "data_product",
            1,
            None,
            ["unknown_relationship"],
            "both",
            1,
            10,
            10,
            db,
            User(id=1, role="guest"),
        )

    assert error.value.status_code == 422


def test_business_term_summary_includes_its_domain_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    term = BusinessTerm(
        id=8,
        glossary_id=3,
        business_term_owner_id=5,
        name="Customer",
        definition="A buyer",
        status="published",
        published_revision_id=None,
        working_revision_id=None,
    )
    glossary = SimpleNamespace(id=3, name="Sales", domain_id=2)
    domain = SimpleNamespace(id=2, name="Commercial")
    owner = SimpleNamespace(id=5, firstname="Ada", lastname="Lovelace", username="ada")
    db = MagicMock()
    db.get.side_effect = [domain, owner]
    db.scalars.return_value = []
    monkeypatch.setattr(
        service.business_term_service, "readable_term", lambda *_args: term
    )
    monkeypatch.setattr(
        service.glossary_service, "get_readable_glossary", lambda *_args: glossary
    )

    result = service._term_summary(
        SearchResultItem(entity_type="business_term", id=8, title="Customer"),
        db,
        User(id=5, role="guest"),
    )

    assert result.domain_id == 2
    assert result.domain_name == "Commercial"
    assert result.matching_fields is None


def test_business_term_search_filters_glossary_and_explicit_synonym_properties() -> (
    None
):
    statement = search_service._statement(
        "business_term",
        "client",
        User(id=1, role="guest"),
        glossary_ids=[7],
        include_synonyms=True,
    )
    assert statement is not None
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )

    assert "business_term.glossary_id IN (7)" in sql
    assert "business_term_revision_property" in sql
    assert "synonyms" in sql
    assert "abbreviations" in sql


def test_use_case_search_filters_linked_data_products() -> None:
    statement = search_service._statement(
        "use_case",
        "retention",
        User(id=1, role="guest"),
        linked_data_product_ids=[4],
    )
    assert statement is not None
    sql = str(
        statement.compile(
            dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
        )
    )

    assert "data_product_use_case.data_product_id IN (4)" in sql
    # Benefit matching is correlated to the parent rather than multiplying Use Case rows.
    assert "EXISTS (SELECT business_value.id" in sql
    assert "business_value.use_case_id = use_case.id" in sql
    assert "business_value.name" in sql and "business_value.description" in sql


def test_mcp_registers_all_discovery_tools_with_input_contracts() -> None:
    tools = asyncio.run(mcp.get_tools())

    assert set(tools) == {
        "data_domain_list_responsibilities",
        "data_asset_update_description",
        "data_asset_update_ownership",
        "data_asset_update_lineage",
        "data_quality_create_check",
        "data_asset_delete_lineage",
        "data_product_get_release",
        "data_product_list_releases",
        "data_product_publish",
        "data_product_validate_publication",
        "data_product_create_publication_draft",
        "data_issue_create",
        "data_issue_find_similar",
        "data_issue_add_comment",
        "data_quality_get_asset",
        "data_quality_list_checks",
        "data_quality_get_check_history",
        "data_issue_search",
        "data_issue_get",
        "use_case_create",
        "data_management_analyze_maturity_record",
        "data_management_list_governance_gaps",
        "data_product_list_access_requests",
        "business_term_get",
        "business_term_create_draft",
        "data_issue_list",
        "data_issue_get_workspace",
        "data_issue_list_evidence",
        "data_issue_report",
        "data_issue_add_evidence",
        "data_issue_update_progress",
        "business_term_get_workspace",
        "business_term_update",
        "business_term_publish",
        "glossary_create",
        "glossary_update",
        "data_management_get_governance_context",
        "data_management_list_overlapping_gaps",
        "source_system_analyze_maturity",
        "data_product_analyze_contract_coverage",
        "data_management_get_responsibilities",
        "data_domain_analyze_maturity",
        "cde_list_product_quality_gaps",
        "data_product_list_quality_gaps",
        "data_product_list_low_quality",
        "source_system_list_quality_gaps",
        "use_case_list_quality_risks",
        "source_system_list_disabled_asset_owners",
        "data_domain_list_disabled_stewards",
        "data_product_list_limited_reuse",
        "use_case_list_value_gaps",
        "data_management_get_maturity",
        "use_case_get",
        "data_asset_get",
        "source_system_get",
        "data_management_get_metric",
        "data_management_list_maturity_indicators",
        "data_management_list_maturity_records",
        "data_management_search",
        "data_product_search",
        "data_product_get",
        "use_case_search",
        "business_term_search",
        "cde_search",
        "data_management_list_related_entities",
        "glossary_get_context",
        "data_asset_get_lineage",
        "data_asset_search",
        "source_system_search",
        "data_product_execute_access_request",
    }
    product_search_schema = tools["data_product_search"].parameters
    assert list(product_search_schema["properties"]) == ["input"]
    assert "query" in product_search_schema["properties"]["input"]["properties"]


def test_use_case_tools_advertise_saved_business_values_without_new_inputs() -> None:
    # Existing tools expose the structured benefit contract while retaining their read-only grants.
    tools = asyncio.run(mcp.get_tools())
    for name in ("use_case_get", "use_case_search"):
        tool = tools[name]
        assert tool.annotations is not None and tool.annotations.read_only_hint is True
        assert "business_values" in str(tool.output_schema)
        assert "business_values_truncated" in str(tool.output_schema)
        assert "estimated_value" in str(tool.output_schema)
        assert "expected_value" not in str(tool.output_schema)
    direct_input = tools["use_case_get"].parameters["properties"]["input"]
    assert set(direct_input["properties"]) == {"use_case_id"}
