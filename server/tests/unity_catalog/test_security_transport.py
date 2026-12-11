"""Unity discovery enforces production transport policy before any source request."""

import pytest

from app.connectors.egress import SourceTransportDenied
from app.unity_catalog.configuration import (
    UnityCatalogConnectionOptions,
    validate_runtime_host,
)
from app.unity_catalog.connector.client import UnityCatalogRestClient


def test_anonymous_production_source_is_rejected_at_configuration(monkeypatch):
    # Anonymous metadata remains protected even though no bearer credential is transmitted.
    monkeypatch.setenv("ENV", "PRODUCTION")
    with pytest.raises(ValueError, match="require TLS"):
        validate_runtime_host(
            "catalog.example",
            UnityCatalogConnectionOptions(protocol="http", authentication="none"),
        )


def test_saved_http_source_is_rejected_before_network_setup(monkeypatch):
    # A historical source cannot evade the current policy by skipping the configuration form.
    monkeypatch.setenv("ENV", "PRODUCTION")
    with pytest.raises(SourceTransportDenied):
        UnityCatalogRestClient(
            "catalog.example",
            8080,
            "",
            timeout_seconds=5,
            protocol="http",
            authentication="none",
        )


def test_anonymous_https_source_remains_supported(monkeypatch):
    # TLS policy does not invent an authentication requirement for standalone catalogue providers.
    monkeypatch.setenv("ENV", "PRODUCTION")
    validate_runtime_host(
        "catalog.example",
        UnityCatalogConnectionOptions(protocol="https", authentication="none"),
    )
