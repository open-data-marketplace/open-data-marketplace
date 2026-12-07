"""Soda configuration verifies access without importing metadata or retaining plaintext secrets."""

import base64
import logging
from datetime import datetime
from unittest.mock import MagicMock

import httpx2 as httpx
import pytest
from fastapi import HTTPException
from pydantic import SecretStr, ValidationError
from sqlalchemy.orm import Session

from app.connectors import create_default_registry
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorPermissionError,
)
from app.connectors.models import DiscoveryScope
from app.soda import client as metadata
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import SourceSystem
from app.source_systems.operations_service import _test_configuration
from app.source_systems.operations_service import test_draft_connection as check_draft
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
    SourceSystemConnectionTest,
)
from app.users.model import User


def configuration(username: str = "token") -> SourceSystemConnectionRead:
    return SourceSystemConnectionRead(
        id=1,
        source_system_id=1,
        connector_type="soda",
        host="cloud.soda.io",
        port=443,
        database_name=None,
        username=username,
        credentials_configured=True,
        connection_options_json=None,
        ssl_mode=None,
        is_enabled=True,
        credential_version=1,
        last_connection_test_at=None,
        last_connection_test_status=None,
        last_connection_test_message=None,
        created_at=datetime(2026, 11, 20),
        updated_at=datetime(2026, 11, 20),
    )


def test_scoped_metadata_requests_use_documented_soda_filters(monkeypatch):
    requests = []
    client_type = httpx.Client

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"content": [], "last": True})

    monkeypatch.setattr(
        metadata.httpx,
        "Client",
        lambda **kwargs: client_type(**kwargs, transport=httpx.MockTransport(respond)),
    )
    client = metadata.SodaMetadataClient(
        "cloud.soda.io", 443, "synthetic-id", SecretStr("synthetic-secret")
    )
    client.read("checks", datasource_id="one-uuid")
    client.read("datasets", datasource_name="one-name")
    assert requests[0].url.params["datasourceId"] == "one-uuid"
    assert requests[1].url.params["datasourceName"] == "one-name"
    assert all(request.url.params["page"] == "0" for request in requests)


@pytest.mark.parametrize(
    ("username", "credential", "basic_value"),
    [
        ("synthetic-id", "synthetic-secret", "synthetic-id:synthetic-secret"),
        ("token", "synthetic-id:synthetic-secret", "synthetic-id:synthetic-secret"),
        ("token", "encoded-token", "encoded-token"),
    ],
)
def test_connection_uses_one_read_only_soda_request(
    monkeypatch, username, credential, basic_value
):
    requests: list[httpx.Request] = []
    client_type = httpx.Client

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"content": [], "totalElements": 0})

    monkeypatch.setattr(
        metadata.httpx,
        "Client",
        lambda **kwargs: client_type(**kwargs, transport=httpx.MockTransport(respond)),
    )
    result = _test_configuration(
        configuration(username), SecretStr(credential), "soda_test"
    )
    assert result.success
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "GET"
    assert str(request.url) == "https://cloud.soda.io/api/v1/checks?size=10&page=0"
    expected = (
        base64.b64encode(basic_value.encode()).decode()
        if ":" in basic_value
        else basic_value
    )
    assert request.headers["Authorization"] == f"Basic {expected}"
    assert credential not in result.model_dump_json()


def test_soda_draft_with_empty_options_reaches_provider(monkeypatch):
    client_type = httpx.Client
    requested: list[httpx.URL] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requested.append(request.url)
        return httpx.Response(200, json={"content": [], "totalElements": 0})

    monkeypatch.setattr(
        metadata.httpx,
        "Client",
        lambda **kwargs: client_type(**kwargs, transport=httpx.MockTransport(respond)),
    )
    # The setup form sends an empty options object before a catalog mapping exists.
    draft = SourceSystemConnectionTest.model_validate(
        {
            "connector_type": "soda",
            "host": "cloud.soda.io",
            "port": 443,
            "username": "synthetic-id",
            "password": "synthetic-secret",
            "connection_options_json": {},
        }
    )
    result = check_draft(draft, User(id=1, role="admin"))

    assert result.success
    assert requested == [
        httpx.URL("https://cloud.soda.io/api/v1/checks?size=10&page=0")
    ]


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (401, {"detail": "private provider detail"}, "authentication_failed"),
        (403, {}, "permission_denied"),
        (500, {}, "connection_unavailable"),
        (302, {}, "connection_unavailable"),
        (200, {"unexpected": []}, "connection_unavailable"),
        (200, "not json", "connection_unavailable"),
    ],
)
def test_connection_failures_are_explicit_and_sanitized(
    monkeypatch, status, body, error
):
    client_type = httpx.Client

    def respond(request):
        return (
            httpx.Response(status, text=body)
            if isinstance(body, str)
            else httpx.Response(status, json=body)
        )

    monkeypatch.setattr(
        metadata.httpx,
        "Client",
        lambda **kwargs: client_type(**kwargs, transport=httpx.MockTransport(respond)),
    )
    result = _test_configuration(
        configuration(), SecretStr("synthetic-secret"), "soda_test"
    )
    assert not result.success and result.error_code == error
    assert "private provider detail" not in result.model_dump_json()
    assert "synthetic-secret" not in result.model_dump_json()


@pytest.mark.parametrize(
    "changes",
    [
        {"host": "https://cloud.soda.io/"},
        {"database_name": "customers"},
        {"ssl_mode": "disabled"},
        {"connection_options_json": {"include_view_definitions": True}},
        {"username": "synthetic-id:synthetic-secret"},
        {"username": "synthetic id"},
    ],
)
def test_configuration_rejects_database_and_insecure_transport_settings(changes):
    with pytest.raises(ValidationError):
        SourceSystemConnectionCreate.model_validate(
            {
                "connector_type": "soda",
                "host": "cloud.soda.io",
                "port": 443,
                **changes,
            }
        )


def test_soda_cannot_enqueue_or_perform_metadata_discovery():
    db = MagicMock(spec=Session)
    source = SourceSystem(code="soda_test", name="Soda", source_type="soda")
    with pytest.raises(HTTPException, match="configuration only") as error:
        enqueue_source_sync(source, db)
    assert error.value.status_code == 422
    db.add.assert_not_called()
    connector = create_default_registry().create(
        "soda",
        configuration=configuration(),
        password=SecretStr("synthetic-secret"),
        source_system_code="soda_test",
    )
    with pytest.raises(ConnectorConfigurationError):
        connector.discover(DiscoveryScope())


def metadata_client(monkeypatch, respond):
    client_type = httpx.Client
    monkeypatch.setattr(
        metadata.httpx,
        "Client",
        lambda **kwargs: client_type(**kwargs, transport=httpx.MockTransport(respond)),
    )
    return metadata.SodaMetadataClient(
        "cloud.soda.io", 443, "synthetic-id", SecretStr("synthetic-secret")
    )


def test_probe_bounds_response_and_keeps_provider_logs_private(monkeypatch, caplog):
    # Even connectivity tests can receive large or sensitive provider responses.
    monkeypatch.setattr(metadata, "MAX_RESPONSE_BYTES", 16)
    caplog.set_level(logging.DEBUG)

    def respond(request):
        logging.getLogger("httpcore2.http11").debug("private fixture header")
        return httpx.Response(200, json={"content": ["private fixture body"]})

    client = metadata_client(monkeypatch, respond)
    with pytest.raises(ConnectorConnectionError):
        client.probe()
    assert "private fixture" not in caplog.text
    assert "https://cloud.soda.io" not in caplog.text
    assert "synthetic-secret" not in caplog.text


def test_soda_probe_refuses_redirects(monkeypatch):
    # The connectivity check stops at the original endpoint even on a redirect response.
    requests = []

    def respond(request):
        requests.append(request.url.path)
        return httpx.Response(302, headers={"Location": "/other"})

    client = metadata_client(monkeypatch, respond)
    with pytest.raises(ConnectorConnectionError):
        client.probe()
    assert requests == ["/api/v1/checks"]


def test_metadata_paginates_only_identity_endpoints_and_discards_results(monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        page = int(request.url.params["page"])
        return httpx.Response(
            200,
            json={
                "content": [
                    {
                        "id": f"dataset-{page}",
                        "datasetQualifiedName": "soda/catalog/schema/table",
                        "datasource": {"name": "soda"},
                        "checks": [{"result": "not retained"}],
                    }
                ],
                "last": page == 1,
            },
        )

    rows = metadata_client(monkeypatch, respond).read("datasets")
    assert [row["id"] for row in rows] == ["dataset-0", "dataset-1"]
    assert all("checks" not in row for row in rows)
    assert all(
        request.method == "GET" and request.url.path == "/api/v1/datasets"
        for request in requests
    )
    assert all(request.url.params["size"] == "100" for request in requests)


def test_metadata_stops_before_requesting_another_page_after_lease_loss(monkeypatch):
    from app.source_systems.execution_lease import LeaseLost

    pages = []

    def respond(request):
        pages.append(request.url.params["page"])
        return httpx.Response(200, json={"content": [{"id": "check"}], "last": False})

    def require_owner():
        if pages:
            raise LeaseLost()

    client = metadata_client(monkeypatch, respond)
    client.before_page = require_owner
    with pytest.raises(LeaseLost):
        client.read("checks")
    assert pages == ["0"]


def test_quality_metadata_retains_latest_evidence_not_governance(monkeypatch):
    row = {
        "id": "check",
        "attributes": {"Standard": "DQ-01"},
        "datasets": [{"id": "dataset"}],
        "lastCheckRunTime": "2026-11-20T12:00:00Z",
        "lastCheckResultValue": {"id": "result", "value": "pass"},
    }
    client = metadata_client(
        monkeypatch,
        lambda request: httpx.Response(
            200,
            json={
                "content": [
                    {
                        **row,
                        "owner": {"email": "excluded@example.test"},
                        "incidents": [{"id": "excluded"}],
                        "agreements": [{"id": "excluded"}],
                    }
                ],
                "last": True,
            },
        ),
    )
    assert client.read("checks") == [row]


def test_metadata_stops_reading_an_oversized_response(monkeypatch):
    consumed: list[int] = []
    closed: list[bool] = []

    class OversizedPage(httpx.SyncByteStream):
        def __iter__(self):
            for index in range(150):
                consumed.append(index)
                yield b"x" * 65536

        def close(self):
            closed.append(True)

    client = metadata_client(
        monkeypatch,
        lambda request: httpx.Response(200, stream=OversizedPage()),
    )
    with pytest.raises(ConnectorConnectionError):
        client.read("checks")
    assert len(consumed) == 129
    assert closed == [True]


@pytest.mark.parametrize(
    ("status", "body", "error"),
    [
        (401, {}, ConnectorAuthenticationError),
        (403, {}, ConnectorPermissionError),
        (302, {}, ConnectorConnectionError),
        (500, {"secret": "private"}, ConnectorConnectionError),
        (200, {"content": [], "last": False}, ConnectorConnectionError),
        (200, {"content": [{}] * 101, "last": True}, ConnectorConnectionError),
        (200, {"content": "invalid", "last": True}, ConnectorConnectionError),
    ],
)
def test_metadata_failure_never_returns_partial_success(
    monkeypatch, status, body, error
):
    client = metadata_client(
        monkeypatch, lambda request: httpx.Response(status, json=body)
    )
    with pytest.raises(error) as caught:
        client.read("datasources")
    assert "private" not in str(caught.value)
    assert "synthetic-secret" not in str(caught.value)


def test_metadata_rejects_page_and_elapsed_time_limits(monkeypatch):
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(
            200, json={"content": [{"id": "source", "name": "source"}], "last": False}
        )

    client = metadata_client(monkeypatch, respond)
    with pytest.raises(ConnectorConnectionError):
        client.read("datasources")
    assert len(requests) == 100
    requests.clear()
    clock = iter((0, 58, 60))
    monkeypatch.setattr(metadata, "monotonic", lambda: next(clock))
    with pytest.raises(ConnectorConnectionError):
        client.read("datasources")
    assert len(requests) == 1
    assert requests[0].extensions["timeout"]["read"] == 2


def test_contract_and_scan_reads_keep_dataset_scope(monkeypatch):
    requests: list[httpx.Request] = []
    responses = iter(
        [
            {"content": [{"id": "contract-1"}], "last": True},
            {
                "content": [{"id": "scan-1"}],
                "nextCursor": "cursor-2",
            },
            {"content": [{"id": "scan-2"}]},
        ]
    )

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=next(responses))

    client = metadata_client(monkeypatch, respond)
    contracts = client.list_contracts(dataset_id="dataset-1")
    scans = client.list_scans(dataset_id="dataset-1", datasource_id="source-1")
    assert [row["id"] for row in contracts] == ["contract-1"]
    assert [row["id"] for row in scans] == ["scan-1", "scan-2"]
    assert requests[0].url.path == "/api/v1/contracts"
    assert requests[0].url.params["datasetId"] == "dataset-1"
    assert requests[1].url.path == "/api/v1/scans"
    assert requests[1].url.params["datasetIds"] == "dataset-1"
    assert requests[1].url.params["datasourceId"] == "source-1"
    assert requests[2].url.params["cursor"] == "cursor-2"


def test_scan_reads_fail_on_oversized_page(monkeypatch):
    client = metadata_client(
        monkeypatch, lambda request: httpx.Response(200, json={"content": [{}] * 101})
    )
    with pytest.raises(ConnectorConnectionError):
        client.list_scans(dataset_id="dataset-1")


@pytest.mark.parametrize(
    ("options", "error"),
    [
        ({"target_source_system_id": 12}, "Extra inputs are not permitted"),
        ({"datasource_ids": ["source"]}, "Select Unity Catalog connections"),
        (
            {
                "target_connections": [
                    {"source_system_id": True, "selected_catalog_ids": [5]}
                ]
            },
            "Input should be a valid integer",
        ),
        (
            {
                "target_connections": [
                    {"source_system_id": 12, "selected_catalog_ids": [5]}
                ],
                "datasource_ids": ["source", "source"],
            },
            "Soda datasource IDs must be unique",
        ),
        (
            {
                "target_connections": [
                    {"source_system_id": 12, "selected_catalog_ids": [5]}
                ],
                "datasource_ids": [str(i) for i in range(101)],
            },
            "at most 100 items",
        ),
    ],
)
def test_soda_mapping_options_require_bounded_paired_selections(options, error):
    with pytest.raises(ValidationError, match=error):
        SourceSystemConnectionCreate.model_validate(
            {
                "connector_type": "soda",
                "host": "cloud.soda.io",
                "port": 443,
                "connection_options_json": options,
            }
        )
