"""Allowlisted SQL metadata extraction, complementary to REST structural discovery."""

from collections.abc import Iterator
from datetime import UTC, datetime

from app.connectors.base import MetadataConnector
from app.connectors.models import (
    ConnectionTestResult,
    DiscoveryBatch,
    DiscoveryScope,
)
from app.unity_catalog.sql_warehouse.client import DatabricksSqlClient

# SQL identifiers are application-owned constants; catalog values and windows are bound parameters.
INFORMATION_VIEWS = {
    "catalogs": ("catalog_name",),
    "schemata": ("catalog_name", "schema_name"),
    "tables": ("table_catalog", "table_schema", "table_name"),
    "columns": ("table_catalog", "table_schema", "table_name", "column_name"),
    "views": ("table_catalog", "table_schema", "table_name"),
    "table_constraints": (
        "table_catalog",
        "table_schema",
        "table_name",
        "constraint_name",
    ),
    "key_column_usage": (
        "table_catalog",
        "table_schema",
        "table_name",
        "constraint_name",
        "column_name",
    ),
    "referential_constraints": (
        "constraint_catalog",
        "constraint_schema",
        "constraint_name",
    ),
    "table_tags": ("catalog_name", "schema_name", "table_name", "tag_name"),
    "column_tags": (
        "catalog_name",
        "schema_name",
        "table_name",
        "column_name",
        "tag_name",
    ),
    "schema_tags": ("catalog_name", "schema_name", "tag_name"),
    "catalog_tags": ("catalog_name", "tag_name"),
    "table_privileges": (
        "table_catalog",
        "table_schema",
        "table_name",
        "grantee",
        "privilege_type",
    ),
    "schema_privileges": ("catalog_name", "schema_name", "grantee", "privilege_type"),
    "catalog_privileges": ("catalog_name", "grantee", "privilege_type"),
    "volumes": ("volume_catalog", "volume_schema", "volume_name"),
}


class DatabricksSqlWarehouseConnector(MetadataConnector):
    @property
    def connector_type(self) -> str:
        # Distinguish SQL operational evidence without creating another Source registration.
        return "databricks_sql_warehouse"

    @property
    def capabilities(self):
        # SQL supports read-only enrichment, not structural Asset insertion.
        from app.unity_catalog.connector.connector import UNITY_CATALOG_CAPABILITIES

        return UNITY_CATALOG_CAPABILITIES.model_copy(
            update={
                "supports_incremental_scan": True,
                "supports_primary_keys": True,
                "supports_foreign_keys": True,
            }
        )

    def __init__(
        self,
        *,
        client: DatabricksSqlClient,
        maximum_rows: int = 50000,
        timeout_seconds: int = 300,
    ):
        # One connector executes statements serially; the worker additionally serializes shared-warehouse use.
        self.client = client
        self.maximum_rows = maximum_rows
        self.timeout_seconds = timeout_seconds

    def close(self) -> None:
        # The SQL pool belongs to this extraction and cannot leak into another Source run.
        self.client.close()

    def context(self) -> list[dict[str, str | None]]:
        # Only execution-context functions are queried; no business rows or SQL parameter values are exposed.
        return self.client.execute(
            "SELECT current_user() AS current_user, current_catalog() AS current_catalog, current_schema() AS current_schema",
            maximum_rows=1,
            timeout_seconds=self.timeout_seconds,
        )

    def test_connection(self) -> ConnectionTestResult:
        # The browser receives accessibility only; run receipts retain a minimized execution-context summary.
        return ConnectionTestResult(
            success=len(self.context()) == 1, checked_at=datetime.now(UTC)
        )

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # SQL enrichment must never enter structural Asset insertion/reconciliation.
        raise NotImplementedError("Use SQL enrichment against existing REST Assets")
        yield

    def information_pages(
        self, view: str, catalog: str
    ) -> Iterator[list[dict[str, str | None]]]:
        # Complete bounded SQL pages are an alternative to signed external download links for large inventories.
        keys = INFORMATION_VIEWS[view]
        for offset in range(0, self.maximum_rows + 1, 500):
            if view == "referential_constraints":
                statement = f"SELECT r.*, t.table_catalog, t.table_schema, t.table_name, k.column_name, k.ordinal_position, u.table_catalog AS referenced_table_catalog, u.table_schema AS referenced_table_schema, u.table_name AS referenced_table_name, u.column_name AS referenced_column_name FROM system.information_schema.referential_constraints r JOIN system.information_schema.table_constraints t ON r.constraint_catalog=t.constraint_catalog AND r.constraint_schema=t.constraint_schema AND r.constraint_name=t.constraint_name LEFT JOIN system.information_schema.key_column_usage k ON t.constraint_catalog=k.constraint_catalog AND t.constraint_schema=k.constraint_schema AND t.constraint_name=k.constraint_name LEFT JOIN system.information_schema.key_column_usage u ON r.unique_constraint_catalog=u.constraint_catalog AND r.unique_constraint_schema=u.constraint_schema AND r.unique_constraint_name=u.constraint_name AND k.position_in_unique_constraint=u.ordinal_position WHERE t.table_catalog=:catalog ORDER BY t.table_catalog,t.table_schema,t.table_name,r.constraint_name,k.ordinal_position LIMIT 500 OFFSET {offset}"
            else:
                statement = f"SELECT * FROM system.information_schema.{view} WHERE {keys[0]} = :catalog ORDER BY {', '.join(keys)} LIMIT 500 OFFSET {offset}"
            rows = self.client.execute(
                statement,
                [{"name": "catalog", "value": catalog, "type": "STRING"}],
                maximum_rows=500,
                timeout_seconds=self.timeout_seconds,
            )
            if offset + len(rows) > self.maximum_rows:
                from app.unity_catalog.sql_warehouse.client import DatabricksSqlError

                raise DatabricksSqlError("incomplete_results")
            yield rows
            if len(rows) < 500:
                return

    def system_pages(
        self, phase: str, start: str, end: str, catalogs: list[str]
    ) -> Iterator[list[dict[str, str | None]]]:
        # Fixed, read-only system-table queries retain event context without inferring dependencies from SQL text.
        if phase != "audit":
            raise ValueError("Unknown system table")
        columns = "event_time, event_date, workspace_id, user_identity, service_name, action_name, request_id"
        extra = " AND service_name = 'unityCatalog'"
        if not catalogs:
            return
        scope_params = [
            {"name": f"catalog_{index}", "value": name, "type": "STRING"}
            for index, name in enumerate(catalogs)
        ]
        markers = ", ".join(":" + item["name"] for item in scope_params)
        columns += ", request_params['catalog_name'] AS catalog_name"
        extra += f" AND request_params['catalog_name'] IN ({markers})"
        order = "event_time, request_id, workspace_id, service_name, action_name, to_json(user_identity)"
        for offset in range(0, self.maximum_rows + 1, 500):
            rows = self.client.execute(
                f"SELECT {columns} FROM system.access.{phase} WHERE event_date >= DATE_SUB(CAST(:window_start AS DATE), 1) AND event_date <= DATE_ADD(CAST(:window_end AS DATE), 1) AND event_time >= :window_start AND event_time < :window_end{extra} ORDER BY {order} LIMIT 500 OFFSET {offset}",
                [
                    {"name": "window_start", "value": start + "Z", "type": "TIMESTAMP"},
                    {"name": "window_end", "value": end + "Z", "type": "TIMESTAMP"},
                ]
                + scope_params,
                maximum_rows=500,
                timeout_seconds=self.timeout_seconds,
            )
            if offset + len(rows) > self.maximum_rows:
                from app.unity_catalog.sql_warehouse.client import DatabricksSqlError

                raise DatabricksSqlError("incomplete_results")
            yield rows
            if len(rows) < 500:
                return
