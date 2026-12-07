"""Automatic indexing still requires configured providers and local download consent."""

import os
from pathlib import Path

import pytest
from dotenv import dotenv_values

from app.semantic_index.embedding.errors import EmbeddingServiceError
from app.semantic_index.embedding.settings import embedding_service_settings
from app.semantic_index.indexing import settings as indexing_settings
from app.semantic_index.indexing.settings import worker_settings
from app.semantic_index.model_runtime import settings as runtime_settings
from app.semantic_index.model_runtime.settings import embedding_model_settings
from app.semantic_index.vector_store.settings import vector_store_settings


def test_development_semantic_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    """A basic installation starts without indexing, vectors or downloaded models."""
    # A developer's private deployment settings must not change the example's contract.
    prefixes = ("EMBEDDING_", "SEMANTIC_", "QDRANT_", "VECTOR_STORE_")
    for key in list(os.environ):
        if key.startswith(prefixes):
            monkeypatch.delenv(key)
    monkeypatch.setattr(
        indexing_settings, "load_dotenv", lambda *_args, **_kwargs: False
    )
    monkeypatch.setattr(
        runtime_settings, "load_dotenv", lambda *_args, **_kwargs: False
    )
    values = dotenv_values(Path(__file__).resolve().parents[3] / ".env.example")
    for key, value in values.items():
        if value is not None and key.startswith(prefixes):
            monkeypatch.setenv(key, value)
    model = embedding_model_settings()
    vector = vector_store_settings()
    assert not worker_settings().indexing_enabled
    assert model.revision is None
    assert not model.download_enabled and model.local_files_only
    assert vector is None
    assert embedding_service_settings().normalize is True


@pytest.mark.parametrize("value", ["true", "True", "1"])
def test_environment_normalization_enabled(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """Normal dotenv boolean values preserve the required unit-vector contract."""
    monkeypatch.setenv("EMBEDDING_SERVICE_NORMALIZE", value)
    assert embedding_service_settings().normalize is True


@pytest.mark.parametrize("value", ["false", "0", "invalid"])
def test_environment_cannot_disable_normalization(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    """Reject settings that would produce incompatible vector magnitudes."""
    monkeypatch.setenv("EMBEDDING_SERVICE_NORMALIZE", value)
    with pytest.raises(EmbeddingServiceError, match="configuration"):
        embedding_service_settings()
