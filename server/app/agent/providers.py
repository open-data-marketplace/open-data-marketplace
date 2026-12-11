"""Generation adapters keep provider protocols out of Marketplace business services."""

import asyncio

from agents import (
    Model,
    ModelSettings,
    OpenAIChatCompletionsModel,
    OpenAIResponsesModel,
)
from openai import (
    AsyncAzureOpenAI,
    AsyncOpenAI,
    AzureOpenAI,
    ContentFilterFinishReasonError,
    DefaultAsyncHttpxClient,
    DefaultHttpxClient,
    LengthFinishReasonError,
    OpenAI,
)
from pydantic import BaseModel

from app.core.outbound_http import outbound_tls_verification

from .settings import AgentSettings


class IncompleteGenerationError(ValueError):
    """An unusable draft must not overwrite the author's existing content."""


class OpenAIAdapter:
    def __init__(self, settings: AgentSettings) -> None:
        self.settings = settings

    def _key(self) -> str:
        if not self.settings.ready or self.settings.api_key is None:
            raise ValueError("Generation provider is not configured")
        return self.settings.api_key.get_secret_value()

    def sync_client(self) -> OpenAI:
        return OpenAI(
            api_key=self._key(),
            timeout=self.settings.timeout_seconds,
            max_retries=self.settings.max_retries,
            http_client=DefaultHttpxClient(
                verify=outbound_tls_verification(),
                timeout=self.settings.timeout_seconds,
            ),
        )

    def async_client(self) -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key=self._key(),
            timeout=self.settings.timeout_seconds,
            max_retries=self.settings.max_retries,
            http_client=DefaultAsyncHttpxClient(
                verify=outbound_tls_verification(),
                timeout=self.settings.timeout_seconds,
            ),
        )

    def agent_model(self, client: AsyncOpenAI) -> Model:
        return OpenAIResponsesModel(self.settings.model, client)

    def model_settings(self, max_output_tokens: int) -> ModelSettings:
        return ModelSettings(
            temperature=self.settings.temperature,
            parallel_tool_calls=False,
            max_tokens=max_output_tokens,
            store=False,
        )

    def generate_text(
        self, *, instructions: str, input: str, max_output_tokens: int
    ) -> str:
        with self.sync_client() as client:
            response = client.responses.create(
                model=self.settings.model,
                instructions=instructions,
                input=input,
                max_output_tokens=max_output_tokens,
                store=False,
            )
        if response.status != "completed" or not response.output_text.strip():
            raise IncompleteGenerationError("Provider did not return complete text")
        return response.output_text.strip()

    def generate_text_with_timeout(
        self,
        *,
        timeout_seconds: float,
        instructions: str,
        input: str,
        max_output_tokens: int,
    ) -> str:
        # A hard deadline includes transport retries so capacity never expires while this draft is still running.
        async def generate() -> str:
            async with asyncio.timeout(timeout_seconds):
                async with self.async_client() as client:
                    if isinstance(self, AzureOpenAIAdapter):
                        response = await client.chat.completions.create(
                            model=self.settings.model,
                            messages=[
                                {"role": "system", "content": instructions},
                                {"role": "user", "content": input},
                            ],
                            max_completion_tokens=max_output_tokens,
                            store=False,
                        )
                        if (
                            not response.choices
                            or response.choices[0].finish_reason != "stop"
                        ):
                            raise IncompleteGenerationError(
                                "Provider did not return complete text"
                            )
                        text = response.choices[0].message.content
                    else:
                        response = await client.responses.create(
                            model=self.settings.model,
                            instructions=instructions,
                            input=input,
                            max_output_tokens=max_output_tokens,
                            store=False,
                        )
                        if response.status != "completed":
                            raise IncompleteGenerationError(
                                "Provider did not return complete text"
                            )
                        text = response.output_text
                    if not text or not text.strip():
                        raise IncompleteGenerationError(
                            "Provider did not return complete text"
                        )
                    return text.strip()

        return asyncio.run(generate())

    def generate_structured[T: BaseModel](
        self,
        *,
        instructions: str,
        input: str,
        text_format: type[T],
        max_output_tokens: int,
    ) -> T:
        with self.sync_client() as client:
            response = client.responses.parse(
                model=self.settings.model,
                instructions=instructions,
                input=input,
                text_format=text_format,
                max_output_tokens=max_output_tokens,
                store=False,
            )
        if response.status != "completed" or response.output_parsed is None:
            raise IncompleteGenerationError(
                "Provider did not return complete structured output"
            )
        return text_format.model_validate(response.output_parsed)

    def generate_structured_with_timeout[T: BaseModel](
        self,
        *,
        timeout_seconds: float,
        instructions: str,
        input: str,
        text_format: type[T],
        max_output_tokens: int,
    ) -> T:
        # Bound the entire provider operation, including SDK retries, without a worker watchdog.
        async def generate() -> T:
            async with asyncio.timeout(timeout_seconds):
                return await self._generate_structured_async(
                    instructions=instructions,
                    input=input,
                    text_format=text_format,
                    max_output_tokens=max_output_tokens,
                )

        return asyncio.run(generate())

    async def _generate_structured_async[T: BaseModel](
        self,
        *,
        instructions: str,
        input: str,
        text_format: type[T],
        max_output_tokens: int,
    ) -> T:
        # Async transport lets the mapper cancel an in-flight call when its execution budget expires.
        async with self.async_client() as client:
            response = await client.responses.parse(
                model=self.settings.model,
                instructions=instructions,
                input=input,
                text_format=text_format,
                max_output_tokens=max_output_tokens,
                store=False,
            )
        if response.status != "completed" or response.output_parsed is None:
            raise IncompleteGenerationError(
                "Provider did not return complete structured output"
            )
        return text_format.model_validate(response.output_parsed)


class AzureOpenAIAdapter(OpenAIAdapter):
    # Azure-compatible gateways preserve deployment paths and API-key authentication.
    def sync_client(self) -> AzureOpenAI:
        return AzureOpenAI(
            api_key=self._key(),
            azure_endpoint=str(self.settings.azure_endpoint).rstrip("/"),
            api_version=self.settings.azure_api_version,
            timeout=self.settings.timeout_seconds,
            max_retries=self.settings.max_retries,
            http_client=DefaultHttpxClient(
                verify=outbound_tls_verification(),
                timeout=self.settings.timeout_seconds,
            ),
        )

    def async_client(self) -> AsyncAzureOpenAI:
        return AsyncAzureOpenAI(
            api_key=self._key(),
            azure_endpoint=str(self.settings.azure_endpoint).rstrip("/"),
            api_version=self.settings.azure_api_version,
            timeout=self.settings.timeout_seconds,
            max_retries=self.settings.max_retries,
            http_client=DefaultAsyncHttpxClient(
                verify=outbound_tls_verification(),
                timeout=self.settings.timeout_seconds,
            ),
        )

    def agent_model(self, client: AsyncOpenAI) -> Model:
        return OpenAIChatCompletionsModel(self.settings.model, client)

    def model_settings(self, max_output_tokens: int) -> ModelSettings:
        # The Agents SDK sends legacy max_tokens; Azure GPT-5 requires the newer name.
        options = super().model_settings(max_output_tokens)
        options.max_tokens = None
        options.extra_args = {"max_completion_tokens": max_output_tokens}
        return options

    def generate_text(
        self, *, instructions: str, input: str, max_output_tokens: int
    ) -> str:
        with self.sync_client() as client:
            response = client.chat.completions.create(
                model=self.settings.model,
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": input},
                ],
                max_completion_tokens=max_output_tokens,
                store=False,
            )
        if not response.choices:
            raise IncompleteGenerationError("Provider returned no choices")
        choice = response.choices[0]
        content = (choice.message.content or "").strip()
        if choice.finish_reason != "stop" or not content:
            raise IncompleteGenerationError("Provider did not return complete text")
        return content

    def generate_structured[T: BaseModel](
        self,
        *,
        instructions: str,
        input: str,
        text_format: type[T],
        max_output_tokens: int,
    ) -> T:
        try:
            with self.sync_client() as client:
                response = client.chat.completions.parse(
                    model=self.settings.model,
                    messages=[
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": input},
                    ],
                    response_format=text_format,
                    max_completion_tokens=max_output_tokens,
                    store=False,
                )
        except (LengthFinishReasonError, ContentFilterFinishReasonError):
            # Azure parsing raises before returning truncated or filtered drafts.
            raise IncompleteGenerationError(
                "Provider did not return complete structured output"
            ) from None
        if not response.choices:
            raise IncompleteGenerationError("Provider returned no choices")
        choice = response.choices[0]
        if choice.finish_reason != "stop" or choice.message.parsed is None:
            raise IncompleteGenerationError(
                "Provider did not return complete structured output"
            )
        return text_format.model_validate(choice.message.parsed)

    async def _generate_structured_async[T: BaseModel](
        self,
        *,
        instructions: str,
        input: str,
        text_format: type[T],
        max_output_tokens: int,
    ) -> T:
        # Preserve Azure's structured-output protocol while making deadline cancellation possible.
        try:
            async with self.async_client() as client:
                response = await client.chat.completions.parse(
                    model=self.settings.model,
                    messages=[
                        {"role": "system", "content": instructions},
                        {"role": "user", "content": input},
                    ],
                    response_format=text_format,
                    max_completion_tokens=max_output_tokens,
                    store=False,
                )
        except (LengthFinishReasonError, ContentFilterFinishReasonError):
            raise IncompleteGenerationError(
                "Provider did not return complete structured output"
            ) from None
        if not response.choices:
            raise IncompleteGenerationError("Provider returned no choices")
        choice = response.choices[0]
        if choice.finish_reason != "stop" or choice.message.parsed is None:
            raise IncompleteGenerationError(
                "Provider did not return complete structured output"
            )
        return text_format.model_validate(choice.message.parsed)


def generation_provider(settings: AgentSettings) -> OpenAIAdapter:
    if settings.provider == "azure_openai":
        return AzureOpenAIAdapter(settings)
    return OpenAIAdapter(settings)
