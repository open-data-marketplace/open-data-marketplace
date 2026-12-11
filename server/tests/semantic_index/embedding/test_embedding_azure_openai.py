"""The hosted embedding backend must behave like any other backend without calling the network."""

import asyncio
from types import SimpleNamespace

import pytest
from openai import APIConnectionError, Omit

from app.semantic_index.embedding.azure_openai import (
    AzureEmbeddingSettings,
    AzureOpenAIEmbeddingBackend,
    azure_embedding_settings,
)
from app.semantic_index.embedding.errors import EmbeddingServiceError
from app.semantic_index.embedding.factory import create_embedding_service
from app.semantic_index.embedding.service import LocalEmbeddingService
from app.semantic_index.embedding.settings import EmbeddingServiceSettings

ENV = {
    "AZURE_OPENAI_ENDPOINT": "https://gateway.example",
    "AZURE_OPENAI_API_KEY": "secret-key-value",
}


class FakeEmbeddings:
    def __init__(self, dims: int = 4, fail: bool = False) -> None:
        self.dims, self.fail, self.calls = dims, fail, []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail:
            raise APIConnectionError(request=None)  # type: ignore[arg-type]
        data = [
            SimpleNamespace(index=i, embedding=[3.0, 4.0] + [0.0] * (self.dims - 2))
            for i in reversed(range(len(kwargs["input"])))
        ]
        return SimpleNamespace(data=data)


def make(dims: int = 4, **fake_args):
    settings = azure_embedding_settings(
        {**ENV, "EMBEDDING_AZURE_DIMENSIONS": str(dims)}
    )
    backend = AzureOpenAIEmbeddingBackend(settings)
    fake = FakeEmbeddings(dims, **fake_args)
    backend._client = SimpleNamespace(embeddings=fake)  # type: ignore[assignment]
    service = LocalEmbeddingService(
        backend, EmbeddingServiceSettings(backend="azure_openai", max_input_tokens=100)
    )
    return service, fake


def test_settings_fall_back_to_generation_gateway_and_allow_overrides() -> None:
    """Embeddings reuse the gateway credentials but can be pointed elsewhere."""
    settings = azure_embedding_settings(ENV)
    assert settings.deployment == "text-embedding-3-small"
    assert settings.dimensions == 1536
    override = azure_embedding_settings(
        {**ENV, "EMBEDDING_AZURE_DEPLOYMENT": "text-embedding-3-large"}
    )
    assert override.deployment == "text-embedding-3-large"
    assert "secret-key-value" not in repr(settings)


def test_missing_credentials_are_a_configuration_error() -> None:
    with pytest.raises(EmbeddingServiceError, match="configuration"):
        azure_embedding_settings({})


def test_documents_keep_order_and_are_unit_vectors() -> None:
    service, fake = make()
    result = asyncio.run(service.embed_documents(["a", "b"]))
    assert len(result.embeddings) == 2
    assert result.embeddings[0].vector[:2] == pytest.approx((0.6, 0.8))
    assert result.backend_id == "azure_openai"
    assert result.model_revision == "text-embedding-3-small-1"
    assert fake.calls[0]["dimensions"] == 4


def test_query_has_no_instruction_prefix() -> None:
    service, fake = make()
    asyncio.run(service.embed_query("find sales data"))
    assert fake.calls[0]["input"] == ["find sales data"]


def test_ada_deployment_does_not_send_dimensions() -> None:
    settings = azure_embedding_settings(
        {**ENV, "EMBEDDING_AZURE_DEPLOYMENT": "text-embedding-ada-002"}
    )
    assert isinstance(settings, AzureEmbeddingSettings)
    backend = AzureOpenAIEmbeddingBackend(settings.model_copy(update={"dimensions": 4}))
    fake = FakeEmbeddings()
    backend._client = SimpleNamespace(embeddings=fake)  # type: ignore[assignment]
    service = LocalEmbeddingService(
        backend, EmbeddingServiceSettings(backend="azure_openai", max_input_tokens=100)
    )
    asyncio.run(service.embed_documents(["a"]))
    assert isinstance(fake.calls[0]["dimensions"], Omit)


def test_provider_failure_is_sanitized() -> None:
    service, _ = make(fail=True)
    with pytest.raises(EmbeddingServiceError, match="Embedding inference failed"):
        asyncio.run(service.embed_documents(["a"]))


def test_wrong_dimension_is_rejected() -> None:
    service, fake = make()
    fake.dims = 6
    with pytest.raises(EmbeddingServiceError):
        asyncio.run(service.embed_documents(["a"]))


def test_factory_selects_hosted_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    service = create_embedding_service(
        EmbeddingServiceSettings(backend="azure_openai", max_input_tokens=100),
        None,  # type: ignore[arg-type]
    )
    assert isinstance(service.backend, AzureOpenAIEmbeddingBackend)  # type: ignore[attr-defined]


def test_hosted_model_registration_is_idempotent_and_mismatch_safe() -> None:
    """Re-provisioning reuses the registry row; a changed shape is refused."""
    from unittest.mock import MagicMock, patch

    from app.semantic_index import registration as script

    info = asyncio.run(make()[0].get_info())
    row = MagicMock(id=7, embedding_dimensions=info.dimensions, provider="azure_openai")
    row.distance_metric = script.SemanticDistanceMetric.COSINE
    with (
        patch.object(script.repository, "get_model_configuration", return_value=row),
        patch.object(script.repository, "activate_model_configuration") as activate,
    ):
        assert script.register_hosted_model(MagicMock(), info) == 7
        activate.assert_called_once()
        row.embedding_dimensions = 99
        with pytest.raises(script.ModelError):
            script.register_hosted_model(MagicMock(), info)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://gateway.example",
        "https://user:password@gateway.example",
        "https://gateway.example?key=value",
        "https://gateway.example#fragment",
    ],
)
def test_hosted_embedding_endpoint_requires_safe_https(endpoint):
    # Credentials and catalogue content may only leave through a validated HTTPS endpoint.
    with pytest.raises(EmbeddingServiceError):
        azure_embedding_settings({**ENV, "EMBEDDING_AZURE_ENDPOINT": endpoint})
