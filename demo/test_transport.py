"""Offline end-to-end SDK validation against a synthetic loopback MCP service."""

import asyncio
import json
import socket
import subprocess
import sys
import time
from contextlib import contextmanager

import agent
import providers
import pytest
from agents import Model
from openai.types.responses import (
    Response,
    ResponseCompletedEvent,
    ResponseFunctionToolCall,
    ResponseOutputMessage,
    ResponseOutputText,
    ResponseTextDeltaEvent,
)

# This is a test double, not a Marketplace server or an alternative authentication implementation.
SYNTHETIC_SERVER = """
import sys
from mcp.server.fastmcp import FastMCP, Context
server = FastMCP("Synthetic test catalogue", host="127.0.0.1", port=int(sys.argv[1]), stateless_http=True, json_response=True)
@server.tool(annotations={"readOnlyHint": True})
def data_product_search(input: dict[str, str], ctx: Context) -> dict:
    # Verify the demo forwards the credential on tool calls as well as initialization.
    if ctx.request_context.request.headers.get("authorization") != "Bearer mkt_" + "a" * 43:
        raise ValueError("Authentication is required to use Marketplace discovery.")
    return {"items": [{"id": 1, "name": "Synthetic retention product"}], "query": input["query"]}
server.run(transport="streamable-http")
"""


@contextmanager
def synthetic_endpoint():
    # Isolate the transport exercise from real Marketplace credentials, databases and paid APIs.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    process = subprocess.Popen(
        [sys.executable, "-c", SYNTHETIC_SERVER, str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        else:
            raise AssertionError("Synthetic MCP service did not start")
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        # The temporary listener cannot outlive a failed test.
        process.terminate()
        process.wait(timeout=5)


class OfflineModel(Model):
    def __init__(self):
        # Two model turns let the real SDK choose a tool, consume its result and complete an answer.
        self.turns = 0
        self.inputs = []

    async def get_response(self, *_args, **_kwargs):
        # The demo promises streaming; a fallback must not silently bypass that adapter.
        raise AssertionError("Expected streamed execution")

    async def stream_response(self, *args, **kwargs):
        # A deterministic provider response exercises SDK orchestration without an OpenAI API call.
        self.inputs.append(args[1] if len(args) > 1 else kwargs.get("input"))
        self.turns += 1
        if self.turns == 1:
            output = [
                ResponseFunctionToolCall(
                    id="call-1",
                    call_id="call-1",
                    name="data_product_search",
                    arguments=json.dumps({"input": {"query": "retention"}}),
                    type="function_call",
                )
            ]
        else:
            text = "Synthetic retention product (ID 1)"
            output = [
                ResponseOutputMessage(
                    id="message-1",
                    role="assistant",
                    status="completed",
                    type="message",
                    content=[
                        ResponseOutputText(
                            type="output_text", text=text, annotations=[]
                        )
                    ],
                )
            ]
            yield ResponseTextDeltaEvent(
                type="response.output_text.delta",
                delta=text,
                sequence_number=1,
                item_id="message-1",
                output_index=0,
                content_index=0,
                logprobs=[],
            )
        yield ResponseCompletedEvent(
            type="response.completed",
            sequence_number=2,
            response=Response.model_construct(
                id=f"response-{self.turns}", output=output, usage=None
            ),
        )


@pytest.mark.parametrize("provider_name", ["openai", "azure_openai"])
def test_real_sdk_and_streamable_http(monkeypatch, provider_name):
    # Use the real Agent runner, initialization, discovery, tool invocation, streaming and session cleanup.
    monkeypatch.setenv("OPENAI_API_KEY", "sk-synthetic")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1-mini")
    if provider_name == "azure_openai":
        monkeypatch.setenv("MARKETPLACE_AGENT_PROVIDER", "azure_openai")
        monkeypatch.setenv("AZURE_OPENAI_API_KEY", "synthetic-azure-key")
        monkeypatch.setenv("AZURE_OPENAI_MODEL", "gpt-5.1")
        monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "https://gateway.example")
    model = OfflineModel()
    monkeypatch.setattr(providers, "OpenAIResponsesModel", lambda *_args: model)
    monkeypatch.setattr(providers, "OpenAIChatCompletionsModel", lambda *_args: model)
    with synthetic_endpoint() as url:
        connection = agent.Connection(url, "mkt_" + "a" * 43)
        discovered = asyncio.run(agent.discover(connection))
        assert discovered[0]["name"] == "data_product_search"
        activity, rendered = [], []
        result = asyncio.run(
            agent.answer(
                connection,
                [],
                "Find retention products",
                activity.append,
                rendered.append,
            )
        )
        assert result == "Synthetic retention product (ID 1)"
        assert rendered[-1] == result and model.turns == 2
        assert "Synthetic retention product" in str(model.inputs[-1])
        assert activity == [
            "Agent invoked: data_product_search",
            "Tool completed: data_product_search",
            "Generated final answer",
        ]
        assert connection.token not in str(model.inputs)
        # An initialization success does not claim authentication: the server checks at invocation time.
        bad = agent.Connection(url, "mkt_" + "b" * 43)
        assert asyncio.run(agent.discover(bad))
        model.turns = 0
        with pytest.raises(agent.DemoError) as failure:
            asyncio.run(
                agent.answer(bad, [], "Find products", activity.append, rendered.append)
            )
        assert failure.value.state == "Authentication failed"


def test_real_sdk_timeout_settles_tasks(monkeypatch):
    # A cancelled provider stream must finish before the per-operation event loop is closed.
    class WaitingModel(OfflineModel):
        async def stream_response(self, *_args, **_kwargs):
            # Represent a stalled model with no paid API connection.
            self.started = True
            try:
                await asyncio.Event().wait()
            finally:
                self.cancelled = True
            if False:
                yield

    monkeypatch.setenv("OPENAI_API_KEY", "sk-synthetic")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4.1-mini")
    monkeypatch.setattr(agent, "RUN_TIMEOUT", 1)
    model = WaitingModel()
    monkeypatch.setattr(providers, "OpenAIResponsesModel", lambda *_args: model)
    with synthetic_endpoint() as url:

        async def scenario():
            # Inspect cleanup while the loop is still alive, before asyncio.run can clean it for us.
            connection = agent.Connection(url, "mkt_" + "a" * 43)
            with pytest.raises(agent.DemoError, match="timed out"):
                await agent.answer(
                    connection, [], "Find products", lambda _: None, lambda _: None
                )
            await asyncio.sleep(0)
            assert model.started and model.cancelled
            assert not [
                task
                for task in asyncio.all_tasks()
                if task is not asyncio.current_task() and not task.done()
            ]

        asyncio.run(scenario())
