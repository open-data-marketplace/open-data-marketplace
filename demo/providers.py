"""Standalone generation adapters; no Marketplace application dependencies."""

import os
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

from agents import (
    Model,
    ModelSettings,
    OpenAIChatCompletionsModel,
    OpenAIResponsesModel,
)
from openai import AsyncAzureOpenAI, AsyncOpenAI


@dataclass(frozen=True)
class GenerationConfig:
    provider: Literal["openai", "azure_openai"]
    api_key: str = field(repr=False)
    model: str
    endpoint: str = ""
    api_version: str = "2025-04-01-preview"
    max_retries: int = 2


def generation_config() -> GenerationConfig:
    # Provider selection never falls back to another provider's credential or deployment.
    provider = os.getenv("MARKETPLACE_AGENT_PROVIDER", "openai").strip()
    if provider != "openai" and provider != "azure_openai":
        raise ValueError("Set MARKETPLACE_AGENT_PROVIDER to openai or azure_openai.")
    prefix = "AZURE_OPENAI" if provider == "azure_openai" else "OPENAI"
    key = os.getenv(f"{prefix}_API_KEY", "").strip()
    model = os.getenv(f"{prefix}_MODEL", "").strip()
    if not key or not model:
        raise ValueError(
            f"Set {prefix}_API_KEY and {prefix}_MODEL in the demo environment before chatting."
        )
    try:
        retries = int(os.getenv("MARKETPLACE_AGENT_MAX_RETRIES", "2"))
        if not 0 <= retries <= 5:
            raise ValueError
    except ValueError:
        raise ValueError(
            "Set MARKETPLACE_AGENT_MAX_RETRIES to an integer from 0 to 5."
        ) from None
    endpoint = ""
    version = "2025-04-01-preview"
    if provider == "azure_openai":
        endpoint = os.getenv("AZURE_OPENAI_ENDPOINT", "").strip().rstrip("/")
        version = os.getenv("AZURE_OPENAI_API_VERSION", version).strip()
        try:
            parsed = urlsplit(endpoint)
            if (
                parsed.scheme != "https"
                or not parsed.hostname
                or parsed.username is not None
                or parsed.password is not None
                or parsed.query
                or parsed.fragment
                or "\\" in endpoint
                or any(char.isspace() or ord(char) < 32 for char in endpoint)
                or (parsed.port is not None and parsed.port < 1)
            ):
                raise ValueError
        except ValueError:
            raise ValueError(
                "Set AZURE_OPENAI_ENDPOINT to a credential-free HTTPS resource or gateway root."
            ) from None
        if not version:
            raise ValueError(
                "Set AZURE_OPENAI_API_VERSION to the supported API version."
            )
    return GenerationConfig(
        provider=provider,
        api_key=key,
        model=model,
        endpoint=endpoint,
        api_version=version,
        max_retries=retries,
    )


class OpenAIAdapter:
    def __init__(self, config: GenerationConfig):
        self.config = config

    def client(self) -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key=self.config.api_key,
            timeout=45,
            max_retries=self.config.max_retries,
        )

    def model(self, client: AsyncOpenAI) -> Model:
        return OpenAIResponsesModel(self.config.model, client)

    def model_settings(self) -> ModelSettings:
        return ModelSettings(max_tokens=1600, parallel_tool_calls=False, store=False)


class AzureOpenAIAdapter(OpenAIAdapter):
    def client(self) -> AsyncAzureOpenAI:
        return AsyncAzureOpenAI(
            api_key=self.config.api_key,
            azure_endpoint=self.config.endpoint,
            api_version=self.config.api_version,
            timeout=45,
            max_retries=self.config.max_retries,
        )

    def model(self, client: AsyncOpenAI) -> Model:
        return OpenAIChatCompletionsModel(self.config.model, client)

    def model_settings(self) -> ModelSettings:
        # GPT-5 deployments reject the legacy max_tokens emitted by the Agents SDK.
        return ModelSettings(
            parallel_tool_calls=False,
            store=False,
            extra_args={"max_completion_tokens": 1600},
        )


def generation_provider(config: GenerationConfig) -> OpenAIAdapter:
    return (
        AzureOpenAIAdapter(config)
        if config.provider == "azure_openai"
        else OpenAIAdapter(config)
    )
