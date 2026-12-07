"""Soda connection adapter; physical discovery is excluded from quality collection."""

from collections.abc import Iterator
from datetime import UTC, datetime
from time import perf_counter

from pydantic import SecretStr, ValidationError

from app.connectors.base import MetadataConnector
from app.connectors.egress import require_source_destination
from app.connectors.errors import (
    ConnectorConfigurationError,
)
from app.connectors.models import (
    ConnectionTestResult,
    ConnectorCapabilities,
    DiscoveryBatch,
    DiscoveryScope,
)
from app.soda.client import SodaMetadataClient
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
)


class SodaMetadataConnector(MetadataConnector):
    @property
    def connector_type(self) -> str:
        return "soda"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        return ConnectorCapabilities(
            supports_connection_test=True,
            supports_catalogs=False,
            supports_schemas=False,
            supports_tables=False,
            supports_views=False,
            supports_columns=False,
            supports_primary_keys=False,
            supports_foreign_keys=False,
            supports_indexes=False,
            supports_comments=False,
            supports_row_count=False,
            supports_incremental_scan=False,
        )

    def __init__(
        self,
        configuration: SourceSystemConnectionRead,
        password: SecretStr,
        source_system_code: str,
    ) -> None:
        try:
            config = SourceSystemConnectionCreate.model_validate(
                configuration.model_dump(
                    include={
                        "connector_type",
                        "host",
                        "port",
                        "database_name",
                        "username",
                        "connection_options_json",
                        "ssl_mode",
                        "is_enabled",
                    }
                )
            )
        except ValidationError:
            raise ConnectorConfigurationError() from None
        if (
            config.connector_type != "soda"
            or not config.is_enabled
            or not password.get_secret_value().strip()
            or any(char in password.get_secret_value() for char in "\r\n")
        ):
            raise ConnectorConfigurationError()
        require_source_destination(config.host, config.port)
        self._host = config.host
        self._port = config.port
        self._api_key_id = config.username
        self._password = password

    def test_connection(self) -> ConnectionTestResult:
        # A single read-only page verifies API access without importing checks or dataset metadata.
        started = perf_counter()
        SodaMetadataClient(
            self._host, self._port, self._api_key_id, self._password
        ).probe()
        return ConnectionTestResult(
            success=True,
            checked_at=datetime.now(UTC).replace(tzinfo=None),
            latency_ms=(perf_counter() - started) * 1000,
            sanitized_message="Connected successfully",
        )

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Quality collection is a separate job; Soda must never discover physical Assets.
        raise ConnectorConfigurationError()
