"""New deployments need credentials, while blank optional slots retain validated defaults."""

from collections.abc import Callable

import pytest
from pydantic import BaseModel

from app.agent.settings import AgentSettings, agent_settings
from app.core import config
from app.core.environment import environment_value
from app.core.rate_limiting import RateLimitSettings, rate_limit_settings
from app.glossaries.excel.settings import ExcelSettings, excel_settings
from app.mcp.config import McpSettings, load_mcp_settings
from app.semantic_index.embedding.settings import (
    EmbeddingServiceSettings,
    embedding_service_settings,
)
from app.semantic_index.indexing.settings import WorkerSettings, worker_settings
from app.semantic_index.model_runtime.settings import (
    EmbeddingModelSettings,
    embedding_model_settings,
)
from app.semantic_index.retrieval.settings import RetrievalSettings, retrieval_settings
from app.semantic_index.vector_store.settings import (
    QdrantSettings,
    vector_store_settings,
)
from app.users.oidc_settings import AuthSettings, auth_settings

# Exercise each deployment loader, including independently started workers and model tooling.
LOADERS: list[tuple[Callable[[], BaseModel], type[BaseModel], str]] = [
    (config.database_settings, config.DatabaseSettings, "DB_"),
    (config.job_settings, config.JobSettings, "SYNC_"),
    (
        config.semantic_index_job_settings,
        config.SemanticIndexJobSettings,
        "SEMANTIC_INDEX_",
    ),
    (config.lineage_import_settings, config.LineageImportSettings, "LINEAGE_IMPORT_"),
    (excel_settings, ExcelSettings, "GLOSSARY_EXCEL_"),
    (load_mcp_settings, McpSettings, "MCP_"),
    (embedding_service_settings, EmbeddingServiceSettings, "EMBEDDING_SERVICE_"),
    (worker_settings, WorkerSettings, "SEMANTIC_"),
    (embedding_model_settings, EmbeddingModelSettings, "EMBEDDING_MODEL_"),
    (retrieval_settings, RetrievalSettings, "RETRIEVAL_"),
    (agent_settings, AgentSettings, "MARKETPLACE_AGENT_"),
    (auth_settings, AuthSettings, ""),
    (rate_limit_settings, RateLimitSettings, ""),
]


@pytest.mark.parametrize("blank", ["", " \t "])
@pytest.mark.parametrize(("loader", "model", "prefix"), LOADERS)
def test_blank_optional_settings_use_existing_defaults(
    monkeypatch: pytest.MonkeyPatch,
    blank: str,
    loader: Callable[[], BaseModel],
    model: type[BaseModel],
    prefix: str,
) -> None:
    # Compare absent and blank deployments without reloading a developer's local .env.
    for module in (
        "app.semantic_index.indexing.settings",
        "app.semantic_index.retrieval.settings",
        "app.semantic_index.model_runtime.settings",
    ):
        monkeypatch.setattr(f"{module}.load_dotenv", lambda *_args, **_kwargs: None)
    names = {prefix + field.upper() for field in model.model_fields}
    names.update(
        {
            "ENV",
            "SESSION_COOKIE_SECURE",
            "OPENAI_API_KEY",
            "OPENAI_MODEL",
            "AZURE_OPENAI_ENDPOINT",
            "AZURE_OPENAI_API_KEY",
            "AZURE_OPENAI_MODEL",
            "AZURE_OPENAI_API_VERSION",
            "EMBEDDING_MODEL_ID",
            "MARKETPLACE_BASE_URL",
            "RATE_LIMIT_REQUESTS_PER_MINUTE",
            "AUTH_RATE_LIMIT_REQUESTS_PER_MINUTE",
            "EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE",
            "GLOBAL_RATE_LIMIT_REQUESTS_PER_MINUTE",
        }
    )
    for name in names:
        monkeypatch.delenv(name, raising=False)
    agent_settings.cache_clear()
    retrieval_settings.cache_clear()
    try:
        expected = loader().model_dump()
        for name in names:
            monkeypatch.setenv(name, blank)
        agent_settings.cache_clear()
        retrieval_settings.cache_clear()
        assert loader().model_dump() == expected
    finally:
        agent_settings.cache_clear()
        retrieval_settings.cache_clear()


@pytest.mark.parametrize("blank", ["", " \t "])
def test_scalar_defaults_and_optional_vector_store(monkeypatch, blank):
    # Blank infrastructure slots neither disable TLS nor invent an integration endpoint.
    for name in (
        "ENV",
        "REGISTRATION_ENABLED",
        "VERIFY_TLS",
        "SESSION_COOKIE_SECURE",
        "LINEAGE_IMPORT_MAX_BYTES",
        "VECTOR_STORE_BACKEND",
        "QDRANT_URL",
        "DB_HOST",
        "DB_PORT",
    ):
        monkeypatch.setenv(name, blank)
    assert config.application_environment() == "DEVELOPMENT"
    assert config.registration_enabled() is True
    assert config.verify_tls() is True
    assert config.session_cookie_secure() is False
    assert config.lineage_import_max_bytes() == 2_000_000
    assert vector_store_settings() is None
    assert config.database_url().host == "127.0.0.1"
    assert config.database_url().port == 5432


@pytest.mark.parametrize("value", [None, "", " \t "])
@pytest.mark.parametrize(
    "name", ["DB_USER", "DB_PASSWORD", "DB_NAME", "ENCRYPTION_KEY"]
)
def test_required_values_have_no_fallback(monkeypatch, name, value):
    # Persistent identity and encryption must never silently change during setup or restart.
    for variable in ("DB_USER", "DB_PASSWORD", "DB_NAME"):
        monkeypatch.setenv(variable, "configured")
    monkeypatch.delenv(name, raising=False)
    if value is not None:
        monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match=f"{name} is required"):
        if name == "ENCRYPTION_KEY":
            config.encryption_key()
        else:
            config.database_url()


def test_supplied_credentials_are_preserved(monkeypatch):
    # Spaces inside a supplied password belong to the credential and must not be trimmed.
    monkeypatch.setenv("DB_PASSWORD", " secret with spaces ")
    assert config.database_url().password == " secret with spaces "
    assert environment_value("DB_PASSWORD") == " secret with spaces "


def test_blank_rate_limit_override_retains_tighter_base(monkeypatch):
    # Leaving category overrides blank must not loosen the operator's shared request budget.
    monkeypatch.setenv("RATE_LIMIT_REQUESTS_PER_MINUTE", "3")
    monkeypatch.setenv("AUTH_RATE_LIMIT_REQUESTS_PER_MINUTE", " ")
    monkeypatch.setenv("EXPENSIVE_RATE_LIMIT_REQUESTS_PER_MINUTE", "")
    settings = rate_limit_settings()
    assert settings.auth_requests_per_minute == 3
    assert settings.expensive_requests_per_minute == 3


def test_qdrant_blank_tuning_retains_transport_protection(monkeypatch):
    # A configured vector endpoint still uses bounded defaults when overrides are blank.
    for field in QdrantSettings.model_fields:
        monkeypatch.setenv(f"QDRANT_{field.upper()}", " ")
    monkeypatch.setenv("VECTOR_STORE_BACKEND", " ")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:6333")
    assert vector_store_settings() == QdrantSettings(url="http://127.0.0.1:6333")


@pytest.mark.parametrize(
    ("name", "loader"),
    [
        ("DB_READ_TIMEOUT_SECONDS", config.database_settings),
        ("SYNC_BATCH_SIZE", config.job_settings),
        ("MCP_MAX_SEARCH_LIMIT", load_mcp_settings),
        ("EMBEDDING_SERVICE_BATCH_SIZE", embedding_service_settings),
        ("SEMANTIC_WORKER_BATCH_SIZE", worker_settings),
        ("EMBEDDING_MODEL_DEVICE", embedding_model_settings),
        ("RETRIEVAL_MAX_LIMIT", retrieval_settings),
        ("MARKETPLACE_AGENT_PROVIDER", agent_settings),
        ("AUTH_MODE", auth_settings),
        ("RATE_LIMIT_REQUESTS_PER_MINUTE", rate_limit_settings),
    ],
)
def test_invalid_nonempty_overrides_are_not_defaulted(monkeypatch, name, loader):
    # Defaults must never hide mistyped settings or remove existing safety bounds.
    monkeypatch.setenv(name, "invalid-value")
    agent_settings.cache_clear()
    retrieval_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError):
            loader()
    finally:
        agent_settings.cache_clear()
        retrieval_settings.cache_clear()
