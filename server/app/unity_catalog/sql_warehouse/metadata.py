"""Warehouse metadata extraction for the shared durable Unity discovery pipeline."""

from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, datetime
from typing import cast
from urllib.parse import quote

import httpx2 as httpx
from pydantic import SecretStr

from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorCancelledError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorPermissionError,
    ConnectorTimeoutError,
)
from app.core.outbound_http import outbound_tls_context
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.sql_warehouse.client import (
    DatabricksSqlClient,
    DatabricksSqlError,
)
from app.unity_catalog.statement_client import RuntimeQueryError

# Structural scans request only fields that enter the common metadata model; optional governance remains independent.
_METADATA_PROJECTIONS = {
    "catalogs": "catalog_name,comment",
    "schemata": "catalog_name,schema_name,comment",
    "tables": "table_catalog,table_schema,table_name,table_type,comment,created,last_altered,data_source_format",
    "columns": "table_catalog,table_schema,table_name,column_name,ordinal_position,full_data_type,data_type,is_nullable,comment,numeric_precision,numeric_scale",
    "volumes": "volume_catalog,volume_schema,volume_name,volume_type,comment",
}

_IDENTITY_CACHE_LIMIT = 1000
_IDENTITY_VALUE_LIMIT = 700

_IDENTITY_FIELDS = (
    "id",
    "catalog_id",
    "schema_id",
    "table_id",
    "metastore_id",
    "volume_id",
)


class _BorrowedSqlTransport(httpx.BaseTransport):
    # Statement clients keep private deadlines and buffers while their reader owns the reusable connection pool.
    def __init__(self, owner: httpx.BaseTransport):
        self.owner = owner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        # Reuse connections only within this reader; workspace credentials remain on each statement request.
        return self.owner.handle_request(request)

    def close(self) -> None:
        # Completing one statement must not close connections used by another statement from the same reader.
        pass


@dataclass
class _IdentityIndex:
    # This bounded, reader-local cache never supplies metadata enumeration or absence authority.
    rows: dict[str, dict[str, object]] = dataclass_field(default_factory=dict)
    cursor: str | None = None
    tokens: set[str] = dataclass_field(default_factory=set)
    exhausted: bool = False
    row_count: int = 0


class NativeMetadataReader(UnityCatalogRestClient):
    """SQL supplies inventory and metadata; REST supplies opaque identities and file access."""

    def __init__(
        self,
        host: str,
        port: int,
        password: SecretStr,
        options: UnityCatalogConnectionOptions,
        cancelled: Callable[[], bool] | None,
        connection_timeout: int = 10,
        *,
        catalogs: tuple[str, ...] | None = None,
    ):
        # Each catalog worker owns its transport; statement deadlines are never shared across threads.
        super().__init__(
            host,
            port,
            password.get_secret_value(),
            timeout_seconds=connection_timeout,
            is_cancelled=cancelled,
        )
        self.host, self.port, self.password = host, port, password
        self.options, self.cancelled = options, cancelled
        self.catalogs = catalogs
        # A catalog quantum reuses SQL connections without sharing mutable statement execution state.
        self._sql_transport: httpx.BaseTransport = httpx.HTTPTransport(
            verify=outbound_tls_context(), trust_env=False
        )
        self._identity_indexes: dict[
            tuple[str, str | None, str | None], _IdentityIndex
        ] = {}

    @property
    def verifies_table_columns(self) -> bool:
        # Native Columns come from SQL; REST identity reads must never replace their structure or identity.
        return False

    def close(self) -> None:
        # Discovery owns both pools and releases them on success, cancellation, failure or quantum yield.
        try:
            self._sql_transport.close()
        finally:
            super().close()

    def _identity_batch(
        self,
        operation: str,
        catalog: str | None,
        schema: str | None,
        names: set[str],
        *,
        fresh: bool = False,
    ) -> dict[str, dict[str, object]]:
        # REST contributes positive opaque identities only; SQL remains the inventory and metadata authority.
        if operation not in {"catalogs", "schemas", "tables"} or not names:
            return {}
        key = (operation, catalog, schema)
        # Only the current population for each operation survives; previous schemas cannot accumulate for a whole Source.
        self._identity_indexes = {
            scope: value
            for scope, value in self._identity_indexes.items()
            if scope == key or scope[0] != operation
        }
        if fresh:
            # A new enumeration must observe recreated provider objects instead of reusing a prior positive assertion.
            self._identity_indexes.pop(key, None)
        index = self._identity_indexes.setdefault(key, _IdentityIndex())
        limit = min(self.options.sql_maximum_rows, _IDENTITY_CACHE_LIMIT)
        query: dict[str, str | int | bool] = {
            "max_results": 1000 if operation == "catalogs" else 100
        }
        if catalog is not None:
            query["catalog_name"] = catalog
        if schema is not None:
            query["schema_name"] = schema
        if operation == "tables":
            query["omit_columns"] = True
        while not index.exhausted and not names.issubset(index.rows):
            if index.cursor:
                query["page_token"] = index.cursor
            try:
                payload = self._get("/api/2.1/unity-catalog/" + operation, query)
            except (ConnectorPermissionError, ConnectorDiscoveryError):
                # A restricted or unavailable listing must retain the previous exact-name identity lookup.
                index.rows.clear()
                index.exhausted = True
                break
            entries = payload.get(operation)
            if not isinstance(entries, list) or any(
                not isinstance(entry, dict) or not isinstance(entry.get("name"), str)
                for entry in entries
            ):
                index.rows.clear()
                index.exhausted = True
                break
            for entry in entries[: max(0, limit - index.row_count)]:
                name = cast(str, entry["name"])
                identity = {
                    field: entry[field] for field in _IDENTITY_FIELDS if field in entry
                }
                if len(name) > _IDENTITY_VALUE_LIMIT or any(
                    value is not None
                    and (
                        not isinstance(value, str)
                        or not value.strip()
                        or len(value) > _IDENTITY_VALUE_LIMIT
                    )
                    for value in identity.values()
                ):
                    # Oversized or malformed identity-only entries retain exact detail lookup without growing the cache.
                    continue
                native_key = {
                    "catalogs": "catalog_id",
                    "schemas": "schema_id",
                    "tables": "table_id",
                }[operation]
                native_id = identity.get(native_key, identity.get("id"))
                if not isinstance(native_id, str) or not native_id.strip():
                    # Listings with names but no object ID cannot replace an identity-bearing detail response.
                    continue
                if operation == "tables" and not identity.get("metastore_id"):
                    # Preserve the table's metastore fence when a compact listing omits it.
                    continue
                if name in index.rows and index.rows[name] != identity:
                    # Ambiguous provider identities cannot be joined to otherwise valid SQL metadata.
                    raise ConnectorDiscoveryError()
                index.rows[name] = identity
            index.row_count += len(entries)
            cursor = payload.get("next_page_token")
            if cursor and (not isinstance(cursor, str) or cursor in index.tokens):
                # An unusable cursor cannot certify absence or trap the scan in an identity-only loop.
                index.rows.clear()
                index.exhausted = True
                break
            index.cursor = cast(str | None, cursor) or None
            if index.cursor:
                index.tokens.add(index.cursor)
            index.exhausted = (
                not index.cursor
                or index.row_count >= limit
                or len(index.tokens) >= (limit + 99) // 100
            )
        return {name: index.rows[name] for name in names if name in index.rows}

    def query(self, statement: str, parameters: list[dict[str, str]]):
        # A fresh statement client isolates cancellation, result limits and buffers for every page.
        client = DatabricksSqlClient(
            self.host,
            self.port,
            self.password,
            self.options,
            is_cancelled=self.cancelled or (lambda: False),
            transport=_BorrowedSqlTransport(self._sql_transport),
        )
        # Statement submissions, polls and chunks share the same budget as identity reads.
        client.before_request = self.before_request
        try:
            return client.execute(
                statement,
                parameters,
                maximum_rows=500,
                timeout_seconds=self.options.sql_statement_timeout_seconds,
            )
        except (DatabricksSqlError, RuntimeQueryError) as error:
            # SQL failures retain the shared scan's actionable categories and never trigger REST discovery fallback.
            if error.code == "authentication_failed":
                raise ConnectorAuthenticationError() from None
            if error.code == "permission_denied":
                raise ConnectorPermissionError() from None
            if error.code == "timeout":
                raise ConnectorTimeoutError() from None
            if error.code == "cancelled":
                raise ConnectorCancelledError() from None
            if error.code == "warehouse_error":
                raise ConnectorConnectionError() from None
            raise ConnectorDiscoveryError() from None
        finally:
            client.close()

    def pages(
        self,
        operation: str,
        catalog: str | None = None,
        schema: str | None = None,
        *,
        include_columns: bool = True,
    ):
        # Legacy and staged execution use the same SQL extraction without a REST listing fallback.
        token = None
        while True:
            rows, token = self.read_page(
                operation,
                catalog=catalog,
                schema=schema,
                token=token,
                include_columns=include_columns,
            )
            yield from rows
            if token is None:
                return

    def list_catalogs(self, *, max_results: int = 0):
        # Setup and legacy scans can enumerate SQL-visible catalogs using the normal connector interface.
        return self.pages("catalogs")

    def list_schemas(self, catalog_name: str, *, max_results: int = 0):
        # Schema enumeration remains warehouse-native outside durable discovery too.
        return self.pages("schemas", catalog_name)

    def list_tables(
        self,
        catalog_name: str,
        schema_name: str,
        *,
        include_columns: bool,
        max_results: int = 0,
    ):
        # Legacy scans retain the caller's column collection choice.
        return self.pages(
            "tables", catalog_name, schema_name, include_columns=include_columns
        )

    def prepare_schema_batch(self, catalog: str, schemas: list[str]) -> None:
        # Only the scheduler's already admitted namespaces may share this reader-local SQL window.
        names = tuple(dict.fromkeys(schemas[:20]))
        self._schema_batch = (catalog, names) if len(names) > 1 else None
        self._batch_rows: dict[str, list[dict[str, str | None]]] = {}

    def _read_schema_batch(self, catalog: str, schema: str):
        # A filled window has unknown remainder; retain independent namespace reads without claiming coverage.
        scope = getattr(self, "_schema_batch", None)
        if scope is None or scope[0] != catalog or schema not in scope[1]:
            return None
        if not self._batch_rows:
            parameters = [{"name": "catalog", "value": catalog, "type": "STRING"}]
            parameters.extend(
                {"name": f"schema_{i}", "value": name, "type": "STRING"}
                for i, name in enumerate(scope[1])
            )
            markers = ",".join(":" + p["name"] for p in parameters[1:])
            limit = min(500, self.options.sql_maximum_rows)
            pending: dict[str, list[dict[str, str | None]]] = {}
            ready = False
            try:
                for view, ordering in (
                    ("tables", "table_schema,table_name"),
                    ("columns", "table_schema,table_name,ordinal_position"),
                ):
                    rows = self.query(
                        f"SELECT {_METADATA_PROJECTIONS[view]} FROM system.information_schema.{view} WHERE table_catalog=:catalog AND table_schema IN ({markers}) ORDER BY {ordering} LIMIT {limit} OFFSET 0",
                        parameters,
                    )
                    if len(rows) >= limit or any(
                        row.get("table_catalog") != catalog
                        or row.get("table_schema") not in scope[1]
                        for row in rows
                    ):
                        return None
                    if view == "columns":
                        # Columns outside the admitted table set cannot establish a complete structural population.
                        tables = {
                            (table.get("table_schema"), table.get("table_name"))
                            for table in pending["tables"]
                        }
                        if any(
                            (row.get("table_schema"), row.get("table_name"))
                            not in tables
                            for row in rows
                        ):
                            return None
                    pending[view] = rows
                # Publish only a fully validated pair; no sibling may observe a table-only cache after a timeout.
                self._batch_rows = pending
                ready = True
            except (ConnectorPermissionError, ConnectorDiscoveryError):
                # A batch failure cannot poison healthy siblings: retain their independent SQL extraction and receipts.
                return None
            finally:
                if not ready:
                    # Timeouts, cancellation and all other failures also discard partial results before propagating.
                    self._schema_batch = None
                    self._batch_rows.clear()
        return (
            [
                row
                for row in self._batch_rows["tables"]
                if row["table_schema"] == schema
            ],
            [
                row
                for row in self._batch_rows["columns"]
                if row["table_schema"] == schema
            ],
        )

    def read_page(
        self,
        operation: str,
        *,
        catalog: str | None = None,
        schema: str | None = None,
        token: str | None = None,
        include_columns: bool = True,
    ) -> tuple[list[dict[str, object]], str | None]:
        # Only fixed information-schema views are executable; scope names remain bound values.
        definitions = {
            "catalogs": ("catalogs", "catalog_name", None),
            "schemas": ("schemata", "schema_name", "catalog_name"),
            "tables": ("tables", "table_name", "table_catalog"),
            "volumes": ("volumes", "volume_name", "volume_catalog"),
        }
        if operation not in definitions or (
            token is not None and not token.isdecimal()
        ):
            raise ConnectorConfigurationError()
        view, name_key, catalog_key = definitions[operation]
        offset = int(token or "0")
        if offset >= self.options.sql_maximum_rows:
            raise ConnectorDiscoveryError()
        # The final namespace page must fit the remaining configured budget, including non-round limits.
        page_size = min(
            500 if operation == "catalogs" else 50,
            self.options.sql_maximum_rows - offset,
        )
        conditions: list[str] = []
        parameters: list[dict[str, str]] = []
        if operation == "catalogs" and self.catalogs is not None:
            # Narrow explicit request scope before fetching identities for unrelated visible namespaces.
            parameters.extend(
                {"name": f"scope_catalog_{index}", "value": name, "type": "STRING"}
                for index, name in enumerate(self.catalogs)
            )
            conditions.append(
                "catalog_name IN ("
                + ",".join(":" + parameter["name"] for parameter in parameters)
                + ")"
                if parameters
                else "1=0"
            )
        if catalog_key:
            if catalog is None:
                raise ConnectorConfigurationError()
            conditions.append(f"{catalog_key}=:catalog")
            parameters.append({"name": "catalog", "value": catalog, "type": "STRING"})
        if operation in {"tables", "volumes"}:
            if schema is None:
                raise ConnectorConfigurationError()
            schema_key = "table_schema" if operation == "tables" else "volume_schema"
            conditions.append(f"{schema_key}=:schema")
            parameters.append({"name": "schema", "value": schema, "type": "STRING"})
        where = " WHERE " + " AND ".join(conditions) if conditions else ""
        batch = (
            self._read_schema_batch(catalog, schema)
            if operation == "tables"
            and catalog is not None
            and schema is not None
            and include_columns
            else None
        )
        rows = (
            batch[0][offset : offset + page_size]
            if batch is not None
            else self.query(
                f"SELECT {_METADATA_PROJECTIONS[view]} FROM system.information_schema.{view}{where} ORDER BY {name_key} LIMIT {page_size} OFFSET {offset}",
                parameters,
            )
        )
        if len(rows) > page_size:
            raise ConnectorDiscoveryError()
        result: list[dict[str, object]] = []
        column_rows: list[dict[str, str | None]] = batch[1] if batch is not None else []
        if operation == "tables" and include_columns and rows and batch is None:
            # Collect columns for this bounded table page together, avoiding one warehouse statement per table.
            names = [row[name_key] for row in rows]
            if any(name is None for name in names):
                raise ConnectorDiscoveryError()
            bound_names = [
                {"name": f"table_{i}", "value": str(name), "type": "STRING"}
                for i, name in enumerate(names)
            ]
            markers = ",".join(":" + param["name"] for param in bound_names)
            for start in range(0, self.options.sql_maximum_rows, 500):
                # A filled final budget is incomplete evidence, not permission to fetch or accept extra columns.
                column_page_size = min(500, self.options.sql_maximum_rows - start)
                page = self.query(
                    # Keep typed column facts and observation identity without transferring unused provider fields.
                    f"SELECT {_METADATA_PROJECTIONS['columns']} FROM system.information_schema.columns WHERE table_catalog=:catalog AND table_schema=:schema AND table_name IN ({markers}) ORDER BY table_name,ordinal_position LIMIT {column_page_size} OFFSET {start}",
                    parameters + bound_names,
                )
                if len(page) > column_page_size:
                    raise ConnectorDiscoveryError()
                column_rows.extend(page)
                if len(page) < column_page_size:
                    break
            else:
                raise ConnectorDiscoveryError()
        identities = self._identity_batch(
            operation,
            catalog,
            schema,
            {str(row[name_key]) for row in rows if row.get(name_key)},
            fresh=offset == 0,
        )
        for row in rows:
            name = row[name_key]
            if not name:
                raise ConnectorDiscoveryError()
            item: dict[str, object] = {"name": name, "comment": row.get("comment")}
            parts = [part for part in (catalog, schema, name) if part is not None]
            # REST is used solely for provider identity, never to populate SQL metadata or discover missing rows.
            identity = identities.get(name)
            if identity is None:
                # SQL-visible names omitted from a REST listing still receive the original exact lookup.
                identity = self._get(
                    "/api/2.1/unity-catalog/"
                    + operation
                    + "/"
                    + quote(".".join(parts), safe=""),
                    {},
                )
            for field in _IDENTITY_FIELDS:
                if field in identity:
                    item[field] = identity[field]
            if operation == "tables":
                item["table_type"] = row.get("table_type") or "UNKNOWN"
                item["data_source_format"] = row.get("data_source_format")
                for source, target in [
                    ("created", "created_at"),
                    ("last_altered", "updated_at"),
                ]:
                    if value := row.get(source):
                        # Preserve explicit provider offsets; only timezone-free SQL timestamps inherit UTC.
                        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
                        if instant.tzinfo is None:
                            instant = instant.replace(tzinfo=UTC)
                        item[target] = int(instant.timestamp() * 1000)
                if include_columns:
                    # Some deployed views expose zero-based ordinals; normalize the complete table's sequence once.
                    ordinal_base = (
                        0
                        if any(
                            c["table_name"] == name and c.get("ordinal_position") == "0"
                            for c in column_rows
                        )
                        else 1
                    )
                    # Column endpoints remain attached to their exact case-sensitive table name.
                    item["columns"] = [
                        {
                            "name": c["column_name"],
                            "type_text": c.get("full_data_type") or c.get("data_type"),
                            "type_name": c.get("data_type"),
                            "nullable": {"YES": True, "NO": False}.get(
                                c.get("is_nullable") or ""
                            ),
                            "position": int(ordinal) - ordinal_base
                            if (ordinal := c.get("ordinal_position")) is not None
                            else None,
                            "comment": c.get("comment"),
                            # SQL numeric facets are independent of REST's zero placeholders.
                            **{
                                target: int(value)
                                for source, target in (
                                    ("numeric_precision", "type_precision"),
                                    ("numeric_scale", "type_scale"),
                                )
                                if (value := c.get(source)) is not None
                                and value.isdecimal()
                            },
                        }
                        for c in column_rows
                        if c["table_name"] == name
                    ]
            if operation == "volumes":
                item["volume_type"] = row.get("volume_type")
            result.append(item)
        return result, str(offset + page_size) if len(rows) == page_size else None
