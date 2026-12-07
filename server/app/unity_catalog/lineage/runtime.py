"""Legacy runtime lineage queries and operator outcomes, separate from SQL transport."""

from datetime import UTC, datetime
from typing import Literal

from app.unity_catalog.runtime_schemas import RuntimeLineageTestResult
from app.unity_catalog.statement_client import RuntimeQueryError, RuntimeSqlClient

COLUMNS = (
    "source_table_catalog",
    "source_table_schema",
    "source_table_name",
    "target_table_catalog",
    "target_table_schema",
    "target_table_name",
    "event_time",
)
# SQL structure is fixed; provider identifiers and dates never become SQL syntax.
WINDOW_QUERY = """SELECT DISTINCT source_table_catalog, source_table_schema, source_table_name,
 target_table_catalog, target_table_schema, target_table_name, event_time
 FROM system.access.table_lineage
 WHERE event_time >= :window_start AND event_time < :window_end
 AND source_table_name IS NOT NULL AND target_table_name IS NOT NULL
 ORDER BY event_time, source_table_catalog, source_table_schema, source_table_name,
 target_table_catalog, target_table_schema, target_table_name"""
TEST_QUERY = "SELECT event_time FROM system.access.table_lineage WHERE event_time >= :window_start LIMIT 1"
ACTIONS = "Check CAN USE on the SQL warehouse, USE CATALOG on system, USE SCHEMA on system.access and SELECT on system.access.table_lineage."
MESSAGES = {
    "authentication_failed": (
        "Databricks rejected the credential.",
        "Update the PAT and test again.",
    ),
    "permission_denied": ("Runtime lineage access was denied.", ACTIONS),
    "warehouse_error": (
        "The SQL warehouse could not execute the request.",
        "Verify the warehouse ID, availability and CAN USE permission.",
    ),
    "query_failed": (
        "The runtime lineage query failed.",
        ACTIONS + " Verify that lineage system tables are available.",
    ),
    "incomplete_results": (
        "The runtime lineage result was incomplete or exceeded the safety budget.",
        "Retry the retained window; review system-table volume and warehouse availability.",
    ),
    "timeout": (
        "The runtime lineage query timed out.",
        "Check the warehouse is available and retry.",
    ),
    "cancelled": (
        "Runtime lineage collection was cancelled.",
        "Review scan history before retrying.",
    ),
}
COLUMN_COLUMNS = (
    "source_table_catalog",
    "source_table_schema",
    "source_table_name",
    "source_column_name",
    "target_table_catalog",
    "target_table_schema",
    "target_table_name",
    "target_column_name",
    "event_time",
)
COLUMN_WINDOW_QUERY = """SELECT DISTINCT source_table_catalog, source_table_schema, source_table_name, source_column_name,
 target_table_catalog, target_table_schema, target_table_name, target_column_name, event_time
 FROM system.access.column_lineage
 WHERE event_time >= :window_start AND event_time < :window_end
 AND source_column_name IS NOT NULL AND target_column_name IS NOT NULL
 ORDER BY event_time, source_table_catalog, source_table_schema, source_table_name, source_column_name,
 target_table_catalog, target_table_schema, target_table_name, target_column_name"""
COLUMN_TEST_QUERY = "SELECT event_time FROM system.access.column_lineage WHERE event_time >= :window_start LIMIT 1"


def result_error(error: RuntimeQueryError) -> RuntimeLineageTestResult:
    # Connection tests and worker outcomes share the same controlled guidance.
    message, action = MESSAGES[error.code]
    return RuntimeLineageTestResult(
        success=False, code=error.code, message=message, action=action
    )


class RuntimeLineageSqlClient(RuntimeSqlClient):
    def query(
        self,
        start: datetime,
        end: datetime | None = None,
        *,
        kind: Literal["table", "column"] = "table",
    ) -> list[list[str | None]]:
        # Only provider-observed lineage system tables are queried; values remain bound timestamps.
        start = start.astimezone(UTC).replace(tzinfo=None) if start.tzinfo else start
        if end is not None:
            end = end.astimezone(UTC).replace(tzinfo=None) if end.tzinfo else end
            if end <= start:
                raise RuntimeQueryError("incomplete_results")
        parameters = [
            {
                "name": "window_start",
                "value": start.isoformat() + "Z",
                "type": "TIMESTAMP",
            }
        ]
        if end is not None:
            parameters.append(
                {
                    "name": "window_end",
                    "value": end.isoformat() + "Z",
                    "type": "TIMESTAMP",
                }
            )
        statement = (
            (COLUMN_TEST_QUERY if kind == "column" else TEST_QUERY)
            if end is None
            else (COLUMN_WINDOW_QUERY if kind == "column" else WINDOW_QUERY)
        )
        columns = (
            ("event_time",)
            if end is None
            else COLUMN_COLUMNS
            if kind == "column"
            else COLUMNS
        )
        return self.execute_rows(statement, parameters, expected_columns=columns)

    def test(
        self, start: datetime, *, table: bool = True, column: bool = True
    ) -> list[list[str | None]]:
        # Test each selected capability independently; an empty result confirms access without inventing an event.
        rows = []
        if table:
            rows.extend(self.query(start))
        if column:
            rows.extend(self.query(start, kind="column"))
        return rows
