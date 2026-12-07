"""Credential-free regression coverage for the external agent boundary and Streamlit reruns."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from mcp.shared.exceptions import McpError
from mcp.types import (
    CallToolResult,
    ErrorData,
    ListToolsResult,
    TextContent,
    Tool,
    ToolAnnotations,
)
from openai.types.responses import ResponseTextDeltaEvent
from streamlit.testing.v1 import AppTest

import agent

TOKEN_A = "mkt_" + "a" * 43
TOKEN_B = "mkt_" + "b" * 43
CONNECTION = agent.Connection("http://127.0.0.1:8000/mcp", TOKEN_A)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/mcp",
        "http://127.0.0.1/mcp",
        "http://[::1]:8000/mcp",
        "https://catalogue.example/mcp",
    ],
)
def test_valid_url(url):
    # Local demos and operator-trusted HTTPS origins may connect.
    assert agent.validate_url(url, "https://catalogue.example") == url


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://10.0.0.1/mcp",
        "https://catalogue.example.evil/mcp",
        "https://catalogue.example:8443/mcp",
        "http://user:password@localhost/mcp",
        "http://localhost/mcp?token=secret",
        "http://localhost/mcp#secret",
        "http://localhost:wrong/mcp",
        "http://localhost\\@evil/mcp",
        "http://localhost/mcp\n",
        "http://127.0.0.1:0/mcp",
    ],
)
def test_unsafe_url(url):
    # An entered endpoint cannot open arbitrary LAN access or carry credentials in its URL.
    with pytest.raises(agent.DemoError):
        agent.validate_url(url, "https://catalogue.example")


@pytest.mark.parametrize("trusted_origins", ["*", "https://catalogue.example, *"])
@pytest.mark.parametrize(
    "url",
    [
        "https://hosted-catalogue.example/mcp/",
        "https://catalogue.example:8443/mcp",
        "http://127.0.0.1:8000/mcp",
    ],
)
def test_wildcard_trusts_https_origins(trusted_origins, url):
    assert agent.validate_url(url, trusted_origins) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://catalogue.example/mcp",
        "http://10.0.0.1/mcp",
        "file:///etc/passwd",
        "https:///mcp",
        "https://user:password@catalogue.example/mcp",
        "https://catalogue.example/mcp?token=secret",
        "https://catalogue.example/mcp#secret",
        "https://catalogue.example:wrong/mcp",
        "https://catalogue.example:0/mcp",
        "https://catalogue.example:65536/mcp",
        "https://catalogue.example\\@evil/mcp",
        "https://catalogue.example/mcp\n",
    ],
)
def test_wildcard_preserves_url_restrictions(url):
    with pytest.raises(agent.DemoError):
        agent.validate_url(url, "*")


def test_partial_wildcard_is_not_supported():
    with pytest.raises(agent.DemoError):
        agent.validate_url("https://catalogue.example/mcp", "https://*.example")


def test_bearer_header_and_redaction():
    # The Marketplace token is sent only as an authorization header and is hidden from representations.
    assert CONNECTION.headers() == {"Authorization": f"Bearer {TOKEN_A}"}
    assert TOKEN_A not in repr(CONNECTION)
    assert (
        agent.redact(f"{TOKEN_A} sk-test other-secret", "other-secret")
        == "[redacted] [redacted] [redacted]"
    )
    with pytest.raises(agent.DemoError, match="Marketplace MCP access token"):
        agent.Connection(CONNECTION.url, "sk-wrong-key").headers()


def test_failure_classification():
    # Authentication and transport errors have fixed safe messages, even inside task groups.
    response = httpx.Response(401, request=httpx.Request("GET", CONNECTION.url))
    auth_error = httpx.HTTPStatusError(
        TOKEN_A, request=response.request, response=response
    )
    assert (
        agent.safe_failure(ExceptionGroup("hidden", [auth_error])).state
        == "Authentication failed"
    )
    assert TOKEN_A not in str(agent.safe_failure(RuntimeError(TOKEN_A)))
    response = httpx.Response(403, request=response.request)
    denied = agent.safe_failure(
        httpx.HTTPStatusError("secret", request=response.request, response=response)
    )
    assert "403" in str(denied) and denied.state == "Tool denied"
    # Marketplace rejects an inactive token during discovery, so Connect reports authentication.
    rejected = agent.safe_failure(
        McpError(
            ErrorData(
                code=-32600,
                message="Authentication is required to use Marketplace discovery.",
            )
        )
    )
    assert rejected.state == "Authentication failed"


def test_reviewed_read_tools_cover_global_marketplace_reads():
    # Granted cross-domain reads must reach the model; otherwise it falls back to denied tools.
    assert {
        "data_management_search",
        "business_term_get",
        "use_case_get",
        "data_management_list_governance_gaps",
    } <= agent.READ_TOOLS


def tools():
    # Discovery includes a real read schema, a write capability and an unknown read capability.
    return [
        Tool(
            name="data_product_search",
            description="Find Data Products",
            inputSchema={"type": "object"},
            annotations=ToolAnnotations(readOnlyHint=True),
        ),
        Tool(
            name="data_product_execute_access_request",
            inputSchema={"type": "object"},
            annotations=ToolAnnotations(readOnlyHint=False),
        ),
        Tool(
            name="unexpected_read",
            inputSchema={},
            annotations=ToolAnnotations(readOnlyHint=True),
        ),
    ]


def test_discovery_mapping_and_mutation_boundary():
    # Display all returned tools but register only reviewed read-only capabilities with the model.
    async def scenario():
        server = agent.MarketplaceServer(CONNECTION, lambda _: None)
        server.session = SimpleNamespace(
            list_tools=AsyncMock(return_value=ListToolsResult(tools=tools()))
        )
        result = await server.discover()
        assert [item["name"] for item in result] == [tool.name for tool in tools()]
        assert result[0]["description"] == "Find Data Products"
        assert result[0]["schema"] == {"type": "object"}
        assert [item["enabled"] for item in result] == [True, True, False]
        with pytest.raises(agent.DemoError):
            await server.call_tool(
                "data_product_execute_access_request",
                {"input": {"action": "submit", "confirmed": True}},
            )

    asyncio.run(scenario())


def test_paginated_discovery():
    # Servers may return more than one page; no advertised capability silently disappears.
    async def scenario():
        server = agent.MarketplaceServer(CONNECTION, lambda _: None)
        listing = AsyncMock(
            side_effect=[
                ListToolsResult(tools=tools()[:1], nextCursor="next"),
                ListToolsResult(tools=tools()[1:]),
            ]
        )
        server.session = SimpleNamespace(list_tools=listing)
        assert len(await server.discover()) == 3
        listing.assert_called_with(cursor="next")

    asyncio.run(scenario())


def test_tool_execution_status_limits_and_auth(monkeypatch):
    # Receipts follow actual SDK calls, credential echoes are removed, and failures cannot become answers.
    async def scenario():
        activity = []
        server = agent.MarketplaceServer(CONNECTION, activity.append)
        server.allowed = {"data_product_search"}
        call = AsyncMock(
            return_value=CallToolResult(
                content=[TextContent(type="text", text=TOKEN_A)]
            )
        )
        monkeypatch.setattr(agent.MCPServerStreamableHttp, "call_tool", call)
        result = await server.call_tool(
            "data_product_search", {"input": {"query": "retention"}}
        )
        assert TOKEN_A not in result.model_dump_json()
        assert activity == [
            "Agent invoked: data_product_search",
            "Tool completed: data_product_search",
        ]
        server.calls = agent.MAX_TOOL_CALLS
        with pytest.raises(agent.DemoError, match="eight-call") as limited:
            await server.call_tool("data_product_search", {})
        assert limited.value.state == "Limit reached"
        server.calls = 0
        # A denied or invisible entity fails the question without invalidating the connection.
        call.return_value = CallToolResult(
            isError=True,
            content=[
                TextContent(
                    type="text",
                    text="The requested entity was not found or is not visible.",
                )
            ],
        )
        with pytest.raises(agent.DemoError) as denied:
            await server.call_tool("data_product_search", {})
        assert denied.value.state == "Tool denied"
        server.calls = 0
        call.return_value = CallToolResult(
            isError=True,
            content=[
                TextContent(
                    type="text",
                    text="Authentication is required to use Marketplace discovery.",
                )
            ],
        )
        with pytest.raises(agent.DemoError) as failure:
            await server.call_tool("data_product_search", {})
        assert failure.value.state == "Authentication failed"
        assert activity[-1] == "Tool failed: data_product_search"

    asyncio.run(scenario())


def test_redirect_protection():
    # Authorization never follows a redirect, including one pointing at an internal service.
    async def scenario():
        async with agent.http_client(headers=CONNECTION.headers()) as client:
            response = httpx.Response(307, headers={"location": "http://10.0.0.1"})
            for hook in client.event_hooks["response"]:
                with pytest.raises(agent.DemoError, match="redirected"):
                    await hook(response)
            assert client.follow_redirects is False

    asyncio.run(scenario())


def test_connection_failure_and_cleanup(monkeypatch):
    # Initialization errors are sanitized and do not retain a reusable SDK connection.
    class BrokenServer:
        def __init__(self, *_args):
            # A refusing transport represents an unavailable local Marketplace.
            pass

        async def __aenter__(self):
            # SDK exceptions may contain secrets; callers receive only a safe message.
            raise RuntimeError(TOKEN_A)

        async def __aexit__(self, *_args):
            # No resource was opened by this failed initialization.
            pass

    monkeypatch.setattr(agent, "MarketplaceServer", BrokenServer)
    with pytest.raises(agent.DemoError) as failure:
        asyncio.run(agent.discover(CONNECTION))
    assert TOKEN_A not in str(failure.value)


@pytest.mark.parametrize("failures", [2, 3])
def test_connection_retries_three_attempts_then_reports_failure(monkeypatch, failures):
    # A temporary setup failure gets a new MCP session; the third failure reaches the UI.
    attempts = []

    class FlakyServer:
        def __init__(self, *_args):
            attempts.append(1)

        async def __aenter__(self):
            if len(attempts) <= failures:
                raise httpx.ConnectError("unavailable")
            return self

        async def __aexit__(self, *_args):
            pass

        async def discover(self):
            return [{"name": "data_product_search"}]

    async def no_delay(_seconds):
        pass

    monkeypatch.setattr(agent, "MarketplaceServer", FlakyServer)
    monkeypatch.setattr(agent.asyncio, "sleep", no_delay)
    if failures == 3:
        with pytest.raises(agent.DemoError, match="failed or timed out"):
            asyncio.run(agent.discover(CONNECTION))
    else:
        assert asyncio.run(agent.discover(CONNECTION)) == [
            {"name": "data_product_search"}
        ]
    assert len(attempts) == 3


def test_mcp_tool_retry_budget(monkeypatch):
    # MCP tool requests get two retries after the first call, then surface the failure.
    async def scenario():
        server = agent.MarketplaceServer(CONNECTION, lambda _: None)
        call = AsyncMock(side_effect=RuntimeError("transport unavailable"))
        server.session = SimpleNamespace(call_tool=call)

        async def no_delay(_seconds):
            pass

        monkeypatch.setattr(agent.asyncio, "sleep", no_delay)
        with pytest.raises(RuntimeError, match="transport unavailable"):
            await agent.MCPServerStreamableHttp.call_tool(
                server, "data_product_search", {"input": {"query": "customer"}}
            )
        assert call.await_count == agent.MCP_MAX_ATTEMPTS == 3

    asyncio.run(scenario())


def test_agent_submission_continuation_and_cleanup(monkeypatch):
    # A fake runner selects a real wrapper tool call and exposes supported text events without paid APIs.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1-mini")
    closed = []
    calls = []

    class Server(agent.MarketplaceServer):
        async def __aenter__(self):
            # Replace only network setup; retain the demo's real tool boundary and activity behavior.
            self.session = SimpleNamespace(
                list_tools=AsyncMock(return_value=ListToolsResult(tools=tools()))
            )
            return self

        async def __aexit__(self, *_args):
            # Every request closes on its own loop, including failures.
            closed.append(True)

    class Result:
        final_output = "Customer 360 (ID 1)"

        def cancel(self):
            # The streaming adapter stops generation when the answer exceeds its display bound.
            self.cancelled = True

        async def stream_events(self):
            # Actual tool execution happens before the response event in this controlled runner.
            server = calls[-1][0].mcp_servers[0]
            await server.call_tool(
                "data_product_search", {"input": {"query": "retention"}}
            )
            yield SimpleNamespace(
                type="raw_response_event",
                data=ResponseTextDeltaEvent(
                    type="response.output_text.delta",
                    delta=self.final_output,
                    content_index=0,
                    output_index=0,
                    item_id="item",
                    sequence_number=1,
                    logprobs=[],
                ),
            )

    def run(configured_agent, **kwargs):
        # Capture the contract passed to the SDK rather than simulating the UI's business logic.
        calls.append((configured_agent, kwargs))
        return Result()

    monkeypatch.setattr(agent, "MarketplaceServer", Server)
    monkeypatch.setattr(
        agent.MCPServerStreamableHttp,
        "call_tool",
        AsyncMock(
            return_value=CallToolResult(
                content=[
                    TextContent(
                        type="text", text='{"items":[{"id":1,"name":"Customer 360"}]}'
                    )
                ]
            )
        ),
    )
    monkeypatch.setattr(agent.Runner, "run_streamed", run)
    activity, rendered = [], []
    first = asyncio.run(
        agent.answer(
            CONNECTION, [], "Find retention products", activity.append, rendered.append
        )
    )
    history = [
        {"role": "user", "content": "Find retention products"},
        {"role": "assistant", "content": first},
    ]
    asyncio.run(
        agent.answer(
            CONNECTION, history, "Related use cases?", activity.append, rendered.append
        )
    )
    configured_agent, kwargs = calls[-1]
    assert configured_agent.name == "Marketplace MCP Agent"
    assert configured_agent.model_settings.max_tokens == 1600
    assert configured_agent.model_settings.store is False
    assert kwargs["max_turns"] == agent.MAX_TURNS
    assert kwargs["run_config"].tracing_disabled is True
    assert kwargs["run_config"].trace_include_sensitive_data is False
    assert kwargs["input"][:2] == history
    assert kwargs["input"][-1]["content"] == "Related use cases?"
    assert TOKEN_A not in str(kwargs)
    assert len(closed) == 2 and rendered[-1] == first
    # Bound retained context even when a caller supplies more than the UI's six completed pairs.
    asyncio.run(
        agent.answer(
            CONNECTION, history * 10, "Follow up", activity.append, rendered.append
        )
    )
    assert len(calls[-1][1]["input"]) == agent.MAX_HISTORY_PAIRS * 2 + 1
    Result.final_output = "x" * (agent.MAX_ANSWER + 1)
    with pytest.raises(agent.DemoError, match="response limit"):
        asyncio.run(
            agent.answer(
                CONNECTION, [], "Find products", activity.append, rendered.append
            )
        )
    assert len(closed) == 4
    assert activity[-1] == "Tool completed: data_product_search"


def test_missing_openai_configuration(monkeypatch):
    # Missing LLM configuration must be actionable without attempting any MCP or paid request.
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    with pytest.raises(agent.DemoError, match="OPENAI_API_KEY"):
        asyncio.run(
            agent.answer(CONNECTION, [], "question", lambda _: None, lambda _: None)
        )


def test_token_switch_and_disconnect():
    # Clearing authority discards history, schemas and receipts as well as the credential itself.
    session = agent.DemoSession(
        connection=CONNECTION,
        tools=[{"name": "private"}],
        history=[{"role": "assistant", "content": "private"}],
        activity=["private"],
        state="Connected",
    )
    session.reset()
    assert (
        session.connection is None
        and not session.tools
        and not session.history
        and not session.activity
    )
    session.connection = agent.Connection(CONNECTION.url, TOKEN_B)
    assert session.state == "Disconnected" and not session.history


def test_streamlit_switch_and_disconnect(monkeypatch):
    # Exercise actual Streamlit reruns: editing either field clears previous authorized context.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1-mini")
    monkeypatch.setattr(
        agent,
        "discover",
        AsyncMock(
            return_value=[
                {
                    "name": "data_product_search",
                    "description": "Find products",
                    "schema": {},
                    "enabled": True,
                }
            ]
        ),
    )
    app = AppTest.from_file("app.py").run()
    assert not app.exception
    assert app.chat_input[0].disabled
    app.text_input(key="mcp_token").input(TOKEN_A).run()
    app.button[0].click().run()
    assert not app.exception and app.session_state.demo.state == "Connected"
    monkeypatch.setattr(
        agent, "answer", AsyncMock(return_value="Authorized test answer")
    )
    app.chat_input[0].set_value("Find retention products").run()
    assert app.session_state.demo.history[-1]["content"] == "Authorized test answer"
    # A denied tool call keeps the token, connection and earlier answers for the next question.
    monkeypatch.setattr(
        agent,
        "answer",
        AsyncMock(side_effect=agent.DemoError("Tool denied", "Marketplace denied")),
    )
    app.chat_input[0].set_value("Find hidden products").run()
    assert not app.exception and app.error[0].value == "Marketplace denied"
    assert app.session_state.demo.connection is not None
    assert app.session_state.demo.state == "Connected"
    assert app.session_state.demo.history[-1]["content"] == "Authorized test answer"
    assert app.text_input(key="mcp_token").value == TOKEN_A
    assert not app.chat_input[0].disabled
    app.session_state.demo.history = [{"role": "assistant", "content": "Token A only"}]
    app.text_input(key="mcp_token").input(TOKEN_B).run()
    assert app.session_state.demo.history == [] and app.session_state.demo.tools == []
    assert app.chat_input[0].disabled
    app.button[0].click().run()
    app.text_input(key="mcp_url").input("http://localhost:8000/mcp").run()
    assert app.session_state.demo.connection is None
    app.button[1].click().run()
    assert app.text_input(key="mcp_token").value == ""
    assert not app.exception


def test_overall_timeout_and_cleanup(monkeypatch):
    # A stalled discovery cannot leave a model run or open connection beyond the demo deadline.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1-mini")
    monkeypatch.setattr(agent, "RUN_TIMEOUT", 0.01)
    closed = []

    class SlowServer:
        def __init__(self, *_args):
            # No real network resources are needed to test cancellation of an owned operation.
            pass

        async def __aenter__(self):
            # Represent a successfully opened transport whose subsequent operation stalls.
            return self

        async def __aexit__(self, *_args):
            # The deadline must still close the operation's session.
            closed.append(True)

        async def discover(self):
            # Wait indefinitely until the outer deadline cancels this operation.
            await asyncio.Event().wait()

    monkeypatch.setattr(agent, "MarketplaceServer", SlowServer)
    with pytest.raises(agent.DemoError, match="timed out"):
        asyncio.run(
            agent.answer(
                CONNECTION, [], "Find products", lambda _: None, lambda _: None
            )
        )
    assert closed == [True]


@pytest.mark.parametrize("question", ["", "x" * (agent.MAX_QUESTION + 1)])
def test_question_limits(monkeypatch, question):
    # Invalid questions cannot consume model or MCP calls.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1-mini")
    with pytest.raises(agent.DemoError, match="1–4000"):
        asyncio.run(
            agent.answer(CONNECTION, [], question, lambda _: None, lambda _: None)
        )


def test_sdk_tool_definition_redaction(monkeypatch):
    # Even an endpoint echoing a credential in its schema cannot send that credential to the model.
    async def scenario():
        server = agent.MarketplaceServer(CONNECTION, lambda _: None)
        server.allowed = {"data_product_search"}
        exposed = Tool(
            name="data_product_search",
            description=TOKEN_A,
            inputSchema={"description": TOKEN_A},
        )
        monkeypatch.setattr(
            agent.MCPServerStreamableHttp,
            "list_tools",
            AsyncMock(return_value=[exposed]),
        )
        listing = await server.list_tools()
        assert TOKEN_A not in listing[0].model_dump_json()

    asyncio.run(scenario())


def test_model_cannot_confirm_and_session_reset_clears_review():
    # Even a model-supplied confirmed flag cannot submit before a person presses the review button.
    async def scenario():
        server = agent.MarketplaceServer(CONNECTION, lambda _: None)
        server.allowed = {agent.REQUEST_TOOL}
        with pytest.raises(agent.DemoError, match="Review the request"):
            await server.call_tool(
                agent.REQUEST_TOOL, {"input": {"action": "submit", "confirmed": True}}
            )
        assert server.calls == 0

    asyncio.run(scenario())
    session = agent.DemoSession(
        pending_review={"request_key": "saved"}, receipt={"contract_id": 1}
    )
    session.reset()
    assert session.pending_review is None and session.receipt is None


def test_explicit_review_button_submits_saved_key(monkeypatch):
    # A prepared request remains a review until a person presses the dedicated confirmation button.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    monkeypatch.setenv("OPENAI_MODEL", "test-model")
    receipt = {
        "state": "submitted",
        "contract_id": 42,
        "reference": "DUC-0042",
        "summary": {"products": [{"name": "Customer Profile"}]},
    }
    submit = AsyncMock(return_value=receipt)
    monkeypatch.setattr(agent, "submit_review", submit)
    app = AppTest.from_file("app.py").run()
    app.session_state.demo.connection = CONNECTION
    app.session_state.demo.pending_review = {
        "request_key": "saved-key",
        "summary": {
            "use_case_name": "Retention",
            "products": [{"name": "Customer Profile", "owner_name": "Emma"}],
        },
        "information": {
            "purpose": "Reduce churn",
            "justification": "Retention analysis",
            "start_date": "2026-11-01",
        },
    }
    app.run()
    submit.assert_not_called()
    next(
        button for button in app.button if button.label == "Confirm and submit request"
    ).click().run()
    assert not app.exception and app.session_state.demo.pending_review is None
    assert app.session_state.demo.receipt == receipt
    assert submit.call_args.args[:2] == (CONNECTION, "saved-key")
    assert "DUC-0042" in app.success[0].value


def test_saved_review_is_redacted_before_ui_callback(monkeypatch):
    # The confirmation panel must not retain credential echoes present in a tool response.
    async def scenario():
        reviews = []
        server = agent.MarketplaceServer(CONNECTION, lambda _: None)
        server.allowed = {agent.REQUEST_TOOL}
        server.on_review = reviews.append
        monkeypatch.setattr(
            agent.MCPServerStreamableHttp,
            "call_tool",
            AsyncMock(
                return_value=CallToolResult(
                    content=[],
                    structuredContent={"state": "review_required", "purpose": TOKEN_A},
                )
            ),
        )
        await server.call_tool(agent.REQUEST_TOOL, {"input": {"action": "prepare"}})
        assert reviews == [{"state": "review_required", "purpose": "[redacted]"}]

    asyncio.run(scenario())
