"""Hosted embedding backend for Azure OpenAI deployments such as text-embedding-3-small."""

import os
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass

from openai import AzureOpenAI, DefaultHttpxClient, OpenAIError, omit
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    SecretStr,
    TypeAdapter,
    ValidationError,
    field_validator,
)

from app.core.outbound_http import outbound_tls_verification

from .contracts import EmbeddingSession
from .errors import EmbeddingErrorCode, EmbeddingServiceError
from .schemas import BackendCapabilities, BackendEmbedding, ResolvedEmbeddingOptions
from .vectors import normalize_vector

BACKEND_ID = "azure_openai"
# OpenAI tokenizers average roughly four characters per token for English business text.
CHARACTERS_PER_TOKEN = 4
# Documented input ceiling shared by the text-embedding-3 and ada-002 model families.
MODEL_MAX_INPUT_TOKENS = 8191


class AzureEmbeddingSettings(BaseModel):
    """Connection and model choice for hosted embeddings, supplied by environment variables."""

    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    endpoint: str = Field(min_length=1, max_length=2048)
    api_key: SecretStr
    api_version: str = Field(default="2025-04-01-preview", min_length=1, max_length=64)
    # Azure routes by deployment name, which may differ from the underlying model name.
    deployment: str = Field(
        default="text-embedding-3-small", pattern=r"^[\w.-]{1,128}$"
    )
    # Changing this value starts a new vector collection, so bump it when the deployment is re-pointed.
    model_version: str = Field(default="1", pattern=r"^[a-zA-Z0-9_.-]{1,32}$")
    dimensions: int = Field(default=1536, ge=1, le=3072)
    timeout_seconds: float = Field(default=30, gt=0, le=300)
    max_retries: int = Field(default=2, ge=0, le=5)

    @field_validator("endpoint")
    @classmethod
    def secure_endpoint(cls, value: str) -> str:
        # Hosted embeddings always transmit a reusable key and catalogue text, including in development.
        endpoint = TypeAdapter(HttpUrl).validate_python(value)
        if (
            endpoint.scheme != "https"
            or endpoint.username
            or endpoint.password
            or endpoint.query
            or endpoint.fragment
        ):
            raise ValueError(
                "Azure embeddings require a credential-free HTTPS endpoint"
            )
        return str(endpoint)


def azure_embedding_settings(
    environ: Mapping[str, str] | None = None,
) -> AzureEmbeddingSettings:
    """Reuse the generation provider's gateway credentials unless embeddings override them."""
    env = os.environ if environ is None else environ
    sources = {
        "endpoint": ("EMBEDDING_AZURE_ENDPOINT", "AZURE_OPENAI_ENDPOINT"),
        "api_key": ("EMBEDDING_AZURE_API_KEY", "AZURE_OPENAI_API_KEY"),
        "api_version": ("EMBEDDING_AZURE_API_VERSION", "AZURE_OPENAI_API_VERSION"),
        "deployment": ("EMBEDDING_AZURE_DEPLOYMENT",),
        "model_version": ("EMBEDDING_AZURE_MODEL_VERSION",),
        "dimensions": ("EMBEDDING_AZURE_DIMENSIONS",),
        "timeout_seconds": ("EMBEDDING_AZURE_TIMEOUT_SECONDS",),
        "max_retries": ("EMBEDDING_AZURE_MAX_RETRIES",),
    }
    values: dict[str, str] = {}
    for field, names in sources.items():
        for name in names:
            if env.get(name, "").strip():
                values[field] = env[name].strip()
                break
    try:
        return AzureEmbeddingSettings.model_validate(values)
    except ValidationError as error:
        raise EmbeddingServiceError(EmbeddingErrorCode.CONFIGURATION) from error


@dataclass(frozen=True)
class AzureOpenAISession:
    client: AzureOpenAI
    settings: AzureEmbeddingSettings
    capabilities: BackendCapabilities

    def encode_documents(
        self,
        texts: Sequence[str],
        options: ResolvedEmbeddingOptions,
    ) -> tuple[BackendEmbedding, ...]:
        return self._encode(texts, options)

    def encode_query(
        self,
        text: str,
        options: ResolvedEmbeddingOptions,
    ) -> BackendEmbedding:
        # Hosted OpenAI models are symmetric: queries and documents share one representation.
        return self._encode((text,), options)[0]

    def _encode(
        self,
        texts: Sequence[str],
        options: ResolvedEmbeddingOptions,
    ) -> tuple[BackendEmbedding, ...]:
        prepared: list[str] = []
        token_counts: list[int] = []
        truncated: list[bool] = []
        for index, text in enumerate(texts):
            # No local tokenizer is installed, so length limits use a character estimate.
            estimate = max(1, -(-len(text) // CHARACTERS_PER_TOKEN))
            was_truncated = estimate > options.max_tokens
            if was_truncated and not options.truncation:
                raise EmbeddingServiceError(
                    EmbeddingErrorCode.TEXT_TOO_LONG, input_index=index
                )
            prepared.append(text[: options.max_tokens * CHARACTERS_PER_TOKEN])
            token_counts.append(min(estimate, options.max_tokens))
            truncated.append(was_truncated)
        # Only the text-embedding-3 family can shorten vectors; ada-002 rejects the parameter.
        shortenable = self.settings.deployment.startswith("text-embedding-3")
        try:
            response = self.client.embeddings.create(
                model=self.settings.deployment,
                input=prepared,
                dimensions=options.dimensions if shortenable else omit,
            )
        except OpenAIError as error:
            # Provider messages can echo gateway details, so only a safe code leaves this layer.
            raise EmbeddingServiceError(EmbeddingErrorCode.BACKEND) from error
        data = sorted(response.data, key=lambda item: item.index)
        if len(data) != len(prepared):
            raise EmbeddingServiceError(EmbeddingErrorCode.OUTPUT)
        results: list[BackendEmbedding] = []
        for index, item in enumerate(data):
            try:
                vector = normalize_vector(item.embedding)
            except EmbeddingServiceError as error:
                raise EmbeddingServiceError(error.code, input_index=index) from error
            results.append(
                BackendEmbedding(
                    vector=vector,
                    token_count=token_counts[index],
                    truncated=truncated[index],
                )
            )
        return tuple(results)


class AzureOpenAIEmbeddingBackend:
    """Calls a hosted deployment; there is no local model to download or load."""

    def __init__(self, settings: AzureEmbeddingSettings) -> None:
        self.settings = settings
        self._client: AzureOpenAI | None = None

    def _get_client(self) -> AzureOpenAI:
        # Create the client lazily so a missing network never blocks API startup.
        if self._client is None:
            self._client = AzureOpenAI(
                api_key=self.settings.api_key.get_secret_value(),
                azure_endpoint=self.settings.endpoint.rstrip("/"),
                api_version=self.settings.api_version,
                timeout=self.settings.timeout_seconds,
                max_retries=self.settings.max_retries,
                http_client=DefaultHttpxClient(
                    verify=outbound_tls_verification(),
                    timeout=self.settings.timeout_seconds,
                ),
            )
        return self._client

    def get_capabilities(self) -> BackendCapabilities:
        return BackendCapabilities(
            backend_id=BACKEND_ID,
            model_id=self.settings.deployment,
            # The deployment name alone cannot detect a re-pointed model, so the operator versions it.
            model_revision=f"{self.settings.deployment}-{self.settings.model_version}",
            dimensions=self.settings.dimensions,
            max_input_tokens=MODEL_MAX_INPUT_TOKENS,
            ready=True,
            preprocessing_recipe="azure-openai-embeddings-symmetric-l2-v1",
        )

    @contextmanager
    def session(self) -> Iterator[EmbeddingSession]:
        yield AzureOpenAISession(
            self._get_client(), self.settings, self.get_capabilities()
        )
