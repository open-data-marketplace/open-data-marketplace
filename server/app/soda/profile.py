"""Soda connection settings reuse Source System credential storage without discovery."""

from app.connectors.models import (
    ConnectorAuthenticationMode,
    ConnectorConfiguration,
)

PROFILE = ConnectorConfiguration(
    code="soda",
    name="Soda Data Cloud",
    source_types=["soda"],
    default_port=443,
    flow="configuration",
    credential_kind="username_password",
    authentication_modes=[
        ConnectorAuthenticationMode(
            code="api_key",
            label="API key",
            credential_kind="username_password",
        )
    ],
    credential_label="API Key Secret",
    protocol_label="HTTPS",
    connection_description=(
        "Use your Soda Cloud hostname, API Key ID and API Key Secret. "
        "Quality scans import evaluations for mapped catalogs."
    ),
    container_kinds=[],
    lineage_provider_selection=False,
)
