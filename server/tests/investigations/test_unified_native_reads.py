"""Production native registration, typed adapters, source grounding and scope contracts."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from agents import RunConfig, Runner
from agents.tool_context import ToolContext
from fastapi import HTTPException
from pydantic import ValidationError

from app.agent import execution, read_tools, service, tools
from app.agent.schemas import ChatSource
from app.investigations import orchestration
from app.investigations.contracts import InvestigationScope
from app.semantic_index.model import SemanticEntityType as Entity
from app.users.model import User
from tests.agent.test_agent import state
from tests.agent_workflow_fixtures import checks, history, term
from tests.data_management_maturity.test_maturity_assistant import NativeScriptedModel


@pytest.fixture
def native(monkeypatch):
    # Replace database/evidence boundaries, keeping the actual native callback and SDK model loop.
    ctx = state()
    ctx.investigation.explicit_scope = InvestigationScope(domain_ids=[1])
    db = MagicMock()
    db.get.return_value = User(id=7, role="admin", is_disabled=False)
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(read_tools, "SessionLocal", lambda: manager)
    asset = ChatSource(
        entity_type="data_asset",
        entity_id=10,
        name="Checked Asset",
        status="active",
        url="#assets/10",
    )
    monkeypatch.setattr(
        tools,
        "load_sources",
        lambda identities, _principal: [asset] if identities else [],
    )
    calls = []

    def capture(_kind, _conversation, _owner, name, selectors, **_kwargs):
        calls.append((name, selectors))
        return str(uuid4())

    monkeypatch.setattr(read_tools.composition, "capture_navigation", capture)
    monkeypatch.setattr(
        read_tools.navigation, "list_checks", lambda _db, actor, data: checks()
    )
    monkeypatch.setattr(
        read_tools.navigation, "check_history", lambda _db, actor, data: history()
    )
    monkeypatch.setattr(
        execution,
        "native_authority",
        AsyncMock(return_value={"user": 7, "role": "admin"}),
    )
    return ctx, calls


def test_production_native_sdk_check_history_chaining_and_citations(native):
    async def run():
        ctx, calls = native
        model = NativeScriptedModel(
            [
                ("data_quality_list_checks", {"input": {"data_asset_id": 10}}),
                (
                    "data_quality_get_check_history",
                    {"input": {"data_quality_check_id": 20}},
                ),
                ("answer", "Measured value 23 fails minimum 90 [data_asset:10]."),
            ]
        )
        selected = [
            t
            for t in tools.tool_registry()
            if t.name in {"data_quality_list_checks", "data_quality_get_check_history"}
        ]
        agent = orchestration.coordinator(
            context_type=tools.AgentContext,
            name="Unified native regression",
            instructions="Use checked facts and citations.",
            model=model,
            tools=selected,
            settings=ctx.settings,
        )
        result = await Runner.run(
            agent,
            "Inspect Asset 10",
            context=ctx,
            max_turns=8,
            run_config=RunConfig(tracing_disabled=True),
        )
        assert service.validate_answer(result.final_output, ctx)
        assert (
            list(ctx.sources) == ["data_asset:10"] and len(ctx.new_evidence_refs) == 2
        )
        assert (
            calls[0][1].data_asset_id == 10 and calls[1][1].data_quality_check_id == 20
        )
        assert ctx.investigation.explicit_scope.domain_ids == [1]
        assert ctx.execution.charged_calls == 2
        assert '"check_id":20' in json.dumps(model.inputs).replace(" ", "").replace(
            '\\"', '"'
        )

    asyncio.run(run())


def test_linked_identity_is_not_permission_and_error_contains_no_secret(
    native, monkeypatch
):
    ctx, _calls = native

    def forbidden(*_args):
        raise HTTPException(404, "PROTECTED_ENTITY_ID_10")

    monkeypatch.setattr(read_tools.navigation, "list_checks", forbidden)
    tool = next(
        t for t in tools.tool_registry() if t.name == "data_quality_list_checks"
    )
    args = '{"input":{"data_asset_id":10}}'
    call = ToolContext(
        context=ctx, tool_name=tool.name, tool_call_id="test", tool_arguments=args
    )

    async def run_denied():
        return await tool.on_invoke_tool(call, args)

    result = asyncio.run(run_denied())
    assert json.loads(result)["code"] == "not_found_or_forbidden"
    assert "PROTECTED" not in result and not ctx.sources and not ctx.new_evidence_refs


def test_native_windows_and_explicit_responsibility_scope_contracts():
    # Related resource accountability cannot silently inherit a different analytical domain filter.
    with pytest.raises(ValidationError):
        read_tools.ResponsibilityInput.model_validate(
            {
                "entities": [{"entity_type": "data_asset", "entity_id": 10}],
                "domain_ids": [1],
            }
        )
    for model, args in (
        (read_tools.ChecksInput, {"data_asset_id": 10}),
        (read_tools.HistoryInput, {"data_quality_check_id": 20}),
        (read_tools.CDEInput, {"query": "Customer"}),
    ):
        with pytest.raises(ValidationError):
            model.model_validate(dict(args, limit=6))
    listed = {t.name: t for t in tools.tool_registry()}
    assert len(listed) == len(tools.tool_registry())
    schema = listed["show_shared_metric_records"].params_json_schema["properties"][
        "page_size"
    ]
    assert schema["minimum"] == 1 and schema["maximum"] == 5
    assert {
        "data_management_get_maturity",
        "data_management_list_maturity_records",
        "data_management_analyze_maturity_record",
        "data_management_get_responsibilities",
    } <= tools.MATURITY_READ_TOOLS
    assert {
        "cde_search",
        "data_asset_get",
        "data_issue_search",
        "data_quality_list_checks",
        "data_quality_get_check_history",
    }.isdisjoint(tools.MATURITY_READ_TOOLS)


def test_term_mapping_adapter_registers_exact_term_and_asset_sources(
    native, monkeypatch
):
    ctx, _calls = native
    response = term().model_dump(mode="json")
    monkeypatch.setattr(
        read_tools.catalogue_evidence,
        "capture",
        lambda conversation, owner, selector: (response, "term-receipt"),
    )
    card = ChatSource(
        entity_type=Entity.BUSINESS_TERM,
        entity_id=60,
        name="Customer",
        status="published",
        url="#business-terms/60",
    )
    asset = ChatSource(
        entity_type="data_asset",
        entity_id=10,
        name="Table",
        status="active",
        url="#assets/10",
    )
    monkeypatch.setattr(tools, "load_sources", lambda identities, _: [card, asset])
    result = json.loads(asyncio.run(read_tools.term_details(ctx, 60)))
    assert set(ctx.sources) == {"business_term:60", "data_asset:10"}
    assert (
        result["metadata"]["term"]["mapping_basis"]
        == "explicit_business_term_asset_mapping"
    )
    assert ctx.new_evidence_refs == ["term-receipt"]


def test_complete_page_clears_old_cursor_but_unrelated_evidence_preserves_it():
    ctx = state()
    ctx.investigation.active_finding_set = "old"
    read_tools.remember(ctx, "observation")
    assert ctx.investigation.active_finding_set == "old"
    read_tools.remember(ctx, "last-page", None)
    assert ctx.investigation.active_finding_set is None
