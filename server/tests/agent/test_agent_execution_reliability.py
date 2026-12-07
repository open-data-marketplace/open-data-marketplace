"""Reliable SDK callback boundaries, live grants, budgets and cancellation."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from agents import FunctionTool
from agents.tool_context import ToolContext
from fastapi import HTTPException

from app.agent import execution, tools
from app.agent.settings import AgentSettings
from app.investigations import orchestration
from app.investigations.contracts import InvestigationContext
from app.semantic_index.retrieval.schemas import RetrievalContext
from app.users.model import User
from tests.agent_fakes import ScriptedModel


def context(question="investigate"):
    """One request owns its execution ledger; nothing is stored between conversation turns."""
    return ToolContext(
        tool_name="test",
        tool_call_id="call",
        tool_arguments="{}",
        context=SimpleNamespace(
            execution=execution.RunExecution(),
            used_characters=0,
            investigation=InvestigationContext(),
            question=question,
        ),
    )


def tool(callback, name="read_asset"):
    """Use the installed SDK FunctionTool callback interface, without a substitute executor."""
    return FunctionTool(
        name=name,
        description="Read synthetic authorized facts",
        params_json_schema={
            "type": "object",
            "properties": {
                "asset_id": {"type": "integer"},
                "limit": {"type": "integer", "default": 20},
                "domain_ids": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["asset_id"],
        },
        on_invoke_tool=callback,
    )


async def authority(_state, _name):
    """Synthetic authority isolates these tests from user/role persistence."""
    return {"user": 7, "role": "reader", "session_version": 0}


def test_equivalent_defaults_and_sets_suppress_without_caching_payload():
    async def run():
        callback = AsyncMock(
            return_value='{"items":[{"id":10}],"private":"not cached"}'
        )
        wrapped = execution.wrap_tool(
            tool(callback), AgentSettings(), read_only=True, authorize=authority
        )
        ctx = context()
        await wrapped.on_invoke_tool(ctx, '{"asset_id":10,"domain_ids":[2,1,2]}')
        result = await wrapped.on_invoke_tool(
            ctx, '{"domain_ids":[1,2],"limit":20,"asset_id":10}'
        )
        assert json.loads(result)["code"] == "duplicate_call"
        assert callback.await_count == 1 and ctx.context.execution.duplicates == 1
        assert "not cached" not in repr(ctx.context.execution)
        with pytest.raises(execution.ToolBudgetExceeded):
            await wrapped.on_invoke_tool(ctx, '{"domain_ids":[1,2],"asset_id":10}')

    asyncio.run(run())


def test_pydantic_schema_refs_and_defaults_normalize_conservatively():
    schema = {
        "type": "object",
        "properties": {"input": {"$ref": "#/$defs/Input"}},
        "$defs": {
            "Input": {
                "type": "object",
                "properties": {
                    "limit": {"default": 20, "type": "integer"},
                    "query": {"type": "string"},
                },
            }
        },
    }
    assert execution.normalize(
        {"input": {"query": "Customer"}}, schema
    ) == execution.normalize({"input": {"query": "Customer", "limit": 20}}, schema)
    assert execution.normalize(
        {"input": {"query": "Customer"}}, schema
    ) != execution.normalize({"input": {"query": "customer"}}, schema)


@pytest.mark.parametrize(
    "question,read_only,window",
    [
        ("refresh the facts", True, 5),
        ("latest quality", True, 5),
        ("investigate", False, 5),
        ("investigate", True, 0),
    ],
)
def test_freshness_and_mutations_bypass_duplicate_suppression(
    question, read_only, window
):
    async def run():
        callback = AsyncMock(return_value='{"items":[]}')
        wrapped = execution.wrap_tool(
            tool(callback),
            AgentSettings(read_duplicate_window_seconds=window),
            read_only=read_only,
            authorize=authority,
        )
        ctx = context(question)
        for _ in range(2):
            await wrapped.on_invoke_tool(ctx, '{"asset_id":10}')
        assert callback.await_count == 2

    asyncio.run(run())


def test_authorization_scope_and_new_run_never_share_deduplication():
    async def run():
        callback = AsyncMock(return_value='{"items":[]}')
        authorize = AsyncMock(
            side_effect=[
                {"user": 7, "roles": ["reader"]},
                {"user": 7, "roles": ["steward"]},
                {"user": 7, "roles": ["steward"]},
                {"user": 8, "roles": ["steward"]},
            ]
        )
        wrapped = execution.wrap_tool(
            tool(callback), AgentSettings(), read_only=True, authorize=authorize
        )
        ctx = context()
        await wrapped.on_invoke_tool(ctx, '{"asset_id":10}')
        await wrapped.on_invoke_tool(ctx, '{"asset_id":10}')
        ctx.context.investigation.explicit_scope = SimpleNamespace(
            model_dump=lambda **_: {"domain_ids": [2]}
        )
        await wrapped.on_invoke_tool(ctx, '{"asset_id":10}')
        await wrapped.on_invoke_tool(context(), '{"asset_id":10}')
        assert callback.await_count == 4

    asyncio.run(run())


@pytest.mark.parametrize(
    "status,code",
    [
        (422, "invalid_input"),
        (403, "not_found_or_forbidden"),
        (404, "not_found_or_forbidden"),
        (409, "ambiguous_identity"),
        (504, "timeout"),
    ],
)
def test_safe_failures_are_not_retried_or_echoed(status, code):
    async def run():
        callback = AsyncMock(side_effect=HTTPException(status, "SECRET_ID_991"))
        wrapped = execution.wrap_tool(
            tool(callback), AgentSettings(), read_only=True, authorize=authority
        )
        ctx = context()
        result = await wrapped.on_invoke_tool(ctx, '{"asset_id":10}')
        assert json.loads(result)["code"] == code and "SECRET_ID" not in result
        assert callback.await_count == 1 and ctx.context.execution.retries == 0

    asyncio.run(run())


def test_transient_read_retries_once_but_never_after_progress_or_for_mutations():
    async def run(progress=False, read_only=True):
        ctx = context()
        count = 0

        async def callback(_ctx, _args):
            nonlocal count
            count += 1
            if count == 1:
                if progress:
                    ctx.context.used_characters += 10
                raise HTTPException(503, "SECRET")
            return '{"items":[]}'

        wrapped = execution.wrap_tool(
            tool(callback),
            AgentSettings(tool_retry_delay_seconds=0),
            read_only=read_only,
            authorize=authority,
        )
        result = await wrapped.on_invoke_tool(ctx, '{"asset_id":10}')
        assert count == (2 if not progress and read_only else 1)
        assert ctx.context.execution.charged_calls == count
        assert "SECRET" not in result

    asyncio.run(run())
    asyncio.run(run(progress=True))
    asyncio.run(run(read_only=False))


def test_denied_live_authorization_prevents_a_duplicate_response():
    async def run():
        callback = AsyncMock(return_value='{"items":[]}')
        authorize = AsyncMock(side_effect=[{"user": 7}, HTTPException(403, "hidden")])
        wrapped = execution.wrap_tool(
            tool(callback), AgentSettings(), read_only=True, authorize=authorize
        )
        ctx = context()
        await wrapped.on_invoke_tool(ctx, '{"asset_id":10}')
        result = await wrapped.on_invoke_tool(ctx, '{"asset_id":10}')
        assert (
            json.loads(result)["code"] == "not_found_or_forbidden"
            and ctx.context.execution.duplicates == 0
        )
        assert callback.await_count == 1

    asyncio.run(run())


def test_coordinator_does_not_retry_product_publication(monkeypatch):
    # A provider disconnect can follow a committed publication, so never retry it as a read.
    monkeypatch.setattr(execution, "native_authority", authority)
    callback = AsyncMock(side_effect=HTTPException(503, "Transient fixture failure"))
    (wrapped,) = orchestration.coordinator(
        context_type=SimpleNamespace,
        name="Fixture",
        instructions="Use the supplied declaration",
        model=ScriptedModel([]),
        tools=[tool(callback, name="data_product_publish")],
        settings=AgentSettings(tool_retry_delay_seconds=0),
    ).tools
    assert isinstance(wrapped, FunctionTool)

    async def invoke() -> None:
        await wrapped.on_invoke_tool(context(), '{"asset_id":10}')

    asyncio.run(invoke())
    assert callback.await_count == 1


def test_atomic_call_budget_and_serial_execution_for_sdk_batches():
    async def run():
        current = maximum = 0

        async def callback(_ctx, _args):
            nonlocal current, maximum
            current += 1
            maximum = max(maximum, current)
            await asyncio.sleep(0)
            current -= 1
            return "{}"

        wrapped = execution.wrap_tool(
            tool(callback),
            AgentSettings(max_tool_calls=3),
            read_only=True,
            authorize=authority,
        )
        ctx = context()
        results = await asyncio.gather(
            *(
                wrapped.on_invoke_tool(ctx, json.dumps({"asset_id": i}))
                for i in range(1, 8)
            ),
            return_exceptions=True,
        )
        assert (
            sum(isinstance(result, execution.ToolBudgetExceeded) for result in results)
            == 4
        )
        assert maximum == 1 and ctx.context.execution.backend_attempts == 3

    asyncio.run(run())


def test_partial_and_oversize_are_distinct_from_empty_success():
    async def run():
        ctx = context()
        callback = AsyncMock(return_value='{"items":[],"has_more":true}')
        wrapped = execution.wrap_tool(
            tool(callback),
            AgentSettings(max_tool_result_bytes=1000),
            read_only=True,
            authorize=authority,
        )
        result = await wrapped.on_invoke_tool(ctx, '{"asset_id":10}')
        assert (
            json.loads(result)["has_more"]
            and ctx.context.execution.measurements[-1].outcome == "partial_result"
        )
        callback.return_value = '{"large":"' + "x" * 1100 + '"}'
        result = await wrapped.on_invoke_tool(ctx, '{"asset_id":11}')
        assert json.loads(result)["code"] == "result_limit"

    asyncio.run(run())


def test_cancellation_drains_workers_before_releasing_execution_lock():
    import time

    from app.semantic_index.indexing.resources import offload

    async def run():
        finished = []

        def work():
            time.sleep(0.02)
            finished.append(True)
            return "{}"

        async def callback(_ctx, _args):
            return await offload(work)

        wrapped = execution.wrap_tool(
            tool(callback), AgentSettings(), read_only=True, authorize=authority
        )
        ctx = context()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(
                wrapped.on_invoke_tool(ctx, '{"asset_id":10}'), 0.005
            )
        assert finished == [True] and not ctx.context.execution.lock.locked()
        assert ctx.context.execution.retries == 0

    asyncio.run(run())


def test_query_counter_propagates_to_worker_and_does_not_cross_context():
    from app.semantic_index.indexing.resources import offload

    async def run():
        async def callback(_ctx, _args):
            await offload(
                lambda: execution._count_query(None, None, None, None, None, None)
            )
            return "{}"

        wrapped = execution.wrap_tool(
            tool(callback), AgentSettings(), read_only=True, authorize=authority
        )
        a, b = context(), context()
        await asyncio.gather(
            wrapped.on_invoke_tool(a, '{"asset_id":10}'),
            wrapped.on_invoke_tool(b, '{"asset_id":10}'),
        )
        assert (
            a.context.execution.measurements[0].sql_statements
            == b.context.execution.measurements[0].sql_statements
            == 1
        )

    asyncio.run(run())


@pytest.mark.parametrize("role", ["guest", "admin", "central_data_steward"])
def test_tool_visibility_follows_actual_maturity_policy_and_keeps_navigation(
    monkeypatch, role
):
    db = MagicMock()
    db.get.return_value = User(id=7, role=role, is_disabled=False)
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(tools, "SessionLocal", lambda: manager)
    available = {
        tool.name for tool in tools.available_tools(RetrievalContext(principal_id=7))
    }
    assert {
        "data_management_search",
        "data_product_get",
        "business_term_get",
        "data_asset_search",
        "get_data_issue",
    } <= available
    assert (
        tools.MATURITY_READ_TOOLS.isdisjoint(available)
        if role == "guest"
        else tools.MATURITY_READ_TOOLS <= available
    )
    ranked = execution.prioritize(
        tools.available_tools(RetrievalContext(principal_id=7)),
        "critical quality issue",
    )
    assert {tool.name for tool in ranked} == available


def test_live_native_authority_checks_role_revocation_and_user_disablement(monkeypatch):
    # A cached visible-tool list cannot preserve grants revoked during model reasoning.
    from app.agent import service

    actor = User(id=7, role="guest", is_disabled=False, session_version=0)
    db = MagicMock()
    db.get.return_value = actor
    db.execute.return_value = [(1, "steward")]
    manager = MagicMock()
    manager.__enter__.return_value = db
    monkeypatch.setattr(service, "SessionLocal", lambda: manager)
    state = SimpleNamespace(
        principal=RetrievalContext(principal_id=7, session_version=0)
    )

    async def run():
        initial = await execution.native_authority(state, "data_product_get")
        assert isinstance(initial, dict)
        assert initial["responsibilities"] == [(1, "steward")]
        with pytest.raises(HTTPException) as forbidden:
            await execution.native_authority(
                state, "data_domain_list_disabled_stewards"
            )
        assert forbidden.value.status_code == 403
        actor.role = "central_data_steward"
        changed = await execution.native_authority(
            state, "data_domain_list_disabled_stewards"
        )
        assert changed != initial
        actor.session_version += 1
        with pytest.raises(HTTPException) as signed_out:
            await execution.native_authority(state, "data_product_get")
        assert signed_out.value.status_code == 401
        actor.session_version = 0
        actor.role = "admin"
        with pytest.raises(HTTPException) as stale_admin:
            await execution.native_authority(state, "data_product_get")
        assert stale_admin.value.status_code == 401
        actor.is_disabled = True
        with pytest.raises(HTTPException) as disabled:
            await execution.native_authority(state, "data_product_get")
        assert disabled.value.status_code == 401

    asyncio.run(run())
