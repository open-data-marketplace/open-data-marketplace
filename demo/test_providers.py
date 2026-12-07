"""Provider selection and Azure wire contracts use synthetic credentials only."""

import asyncio
import json

import agent
import httpx2
import providers
import pytest
from agents import (
    Agent,
    OpenAIChatCompletionsModel,
    OpenAIResponsesModel,
    RunConfig,
    Runner,
)
from openai import AsyncAzureOpenAI
from streamlit.testing.v1 import AppTest

ENDPOINT = "https://gateway.example/tenant/ai-services/v1"


def azure_environment(monkeypatch):
    monkeypatch.setenv("MARKETPLACE_AGENT_PROVIDER", "azure_openai")
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "synthetic-azure-key")
    monkeypatch.setenv("AZURE_OPENAI_MODEL", "gpt-5.1")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", ENDPOINT)


def test_public_provider_remains_default(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-public-key")
    monkeypatch.setenv("OPENAI_MODEL", "gpt-5.4-mini")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "ignored-invalid-url")
    config = providers.generation_config()
    assert config.provider == "openai"
    assert "synthetic-public-key" not in repr(config)
    adapter = providers.generation_provider(config)

    async def scenario():
        async with adapter.client() as client:
            assert isinstance(adapter.model(client), OpenAIResponsesModel)
            assert client.max_retries == 2
        assert client.is_closed()

    asyncio.run(scenario())
    assert adapter.model_settings().max_tokens == 1600


def test_azure_provider_configuration_and_lifetime(monkeypatch):
    azure_environment(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "unused-public-key")
    monkeypatch.setenv("OPENAI_MODEL", "unused-public-model")
    config = agent.provider_config()
    assert config.model == "gpt-5.1"
    assert config.api_version == "2025-04-01-preview"
    assert config.api_key == "synthetic-azure-key"
    assert "synthetic-azure-key" not in repr(config)
    adapter = providers.generation_provider(config)

    async def scenario():
        async with adapter.client() as client:
            assert isinstance(client, AsyncAzureOpenAI)
            assert isinstance(adapter.model(client), OpenAIChatCompletionsModel)
        assert client.is_closed()

    asyncio.run(scenario())
    options = adapter.model_settings()
    assert options.max_tokens is None
    assert options.extra_args == {"max_completion_tokens": 1600}
    assert options.store is False


def test_azure_does_not_fall_back_to_public_key(monkeypatch):
    azure_environment(monkeypatch)
    monkeypatch.delenv("AZURE_OPENAI_API_KEY")
    monkeypatch.setenv("OPENAI_API_KEY", "not-a-fallback")
    with pytest.raises(agent.DemoError, match="AZURE_OPENAI_API_KEY"):
        agent.provider_config()


@pytest.mark.parametrize(
    "endpoint",
    [
        "",
        "http://gateway.example",
        "https://user:secret@gateway.example",
        "https://gateway.example?key=secret",
        "https://gateway.example/#fragment",
        "https://gateway.example:invalid",
        "https://gate way.example",
    ],
)
def test_invalid_azure_endpoint_is_sanitized(monkeypatch, endpoint):
    azure_environment(monkeypatch)
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", endpoint)
    with pytest.raises(agent.DemoError) as error:
        agent.provider_config()
    assert "secret" not in str(error.value)
    assert "AZURE_OPENAI_ENDPOINT" in str(error.value)


@pytest.mark.parametrize("value", ["-1", "6", "invalid"])
def test_retry_bounds(monkeypatch, value):
    azure_environment(monkeypatch)
    monkeypatch.setenv("MARKETPLACE_AGENT_MAX_RETRIES", value)
    with pytest.raises(agent.DemoError, match="MAX_RETRIES"):
        agent.provider_config()


def test_provider_typo_is_actionable(monkeypatch):
    monkeypatch.setenv("MARKETPLACE_AGENT_PROVIDER", "azure_typo")
    with pytest.raises(agent.DemoError, match="MARKETPLACE_AGENT_PROVIDER"):
        agent.provider_config()


def test_azure_wire_protocol_and_retry(monkeypatch):
    # Exercise the real SDK so GPT-5 token limits, URL prefix and headers cannot drift.
    azure_environment(monkeypatch)
    adapter = providers.generation_provider(agent.provider_config())
    requests: list[httpx2.Request] = []

    def respond(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx2.Response(
                429,
                headers={"retry-after-ms": "1"},
                json={
                    "error": {"message": "Synthetic throttle", "code": "429"},
                },
            )
        return httpx2.Response(
            200,
            json={
                "id": "synthetic",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-5.1",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "Synthetic answer"},
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 2,
                    "total_tokens": 12,
                },
            },
        )

    async def scenario():
        async with AsyncAzureOpenAI(
            azure_endpoint=ENDPOINT,
            api_key="synthetic-azure-key",
            api_version="2025-04-01-preview",
            max_retries=2,
            http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(respond)),
        ) as client:
            result = await Runner.run(
                Agent(
                    name="Synthetic",
                    model=adapter.model(client),
                    model_settings=adapter.model_settings(),
                ),
                input="Synthetic question",
                run_config=RunConfig(tracing_disabled=True),
            )
            assert result.final_output == "Synthetic answer"

    asyncio.run(scenario())
    assert len(requests) == 2
    for request in requests:
        assert (
            request.url.path
            == "/tenant/ai-services/v1/openai/deployments/gpt-5.1/chat/completions"
        )
        assert request.url.params["api-version"] == "2025-04-01-preview"
        assert request.headers["api-key"] == "synthetic-azure-key"
        payload = json.loads(request.content)
        assert payload["max_completion_tokens"] == 1600
        assert "max_tokens" not in payload
        assert payload["store"] is False


def test_azure_key_is_redacted_from_tool_context(monkeypatch):
    azure_environment(monkeypatch)
    server = agent.MarketplaceServer(
        agent.Connection("http://127.0.0.1:8000/mcp/", "mkt_" + "a" * 43),
        lambda _: None,
    )
    assert (
        agent.redact("Echo synthetic-azure-key", *server.secrets) == "Echo [redacted]"
    )


def test_azure_configuration_enables_streamlit_without_public_key(monkeypatch):
    azure_environment(monkeypatch)
    app = AppTest.from_file("app.py").run()
    assert not app.exception
    assert not app.warning
    assert app.chat_input[0].disabled  # MCP connection is still required.
