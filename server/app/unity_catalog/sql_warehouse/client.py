"""Bounded read-only Statement Execution with named rows and complete chunk validation."""

import logging
import re
from datetime import UTC, datetime
from time import monotonic, sleep
from typing import cast

from app.unity_catalog.statement_client import RuntimeQueryError, RuntimeSqlClient


class DatabricksSqlError(Exception):
    # Provider responses never become log messages, API errors or saved diagnostics.
    def __init__(self, code: str):
        self.code = code
        Exception.__init__(self, code)


class DatabricksSqlClient(RuntimeSqlClient):
    """Reuse the authenticated, redacted workspace transport; callers supply only internal SELECT templates."""

    def execute(
        self,
        statement: str,
        parameters: list[dict[str, str]] | None = None,
        *,
        timeout_seconds: int = 300,
        maximum_rows: int = 500,
    ) -> list[dict[str, str | None]]:
        # Bounded SQL pages avoid inline-size assumptions and never fetch credential-bearing external result URLs.
        if not statement.lstrip().upper().startswith("SELECT ") or ";" in statement:
            raise ValueError("Only internal metadata SELECT statements are supported")
        self.deadline = monotonic() + timeout_seconds
        self.received_bytes = 0
        started_at = datetime.now(UTC)
        statement_id = None
        finished = False
        try:
            payload = self.request(
                "POST",
                "/api/2.0/sql/statements",
                {
                    "warehouse_id": self.warehouse,
                    "statement": statement,
                    "parameters": parameters or [],
                    "wait_timeout": "0s",
                    "on_wait_timeout": "CONTINUE",
                    "disposition": "INLINE",
                    "format": "JSON_ARRAY",
                    "row_limit": maximum_rows + 1,
                    "byte_limit": 16000000,
                },
            )
            value = payload.get("statement_id")
            if not isinstance(value, str) or not re.fullmatch(
                r"[a-zA-Z0-9-]{1,128}", value
            ):
                raise DatabricksSqlError("incomplete_results")
            statement_id = value
            while True:
                self.check()
                status = payload.get("status")
                if not isinstance(status, dict):
                    raise DatabricksSqlError("incomplete_results")
                state = status.get("state")
                if state == "SUCCEEDED":
                    break
                if state not in {"PENDING", "RUNNING"}:
                    error = status.get("error")
                    code = error.get("error_code") if isinstance(error, dict) else None
                    # Provider SQLSTATE wrappers vary; inspect only allowlisted categories and never expose their message.
                    detail = (
                        str(error.get("message", "")) if isinstance(error, dict) else ""
                    )
                    if any(
                        marker in detail
                        for marker in (
                            "TABLE_OR_VIEW_NOT_FOUND",
                            "SCHEMA_NOT_FOUND",
                            "CATALOG_NOT_FOUND",
                            "FEATURE_DISABLED",
                            "UNSUPPORTED_FEATURE",
                        )
                    ):
                        code = "TABLE_OR_VIEW_NOT_FOUND"
                    elif any(
                        marker in detail
                        for marker in ("PERMISSION_DENIED", "INSUFFICIENT_PERMISSIONS")
                    ):
                        code = "PERMISSION_DENIED"
                    # Optional metadata views vary by edition; absence is not a successful empty inventory.
                    category = (
                        "unavailable"
                        if code
                        in {
                            "TABLE_OR_VIEW_NOT_FOUND",
                            "SCHEMA_NOT_FOUND",
                            "CATALOG_NOT_FOUND",
                            "FEATURE_DISABLED",
                            "UNSUPPORTED_FEATURE",
                        }
                        else "permission_denied"
                        if code in {"PERMISSION_DENIED", "INSUFFICIENT_PERMISSIONS"}
                        else "cancelled"
                        if state == "CANCELED"
                        else "query_failed"
                    )
                    raise DatabricksSqlError(category)
                sleep(min(0.2, max(0, self.deadline - monotonic())))
                payload = self.read(f"/api/2.0/sql/statements/{statement_id}")
            manifest = payload.get("manifest")
            if not isinstance(manifest, dict) or manifest.get("truncated") is not False:
                raise DatabricksSqlError("incomplete_results")
            total, chunks = (
                manifest.get("total_row_count"),
                manifest.get("total_chunk_count"),
            )
            schema = manifest.get("schema")
            columns = schema.get("columns") if isinstance(schema, dict) else None
            if not isinstance(columns, list) or not columns:
                raise DatabricksSqlError("incomplete_results")
            names = [
                str(column["name"]).lower()
                for column in columns
                if isinstance(column, dict) and isinstance(column.get("name"), str)
            ]
            if len(names) != len(columns) or len(set(names)) != len(names):
                raise DatabricksSqlError("incomplete_results")
            if (
                type(total) is not int
                or not 0 <= total <= maximum_rows
                or type(chunks) is not int
                or not 0 <= chunks <= 1000
            ):
                raise DatabricksSqlError("incomplete_results")
            rows: list[dict[str, str | None]] = []
            result = payload.get("result")
            for index in range(chunks):
                self.check()
                if index:
                    result = self.read(
                        f"/api/2.0/sql/statements/{statement_id}/result/chunks/{index}"
                    )
                if (
                    not isinstance(result, dict)
                    or result.get("chunk_index") != index
                    or result.get("row_offset") != len(rows)
                    or result.get("external_links")
                ):
                    raise DatabricksSqlError("incomplete_results")
                next_index = result.get("next_chunk_index")
                if (next_index is not None and next_index != index + 1) or (
                    index == chunks - 1
                    and (
                        next_index is not None or result.get("next_chunk_internal_link")
                    )
                ):
                    raise DatabricksSqlError("incomplete_results")
                values = result.get("data_array")
                if not isinstance(values, list) or result.get("row_count") != len(
                    values
                ):
                    raise DatabricksSqlError("incomplete_results")
                for row in values:
                    if (
                        not isinstance(row, list)
                        or len(row) != len(names)
                        or any(v is not None and not isinstance(v, str) for v in row)
                    ):
                        raise DatabricksSqlError("incomplete_results")
                    rows.append(
                        dict(zip(names, cast(list[str | None], row), strict=True))
                    )
                    if len(rows) > maximum_rows:
                        raise DatabricksSqlError("incomplete_results")
            if len(rows) != total:
                raise DatabricksSqlError("incomplete_results")
            finished = True
            return rows
        finally:
            # Retain correlation-safe execution evidence without query text, scope values or credentials.
            logging.getLogger(__name__).info(
                "unity.sql_statement",
                extra={
                    "statement_id": statement_id,
                    "adapter": "databricks_sql_warehouse",
                    "submitted_at": started_at.isoformat(),
                    "completed_at": datetime.now(UTC).isoformat(),
                    "succeeded": finished,
                },
            )
            if statement_id and not finished:
                try:
                    self.request(
                        "POST",
                        f"/api/2.0/sql/statements/{statement_id}/cancel",
                        cleanup=True,
                    )
                except RuntimeQueryError:
                    pass

    def read(self, path: str) -> dict[str, object]:
        # Only idempotent status/chunk reads retry; an ambiguous statement submission is never duplicated.
        for attempt in range(3):
            try:
                return self.request("GET", path)
            except RuntimeQueryError as error:
                if error.code not in {"query_failed", "timeout"} or attempt == 2:
                    raise
                self.check()
                sleep(min(0.2 * 2**attempt, max(0, self.deadline - monotonic())))
        raise DatabricksSqlError("query_failed")
