"""Small synchronous client for the Unity Catalog REST API."""

import json
import logging
import re
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from time import monotonic, sleep
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import Request

import httpx2 as httpx
from pydantic import ValidationError

from app.connectors.egress import (
    require_authenticated_source_tls,
    require_source_destination,
)
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorCancelledError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorPermissionError,
    ConnectorRateLimitError,
    ConnectorServiceUnavailableError,
    ConnectorTimeoutError,
)
from app.connectors.http_logs import private_source_http_logs
from app.connectors.models import ConnectionWarehouse
from app.core.config import UnityCatalogHttpSettings, unity_catalog_http_settings
from app.core.outbound_http import outbound_tls_context
from app.source_systems.telemetry import current_scan
from app.tags.validation import TAG_NAME_MAX_LENGTH

# Keep one REST inventory bounded even when the provider keeps returning new cursors.
_MAX_LIST_PAGES = 1000
_MAX_LIST_ROWS = 100_000
_MAX_CATALOG_ROWS = 10_000
_MAX_PAGE_ROWS = 1000
_MAX_PAGE_TOKEN_LENGTH = 4096
_LIST_TIMEOUT_SECONDS = 300


class PageTokenRejected(ConnectorDiscoveryError):
    """A continuation was rejected; only a new enumeration epoch can restore coverage."""


class UnityCatalogRestClient:
    def __init__(
        self,
        host: str,
        port: int,
        token: str,
        *,
        timeout_seconds: int,
        protocol: str = "https",
        authentication: str = "bearer",
        is_cancelled: Callable[[], bool] | None = None,
        settings: UnityCatalogHttpSettings | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if (
            not isinstance(host, str)
            or not re.fullmatch(
                r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", host
            )
            or isinstance(port, bool)
            or not isinstance(port, int)
            or not 1 <= port <= 65535
            or not isinstance(token, str)
            or (
                authentication == "bearer"
                and (protocol != "https" or not token.strip())
            )
            or authentication not in {"none", "bearer"}
            or protocol not in {"http", "https"}
            or isinstance(timeout_seconds, bool)
            or not isinstance(timeout_seconds, int)
            or not 1 <= timeout_seconds <= 300
        ):
            raise ConnectorConfigurationError()
        endpoint = urlsplit(f"{protocol}://{host}:{port}")
        if (
            endpoint.scheme != protocol
            or endpoint.hostname != host.lower()
            or endpoint.port != port
            or endpoint.path
            or endpoint.query
            or endpoint.fragment
            or endpoint.username is not None
            or endpoint.password is not None
        ):
            raise ConnectorConfigurationError()
        # Recheck persisted sources at execution time; old HTTP registrations cannot bypass production policy.
        require_authenticated_source_tls(verified=protocol == "https")
        self.before_request: Callable[[float], None] | None = None
        self.shared_cooldown: Callable[[float, str | None], None] | None = None
        require_source_destination(host, port)
        self._base_url = f"{protocol}://{host}:{port}"
        self._token = token
        self._authentication = authentication
        self._timeout_seconds = timeout_seconds
        self._is_cancelled = is_cancelled
        self._settings = settings or unity_catalog_http_settings()
        self.authoritative_inventory = (
            authentication == "none"
            and protocol == "http"
            and host.lower() in {"localhost", "127.0.0.1"}
            and port == self._settings.authoritative_oss_port
        )
        self._next_retry_diagnostic = 0.0
        # This per-source pool retains application TLS trust and cannot forward credentials through redirects.
        self._transport = httpx.Client(
            verify=outbound_tls_context(),
            follow_redirects=False,
            trust_env=False,
            limits=httpx.Limits(max_connections=2, max_keepalive_connections=2),
            transport=transport,
        )

    def close(self) -> None:
        # Every connection owner explicitly releases idle sockets after discovery and optional lineage collection.
        self._transport.close()

    def list_sql_warehouses(self) -> tuple[ConnectionWarehouse, ...]:
        # Follow the workspace inventory in provider order, retaining only picker fields.
        query: dict[str, str | int] = {"page_size": 100}
        warehouses: dict[str, ConnectionWarehouse] = {}
        seen_tokens: set[str] = set()
        for _ in range(20):
            payload = self._get("/api/2.0/sql/warehouses", query)
            rows = payload.get("warehouses", [])
            if not isinstance(rows, list) or len(rows) > 100:
                raise ConnectorDiscoveryError()
            for row in rows:
                if not isinstance(row, dict):
                    raise ConnectorDiscoveryError()
                try:
                    warehouse = ConnectionWarehouse.model_validate(
                        {field: row.get(field) for field in ("id", "name", "state")}
                    )
                except ValidationError:
                    raise ConnectorDiscoveryError() from None
                warehouses.setdefault(warehouse.id, warehouse)
            token = payload.get("next_page_token")
            if token is None or token == "":
                return tuple(warehouses.values())
            if not isinstance(token, str) or token in seen_tokens:
                raise ConnectorDiscoveryError()
            seen_tokens.add(token)
            query["page_token"] = token
        # A partial response could silently replace a saved warehouse farther down the list.
        raise ConnectorDiscoveryError()

    def read_page(
        self,
        operation: str,
        *,
        catalog: str | None = None,
        schema: str | None = None,
        token: str | None = None,
        include_columns: bool = True,
    ) -> tuple[list[dict[str, object]], str | None]:
        # Durable discovery fetches exactly one bounded page outside its checkpoint transaction.
        if operation not in {"catalogs", "schemas", "tables", "volumes"}:
            raise ConnectorConfigurationError()
        query: dict[str, str | int | bool] = {
            "max_results": 50
            if operation == "tables"
            else 1000
            if operation == "catalogs"
            else 100,
            # Include BROWSE-only objects alongside those visible through existing SELECT/ownership access.
            "include_browse": True,
        }
        if operation in {"schemas", "tables", "volumes"}:
            if catalog is None:
                raise ConnectorConfigurationError()
            query["catalog_name"] = catalog
        if operation in {"tables", "volumes"}:
            if schema is None:
                raise ConnectorConfigurationError()
            query["schema_name"] = schema
        if operation == "tables":
            query["omit_columns"] = not include_columns
        if token is not None:
            if len(token) > _MAX_PAGE_TOKEN_LENGTH:
                raise ConnectorDiscoveryError()
            query["page_token"] = token
        try:
            payload = self._get(f"/api/2.1/unity-catalog/{operation}", query)
        except ConnectorConfigurationError:
            if token is not None:
                raise PageTokenRejected() from None
            raise
        # Databricks omits empty collections; explicit nulls and malformed values still fail.
        rows, following = payload.get(operation, []), payload.get("next_page_token")
        if (
            not isinstance(rows, list)
            or len(rows) > _MAX_PAGE_ROWS
            or any(not isinstance(row, dict) for row in rows)
        ):
            raise ConnectorDiscoveryError()
        if following is not None and (
            not isinstance(following, str) or len(following) > _MAX_PAGE_TOKEN_LENGTH
        ):
            raise ConnectorDiscoveryError()
        return rows, following or None

    def read_entity_tags(
        self, entity_type: str, entity_name: str
    ) -> dict[str, str | None]:
        # Publish absence only after all pages validate for this exact locator.
        path = (
            f"/api/2.1/unity-catalog/entity-tag-assignments/{entity_type}/"
            f"{quote(entity_name, safe='')}/tags"
        )
        result: dict[str, str | None] = {}
        for row in self._list(path, "tag_assignments", query={}, max_results=100):
            # Some workspaces return inherited rows with the direct listing.
            # Only published direct assignments participate in synchronization.
            inherited = row.get("inherited", False)
            if not isinstance(inherited, bool):
                raise ConnectorDiscoveryError()
            if inherited:
                continue
            key, value = row.get("tag_key"), row.get("tag_value")
            if (
                not isinstance(key, str)
                or not key.strip()
                or len(key) > TAG_NAME_MAX_LENGTH
                or "\x00" in key
                or (
                    value is not None
                    and (not isinstance(value, str) or "\x00" in value)
                )
                or row.get("entity_type") != entity_type
                or row.get("entity_name") != entity_name
                or key in result
            ):
                raise ConnectorDiscoveryError()
            result[key] = value
        return result

    def read_table_lineage(self, table_name: str) -> dict[str, object]:
        # Runtime lineage requests use fixed provider endpoints and never accept SQL expressions.
        if not isinstance(table_name, str) or not table_name.strip():
            raise ConnectorConfigurationError()
        payload = self._get(
            "/api/2.0/lineage-tracking/table-lineage",
            {"table_name": table_name.strip()},
        )
        if not isinstance(payload, dict):
            raise ConnectorDiscoveryError()
        return payload

    def read_column_lineage(
        self, table_name: str, column_name: str
    ) -> dict[str, object]:
        # Column lineage remains opt-in and bounded by one concrete table/column identifier pair.
        if (
            not isinstance(table_name, str)
            or not table_name.strip()
            or not isinstance(column_name, str)
            or not column_name.strip()
        ):
            raise ConnectorConfigurationError()
        payload = self._get(
            "/api/2.0/lineage-tracking/column-lineage",
            {
                "table_name": table_name.strip(),
                "column_name": column_name.strip(),
            },
        )
        if not isinstance(payload, dict):
            raise ConnectorDiscoveryError()
        return payload

    def _check_cancelled(self) -> None:
        # Cancellation remains distinguishable from a successful empty source response.
        if self._is_cancelled is not None and self._is_cancelled():
            raise ConnectorCancelledError()

    def _wait(
        self,
        delay: float,
        deadline: float,
        *,
        provider_cooldown: bool = False,
        provider_attempt: int | None = None,
        provider_status: int | None = None,
    ) -> None:
        # Retry-After is never shortened; an excessive delay fails instead of violating provider rate limits.
        if (
            delay > self._settings.retry_max_delay_seconds
            or monotonic() + delay >= deadline
        ):
            if provider_status is not None:
                self._status_error(provider_status)
            raise ConnectorTimeoutError()
        started = monotonic()
        finish = started + delay
        # Sample eligible backoff while keeping exact retry counts in existing telemetry.
        if (
            provider_attempt is not None
            and current_scan.get() is not None
            and started >= self._next_retry_diagnostic
        ):
            from app.source_systems.scan_logging import emit_scan

            self._next_retry_diagnostic = started + 30
            emit_scan(
                "scan.retry_scheduled",
                logging.WARNING,
                retry_kind="provider_http",
                provider_attempt=provider_attempt,
                reason_code="provider_cooldown"
                if provider_cooldown
                else "provider_transient",
                delay_ms=delay * 1000,
            )
        try:
            while monotonic() < finish:
                self._check_cancelled()
                sleep(min(0.05, max(0, finish - monotonic())))
            self._check_cancelled()
        finally:
            # Interrupted backoff is still real pre-request waiting, never HTTP time.
            from app.source_systems.telemetry import coordination_metric

            elapsed = monotonic() - started
            coordination_metric("quota_wait_inclusive_seconds", elapsed)
            coordination_metric(
                "provider_cooldown_seconds"
                if provider_cooldown
                else "retry_backoff_seconds",
                elapsed,
            )

    @staticmethod
    def _retry_delay(value: str | None, attempt: int) -> float:
        # Both HTTP-date and delta-seconds Retry-After forms are supported without logging header values.
        if value is not None:
            try:
                return max(0, float(value))
            except ValueError:
                try:
                    parsed = parsedate_to_datetime(value)
                    if parsed.tzinfo is None:
                        parsed = parsed.replace(tzinfo=UTC)
                    return max(0, (parsed - datetime.now(UTC)).total_seconds())
                except (ValueError, TypeError, OverflowError):
                    pass
        return 0.25 * 2**attempt

    @staticmethod
    def _status_error(status: int) -> None:
        # Fixed connector exceptions never retain response bodies, redirects, URLs or authentication headers.
        if status == 401:
            raise ConnectorAuthenticationError()
        if status == 403:
            raise ConnectorPermissionError()
        if status in {400, 422}:
            raise ConnectorConfigurationError()
        if status in {408, 504}:
            raise ConnectorTimeoutError()
        if status == 429:
            raise ConnectorRateLimitError()
        if status >= 500:
            raise ConnectorServiceUnavailableError()
        raise ConnectorDiscoveryError()

    def _get(
        self,
        path: str,
        query: Mapping[str, str | int | bool],
        *,
        deadline: float | None = None,
    ) -> dict[str, object]:
        encoded = {
            key: str(value).lower() if isinstance(value, bool) else value
            for key, value in query.items()
        }
        url = f"{self._base_url}{path}?{urlencode(encoded)}"
        request = Request(
            url,
            headers={
                "Accept": "application/json",
                **(
                    {"Authorization": f"Bearer {self._token}"}
                    if self._authentication == "bearer"
                    else {}
                ),
            },
            method="GET",
        )
        return (
            self._send(request, operation_deadline=deadline)
            if deadline is not None
            else self._send(request)
        )

    @private_source_http_logs()
    def _send(
        self, request: Request, *, operation_deadline: float | None = None
    ) -> dict[str, object]:
        # Only safe reads retry; explicitly requested demo comment writes retain single-attempt semantics.
        if not request.full_url.startswith(self._base_url + "/"):
            raise ConnectorConfigurationError()
        method = request.get_method()
        path = urlsplit(request.full_url).path
        endpoint = path.removeprefix("/api/2.1/unity-catalog/")
        operation = (
            endpoint
            if endpoint in {"catalogs", "schemas", "tables", "volumes"}
            else "entity_tags"
            if endpoint.startswith("entity-tag-assignments/")
            else "volume_details"
            if endpoint.startswith("volumes/")
            else "directories"
            if path.startswith("/api/2.0/fs/directories/")
            else "sql_warehouses"
            if path == "/api/2.0/sql/warehouses"
            else "table_details"
            if method == "GET"
            else "comment_write"
        )
        payload_bytes = request.data
        if payload_bytes is not None and not isinstance(payload_bytes, bytes):
            raise ConnectorConfigurationError()
        deadline = monotonic() + self._timeout_seconds
        if operation_deadline is not None:
            deadline = min(deadline, operation_deadline)
        attempts = self._settings.max_attempts if method == "GET" else 1
        for attempt in range(attempts):
            self._check_cancelled()
            if self.before_request is not None:
                self.before_request(deadline)
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise ConnectorTimeoutError()
            started = monotonic()
            status: int | None = None
            received = 0
            retry_after: str | None = None
            retry = False
            try:
                from app.source_systems.worker_activity import state

                with (
                    state("http"),
                    self._transport.stream(
                        method,
                        request.full_url,
                        headers=dict(request.header_items()),
                        content=payload_bytes,
                        timeout=httpx.Timeout(remaining),
                    ) as response,
                ):
                    status = response.status_code
                    if monotonic() >= deadline:
                        raise ConnectorTimeoutError()
                    retry_after = response.headers.get("Retry-After")
                    retry = method == "GET" and status in {408, 429, 500, 502, 503, 504}
                    if not 200 <= status < 300:
                        if (
                            status == 410
                            and method == "GET"
                            and "page_token=" in urlsplit(request.full_url).query
                        ):
                            raise PageTokenRejected()
                        if not retry or attempt + 1 == attempts:
                            self._status_error(status)
                    else:
                        length = response.headers.get("Content-Length")
                        if length is not None:
                            try:
                                if int(length) > self._settings.max_response_bytes:
                                    raise ConnectorDiscoveryError()
                            except ValueError:
                                raise ConnectorDiscoveryError() from None
                        content = bytearray()
                        for chunk in response.iter_bytes():
                            self._check_cancelled()
                            received += len(chunk)
                            if received > self._settings.max_response_bytes:
                                raise ConnectorDiscoveryError()
                            if monotonic() >= deadline:
                                raise ConnectorConnectionError()
                            content.extend(chunk)
                        self._check_cancelled()
                        if monotonic() >= deadline:
                            raise ConnectorConnectionError()
                        try:
                            payload = json.loads(content)
                        except (
                            json.JSONDecodeError,
                            UnicodeDecodeError,
                            RecursionError,
                        ):
                            raise ConnectorDiscoveryError() from None
                        if not isinstance(payload, dict):
                            raise ConnectorDiscoveryError()
                        return payload
            except httpx.TimeoutException:
                # Preserve timeout category without retaining transport text, credentials or URLs.
                retry = method == "GET"
                if not retry or attempt + 1 == attempts:
                    raise ConnectorTimeoutError() from None
            except httpx.RequestError:
                # Transport exceptions may contain credentials and URLs; neither is propagated or logged.
                retry = method == "GET"
                if not retry or attempt + 1 == attempts:
                    raise ConnectorConnectionError() from None
            finally:
                http_elapsed = monotonic() - started
                measurement = current_scan.get()
                if measurement is not None:
                    measurement.remote(
                        operation,
                        status,
                        received,
                        http_elapsed,
                        retry=attempt > 0,
                    )
                # Shared backoff is coordination work after HTTP timing, including the final rejected attempt.
                if status in {429, 503} and self.shared_cooldown is not None:
                    self.shared_cooldown(
                        self._retry_delay(retry_after, attempt), retry_after
                    )
            if retry:
                self._wait(
                    self._retry_delay(retry_after, attempt),
                    deadline,
                    provider_cooldown=status in {429, 503},
                    provider_attempt=attempt + 2,
                    provider_status=status,
                )
        raise ConnectorConnectionError()

    def execute_comment_statement(self, warehouse_id: str, statement: str) -> None:
        # The demo seed uses supported SQL comment operations; normal discovery never invokes this write path.
        if not warehouse_id.strip() or len(warehouse_id) > 128:
            raise ConnectorConfigurationError()
        request = Request(
            f"{self._base_url}/api/2.0/sql/statements",
            data=json.dumps(
                {
                    "warehouse_id": warehouse_id,
                    "statement": statement,
                    "wait_timeout": "10s",
                    "on_wait_timeout": "CANCEL",
                }
            ).encode(),
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
                **(
                    {"Authorization": f"Bearer {self._token}"}
                    if self._authentication == "bearer"
                    else {}
                ),
            },
            method="POST",
        )
        payload = self._send(request)
        status = payload.get("status")
        if not isinstance(status, dict) or status.get("state") != "SUCCEEDED":
            # Timed-out statements are canceled rather than left changing metadata after a reported failure.
            raise ConnectorDiscoveryError()

    def _list(
        self,
        path: str,
        collection_name: str,
        *,
        query: Mapping[str, str | int | bool],
        max_results: int = 0,
    ) -> Iterator[dict[str, object]]:
        if (
            isinstance(max_results, bool)
            or not isinstance(max_results, int)
            or max_results < 0
            or max_results > 1000
        ):
            raise ConnectorConfigurationError()
        page_token: str | None = None
        seen_tokens: set[str] = set()
        deadline = monotonic() + _LIST_TIMEOUT_SECONDS
        total_rows = 0
        max_rows = (
            min(_MAX_CATALOG_ROWS, _MAX_LIST_ROWS)
            if collection_name == "catalogs"
            else _MAX_LIST_ROWS
        )
        for _ in range(_MAX_LIST_PAGES):
            self._check_cancelled()
            if monotonic() >= deadline:
                raise ConnectorTimeoutError()
            params: dict[str, str | int | bool] = {
                **query,
                "max_results": max_results,
            }
            if page_token is not None:
                params["page_token"] = page_token
            page = self._get(path, params, deadline=deadline)
            if collection_name == "tag_assignments" and page.keys() - {
                "tag_assignments",
                "next_page_token",
            }:
                # A non-tag response cannot authorize removal of source associations.
                raise ConnectorDiscoveryError()
            # An omitted empty collection can still include a continuation to another page.
            rows = page.get(collection_name, [])
            if (
                not isinstance(rows, list)
                or len(rows) > _MAX_PAGE_ROWS
                or any(not isinstance(row, dict) for row in rows)
            ):
                raise ConnectorDiscoveryError()
            total_rows += len(rows)
            if total_rows > max_rows:
                raise ConnectorDiscoveryError()
            next_token = page.get("next_page_token")
            if next_token not in (None, "") and (
                not isinstance(next_token, str)
                or len(next_token) > _MAX_PAGE_TOKEN_LENGTH
                or next_token in seen_tokens
            ):
                raise ConnectorDiscoveryError()
            # A caller may traverse every child namespace between consecutive pages.
            # Charge page retrieval and processing to this listing, never downstream work.
            remaining = deadline - monotonic()
            yield from rows
            if not isinstance(next_token, str) or not next_token:
                return
            deadline = monotonic() + remaining
            seen_tokens.add(next_token)
            page_token = next_token
        # A capped listing must never certify a partial inventory as complete.
        raise ConnectorDiscoveryError()

    def list_catalogs(self, *, max_results: int = 0) -> Iterator[dict[str, object]]:
        return self._list(
            "/api/2.1/unity-catalog/catalogs",
            "catalogs",
            query={"include_browse": True},
            max_results=max_results,
        )

    def list_schemas(
        self, catalog_name: str, *, max_results: int = 0
    ) -> Iterator[dict[str, object]]:
        return self._list(
            "/api/2.1/unity-catalog/schemas",
            "schemas",
            query={"catalog_name": catalog_name, "include_browse": True},
            max_results=max_results,
        )

    def list_tables(
        self,
        catalog_name: str,
        schema_name: str,
        *,
        include_columns: bool,
        max_results: int = 0,
    ) -> Iterator[dict[str, object]]:
        # Catalog/schema limits differ; table pages must never exceed the published maximum of fifty.
        if (
            isinstance(max_results, bool)
            or not isinstance(max_results, int)
            or not 0 <= max_results <= 50
        ):
            raise ConnectorConfigurationError()
        return self._list(
            "/api/2.1/unity-catalog/tables",
            "tables",
            query={
                "catalog_name": catalog_name,
                "schema_name": schema_name,
                "omit_columns": not include_columns,
                "include_browse": True,
            },
            max_results=max_results,
        )

    def volume_location(self, path: tuple[str, ...]) -> object:
        # The OSS server returns the storage location for the already observed volume.
        name = ".".join(path[:3])
        return self._get(
            "/api/2.1/unity-catalog/volumes/" + quote(name, safe=""),
            {"include_browse": True},
        ).get("storage_location")

    def directory_page(
        self, path: tuple[str, ...], token: str | None, *, page_size: int
    ) -> tuple[list[dict[str, object]], str | None]:
        # The Files API stays on the configured workspace and returns metadata only.
        endpoint = "/api/2.0/fs/directories/Volumes/" + "/".join(
            quote(part, safe="") for part in path
        )
        query: dict[str, str | int | bool] = {"page_size": page_size}
        if token is not None:
            if len(token) > _MAX_PAGE_TOKEN_LENGTH:
                raise ConnectorDiscoveryError()
            query["page_token"] = token
        payload = self._get(endpoint, query)
        rows, following = payload.get("contents", []), payload.get("next_page_token")
        if (
            not isinstance(rows, list)
            or len(rows) > _MAX_PAGE_ROWS
            or any(not isinstance(row, dict) for row in rows)
        ):
            raise ConnectorDiscoveryError()
        if following is not None and (
            not isinstance(following, str) or len(following) > _MAX_PAGE_TOKEN_LENGTH
        ):
            raise ConnectorDiscoveryError()
        return rows, following or None

    @property
    def verifies_table_columns(self) -> bool:
        # Bearer-authenticated detail reads can prove object coverage without trusting listings.
        return self._authentication == "bearer" and not self.authoritative_inventory

    def get_table(
        self, full_name: str, *, include_columns: bool = False
    ) -> dict[str, object]:
        # For column evidence, require a full metadata read rather than a browse-only projection.
        return self._get(
            "/api/2.1/unity-catalog/tables/" + quote(full_name, safe=""),
            {
                "include_browse": not include_columns,
                "omit_columns": not include_columns,
                "read_materialized_view_as_managed": False,
                "read_streaming_table_as_managed": False,
            },
        )
