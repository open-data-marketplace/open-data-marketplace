"""Generic bounded Databricks Statement Execution transport, polling and complete result chunks."""

import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from time import monotonic, sleep
from typing import Literal

import httpx2 as httpx
from pydantic import SecretStr

from app.connectors.egress import SourceDestinationDenied, require_source_destination
from app.connectors.http_logs import private_source_http_logs
from app.core.outbound_http import outbound_tls_context
from app.unity_catalog.configuration import (
    UnityCatalogConnectionOptions,
    validate_runtime_host,
)

ErrorCode = Literal[
    "authentication_failed",
    "permission_denied",
    "warehouse_error",
    "query_failed",
    "incomplete_results",
    "timeout",
    "cancelled",
]


class RuntimeQueryError(Exception):
    def __init__(self, code: ErrorCode):
        # Provider bodies, SQL text, endpoint names and authorization headers never escape as errors.
        self.code: ErrorCode = code
        super().__init__("Databricks statement execution: " + code)


class RuntimeSqlClient:
    def __init__(
        self,
        host: str,
        port: int,
        token: SecretStr,
        options: UnityCatalogConnectionOptions,
        *,
        is_cancelled: Callable[[], bool] = lambda: False,
        timeout_seconds: float = 90,
        transport: httpx.BaseTransport | None = None,
    ):
        # SQL uses exactly the saved workspace transport; OSS and anonymous endpoints cannot opt in.
        validate_runtime_host(host, options)
        try:
            require_source_destination(host, port)
        except SourceDestinationDenied:
            raise RuntimeQueryError("permission_denied") from None
        if (
            options.protocol != "https"
            or options.authentication != "bearer"
            or not options.sql_warehouse_id
            or not token.get_secret_value()
        ):
            raise ValueError(
                "Statement execution requires a Databricks HTTPS connection and warehouse"
            )
        self.before_request: Callable[[float], None] | None = None
        self.received_bytes = 0
        self.warehouse = options.sql_warehouse_id
        self.deadline = monotonic() + timeout_seconds
        self.cancelled = is_cancelled
        self.client = httpx.Client(
            base_url=f"https://{host}:{port}",
            headers={"Authorization": f"Bearer {token.get_secret_value()}"},
            verify=outbound_tls_context(),
            follow_redirects=False,
            trust_env=False,
            transport=transport,
        )

    def close(self) -> None:
        # Release the separate SQL transport even when metadata import already completed.
        self.client.close()

    def check(self) -> None:
        # Every poll and chunk respects the worker's live ownership/cancellation fence.
        if self.cancelled():
            raise RuntimeQueryError("cancelled")
        if monotonic() >= self.deadline:
            raise RuntimeQueryError("timeout")

    @private_source_http_logs()
    def request(
        self,
        method: str,
        path: str,
        body: dict[str, object] | None = None,
        *,
        cleanup: bool = False,
    ) -> dict[str, object]:
        # Construct only same-origin Statement API paths; never follow returned external result URLs.
        if path != "/api/2.0/sql/statements" and not path.startswith(
            "/api/2.0/sql/statements/"
        ):
            raise RuntimeQueryError("query_failed")
        if not cleanup:
            self.check()
            # Metadata adapters can share the source's provider budget without putting scope rules in this transport.
            if self.before_request is not None:
                self.before_request(self.deadline)
                self.check()
        try:
            with self.client.stream(
                method,
                path,
                json=body,
                timeout=2
                if cleanup
                else min(10, max(0.01, self.deadline - monotonic())),
            ) as response:
                if response.status_code >= 300:
                    raise RuntimeQueryError(
                        "authentication_failed"
                        if response.status_code == 401
                        else "permission_denied"
                        if response.status_code == 403
                        else "warehouse_error"
                        if response.status_code in {400, 404}
                        else "query_failed"
                    )
                content = bytearray()
                for part in response.iter_bytes():
                    if not cleanup:
                        if method == "POST" and path == "/api/2.0/sql/statements":
                            # Retain an accepted statement ID before handling cancellation, so cleanup can stop provider work.
                            if monotonic() >= self.deadline:
                                raise RuntimeQueryError("timeout")
                        else:
                            self.check()
                    self.received_bytes += len(part)
                    if self.received_bytes > 32 * 1024 * 1024:
                        raise RuntimeQueryError("incomplete_results")
                    content.extend(part)
                    if len(content) > 16 * 1024 * 1024:
                        raise RuntimeQueryError("incomplete_results")
                import json

                data = json.loads(content)
                if not isinstance(data, dict):
                    raise RuntimeQueryError("incomplete_results")
                return data
        except httpx.TimeoutException:
            raise RuntimeQueryError("timeout") from None
        except (httpx.HTTPError, ValueError):
            raise RuntimeQueryError("query_failed") from None

    @contextmanager
    def _statement(
        self, statement: str, options: dict[str, object]
    ) -> Iterator[tuple[str, dict[str, object]]]:
        # Share polling and cancellation between metadata reads and contract view DDL.
        statement_id = None
        finished = False
        try:
            payload = self.request(
                "POST",
                "/api/2.0/sql/statements",
                {
                    "warehouse_id": self.warehouse,
                    "statement": statement,
                    "wait_timeout": "0s",
                    "disposition": "INLINE",
                    "format": "JSON_ARRAY",
                    **options,
                },
            )
            value = payload.get("statement_id")
            if not isinstance(value, str) or not re.fullmatch(
                r"[a-zA-Z0-9-]{1,128}", value
            ):
                raise RuntimeQueryError("incomplete_results")
            statement_id = value
            # Pending warehouse work must finish within the same cancellation and deadline budget.
            while True:
                self.check()
                status = payload.get("status")
                if not isinstance(status, dict):
                    raise RuntimeQueryError("incomplete_results")
                state = status.get("state")
                if state == "SUCCEEDED":
                    break
                if state not in {"PENDING", "RUNNING"}:
                    error = status.get("error")
                    code = error.get("error_code") if isinstance(error, dict) else None
                    raise RuntimeQueryError(
                        "permission_denied"
                        if code in {"PERMISSION_DENIED", "INSUFFICIENT_PERMISSIONS"}
                        else "warehouse_error"
                        if code
                        in {
                            "WAREHOUSE_NOT_FOUND",
                            "WAREHOUSE_UNAVAILABLE",
                            "INVALID_PARAMETER_VALUE",
                        }
                        else "cancelled"
                        if state == "CANCELED"
                        else "query_failed"
                    )
                sleep(min(0.2, max(0, self.deadline - monotonic())))
                payload = self.request("GET", f"/api/2.0/sql/statements/{statement_id}")
            yield statement_id, payload
            finished = True
        finally:
            if statement_id and not finished:
                try:
                    # Best-effort remote cancellation cannot hide the original query/ownership failure.
                    self.request(
                        "POST",
                        f"/api/2.0/sql/statements/{statement_id}/cancel",
                        cleanup=True,
                    )
                except RuntimeQueryError:
                    pass

    def execute_view_ddl(self, statement: str) -> None:
        # Contract deployment supplies compiled DDL and verifies the stored view separately.
        with self._statement(statement, {}):
            pass

    def execute_rows(
        self,
        statement: str,
        parameters: list[dict[str, str]] | None = None,
        *,
        expected_columns: tuple[str, ...],
        maximum_rows: int = 10000,
    ) -> list[list[str | None]]:
        # Domain adapters supply the SELECT and named result contract; transport proves complete bounded delivery.
        if not statement.lstrip().upper().startswith("SELECT ") or ";" in statement:
            raise ValueError("Only internal metadata SELECT statements are supported")
        with self._statement(
            statement,
            {
                "parameters": parameters or [],
                "row_limit": maximum_rows + 1,
                "byte_limit": 16000000,
            },
        ) as (statement_id, payload):
            # A success flag alone cannot certify a complete, untruncated set of result chunks.
            manifest = payload.get("manifest")
            if not isinstance(manifest, dict) or manifest.get("truncated") is not False:
                raise RuntimeQueryError("incomplete_results")
            total, chunks = (
                manifest.get("total_row_count"),
                manifest.get("total_chunk_count"),
            )
            schema = manifest.get("schema")
            fields = schema.get("columns") if isinstance(schema, dict) else None
            expected = expected_columns
            if not isinstance(fields, list) or [
                f.get("name") for f in fields if isinstance(f, dict)
            ] != list(expected):
                raise RuntimeQueryError("incomplete_results")
            if (
                type(total) is not int
                or not 0 <= total <= maximum_rows
                or type(chunks) is not int
                or not 0 <= chunks <= 1000
            ):
                raise RuntimeQueryError("incomplete_results")
            result = payload.get("result")
            rows: list[list[str | None]] = []
            for index in range(chunks):
                self.check()
                if index:
                    result = self.request(
                        "GET",
                        f"/api/2.0/sql/statements/{statement_id}/result/chunks/{index}",
                    )
                if (
                    not isinstance(result, dict)
                    or result.get("chunk_index") != index
                    or result.get("row_offset") != len(rows)
                    or result.get("external_links")
                ):
                    raise RuntimeQueryError("incomplete_results")
                next_index = result.get("next_chunk_index")
                next_link = result.get("next_chunk_internal_link")
                if (next_index is not None and next_index != index + 1) or (
                    index == chunks - 1 and (next_index is not None or next_link)
                ):
                    raise RuntimeQueryError("incomplete_results")
                values = result.get("data_array")
                if not isinstance(values, list) or result.get("row_count") != len(
                    values
                ):
                    raise RuntimeQueryError("incomplete_results")
                for row in values:
                    if (
                        not isinstance(row, list)
                        or len(row) != len(expected)
                        or any(v is not None and not isinstance(v, str) for v in row)
                    ):
                        raise RuntimeQueryError("incomplete_results")
                    rows.append(row)
                    if len(rows) > maximum_rows:
                        raise RuntimeQueryError("incomplete_results")
            if len(rows) != total or (chunks == 0 and total != 0):
                raise RuntimeQueryError("incomplete_results")
            return rows
