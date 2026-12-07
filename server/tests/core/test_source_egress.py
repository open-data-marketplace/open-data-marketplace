"""Verify the same destination policy applies to API and worker transports."""

import pytest
from pydantic import SecretStr

from app.connectors.egress import (
    SourceDestinationDenied,
    require_source_destination,
    source_egress_policy,
)
from app.soda.client import SodaMetadataClient
from app.unity_catalog.connector.client import UnityCatalogRestClient


def test_production_receives_no_implicit_source_destinations(monkeypatch):
    # Deployments grant Source connectivity explicitly, while existing local development still works.
    monkeypatch.delenv("SOURCE_EGRESS_ALLOWLIST", raising=False)
    monkeypatch.setenv("ENV", "DEVELOPMENT")
    require_source_destination("warehouse.example", 443)
    monkeypatch.setenv("ENV", "PRODUCTION")
    with pytest.raises(SourceDestinationDenied):
        require_source_destination("warehouse.example", 443)


def test_source_egress_approves_only_exact_endpoints(monkeypatch):
    # DNS case and IPv6 spelling are normalized. Ports and DSN names remain exact.
    monkeypatch.setenv(
        "SOURCE_EGRESS_ALLOWLIST",
        '["WAREHOUSE.example:443","[2001:db8::1]:5432","odbc:ReportingDSN"]',
    )
    require_source_destination("warehouse.example", 443)
    require_source_destination("2001:0db8::1", 5432)
    require_source_destination("ReportingDSN", 1, odbc=True)
    for host, port in (("warehouse.example", 444), ("other.example", 443)):
        with pytest.raises(SourceDestinationDenied):
            require_source_destination(host, port)
    with pytest.raises(SourceDestinationDenied):
        require_source_destination("reportingdsn", 1, odbc=True)


@pytest.mark.parametrize("raw", ['["*.example:443"]', '["example:0"]', '"example:443"'])
def test_invalid_source_egress_configuration_fails_closed(monkeypatch, raw):
    # Malformed configuration is an operator error and never expands the approved destinations.
    monkeypatch.setenv("SOURCE_EGRESS_ALLOWLIST", raw)
    with pytest.raises(RuntimeError, match="Invalid SOURCE_EGRESS_ALLOWLIST"):
        source_egress_policy()


def test_source_http_transports_refuse_unapproved_destinations(monkeypatch):
    # These transports cover draft API tests and saved worker reads without opening sockets here.
    monkeypatch.setenv("SOURCE_EGRESS_ALLOWLIST", "[]")
    with pytest.raises(SourceDestinationDenied):
        UnityCatalogRestClient("warehouse.example", 443, "fixture", timeout_seconds=5)
    with pytest.raises(SourceDestinationDenied):
        SodaMetadataClient("soda.example", 443, "fixture", SecretStr("fixture"))
