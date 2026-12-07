"""Offline tests must never inherit the developer's paid provider credentials."""

import dotenv
import pytest


@pytest.fixture(autouse=True)
def isolate_generation_environment(monkeypatch):
    for name in (
        "MARKETPLACE_AGENT_PROVIDER",
        "MARKETPLACE_AGENT_MAX_RETRIES",
        "OPENAI_API_KEY",
        "OPENAI_MODEL",
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_ENDPOINT",
        "AZURE_OPENAI_MODEL",
        "AZURE_OPENAI_API_VERSION",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(dotenv, "load_dotenv", lambda *_args, **_kwargs: False)
