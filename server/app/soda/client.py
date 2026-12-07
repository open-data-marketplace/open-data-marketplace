"""Bounded, read-only Soda metadata and latest quality evaluation retrieval."""

import base64
import json
from collections.abc import Callable
from time import monotonic

import httpx2 as httpx
from pydantic import BaseModel, ConfigDict, JsonValue, SecretStr

from app.connectors.egress import require_source_destination
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorConnectionError,
    ConnectorPermissionError,
    ConnectorTimeoutError,
)
from app.connectors.http_logs import private_source_http_logs
from app.core.outbound_http import outbound_tls_context

MAX_RESPONSE_BYTES = 8 * 1024 * 1024


def authorization(api_key_id: str, password: SecretStr) -> str:
    # Preserve older combined credentials while supporting the separate API key fields.
    credential = password.get_secret_value().strip()
    if api_key_id != "token":
        credential = f"{api_key_id}:{credential}"
    if ":" in credential:
        credential = base64.b64encode(credential.encode()).decode("ascii")
    return f"Basic {credential}"


class MetadataPage(BaseModel):
    model_config = ConfigDict(strict=True)
    content: list[dict[str, JsonValue]]
    last: bool


class DatasourceIdentity(BaseModel):
    model_config = ConfigDict(strict=True)
    id: str
    name: str
    label: str | None = None


class DatasetSource(BaseModel):
    model_config = ConfigDict(strict=True)
    name: str


class DatasetIdentity(BaseModel):
    model_config = ConfigDict(strict=True)
    id: str
    datasource: DatasetSource
    datasetQualifiedName: str
    cloudUrl: str | None = None


class CursorPage(BaseModel):
    model_config = ConfigDict(strict=True)
    content: list[dict[str, JsonValue]]
    nextCursor: str | None = None


class SodaMetadataClient:
    before_page: Callable[[], None] | None = None

    def __init__(
        self, host: str, port: int, api_key_id: str, password: SecretStr
    ) -> None:
        require_source_destination(host, port)
        self.endpoint = f"https://{host}:{port}"
        self.headers = {
            "Authorization": authorization(api_key_id, password),
            "Accept": "application/json",
        }

    def _client(self) -> httpx.Client:
        # Every probe and scan uses the same TLS, redirect and proxy policy.
        return httpx.Client(
            verify=outbound_tls_context(),
            timeout=10,
            follow_redirects=False,
            trust_env=False,
        )

    def probe(self) -> None:
        # Verify the credential with one small checks page through the same bounded streaming transport.
        try:
            with self._client() as client:
                payload = json.loads(
                    self._fetch_json(
                        client, "checks", {"size": 10, "page": 0}, monotonic() + 10
                    )
                )
        except (httpx.HTTPError, ValueError, RecursionError):
            raise ConnectorConnectionError() from None
        if not isinstance(payload, dict) or not isinstance(
            payload.get("content"), list
        ):
            raise ConnectorConnectionError()

    def read(
        self,
        kind: str,
        *,
        datasource_id: str | None = None,
        datasource_name: str | None = None,
    ) -> list[dict[str, JsonValue]]:
        # Complete bounded inventories are required; a failed page never yields partial success.
        if kind not in {"datasources", "datasets", "checks"}:
            raise ValueError("Unsupported Soda metadata endpoint")
        if (
            datasource_id is not None
            and kind != "checks"
            or datasource_name is not None
            and kind != "datasets"
        ):
            raise ValueError("Unsupported Soda datasource filter")
        filters = {}
        if datasource_id is not None:
            filters["datasourceId"] = datasource_id
        if datasource_name is not None:
            filters["datasourceName"] = datasource_name
        # Metadata reads always consume complete pages, never partial provider responses.
        return self._read_paged(
            kind,
            params=filters,
            keys=(
                ("id", "name", "label")
                if kind == "datasources"
                else ("id", "datasetQualifiedName", "datasource", "cloudUrl")
                if kind == "datasets"
                else (
                    "id",
                    "name",
                    "description",
                    "definition",
                    "checkType",
                    "attributes",
                    "evaluationStatus",
                    "column",
                    "datasets",
                    "cloudUrl",
                    "lastCheckRunTime",
                    "lastUpdated",
                    "lastCheckResultValue",
                    "source",
                )
            ),
        )

    def list_contracts(self, *, dataset_id: str) -> list[dict[str, JsonValue]]:
        # Contract history remains scoped to one dataset identity.
        return self._read_paged(
            "contracts",
            params={"datasetId": dataset_id},
            keys=(
                "id",
                "datasetId",
                "datasetQualifiedName",
                "contents",
                "created",
                "lastUpdated",
            ),
            max_pages=20,
        )

    def list_scans(
        self, *, dataset_id: str, datasource_id: str | None = None
    ) -> list[dict[str, JsonValue]]:
        # Scan history uses cursor pages and returns newest scans first.
        records: list[dict[str, JsonValue]] = []
        deadline = monotonic() + 60
        cursor: str | None = None
        try:
            with self._client() as client:
                for _ in range(20):
                    page_params: dict[str, str | int | bool] = {
                        "datasetIds": dataset_id,
                        "includeDatasets": True,
                        "size": 100,
                    }
                    if datasource_id is not None:
                        page_params["datasourceId"] = datasource_id
                    if cursor is not None:
                        page_params["cursor"] = cursor
                    page = self._fetch_json(client, "scans", page_params, deadline)
                    parsed = CursorPage.model_validate_json(page)
                    if monotonic() >= deadline or len(parsed.content) > 100:
                        raise ConnectorConnectionError()
                    # Restrict scan payloads to fields used by catalogue evidence pages.
                    keys = (
                        "id",
                        "state",
                        "scanType",
                        "scanReference",
                        "scanTime",
                        "started",
                        "ended",
                        "cloudUrl",
                        "datasets",
                    )
                    records.extend(
                        {key: row[key] for key in keys if key in row}
                        for row in parsed.content
                    )
                    if not parsed.nextCursor:
                        return records
                    cursor = parsed.nextCursor
        except (httpx.HTTPError, ValueError):
            raise ConnectorConnectionError() from None
        raise ConnectorConnectionError()

    def _read_paged(
        self,
        kind: str,
        *,
        params: dict[str, str | int | bool],
        keys: tuple[str, ...],
        max_pages: int = 100,
    ) -> list[dict[str, JsonValue]]:
        records: list[dict[str, JsonValue]] = []
        deadline = monotonic() + 60
        try:
            with self._client() as client:
                for page in range(max_pages):
                    # Metadata pagination must always resolve deterministically.
                    payload = self._fetch_json(
                        client,
                        kind,
                        {"size": 100, "page": page, **params},
                        deadline,
                    )
                    parsed = MetadataPage.model_validate_json(payload)
                    if (
                        monotonic() >= deadline
                        or len(parsed.content) > 100
                        or (not parsed.last and not parsed.content)
                    ):
                        raise ConnectorConnectionError()
                    records.extend(
                        {key: row[key] for key in keys if key in row}
                        for row in parsed.content
                    )
                    if parsed.last:
                        return records
        except (httpx.HTTPError, ValueError):
            raise ConnectorConnectionError() from None
        raise ConnectorConnectionError()

    @private_source_http_logs()
    def _fetch_json(
        self,
        client: httpx.Client,
        kind: str,
        params: dict[str, str | int | bool],
        deadline: float,
    ) -> bytes:
        if self.before_page is not None:
            self.before_page()
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ConnectorTimeoutError()
        try:
            with client.stream(
                "GET",
                f"{self.endpoint}/api/v1/{kind}",
                params=params,
                headers=self.headers,
                timeout=min(10, remaining),
            ) as response:
                if monotonic() >= deadline:
                    raise ConnectorTimeoutError()
                if response.status_code == 401:
                    raise ConnectorAuthenticationError()
                if response.status_code == 403:
                    raise ConnectorPermissionError()
                if response.status_code != 200:
                    raise ConnectorConnectionError()
                body = bytearray()
                for chunk in response.iter_bytes():
                    if monotonic() >= deadline:
                        raise ConnectorTimeoutError()
                    if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise ConnectorConnectionError()
                    body.extend(chunk)
                if monotonic() >= deadline:
                    raise ConnectorTimeoutError()
                return bytes(body)
        except httpx.TimeoutException:
            raise ConnectorTimeoutError() from None
