"""Databricks SQL lineage queries, independent of metadata enrichment."""

from collections.abc import Iterator

from app.unity_catalog.sql_warehouse.client import DatabricksSqlClient


class DatabricksSqlLineageAdapter:
    def __init__(
        self,
        client: DatabricksSqlClient,
        *,
        maximum_rows: int = 50000,
        timeout_seconds: int = 300,
    ):
        # Lineage windows retain their own limits even when sharing a statement transport.
        self.client = client
        self.maximum_rows = maximum_rows
        self.timeout_seconds = timeout_seconds

    def system_pages(
        self, phase: str, start: str, end: str, catalogs: list[str]
    ) -> Iterator[list[dict[str, str | None]]]:
        # Fixed, read-only system-table queries retain event context without inferring dependencies from SQL text.
        if phase not in {"table_lineage", "column_lineage"}:
            raise ValueError("Unknown system table")
        if not catalogs:
            return
        scope_params = [
            {"name": f"catalog_{index}", "value": name, "type": "STRING"}
            for index, name in enumerate(catalogs)
        ]
        markers = ", ".join(":" + item["name"] for item in scope_params)
        extra = f" AND source_table_catalog IN ({markers}) AND target_table_catalog IN ({markers})"
        keys = [
            "event_time",
            "source_table_catalog",
            "source_table_schema",
            "source_table_name",
            "target_table_catalog",
            "target_table_schema",
            "target_table_name",
            "workspace_id",
            "entity_type",
            "entity_id",
            "event_id",
        ]
        if phase == "column_lineage":
            keys += ["source_column_name", "target_column_name"]
        order = ", ".join(keys)
        for offset in range(0, self.maximum_rows + 1, 500):
            rows = self.client.execute(
                f"SELECT * FROM system.access.{phase} WHERE event_date >= DATE_SUB(CAST(:window_start AS DATE), 1) AND event_date <= DATE_ADD(CAST(:window_end AS DATE), 1) AND event_time >= :window_start AND event_time < :window_end{extra} ORDER BY {order} LIMIT 500 OFFSET {offset}",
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
