"""Factory registry for connector implementations."""

import logging
from collections.abc import Callable
from importlib import import_module
from threading import RLock
from typing import Any

from pydantic import JsonValue, TypeAdapter, ValidationError

from app.connectors.base import MetadataConnector, SyncPolicy
from app.connectors.errors import ConnectorConfigurationError
from app.connectors.lineage import LineageCapability
from app.connectors.models import ConnectorConfiguration, ConnectorType, DiscoveryScope

ConnectorFactory = Callable[..., MetadataConnector]
SyncPolicyFactory = Callable[[str, DiscoveryScope, dict[str, JsonValue]], SyncPolicy]
_CONNECTOR_TYPE = TypeAdapter(ConnectorType)
logger = logging.getLogger(__name__)
_driver_warning_states: set[tuple[str, str]] = set()
_driver_warning_lock = RLock()


def _record_driver_availability(
    module: str, *, available: bool, reason: str, driver: str | None = None
) -> None:
    # Expected missing dependencies need one actionable warning per outage, not a traceback per Asset.
    key = (module, reason)
    with _driver_warning_lock:
        if available:
            _driver_warning_states.discard(key)
        elif key not in _driver_warning_states:
            _driver_warning_states.add(key)
            logger.warning(
                "event=connector_driver_unavailable module=%s reason=%s driver=%s",
                module,
                reason,
                driver or "unspecified",
            )


def _validate_connector_type(connector_type: str) -> str:
    try:
        return _CONNECTOR_TYPE.validate_python(connector_type, strict=True)
    except ValidationError:
        raise ConnectorConfigurationError() from None


class ConnectorRegistry:
    def __init__(self) -> None:
        self._factories: dict[str, ConnectorFactory] = {}
        self._sync_policies: dict[str, SyncPolicyFactory] = {}
        self._configurations: dict[str, ConnectorConfiguration] = {}
        self._lineage_capabilities: dict[str, Callable[[], LineageCapability]] = {}
        self._lock = RLock()

    def register(
        self,
        connector_type: str,
        factory: ConnectorFactory,
        *,
        sync_policy_factory: SyncPolicyFactory | None = None,
        configuration: ConnectorConfiguration | None = None,
        lineage_capability_factory: Callable[[], LineageCapability] | None = None,
    ) -> None:
        code = _validate_connector_type(connector_type)
        if not callable(factory) or (
            sync_policy_factory is not None and not callable(sync_policy_factory)
        ):
            raise ConnectorConfigurationError()
        with self._lock:
            # A profile owns its source aliases; overlapping registrations cannot choose authentication by order.
            if configuration is not None and (
                configuration.code != code
                or any(
                    set(configuration.source_types) & set(profile.source_types)
                    for profile in self._configurations.values()
                )
            ):
                raise ConnectorConfigurationError()
            if code in self._factories:
                raise ConnectorConfigurationError()
            self._factories[code] = factory
            if lineage_capability_factory is not None:
                self._lineage_capabilities[code] = lineage_capability_factory
            if configuration is not None:
                self._configurations[code] = configuration
            if sync_policy_factory is not None:
                self._sync_policies[code] = sync_policy_factory

    def create_sync_policy(
        self,
        connector_type: str,
        *,
        source_system_code: str,
        scope: DiscoveryScope,
        options: dict[str, JsonValue],
    ) -> SyncPolicy:
        code = _validate_connector_type(connector_type)
        with self._lock:
            factory = self._sync_policies.get(code)
        if factory is None:
            raise ConnectorConfigurationError()
        policy = factory(source_system_code, scope, options)
        if not isinstance(policy, SyncPolicy):
            raise ConnectorConfigurationError()
        return policy

    def create(self, connector_type: str, **kwargs: Any) -> MetadataConnector:
        code = _validate_connector_type(connector_type)
        with self._lock:
            factory = self._factories.get(code)
        if factory is None:
            raise ConnectorConfigurationError() from None
        connector = factory(**kwargs)
        if not isinstance(connector, MetadataConnector) or (
            connector.connector_type != code
        ):
            raise ConnectorConfigurationError() from None
        return connector

    def configurations(self) -> list[ConnectorConfiguration]:
        # Configuration screens use adapter-owned metadata rather than a second connector registry.
        return list(self._configurations.values())

    def configuration(self, code: str) -> ConnectorConfiguration | None:
        # Stored source aliases resolve to their registered connector without leaking credentials.
        profile = next(
            (
                value
                for value in self._configurations.values()
                if code in value.source_types
            ),
            None,
        )
        if profile is None:
            return None
        # Preserve the adapter contract while naming the selected Source variant accurately in detail pages.
        choice = next(
            (choice for choice in profile.source_type_choices if choice.value == code),
            None,
        )
        return (
            profile.model_copy(update={"name": choice.label})
            if choice is not None
            else profile
        )

    def lineage_capability(self, source_type: str) -> LineageCapability:
        # Aliases and optional lineage support belong to registrations, not HTTP routes or shared scan logic.
        profile = self.configuration(source_type)
        factory = self._lineage_capabilities.get(
            profile.code if profile else source_type
        )
        return factory() if factory is not None else LineageCapability()

    def registered_types(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._factories))


def _driver_available(module_name: str) -> bool:
    # A missing Python package or native library disables only its own source options.
    try:
        import_module(module_name)
    except ImportError:
        _record_driver_availability(
            module_name, available=False, reason="import_failed"
        )
        return False
    # Keep probing so installing or repairing a driver becomes visible without a stale availability cache.
    _record_driver_availability(module_name, available=True, reason="import_failed")
    return True


def _sql_server_available() -> bool:
    # Importing pyodbc alone does not establish that the required SQL Server driver is installed.
    if not _driver_available("pyodbc"):
        return False
    import pyodbc

    from app.connectors.sql_server.configuration import DRIVER

    try:
        available = DRIVER in pyodbc.drivers()
    except pyodbc.Error:
        _record_driver_availability(
            "pyodbc", available=False, reason="driver_enumeration_failed"
        )
        return False
    # Python binding recovery and native-driver recovery are independent conditions.
    _record_driver_availability(
        "pyodbc", available=True, reason="driver_enumeration_failed"
    )
    _record_driver_availability(
        "pyodbc", available=available, reason="native_driver_missing", driver=DRIVER
    )
    return available


def create_default_registry() -> ConnectorRegistry:
    # Advertise and execute only connectors whose drivers can load on this backend host.
    registry = ConnectorRegistry()
    if _driver_available("httpx2"):
        from app.soda.connector import SodaMetadataConnector
        from app.soda.profile import PROFILE as SODA_PROFILE

        registry.register("soda", SodaMetadataConnector, configuration=SODA_PROFILE)
    mysql_available = _driver_available("mysql.connector")
    if mysql_available:
        from app.connectors.mysql import MySQLMetadataConnector
        from app.connectors.mysql.lineage import (
            capability as mysql_lineage_capability,
        )
        from app.connectors.mysql.mapping import MySQLSyncPolicy
        from app.connectors.mysql.profile import PROFILE as MYSQL_PROFILE

        registry.register(
            "mysql",
            MySQLMetadataConnector,
            sync_policy_factory=MySQLSyncPolicy,
            configuration=MYSQL_PROFILE,
            lineage_capability_factory=mysql_lineage_capability,
        )
    if _driver_available("httpx"):
        from app.unity_catalog.connector import UnityCatalogMetadataConnector
        from app.unity_catalog.connector.lineage import unity_lineage_capability
        from app.unity_catalog.connector.mapping import UnityCatalogSyncPolicy
        from app.unity_catalog.connector.profile import PROFILE as UNITY_PROFILE

        registry.register(
            "unity_catalog",
            UnityCatalogMetadataConnector,
            sync_policy_factory=UnityCatalogSyncPolicy,
            configuration=UNITY_PROFILE,
            lineage_capability_factory=unity_lineage_capability,
        )
        from app.unity_catalog.sql_warehouse.connector import (
            DatabricksSqlWarehouseConnector,
        )

        registry.register("databricks_sql_warehouse", DatabricksSqlWarehouseConnector)
    if _driver_available("psycopg"):
        from app.connectors.postgresql.connector import PostgreSQLMetadataConnector
        from app.connectors.postgresql.lineage import (
            capability as postgresql_lineage_capability,
        )
        from app.connectors.postgresql.mapping import PostgreSQLSyncPolicy
        from app.connectors.postgresql.profile import PROFILE as POSTGRESQL_PROFILE

        registry.register(
            "postgresql",
            PostgreSQLMetadataConnector,
            sync_policy_factory=PostgreSQLSyncPolicy,
            configuration=POSTGRESQL_PROFILE,
            lineage_capability_factory=postgresql_lineage_capability,
        )
    if _driver_available("pyodbc"):
        from app.connectors.odbc.connector import ODBCMetadataConnector
        from app.connectors.odbc.mapping import ODBCSyncPolicy
        from app.connectors.odbc.profile import PROFILE as ODBC_PROFILE

        registry.register(
            "odbc",
            ODBCMetadataConnector,
            sync_policy_factory=ODBCSyncPolicy,
            configuration=ODBC_PROFILE,
        )
    if _sql_server_available():
        from app.connectors.sql_server.connector import SQLServerMetadataConnector
        from app.connectors.sql_server.lineage import (
            capability as sql_server_lineage_capability,
        )
        from app.connectors.sql_server.mapping import SQLServerSyncPolicy
        from app.connectors.sql_server.profile import PROFILE as SQLSERVER_PROFILE

        registry.register(
            "sql_server",
            SQLServerMetadataConnector,
            sync_policy_factory=SQLServerSyncPolicy,
            configuration=SQLSERVER_PROFILE,
            lineage_capability_factory=sql_server_lineage_capability,
        )
    if _driver_available("oracledb"):
        from app.connectors.oracle.connector import OracleMetadataConnector
        from app.connectors.oracle.lineage import (
            capability as oracle_lineage_capability,
        )
        from app.connectors.oracle.mapping import OracleSyncPolicy
        from app.connectors.oracle.profile import PROFILE as ORACLE_PROFILE

        registry.register(
            "oracle",
            OracleMetadataConnector,
            sync_policy_factory=OracleSyncPolicy,
            configuration=ORACLE_PROFILE,
            lineage_capability_factory=oracle_lineage_capability,
        )
    if _driver_available("duckdb"):
        from app.connectors.duckdb_quack.connector import (
            DuckDBQuackMetadataConnector,
        )
        from app.connectors.duckdb_quack.lineage import (
            capability as duckdb_quack_lineage_capability,
        )
        from app.connectors.duckdb_quack.mapping import DuckDBQuackSyncPolicy
        from app.connectors.duckdb_quack.profile import PROFILE as DUCKDB_PROFILE

        registry.register(
            "duckdb",
            DuckDBQuackMetadataConnector,
            sync_policy_factory=DuckDBQuackSyncPolicy,
            configuration=DUCKDB_PROFILE,
            lineage_capability_factory=duckdb_quack_lineage_capability,
        )
    if mysql_available:
        from app.connectors.mariadb.connector import MariaDBMetadataConnector
        from app.connectors.mariadb.lineage import (
            capability as mariadb_lineage_capability,
        )
        from app.connectors.mariadb.mapping import MariaDBSyncPolicy
        from app.connectors.mariadb.profile import PROFILE as MARIADB_PROFILE

        registry.register(
            "mariadb",
            MariaDBMetadataConnector,
            sync_policy_factory=MariaDBSyncPolicy,
            configuration=MARIADB_PROFILE,
            lineage_capability_factory=mariadb_lineage_capability,
        )
    if _driver_available("pymongo"):
        from app.connectors.mongodb.connector import MongoDBMetadataConnector
        from app.connectors.mongodb.lineage import (
            capability as mongodb_lineage_capability,
        )
        from app.connectors.mongodb.mapping import MongoDBSyncPolicy
        from app.connectors.mongodb.profile import PROFILE as MONGODB_PROFILE

        registry.register(
            "mongodb",
            MongoDBMetadataConnector,
            sync_policy_factory=MongoDBSyncPolicy,
            configuration=MONGODB_PROFILE,
            lineage_capability_factory=mongodb_lineage_capability,
        )
    return registry
