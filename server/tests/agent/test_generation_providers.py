"""Protocol-level checks for both adapters without network calls or catalogue data."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import httpx2 as httpx
import pytest
from agents import (
    Agent,
    OpenAIChatCompletionsModel,
    OpenAIResponsesModel,
    RunConfig,
    Runner,
)
from fastapi import FastAPI
from openai import AuthenticationError, RateLimitError
from pydantic import BaseModel, HttpUrl, SecretStr, ValidationError

from app.agent import providers, service
from app.agent.settings import AgentSettings, agent_settings

ENDPOINT = "https://gateway.example/t/tenant.example/openaiservices/v1.0.0"


class Draft(BaseModel):
    definition: str


def azure_settings(**overrides) -> AgentSettings:
    return AgentSettings(
        provider="azure_openai",
        azure_endpoint=HttpUrl(ENDPOINT),
        api_key=SecretStr("synthetic-azure-key"),
        model="gpt-5.1",
        **overrides,
    )


@pytest.fixture
def clean_environment(monkeypatch):
    # Each configuration test represents a fresh deployment with no inherited provider choice.
    for name in AgentSettings.model_fields:
        monkeypatch.delenv(f"MARKETPLACE_AGENT_{name.upper()}", raising=False)
    for prefix in ("OPENAI", "AZURE_OPENAI"):
        for name in ("API_KEY", "MODEL", "ENDPOINT", "API_VERSION"):
            monkeypatch.delenv(f"{prefix}_{name}", raising=False)
    agent_settings.cache_clear()
    yield
    agent_settings.cache_clear()


def test_public_defaults_and_provider_isolation(clean_environment, monkeypatch):
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "unused-azure-secret")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", "unused-invalid-endpoint")
    settings = agent_settings()
    assert settings.provider == "openai"
    assert settings.model == "gpt-5.4-mini"
    assert not settings.ready
    agent_settings.cache_clear()
    monkeypatch.setenv("OPENAI_API_KEY", "public-secret")
    assert agent_settings().ready
    key = agent_settings().api_key
    assert key is not None and key.get_secret_value() == "public-secret"


def test_azure_environment_selects_separate_credentials(clean_environment, monkeypatch):
    monkeypatch.setenv("MARKETPLACE_AGENT_PROVIDER", "azure_openai")
    monkeypatch.setenv("AZURE_OPENAI_ENDPOINT", ENDPOINT)
    monkeypatch.setenv("OPENAI_API_KEY", "unused-public-secret")
    monkeypatch.setenv("OPENAI_MODEL", "unused-public-model")
    assert not agent_settings().ready
    assert agent_settings().model == "gpt-4.1-mini"
    agent_settings.cache_clear()
    monkeypatch.setenv("AZURE_OPENAI_API_KEY", "azure-secret")
    monkeypatch.setenv("AZURE_OPENAI_MODEL", "gpt-5.1")
    monkeypatch.setenv("AZURE_OPENAI_API_VERSION", "2025-04-01-preview")
    settings = agent_settings()
    assert settings.ready
    assert settings.model == "gpt-5.1"
    assert settings.api_key is not None
    assert settings.api_key.get_secret_value() == "azure-secret"
    assert "azure-secret" not in repr(settings)
    assert isinstance(
        providers.generation_provider(settings), providers.AzureOpenAIAdapter
    )


@pytest.mark.parametrize(
    "endpoint",
    [
        None,
        "http://gateway.example",
        "https://user:secret@gateway.example",
        "https://gateway.example?api-key=secret",
        "https://gateway.example/#secret",
    ],
)
def test_azure_requires_credential_free_https(endpoint):
    with pytest.raises(ValidationError):
        AgentSettings(provider="azure_openai", azure_endpoint=endpoint)


def test_invalid_configuration_is_sanitized(clean_environment, monkeypatch):
    monkeypatch.setenv("MARKETPLACE_AGENT_PROVIDER", "typo")
    monkeypatch.setenv("OPENAI_API_KEY", "secret-not-for-errors")
    with pytest.raises(RuntimeError) as error:
        agent_settings()
    assert "secret-not-for-errors" not in str(error.value)


@pytest.mark.parametrize("provider_name", ["openai", "azure_openai"])
def test_lifespan_uses_selected_model_and_closes_client(monkeypatch, provider_name):
    async def scenario():
        settings = (
            azure_settings()
            if provider_name == "azure_openai"
            else AgentSettings(api_key=SecretStr("synthetic-public-key"))
        )
        monkeypatch.setattr(service, "agent_settings", lambda: settings)
        application = FastAPI()
        async with service.agent_lifespan(application):
            expected = (
                OpenAIChatCompletionsModel
                if provider_name == "azure_openai"
                else OpenAIResponsesModel
            )
            assert isinstance(application.state.agent_model, expected)
            client = application.state.agent_model._client
            assert client.max_retries == 2
            assert not client.is_closed()
        assert client.is_closed()

    asyncio.run(scenario())


def test_azure_request_routing_authentication_and_retry(monkeypatch):
    # A throttled request must retry the same deployment, preserving the gateway path prefix.
    requests: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(
                429,
                headers={"retry-after-ms": "1"},
                json={"error": {"message": "Synthetic throttle", "code": "429"}},
            )
        return httpx.Response(
            200,
            json={
                "id": "synthetic-completion",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-5.1",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": "Synthetic definition.",
                        },
                    }
                ],
            },
        )

    adapter = providers.generation_provider(azure_settings())
    with providers.AzureOpenAI(
        azure_endpoint=ENDPOINT,
        api_version=adapter.settings.azure_api_version,
        api_key="synthetic-azure-key",
        max_retries=2,
        http_client=httpx.Client(transport=httpx.MockTransport(respond)),
    ) as client:
        monkeypatch.setattr(adapter, "sync_client", lambda: client)
        assert (
            adapter.generate_text(
                instructions="Draft", input="Synthetic", max_output_tokens=100
            )
            == "Synthetic definition."
        )
    assert len(requests) == 2
    for request in requests:
        assert (
            request.url.path
            == "/t/tenant.example/openaiservices/v1.0.0/openai/deployments/gpt-5.1/chat/completions"
        )
        assert request.url.params["api-version"] == "2025-04-01-preview"
        assert request.headers["api-key"] == "synthetic-azure-key"
        payload = json.loads(request.content)
        assert payload["store"] is False
        assert payload["max_completion_tokens"] == 100


def test_azure_sdk_structured_generation_uses_completion_token_limit():
    async def scenario():
        requests: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            requests.append(request)
            return httpx.Response(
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
                            "message": {
                                "role": "assistant",
                                "content": '{"definition":"Synthetic"}',
                            },
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 20,
                        "completion_tokens": 5,
                        "total_tokens": 25,
                    },
                },
            )

        adapter = providers.generation_provider(azure_settings())
        async with providers.AsyncAzureOpenAI(
            azure_endpoint=ENDPOINT,
            api_version="2025-04-01-preview",
            api_key="synthetic-azure-key",
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(respond)),
        ) as client:
            agent = Agent(
                name="Synthetic structured adapter check",
                output_type=Draft,
                model=adapter.agent_model(client),
                model_settings=adapter.model_settings(5000),
            )
            result = await Runner.run(
                agent,
                input="Synthetic definition",
                run_config=RunConfig(tracing_disabled=True),
            )
        assert result.final_output == Draft(definition="Synthetic")
        payload = json.loads(requests[0].content)
        assert payload["max_completion_tokens"] == 5000
        assert "max_tokens" not in payload
        assert payload["response_format"]["type"] == "json_schema"
        assert payload["store"] is False

    asyncio.run(scenario())


@pytest.mark.parametrize("status,expected_attempts", [(429, 3), (401, 1)])
def test_azure_retry_exhaustion_preserves_explicit_provider_errors(
    monkeypatch, status, expected_attempts
):
    attempts = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(
            status,
            headers={"retry-after-ms": "1"},
            json={
                "error": {"message": "Synthetic failure", "code": str(status)},
            },
        )

    adapter = providers.generation_provider(azure_settings())
    with providers.AzureOpenAI(
        azure_endpoint=ENDPOINT,
        api_version="2025-04-01-preview",
        api_key="synthetic-azure-key",
        max_retries=2,
        http_client=httpx.Client(transport=httpx.MockTransport(respond)),
    ) as client:
        monkeypatch.setattr(adapter, "sync_client", lambda: client)
        with pytest.raises(RateLimitError if status == 429 else AuthenticationError):
            adapter.generate_text(
                instructions="Draft", input="Synthetic", max_output_tokens=100
            )
    assert attempts == expected_attempts


@pytest.mark.parametrize("failure", ["length", "refusal", "empty"])
def test_azure_rejects_incomplete_text(monkeypatch, failure):
    adapter = providers.generation_provider(azure_settings())
    client = MagicMock()
    client.__enter__.return_value = client
    client.chat.completions.create.return_value.choices = [
        MagicMock(
            finish_reason="length" if failure == "length" else "stop",
            message=MagicMock(content=None if failure != "length" else "Partial"),
        )
    ]
    monkeypatch.setattr(adapter, "sync_client", lambda: client)
    with pytest.raises(ValueError):
        adapter.generate_text(
            instructions="Draft", input="Synthetic", max_output_tokens=100
        )


def test_azure_structured_output_contract(monkeypatch):
    adapter = providers.generation_provider(azure_settings())
    client = MagicMock()
    client.__enter__.return_value = client
    choice = MagicMock(
        finish_reason="stop", message=MagicMock(parsed=Draft(definition="Synthetic"))
    )
    client.chat.completions.parse.return_value.choices = [choice]
    monkeypatch.setattr(adapter, "sync_client", lambda: client)
    assert adapter.generate_structured(
        instructions="Draft",
        input="Synthetic",
        text_format=Draft,
        max_output_tokens=100,
    ) == Draft(definition="Synthetic")
    arguments = client.chat.completions.parse.call_args.kwargs
    assert arguments["response_format"] is Draft
    assert arguments["store"] is False
    choice.message.parsed = None
    with pytest.raises(ValueError):
        adapter.generate_structured(
            instructions="Draft",
            input="Synthetic",
            text_format=Draft,
            max_output_tokens=100,
        )


@pytest.mark.parametrize("finish_reason", ["length", "content_filter"])
def test_azure_structured_failures_are_normalized(monkeypatch, finish_reason):
    # SDK parser exceptions must follow the same deliberate draft-error path as incomplete Responses.
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "id": "synthetic",
                "object": "chat.completion",
                "created": 1,
                "model": "gpt-5.1",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": finish_reason,
                        "message": {"role": "assistant", "content": ""},
                    }
                ],
            },
        )

    adapter = providers.generation_provider(azure_settings())
    with providers.AzureOpenAI(
        azure_endpoint=ENDPOINT,
        api_version="2025-04-01-preview",
        api_key="synthetic-azure-key",
        http_client=httpx.Client(transport=httpx.MockTransport(respond)),
    ) as client:
        monkeypatch.setattr(adapter, "sync_client", lambda: client)
        with pytest.raises(providers.IncompleteGenerationError):
            adapter.generate_structured(
                instructions="Draft",
                input="Synthetic",
                text_format=Draft,
                max_output_tokens=100,
            )


@pytest.mark.parametrize("provider_name", ["openai", "azure_openai"])
def test_bounded_text_generation_uses_the_selected_async_protocol(
    monkeypatch, provider_name
):
    # Deadline-bound editor drafts preserve each provider's established protocol without any network access.
    settings = (
        azure_settings()
        if provider_name == "azure_openai"
        else AgentSettings(api_key=SecretStr("test"))
    )
    adapter = providers.generation_provider(settings)
    client = MagicMock()
    client.responses.create = AsyncMock(
        return_value=MagicMock(status="completed", output_text="Public draft")
    )
    choice = MagicMock(finish_reason="stop")
    choice.message.content = "Azure draft"
    client.chat.completions.create = AsyncMock(return_value=MagicMock(choices=[choice]))
    manager = MagicMock()
    manager.__aenter__.return_value = client
    monkeypatch.setattr(adapter, "async_client", lambda: manager)
    text = adapter.generate_text_with_timeout(
        timeout_seconds=1,
        instructions="Draft",
        input="Business context",
        max_output_tokens=20,
    )
    assert text == (
        "Azure draft" if provider_name == "azure_openai" else "Public draft"
    )
    if provider_name == "azure_openai":
        client.chat.completions.create.assert_awaited_once()
        client.responses.create.assert_not_awaited()
    else:
        client.responses.create.assert_awaited_once()
        client.chat.completions.create.assert_not_awaited()


def test_text_generation_deadline_cancels_the_provider(monkeypatch):
    # The shared lease cannot expire while a slow provider call continues in the background.
    cancelled = []

    async def delayed(**kwargs):
        # A local future models a stalled provider without creating network traffic.
        try:
            await asyncio.Future()
        finally:
            cancelled.append(True)

    client = MagicMock()
    client.responses.create = delayed
    manager = MagicMock()
    manager.__aenter__.return_value = client
    adapter = providers.OpenAIAdapter(AgentSettings(api_key=SecretStr("test")))
    monkeypatch.setattr(adapter, "async_client", lambda: manager)
    with pytest.raises(TimeoutError):
        adapter.generate_text_with_timeout(
            timeout_seconds=0.01,
            instructions="Draft",
            input="Business context",
            max_output_tokens=20,
        )
    assert cancelled == [True]
