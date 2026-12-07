from datetime import datetime
from types import GeneratorType
from typing import cast

import pytest
from pydantic import ValidationError

from app.connectors.base import MetadataConnector
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorError,
    ConnectorPermissionError,
)
from app.connectors.models import (
    ConnectionTestResult,
    ConnectorCapabilities,
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
    DiscoveryResult,
    DiscoveryScope,
)
from app.connectors.registry import ConnectorFactory, ConnectorRegistry

NOW = datetime.fromisoformat("2026-10-15T10:00:00")
CAPABILITIES = ConnectorCapabilities(
    supports_connection_test=True,
    supports_catalogs=True,
    supports_schemas=True,
    supports_tables=True,
    supports_views=True,
    supports_columns=True,
    supports_primary_keys=True,
    supports_foreign_keys=True,
    supports_indexes=True,
    supports_comments=True,
    supports_row_count=False,
    supports_incremental_scan=False,
)


class DummyConnector(MetadataConnector):
    @property
    def connector_type(self) -> str:
        return "test_connector"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        return CAPABILITIES

    def test_connection(self) -> ConnectionTestResult:
        return ConnectionTestResult(success=True, checked_at=NOW, latency_ms=2.5)

    def discover(self, scope: DiscoveryScope):
        yield DiscoveryBatch(
            assets=(
                DiscoveredAsset(
                    asset_type_code="table",
                    external_qualified_name="warehouse.sales.orders",
                    name="orders",
                ),
            ),
            is_complete=True,
        )


def test_connector_capabilities_and_connection_result_validate() -> None:
    result = ConnectionTestResult(
        success=True,
        checked_at=NOW,
        server_version="8.0",
        latency_ms=0,
    )
    assert result.success and result.latency_ms == 0
    assert CAPABILITIES.supports_indexes
    with pytest.raises(ValidationError):
        ConnectionTestResult(success=True, checked_at=NOW, latency_ms=-1)
    with pytest.raises(ValidationError):
        ConnectorCapabilities(
            **{
                **CAPABILITIES.model_dump(),
                "supports_tables": "yes",
                "unexpected": True,
            }
        )


def test_discovered_assets_validate_and_are_frozen() -> None:
    asset = DiscoveredAsset(
        asset_type_code="column",
        external_id="native-1",
        external_qualified_name="warehouse.sales.orders.id",
        name="id",
        attributes={"nullable": False, "ordinal_position": 1},
        metadata_json={"source_comment": "Identifier"},
        parent_external_qualified_name="warehouse.sales.orders",
    )
    assert asset.parent_relationship_type_code == "contains"
    assert asset.attributes["ordinal_position"] == 1
    with pytest.raises(ValidationError):
        asset.name = "changed"
    with pytest.raises(ValidationError):
        DiscoveredAsset(
            asset_type_code="Table",
            external_qualified_name="warehouse.sales.orders",
            name="orders",
        )
    with pytest.raises(ValidationError):
        DiscoveredAsset.model_validate(
            {
                "asset_type_code": "table",
                "external_qualified_name": "",
                "name": "orders",
                "unknown": "value",
            }
        )
    with pytest.raises(ValidationError):
        DiscoveredAsset.model_validate(
            {
                "asset_type_code": "column",
                "external_qualified_name": "warehouse.sales.orders.id",
                "name": "id",
                "attributes": {"bad": object()},
            }
        )


def test_discovered_relationship_requires_qualified_endpoints() -> None:
    edge = DiscoveredRelationship(
        relationship_type_code="contains",
        source_external_qualified_name="warehouse.sales.orders",
        target_external_qualified_name="warehouse.sales.orders.id",
        metadata_json={"ordinal_position": 1},
    )
    assert edge.metadata_json == {"ordinal_position": 1}
    with pytest.raises(ValidationError):
        DiscoveredRelationship(
            relationship_type_code="contains",
            source_external_qualified_name="",
            target_external_qualified_name="warehouse.sales.orders.id",
        )


def test_discovery_scope_is_normalized_and_rejects_duplicate_names() -> None:
    scope = DiscoveryScope.model_validate(
        {
            "databases": ["warehouse"],
            "schemas": ["sales"],
            "include_columns": False,
            "include_indexes": False,
        }
    )
    assert scope.databases == ("warehouse",)
    assert not scope.include_columns
    with pytest.raises(ValidationError):
        DiscoveryScope.model_validate({"databases": ["warehouse", "warehouse"]})
    with pytest.raises(ValidationError):
        DiscoveryScope.model_validate({"schemas": [""]})
    with pytest.raises(ValidationError):
        DiscoveryScope.model_validate({"unknown": "value"})
    with pytest.raises(ValidationError):
        scope.include_tables = False


def test_batches_and_discovery_result_are_immutable_and_validate_counts() -> None:
    batch = DiscoveryBatch.model_validate(
        {
            "assets": [
                {
                    "asset_type_code": "table",
                    "external_qualified_name": "warehouse.sales.orders",
                    "name": "orders",
                }
            ],
            "warnings": ["Some metadata was unavailable"],
            "is_complete": False,
        }
    )
    assert isinstance(batch.assets, tuple)
    assert batch.assets[0].name == "orders"
    with pytest.raises(ValidationError):
        batch.is_complete = True
    with pytest.raises(ValidationError):
        DiscoveryBatch.model_validate({"is_complete": "yes"})
    with pytest.raises(ValidationError):
        DiscoveryResult(
            connector_type="mysql",
            started_at=NOW,
            completed_at=datetime.fromisoformat("2026-10-15T09:00:00"),
            assets_discovered=-1,
            complete=False,
        )
    result = DiscoveryResult(
        connector_type="mysql",
        started_at=NOW,
        completed_at=NOW,
        assets_discovered=10,
        tables_discovered=4,
        columns_discovered=6,
        warnings=("One view was skipped",),
        complete=False,
    )
    assert result.assets_discovered == 10
    assert result.tables_discovered == 4
    assert result.warnings == ("One view was skipped",)


def test_connector_interface_yields_batches_lazily() -> None:
    connector = DummyConnector()
    batches = connector.discover(DiscoveryScope())
    assert isinstance(batches, GeneratorType)
    assert connector.connector_type == "test_connector"
    assert connector.capabilities == CAPABILITIES
    assert connector.test_connection().success
    assert next(batches).assets[0].name == "orders"


def test_registry_resolves_factory_and_passes_constructor_options() -> None:
    registry = ConnectorRegistry()
    registry.register("test_connector", lambda *, marker: DummyConnector())
    connector = registry.create("test_connector", marker="synthetic")
    assert isinstance(connector, DummyConnector)
    assert registry.registered_types() == ("test_connector",)
    assert registry.create("test_connector", marker="second").connector_type == (
        "test_connector"
    )


@pytest.mark.parametrize(
    "connector_type",
    ["unknown", "MySQL", "", "mysql://reader:synthetic-password@host"],
)
def test_registry_rejects_unknown_or_invalid_codes_without_echoing_input(
    connector_type: str,
) -> None:
    registry = ConnectorRegistry()
    with pytest.raises(ConnectorConfigurationError) as error:
        registry.create(connector_type)
    assert str(error.value) == ConnectorConfigurationError.user_message
    assert not connector_type or connector_type not in str(error.value)


def test_registry_rejects_duplicates_bad_factories_and_type_mismatches() -> None:
    registry = ConnectorRegistry()
    registry.register("test_connector", DummyConnector)
    with pytest.raises(ConnectorConfigurationError):
        registry.register("test_connector", DummyConnector)
    with pytest.raises(ConnectorConfigurationError):
        registry.register("invalid!", DummyConnector)
    # Deliberately model an untyped caller to exercise register's runtime guard.
    invalid_factory = cast(ConnectorFactory, object())
    with pytest.raises(ConnectorConfigurationError):
        registry.register("bad_factory", invalid_factory)
    registry.register("other_connector", DummyConnector)
    with pytest.raises(ConnectorConfigurationError):
        registry.create("other_connector")


@pytest.mark.parametrize(
    "error_type",
    [
        ConnectorError,
        ConnectorConfigurationError,
        ConnectorAuthenticationError,
        ConnectorConnectionError,
        ConnectorPermissionError,
        ConnectorDiscoveryError,
    ],
)
def test_connector_errors_have_safe_fixed_user_messages(error_type) -> None:
    error = error_type()
    assert str(error) == error.user_message
    assert "synthetic-password" not in str(error)
    with pytest.raises(error_type) as caught:
        raise error
    assert caught.value.user_message == str(caught.value)


def test_discovery_only_connector_cannot_implicitly_enable_missing_detection() -> None:
    registry = ConnectorRegistry()
    registry.register("test_connector", DummyConnector)
    with pytest.raises(ConnectorConfigurationError):
        registry.create_sync_policy(
            "test_connector",
            source_system_code="source",
            scope=DiscoveryScope(),
            options={},
        )
