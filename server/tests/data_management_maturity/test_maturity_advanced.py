"""Strict analytical contracts, transport authorization and bounded native adapters."""

import asyncio
from typing import TypedDict, cast
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from fastmcp.tools import FunctionTool
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from app.core.database.session import get_db
from app.data_management_maturity import advanced, assistant, router
from app.data_management_maturity.advanced_schemas import (
    ASSET_GAPS,
    PRODUCT_GAPS,
    BriefingRequest,
    BriefingResponse,
    ContractCategory,
    ContractDiagnosticsRequest,
    ContractDiagnosticsResponse,
    ContractFinding,
    EntityReference,
    GapRecord,
    OverlapRequest,
    OverlapResponse,
    ResponsibilitiesRequest,
    ResponsibilitiesResponse,
    ResponsibilityContext,
    ResultPagination,
    SourcesRequest,
    SourcesResponse,
)
from app.data_management_maturity.assistant_schemas import MaturityAssistantScope
from app.data_management_maturity.definitions import KPIDefinition
from app.data_management_maturity.schemas import (
    Attribution,
    EntitySummary,
    EvaluationMetadata,
    ResolvedFilters,
)
from app.external_agents.permissions import require_tool
from app.main import app
from app.mcp import runtime as tools
from app.mcp.naming import IMPLEMENTATION_NAMES
from app.users.model import User
from tests.data_management_maturity import test_maturity_assistant as assistant_fixtures
from tests.data_management_maturity.test_maturity_assistant import (
    NativeScriptedModel,
    evaluation,
    filters,
    output,
    overview,
    post,
)
from tests.data_management_maturity.test_maturity_assistant import (
    context as assistant_context,
)
from tests.mcp import test_mcp_contract_audit as mcp_fixtures
from tests.mcp.test_mcp_maturity import _agent, _request

OPERATIONS = {
    "data_management_list_overlapping_gaps": (
        "overlap",
        OverlapRequest(
            domain_ids=[1],
            entity_type="data_product",
            kpi_keys=list(PRODUCT_GAPS),
            page_size=5,
        ),
    ),
    "source_system_analyze_maturity": (
        "sources",
        SourcesRequest(domain_ids=[1], page_size=5),
    ),
    "data_product_analyze_contract_coverage": (
        "contract_diagnostics",
        ContractDiagnosticsRequest(domain_ids=[1], page_size=5),
    ),
    "data_management_get_responsibilities": (
        "responsibilities",
        ResponsibilitiesRequest(
            domain_ids=[1],
            entities=[EntityReference(entity_type="data_product", entity_id=42)],
        ),
    ),
    "data_domain_analyze_maturity": (
        "briefing",
        BriefingRequest(
            domain_id=1,
            example_limit=2,
            kpi_keys=list(PRODUCT_GAPS),
        ),
    ),
}


@pytest.fixture
def analytical_browser(monkeypatch):
    """Reuse the existing authenticated offline storage/provider boundary."""
    yield from assistant_fixtures.browser._get_wrapped_function()(monkeypatch)


@pytest.fixture
def analytical_mcp_client():
    """Retain the production MCP handshake, validation and JSON/SSE serialization."""
    yield from mcp_fixtures.mcp_client._get_wrapped_function()()


class _Envelope(TypedDict):
    applied_scope: ResolvedFilters
    evaluation: EvaluationMetadata
    definitions: list[KPIDefinition]
    limitations: list[str]


def analytical_result(name: str):
    """Receipts intentionally contain bounded findings rather than model-written links."""
    _, request = OPERATIONS[name]
    envelope: _Envelope = {
        "applied_scope": filters(),
        "evaluation": evaluation(),
        "definitions": [],
        "limitations": [],
    }
    entity = EntitySummary(
        entity_type="data_product",
        entity_id=42,
        name="Product",
        status="published",
        canonical_url="/data-products/42",
    )
    record = GapRecord(
        entity=entity,
        attribution=Attribution(kind="domain", domain_id=1),
        matched_kpi_keys=list(PRODUCT_GAPS),
        reason_codes=["no_effective_business_term_link"],
    )
    pagination = ResultPagination(
        page=1, page_size=5, returned=1, total=2, has_more=True, complete=False
    )
    if name == "data_management_list_overlapping_gaps":
        return OverlapResponse(
            **envelope,
            request=request,
            eligible_total=3,
            matching_total=2,
            percentage=66.7,
            percentage_status="available",
            indicators=[],
            records=[record],
            pagination=pagination,
        )
    if name == "source_system_analyze_maturity":
        return SourcesResponse(
            **envelope,
            request=request,
            totals=advanced._gap_counts(0, 0, 0, 0),
            source_total=0,
            rows=[],
            pagination=pagination.model_copy(
                update={"total": 0, "returned": 0, "has_more": False, "complete": True}
            ),
        )
    if name == "data_product_analyze_contract_coverage":
        return ContractDiagnosticsResponse(
            **envelope,
            request=request,
            eligible_total=3,
            uncovered_total=2,
            categories=[
                ContractCategory(
                    code="no_contract_associations",
                    definition="No associations.",
                    product_total=2,
                )
            ],
            records=[
                ContractFinding(
                    record=record,
                    categories=["no_contract_associations"],
                    evidence=[],
                    evidence_total=0,
                    evidence_truncated=False,
                )
            ],
            pagination=pagination,
        )
    if name == "data_management_get_responsibilities":
        return ResponsibilitiesResponse(
            **envelope,
            request=request,
            entity_total=1,
            assignment_total=0,
            records=[
                ResponsibilityContext(
                    entity=entity,
                    attribution=record.attribution,
                    ownership_status="missing",
                    assignments=[],
                    missing_roles=["data_product_owner"],
                    assignment_total=0,
                    assignments_truncated=False,
                )
            ],
        )
    return BriefingResponse(
        **envelope,
        request=request,
        domain_id=1,
        domain_name="Customer",
        overview=overview(),
        overlaps=[],
        sources=None,
        contract_diagnostics=None,
        responsibilities=None,
        representative_findings=[record],
        example_selection="Bounded examples.",
        suggested_discussion_questions=["Suggested discussion: review recorded gaps."],
        section_availability={"overview": "available", "sources": "unavailable"},
        section_errors={"sources": "Section unavailable; no fabricated zero."},
    )


@pytest.mark.parametrize("name", OPERATIONS)
@pytest.mark.parametrize(
    "role,disabled,status",
    [
        ("guest", False, 403),
        ("admin", True, 401),
        ("central_data_steward", True, 401),
    ],
)
def test_checked_services_authorize_before_any_database_work(
    name, role, disabled, status
):
    """HTTP and MCP wrappers cannot be used to bypass checked-service capability policy."""
    assert isinstance(name, str)
    db = MagicMock()
    with pytest.raises(HTTPException) as error:
        getattr(advanced, IMPLEMENTATION_NAMES.get(name, name))(
            db, User(id=3, role=role, is_disabled=disabled), OPERATIONS[name][1]
        )
    assert error.value.status_code == status
    db.execute.assert_not_called()
    db.scalar.assert_not_called()


@pytest.mark.parametrize(
    "keys,entity",
    [
        ([PRODUCT_GAPS[0], PRODUCT_GAPS[0]], "data_product"),
        ([PRODUCT_GAPS[0], ASSET_GAPS[0]], "data_product"),
        (["approved_cdes", ASSET_GAPS[0]], "data_asset"),
        (["unknown", ASSET_GAPS[0]], "data_asset"),
    ],
)
def test_overlap_rejects_duplicate_progress_mixed_and_unknown_indicators(keys, entity):
    """Only registered same-entity gap pairs are meaningful analytical overlaps."""
    with pytest.raises(ValidationError):
        OverlapRequest(entity_type=entity, kpi_keys=keys)


def test_requests_reject_extra_history_invalid_sources_and_unbounded_people_batches():
    """Analytical inputs cannot turn into historical, SQL or unrestricted people tools."""
    for data in [
        {"source_system_ids": [1], "source_unassigned": True},
        {"source_system_ids": []},
        {"source_system_ids": [0]},
        {"sql": "SELECT secrets"},
        {"as_of": "2025-01-01"},
        {"kpi_keys": ["approved_cdes"]},
        {"kpi_keys": ["data_assets_without_description"], "sort_by": "missing_owner"},
        {"kpi_keys": ["data_assets_without_description"], "sort_by": "both"},
    ]:
        with pytest.raises(ValidationError):
            SourcesRequest.model_validate(data)
    with pytest.raises(ValidationError):
        BriefingRequest.model_validate(
            {"domain_id": 1, "include_enterprise_shared": True}
        )
    with pytest.raises(ValidationError):
        ResponsibilitiesRequest(
            entities=[EntityReference(entity_type="data_asset", entity_id=1)] * 21
        )
    assert (
        assistant.unsupported_request(
            "Which products lack both Business Terms and contracted consumers?"
        )
        is None
    )
    assert (
        assistant.unsupported_request("Which Assets lack descriptions and ownership?")
        is None
    )
    assert assistant.unsupported_request("Show overall maturity score")


@pytest.mark.parametrize("name", OPERATIONS)
def test_all_mcp_tools_registered_read_only_and_require_explicit_individual_grants(
    name,
):
    """Existing tokens do not acquire a new tool merely from enterprise analytical access."""
    catalogue = asyncio.run(tools.mcp.get_tools())
    tool = catalogue[name]
    assert tool.annotations is not None
    assert tool.annotations.read_only_hint is True
    assert tool.annotations.destructive_hint is False
    with pytest.raises(HTTPException):
        require_tool(
            _agent(
                "data_management_maturity:read",
                "data_management_maturity:enterprise_read",
            ),
            name,
            None,
        )
    require_tool(
        _agent(
            name,
            "data_management_maturity:read",
            "data_management_maturity:enterprise_read",
        ),
        name,
        None,
    )


@pytest.mark.parametrize("name", OPERATIONS)
def test_mcp_adapters_use_the_same_checked_service_and_enterprise_boundary(
    monkeypatch, name
):
    """MCP returns the identical typed receipt and retains audit/tool attribution."""
    result = analytical_result(name)
    operation = MagicMock(return_value=result)
    monkeypatch.setattr(advanced, IMPLEMENTATION_NAMES.get(name, name), operation)
    boundary = MagicMock(
        side_effect=lambda _cookie, callback, *_auth, **_ctx: callback(
            MagicMock(),
            _agent(
                name,
                "data_management_maturity:read",
                "data_management_maturity:enterprise_read",
            ),
        )
    )
    monkeypatch.setattr(tools.service, "run_authenticated", boundary)
    tool = cast(FunctionTool, asyncio.run(tools.mcp.get_tools())[name])
    response = asyncio.run(tool.fn(OPERATIONS[name][1], _request()))
    assert response == result
    operation.assert_called_once()
    assert boundary.call_args.kwargs["tool_name"] == name
    restricted = _agent(name, "data_management_maturity:read")
    monkeypatch.setattr(
        tools.service,
        "run_authenticated",
        lambda _cookie, callback, *_auth, **_ctx: callback(MagicMock(), restricted),
    )
    operation.reset_mock()
    with pytest.raises(Exception, match="enterprise analytical grant"):
        asyncio.run(tool.fn(OPERATIONS[name][1], _request()))
    operation.assert_not_called()


@pytest.mark.parametrize("name", OPERATIONS)
def test_advanced_mcp_json_transport_returns_authorized_typed_envelopes(
    analytical_mcp_client,
    monkeypatch,
    name,
):
    """Real MCP transport delivers server-owned envelopes and sanitizes denied grants."""
    result = analytical_result(name)
    operation = MagicMock(return_value=result)
    monkeypatch.setattr(advanced, IMPLEMENTATION_NAMES.get(name, name), operation)
    principal = _agent(
        name,
        "data_management_maturity:read",
        "data_management_maturity:enterprise_read",
    )

    def authenticated(_cookie, callback, *_auth, **_context):
        """Retain explicit tool and enterprise authorization while replacing credential storage."""
        require_tool(principal, name, None)
        return callback(MagicMock(), principal)

    monkeypatch.setattr(tools.service, "run_authenticated", authenticated)
    response = mcp_fixtures.call(
        analytical_mcp_client, name, OPERATIONS[name][1].model_dump(mode="json")
    )
    assert not response.get("isError")
    assert response["structuredContent"]["request"] == result.request.model_dump(
        mode="json"
    )
    assert response["structuredContent"]["applied_scope"]["resolved_domain_ids"] == [1]
    operation.assert_called_once()
    principal = _agent(
        "data_management_maturity:read", "data_management_maturity:enterprise_read"
    )
    operation.reset_mock()
    denied = mcp_fixtures.call(
        analytical_mcp_client, name, OPERATIONS[name][1].model_dump(mode="json")
    )
    assert denied["isError"] is True
    assert "explicit read capability" in denied["content"][0]["text"]
    operation.assert_not_called()


@pytest.mark.parametrize("name", OPERATIONS)
def test_native_tools_route_representative_questions_to_typed_blocks(
    analytical_browser, monkeypatch, name
):
    """The actual native SDK dispatches all five operations without HTTP/MCP loopback."""
    client, db, *_ = analytical_browser
    kind, request = OPERATIONS[name]
    result = analytical_result(name)
    operation = MagicMock(return_value=result)
    monkeypatch.setattr(advanced, IMPLEMENTATION_NAMES.get(name, name), operation)
    payload = request.model_dump(
        exclude={
            "domain_ids",
            "domain_scope",
            "include_enterprise_shared",
            "include_unassigned",
        }
    )
    if name == "data_domain_analyze_maturity":
        payload = request.model_dump()
    messages = {
        "data_management_list_overlapping_gaps": "Which products lack both Business Terms and contracted consumers?",
        "source_system_analyze_maturity": "Which Source Systems account for most missing descriptions?",
        "data_product_analyze_contract_coverage": "Why do so many Products lack current contracted coverage?",
        "data_management_get_responsibilities": "Who should be involved for Product 42?",
        "data_domain_analyze_maturity": "Prepare my review with Customer.",
    }
    if name == "data_product_analyze_contract_coverage":
        payload["evidence_limit"] = 2
    monkeypatch.setitem(
        app.state._state,
        "agent_model",
        NativeScriptedModel(
            [
                (name, {"input": payload}),
                ("answer", output(["evidence-1"])),
            ]
        ),
    )
    response = post(client, message=messages[name])
    assert response.status_code == 200, response.text
    block = response.json()["blocks"][0]
    assert block["kind"] == kind and block["data"][
        "request"
    ] == result.request.model_dump(mode="json")
    assert block["data"]["applied_scope"]["resolved_domain_ids"] == [1]
    operation.assert_called_once()
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("name", OPERATIONS)
def test_http_typed_endpoints_no_store_and_no_business_mutation(monkeypatch, name):
    """Read-only POST routes expose the same envelope and reject unsupported parameters."""
    kind, request = OPERATIONS[name]
    suffix = "contract-diagnostics" if kind == "contract_diagnostics" else kind
    db = MagicMock()
    operation = MagicMock(return_value=analytical_result(name))
    monkeypatch.setattr(advanced, IMPLEMENTATION_NAMES.get(name, name), operation)
    app.dependency_overrides[router.get_maturity_reader] = lambda: User(
        id=1, role="admin"
    )
    app.dependency_overrides[get_db] = lambda: db
    try:
        with TestClient(app) as client:
            response = client.post(
                f"/data-management-maturity/analysis/{suffix}",
                json=request.model_dump(),
            )
            assert response.status_code == 200, response.text
            assert response.headers["cache-control"] == "no-store"
            assert response.json()["request"] == request.model_dump()
            rejected = client.post(
                f"/data-management-maturity/analysis/{suffix}?as_of=2020",
                json=request.model_dump(),
            )
            assert (
                rejected.status_code == 422
                and rejected.headers["cache-control"] == "no-store"
            )
    finally:
        app.dependency_overrides.clear()
    db.add.assert_not_called()
    db.commit.assert_not_called()


def test_safe_database_errors_and_optional_sections_never_expose_internal_details():
    """All transports receive deliberate availability errors, not SQL or credentials."""
    db = MagicMock()
    db.info = {"data_management_maturity_repeatable_read": True}
    db.execute.side_effect = OperationalError(
        "private secret SQL", {}, Exception("credential")
    )
    with pytest.raises(HTTPException) as error:
        advanced.find_overlapping_maturity_gaps(
            db,
            User(id=1, role="admin"),
            OPERATIONS["data_management_list_overlapping_gaps"][1],
        )
    assert error.value.status_code == 503
    assert "secret" not in error.value.detail and "credential" not in error.value.detail
    errors = {}
    result = advanced._optional_section(
        "sources",
        errors,
        lambda: (_ for _ in ()).throw(HTTPException(503, "private SQL")),
    )
    assert result is None and "sources" in errors and "SQL" not in errors["sources"]


def test_native_responsibility_lookup_requires_grounded_findings(
    analytical_browser, monkeypatch
):
    """History and model guesses cannot bootstrap a people lookup for an invented record."""
    client, *_ = analytical_browser
    operation = MagicMock()
    monkeypatch.setattr(advanced, "get_maturity_responsibility_context", operation)
    monkeypatch.setitem(
        app.state._state,
        "agent_model",
        NativeScriptedModel(
            [
                (
                    "data_management_get_responsibilities",
                    {
                        "input": {
                            "entities": [
                                {"entity_type": "data_product", "entity_id": 42},
                            ]
                        }
                    },
                ),
                ("answer", output(["evidence-1"])),
            ]
        ),
    )
    response = post(client, message="Who should be involved?")
    assert response.status_code != 200
    operation.assert_not_called()


def test_native_briefing_can_narrow_special_buckets_but_never_guess_a_domain():
    """Selecting a Domain review excludes enterprise buckets without weakening scope authority."""
    state = assistant_context()
    state.scope = MaturityAssistantScope(
        include_enterprise_shared=True, include_unassigned=True
    )
    state.request.message = "Prepare my review with Finance"
    requested = MaturityAssistantScope(
        domain_ids=[2], include_enterprise_shared=False, include_unassigned=False
    )
    state.explicit_override(requested, state.domains, domain_briefing=True)
    state.request.message = "Prepare a review"
    with pytest.raises(ValueError, match="requested Data Domain"):
        state.explicit_override(requested, state.domains, domain_briefing=True)
    state.scope = MaturityAssistantScope(
        domain_ids=[2], include_enterprise_shared=True, include_unassigned=True
    )
    state.explicit_override(requested, state.domains, domain_briefing=True)
    with pytest.raises(ValueError):
        state.explicit_override(requested, state.domains)
