from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import MagicMock, patch

import httpx2 as httpx
import pytest
from pydantic import JsonValue, SecretStr

from app.connectors import create_default_registry
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorPermissionError,
    ConnectorTimeoutError,
)
from app.connectors.models import DiscoveredAsset, DiscoveryScope
from app.core.config import UnityCatalogHttpSettings
from app.source_systems.model import SourceSystem
from app.source_systems.schemas import SourceSystemConnectionRead
from app.unity_catalog.connector import UnityCatalogMetadataConnector
from app.unity_catalog.connector.client import (
    UnityCatalogRestClient,
)
from app.unity_catalog.connector.connector import UNITY_CATALOG_CAPABILITIES
from app.unity_catalog.connector.mapping import (
    UnityCatalogSyncPolicy,
    catalog_asset,
    column_assets,
    provider_identity,
    qualified_name,
    schema_asset,
    table_asset,
)

TOKEN = "synthetic-databricks-token"
NOW = datetime.fromisoformat("2026-10-15T00:00:00")


def configuration(**overrides: object) -> SourceSystemConnectionRead:
    return SourceSystemConnectionRead.model_validate(
        {
            "id": 1,
            "source_system_id": 2,
            "connector_type": "unity_catalog",
            "host": "workspace.databricks.example",
            "port": 443,
            "database_name": None,
            "username": "token",
            "credentials_configured": True,
            "connection_options_json": None,
            "ssl_mode": "required",
            "is_enabled": True,
            "credential_version": 1,
            "last_connection_test_at": None,
            "last_connection_test_status": None,
            "last_connection_test_message": None,
            "created_at": NOW,
            "updated_at": NOW,
            **overrides,
        }
    )


def client(*, timeout: int = 10) -> UnityCatalogRestClient:
    return UnityCatalogRestClient(
        "workspace.databricks.example",
        443,
        TOKEN,
        timeout_seconds=timeout,
        settings=UnityCatalogHttpSettings(max_attempts=1),
    )


def response(payload: object) -> httpx.Response:
    # Fixture JSON passes through the real pooled client's decoding and response-closure logic.
    return httpx.Response(200, json=payload)


@contextmanager
def using_transport(
    rest: UnityCatalogRestClient, handler: Callable[[httpx.Request], httpx.Response]
) -> Iterator[None]:
    # Only a unit fixture swaps its network boundary; real HTTP/PostgreSQL benchmarks do not use this helper.
    rest.close()
    rest._transport = httpx.Client(
        transport=httpx.MockTransport(handler), follow_redirects=False
    )
    try:
        yield
    finally:
        rest.close()


def test_client_paginates_empty_pages_and_sends_bearer_auth() -> None:
    # Empty continuation pages must not conceal later catalog identities.
    rest = client()
    pages = iter(
        [
            {"catalogs": [{"name": "main"}], "next_page_token": "page-2"},
            {"catalogs": [], "next_page_token": "page-3"},
            {"catalogs": [{"name": "other"}]},
        ]
    )
    requests = []

    def open_request(request):
        # The pooled transport receives the same authenticated GET and bounded timeout on every page.
        requests.append(request)
        return response(next(pages))

    with using_transport(rest, open_request):
        assert list(rest.list_catalogs()) == [{"name": "main"}, {"name": "other"}]
    assert len(requests) == 3
    first = requests[0]
    assert first.method == "GET"
    assert first.headers["Authorization"] == f"Bearer {TOKEN}"
    assert 0 < first.extensions["timeout"]["read"] <= 10
    assert first.url.path == "/api/2.1/unity-catalog/catalogs"
    assert dict(first.url.params) == {"max_results": "0", "include_browse": "true"}
    assert requests[1].url.params["page_token"] == "page-2"


@pytest.mark.parametrize("operation", ["catalogs", "schemas", "tables"])
def test_client_accepts_omitted_empty_collections(operation: str) -> None:
    # Databricks omits empty collections instead of returning an explicit empty array.
    rest = client()
    with using_transport(rest, lambda request: response({})):
        assert rest.read_page(operation, catalog="main", schema="empty") == ([], None)
        assert (
            list(rest._list(f"/api/2.1/unity-catalog/{operation}", operation, query={}))
            == []
        )


@pytest.mark.parametrize("operation", ["catalogs", "schemas", "tables"])
@pytest.mark.parametrize("durable", [False, True])
def test_client_paginates_omitted_collections(operation: str, durable: bool) -> None:
    # An omitted collection can still carry a continuation to visible metadata.
    rest = client()
    pages = iter(
        [
            {"next_page_token": "next"},
            {operation: [{"name": "visible"}], "next_page_token": "last"},
            {},
        ]
    )
    with using_transport(rest, lambda request: response(next(pages))):
        if durable:
            rows, following = rest.read_page(operation, catalog="main", schema="empty")
            assert (rows, following) == ([], "next")
            rows, following = rest.read_page(
                operation, catalog="main", schema="empty", token=following
            )
            assert (rows, following) == ([{"name": "visible"}], "last")
            assert rest.read_page(
                operation, catalog="main", schema="empty", token=following
            ) == ([], None)
        else:
            assert list(
                rest._list(f"/api/2.1/unity-catalog/{operation}", operation, query={})
            ) == [{"name": "visible"}]


@pytest.mark.parametrize("operation", ["catalogs", "schemas", "tables"])
@pytest.mark.parametrize("value", [None, {}, "", [None]])
def test_client_rejects_explicitly_malformed_collections(
    operation: str, value: object
) -> None:
    # Only omission means empty; malformed provider values must not authorize missing detection.
    rest = client()
    with using_transport(rest, lambda request: response({operation: value})):
        with pytest.raises(ConnectorDiscoveryError):
            rest.read_page(operation, catalog="main", schema="empty")
        with pytest.raises(ConnectorDiscoveryError):
            list(rest._list(f"/api/2.1/unity-catalog/{operation}", operation, query={}))


def test_client_never_forwards_bearer_token_to_redirected_hosts() -> None:
    # A real redirect response must terminate locally rather than disclose credentials to its Location target.
    requests = []

    def redirect(request):
        # Capture only this fixture's requests so following even one redirect fails the assertion.
        requests.append(request)
        return httpx.Response(302, headers={"Location": "https://attacker.example/"})

    rest = client()
    with using_transport(rest, redirect), pytest.raises(ConnectorDiscoveryError):
        list(rest.list_catalogs())
    assert len(requests) == 1 and requests[0].url.host == "workspace.databricks.example"


def test_client_builds_schema_and_table_requests_with_inline_columns() -> None:
    # Required list metadata is requested directly; column discovery never needs per-table detail reads.
    rest = client()
    requested = []

    def open_request(request):
        # The same endpoint returns table and view metadata with optional inline columns.
        requested.append(request)
        collection = "schemas" if request.url.path.endswith("/schemas") else "tables"
        return response({collection: []})

    with using_transport(rest, open_request):
        assert list(rest.list_schemas("main")) == []
        assert list(rest.list_tables("main", "customer", include_columns=True)) == []
        assert list(rest.list_tables("main", "customer", include_columns=False)) == []
    assert dict(requested[0].url.params) == {
        "catalog_name": "main",
        "max_results": "0",
        "include_browse": "true",
    }
    assert dict(requested[1].url.params) == {
        "catalog_name": "main",
        "schema_name": "customer",
        "omit_columns": "false",
        "max_results": "0",
        "include_browse": "true",
    }
    assert requested[2].url.params["omit_columns"] == "true"


@pytest.mark.parametrize(
    ("status", "error_type"),
    [
        (401, ConnectorAuthenticationError),
        (403, ConnectorPermissionError),
        (400, ConnectorConfigurationError),
        (404, ConnectorDiscoveryError),
        (429, ConnectorConnectionError),
        (503, ConnectorConnectionError),
    ],
)
def test_client_maps_http_errors_to_sanitized_connector_errors(
    status: int, error_type: type[Exception]
) -> None:
    # Provider bodies and authentication values never become public exception text.
    rest = client()
    upstream = f"private response {TOKEN}"
    with (
        using_transport(rest, lambda request: httpx.Response(status, content=upstream)),
        pytest.raises(error_type) as captured,
    ):
        list(rest.list_catalogs())
    assert TOKEN not in str(captured.value) and upstream not in str(captured.value)


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ReadTimeout("private timeout"),
        httpx.ConnectError("private network failure"),
    ],
)
def test_client_maps_network_failures_without_reflecting_details(failure) -> None:
    # Transport internals are discarded while retaining a deliberate retryable connector category.
    rest = client()

    def failed(request):
        # A transport exception reproduces the actual pooled client's failure boundary.
        raise failure

    with (
        using_transport(rest, failed),
        pytest.raises(ConnectorConnectionError) as captured,
    ):
        list(rest.list_catalogs())
    expected = (
        ConnectorTimeoutError
        if isinstance(failure, httpx.TimeoutException)
        else ConnectorConnectionError
    )
    assert type(captured.value) is expected
    assert str(captured.value) == expected.user_message


def test_client_rejects_malformed_json_and_repeated_page_tokens() -> None:
    # Invalid JSON and pagination cycles must fail rather than report an authoritative empty population.
    rest = client()
    with (
        using_transport(rest, lambda request: httpx.Response(200, content=b"not json")),
        pytest.raises(ConnectorDiscoveryError),
    ):
        list(rest.list_catalogs())
    pages = iter(
        [
            {"catalogs": [], "next_page_token": "repeat"},
            {"catalogs": [], "next_page_token": "repeat"},
        ]
    )
    with (
        using_transport(rest, lambda request: response(next(pages))),
        pytest.raises(ConnectorDiscoveryError),
    ):
        list(rest.list_catalogs())


def test_mapping_uses_encoded_names_and_native_ids_when_available() -> None:
    catalog = catalog_asset(
        "databricks_prod",
        {"name": "main/catalog", "catalog_id": "native-catalog", "comment": "Main"},
    )
    schema = schema_asset(
        "databricks_prod",
        "main/catalog",
        {"name": "customer data", "comment": "Customer schema"},
        include_relationships=True,
    )
    table = table_asset(
        "databricks_prod",
        "main/catalog",
        "customer data",
        {
            "name": "orders",
            "table_id": "native-table",
            "table_type": "MANAGED",
            "comment": "Orders",
            "columns": [],
        },
        include_relationships=True,
    )
    columns = list(
        column_assets(
            "databricks_prod",
            "main/catalog",
            "customer data",
            {
                "name": "orders",
                "table_type": "MANAGED",
                "columns": [
                    {
                        "name": "order/id",
                        "type_name": "LONG",
                        "type_text": "BIGINT",
                        "nullable": False,
                        "type_precision": 19,
                        "position": 0,
                        "comment": "Order identifier",
                    }
                ],
            },
            include_relationships=True,
        )
    )

    assert catalog.asset_type_code == "catalog"
    assert catalog.external_id == provider_identity("catalog", "native-catalog")
    assert catalog.description == "Main"
    assert catalog.external_qualified_name == (
        "unity_catalog://databricks_prod/main%2Fcatalog"
    )
    assert schema.parent_external_qualified_name == catalog.external_qualified_name
    assert (
        schema.external_id
        == schema_asset(
            "databricks_prod",
            "main/catalog",
            {"name": "customer data", "comment": "Customer schema"},
            include_relationships=True,
        ).external_id
    )
    assert table.external_id == provider_identity("object", "native-table")
    assert table.attributes == {"table_type": "MANAGED"}
    assert table.parent_external_qualified_name == schema.external_qualified_name
    assert columns[0].external_qualified_name.endswith("order%2Fid")
    assert columns[0].attributes == {
        "data_type": "LONG",
        "native_type": "BIGINT",
        "nullable": False,
        "precision": 19,
    }
    assert (
        columns[0].external_id
        == next(
            column_assets(
                "databricks_prod",
                "main/catalog",
                "customer data",
                {
                    "name": "orders",
                    "table_type": "MANAGED",
                    "columns": [
                        {
                            "name": "order/id",
                            "type_name": "LONG",
                            "type_text": "BIGINT",
                            "nullable": False,
                            "type_precision": 19,
                            "position": 0,
                            "comment": "Order identifier",
                        }
                    ],
                },
                include_relationships=True,
            )
        ).external_id
    )
    assert columns[0].description == "Order identifier"
    assert columns[0].parent_external_qualified_name == table.external_qualified_name


def test_mapping_keeps_technical_metadata_small_and_requires_table_columns() -> None:
    table = table_asset(
        "source",
        "main",
        "sales",
        {
            "name": "orders",
            "table_type": "EXTERNAL",
            "table_id": "table-1",
            "comment": "orders table",
            "secret": TOKEN,
        },
        include_relationships=False,
    )
    assert table.metadata_json == {"table_type": "EXTERNAL", "table_id": "table-1"}
    assert table.description == "orders table"
    assert table.parent_external_qualified_name is None
    with pytest.raises(ConnectorDiscoveryError):
        list(
            column_assets(
                "source",
                "main",
                "sales",
                {"name": "orders", "table_type": "MANAGED"},
                include_relationships=True,
            )
        )


def test_unity_catalog_sync_policy_validates_identity_and_missing_scope() -> None:
    scope = DiscoveryScope(catalogs=("main",), schemas=("sales",))
    policy = UnityCatalogSyncPolicy("source", scope, {})
    table = table_asset(
        "source",
        "main",
        "sales",
        {"name": "orders", "table_id": "stable-table-id", "table_type": "MANAGED"},
        include_relationships=True,
    )
    catalog = catalog_asset("source", {"name": "main"})
    assert policy.included_types == ["catalog", "schema", "table", "view", "column"]
    assert policy.asset_order == {
        "catalog": 0,
        "schema": 1,
        "table": 2,
        "view": 2,
        "column": 3,
    }
    assert policy.identity(table) == (
        "main",
        provider_identity("object", "stable-table-id"),
    )
    assert policy.root_asset_type == "catalog"
    assert policy.root_scope_name == "catalogs"
    assert policy.roots({"main"}) == ["unity_catalog://source/main"]
    assert policy.container(
        DiscoveredAsset(
            asset_type_code="column",
            name="id",
            external_qualified_name=qualified_name(
                "source", "main", "sales", "t", "id"
            ),
        )
    ) == qualified_name("source", "main", "sales", "t")
    owner: dict[str, JsonValue] = {
        "connector_type": "unity_catalog",
        "scope_root": "main",
        "container_type": "table",
    }
    assert policy.includes_missing(
        "table", table.external_qualified_name, owner, {"main"}
    )
    assert policy.includes_missing(
        "catalog", catalog.external_qualified_name, owner, {"main"}
    )
    assert not policy.includes_missing(
        "schema", qualified_name("source", "main", "other"), owner, {"main"}
    )
    assert policy.includes_missing(
        "column",
        qualified_name("source", "main", "sales", "orders", "id"),
        owner,
        {"main"},
    )
    assert policy.includes_missing(
        "column",
        qualified_name("source", "main", "sales", "orders", "id"),
        {**owner, "container_type": "view"},
        {"main"},
    )
    for external_name in (
        "unity_catalog://other/main/sales/orders",
        "unity_catalog://source/other/sales/orders",
        "unity_catalog://source/main/sales%2Forders",
    ):
        item = DiscoveredAsset(
            asset_type_code="table",
            name="orders",
            external_qualified_name=external_name,
        )
        with pytest.raises(ConnectorDiscoveryError):
            policy.identity(item)
    with pytest.raises(ConnectorConfigurationError):
        UnityCatalogSyncPolicy("source", DiscoveryScope(databases=("db",)), {})


def connector(
    fake_client: MagicMock | UnityCatalogRestClient,
    *,
    batch_size: int = 100,
    is_cancelled=None,
    config: SourceSystemConnectionRead | None = None,
) -> UnityCatalogMetadataConnector:
    with patch(
        "app.unity_catalog.connector.connector.UnityCatalogRestClient",
        return_value=fake_client,
    ):
        return UnityCatalogMetadataConnector(
            config or configuration(),
            SecretStr(TOKEN),
            "databricks_prod",
            batch_size=batch_size,
            is_cancelled=is_cancelled,
        )


def fake_catalog_client() -> MagicMock:
    result = MagicMock()
    result.list_catalogs.return_value = iter([{"name": "main"}])
    result.list_schemas.return_value = iter([{"name": "sales"}])
    result.list_tables.return_value = iter(
        [
            {
                "name": "orders",
                "table_id": "orders-id",
                "table_type": "MANAGED",
                "columns": [
                    {
                        "name": "id",
                        "type_name": "LONG",
                        "type_text": "BIGINT",
                        "nullable": False,
                        "position": 0,
                    },
                    {
                        "name": "amount",
                        "type_name": "DECIMAL",
                        "type_text": "DECIMAL(8,2)",
                        "nullable": True,
                        "position": 1,
                    },
                ],
            },
            {"name": "active_orders", "table_type": "VIEW", "columns": []},
        ]
    )
    return result


@pytest.mark.parametrize("columns_available", [False, True])
def test_browse_only_scan_retains_visible_assets_without_certifying_hidden_columns(
    columns_available: bool,
) -> None:
    # Browse-only discovery imports available metadata; hidden columns cannot prove that retained columns vanished.
    rest = client()
    actual = connector(rest)
    requests = []
    table = {
        "name": "orders",
        "table_id": "orders-id",
        "table_type": "MANAGED",
        "browse_only": True,
    }
    if columns_available:
        table["columns"] = [{"name": "id", "type_name": "LONG"}]

    def handler(request):
        requests.append(request)
        if request.url.params.get("include_browse") != "true":
            return httpx.Response(403)
        collection = request.url.path.rsplit("/", 1)[-1]
        rows = {
            "catalogs": [{"name": "main", "browse_only": True}],
            "schemas": [{"name": "sales", "browse_only": True}],
            "tables": [table],
        }
        return response({collection: rows[collection]})

    with using_transport(rest, handler):
        assert actual.test_connection().success
        assert [item.name for item in actual.discover_catalogs()] == ["main"]
        assert list(actual.preview_scope())[-1].is_complete
        batches = list(actual.discover(DiscoveryScope()))
    observed = [item for batch in batches for item in batch.assets]
    assert [item.name for item in observed] == (
        ["main", "sales", "orders", "id"]
        if columns_available
        else ["main", "sales", "orders"]
    )
    assert all("description" not in item.model_fields_set for item in observed)
    assert batches[-1].is_complete == columns_available
    # Visible columns are positive observations and cannot certify missing columns.
    hidden = qualified_name("databricks_prod", "main", "sales", "orders", "hidden")
    assert not any(
        item.covers(hidden, "column")
        for batch in batches
        for item in batch.enumerations
    )
    if not columns_available:
        evidence = [
            item
            for batch in batches
            for item in batch.enumerations
            if item.container_identity
            == qualified_name("databricks_prod", "main", "sales")
        ]
        assert len(evidence) == 1
        assert evidence[0].diagnostic == "column_metadata_unavailable"
        assert not evidence[0].covers(
            qualified_name("databricks_prod", "main", "sales", "orders", "hidden"),
            "column",
        )
    assert all(request.method == "GET" for request in requests)
    assert all("/api/2.1/unity-catalog/" in request.url.path for request in requests)


def test_connector_registers_capabilities_tests_one_page_and_discovers_batches() -> (
    None
):
    fake = fake_catalog_client()
    fake.list_catalogs.return_value = iter([{"name": "main"}])
    connector_instance = connector(fake, batch_size=2)

    assert connector_instance.connector_type == "unity_catalog"
    assert connector_instance.capabilities == UNITY_CATALOG_CAPABILITIES
    assert connector_instance.capabilities.supports_catalogs
    assert connector_instance.capabilities.supports_views
    assert connector_instance.test_connection().success
    fake.list_catalogs.assert_called_once_with(max_results=1)
    fake.list_schemas.assert_not_called()
    fake.list_catalogs.return_value = iter([{"name": "main"}])

    batches = list(connector_instance.discover(DiscoveryScope()))
    # The transport drained every page, but an empty column array cannot certify the view schema.
    assert not batches[-1].is_complete
    assert any(
        item.diagnostic == "column_metadata_unavailable"
        for batch in batches
        for item in batch.enumerations
    )
    assert all(not batch.is_complete for batch in batches[:-1])
    assets = [asset for batch in batches for asset in batch.assets]
    assert [asset.asset_type_code for asset in assets] == [
        "catalog",
        "schema",
        "table",
        "column",
        "column",
        "view",
    ]
    assert all(len(batch.assets) <= 2 for batch in batches)
    assert sum(len(batch.relationships) for batch in batches) == 5
    assert fake.list_tables.call_args.kwargs["include_columns"]


def test_connector_filters_catalog_schema_and_column_scopes() -> None:
    fake = fake_catalog_client()
    fake.list_catalogs.return_value = iter([{"name": "other"}, {"name": "main"}])
    connector_instance = connector(fake)
    batches = list(
        connector_instance.discover(
            DiscoveryScope(
                catalogs=("main",),
                schemas=("sales",),
                include_columns=False,
                include_relationships=False,
            )
        )
    )
    assets = [asset for batch in batches for asset in batch.assets]
    assert [asset.asset_type_code for asset in assets] == [
        "catalog",
        "schema",
        "table",
        "view",
    ]
    assert all(asset.parent_external_qualified_name is None for asset in assets)
    fake.list_tables.assert_called_once_with(
        "main", "sales", include_columns=False, max_results=50
    )


def test_connector_cancellation_emits_incomplete_batch_and_no_success_marker() -> None:
    fake = fake_catalog_client()
    cancellation_checks = 0

    def is_cancelled() -> bool:
        nonlocal cancellation_checks
        cancellation_checks += 1
        return cancellation_checks >= 3

    connector_instance = connector(fake, is_cancelled=is_cancelled)
    batches = list(connector_instance.discover(DiscoveryScope()))
    assert batches
    assert not any(batch.is_complete for batch in batches)
    assert any(batch.warnings == ("Discovery cancelled",) for batch in batches)
    fake.list_tables.assert_not_called()


def test_connector_reports_errors_without_emitting_completion() -> None:
    fake = fake_catalog_client()
    fake.list_schemas.side_effect = ConnectorPermissionError()
    batches = list(connector(fake).discover(DiscoveryScope()))
    assert not batches[-1].is_complete
    assert any(
        item.status == "forbidden" for batch in batches for item in batch.enumerations
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"connector_type": "mysql"},
        {"database_name": "analytics"},
        {"ssl_mode": "disabled"},
    ],
)
def test_connector_rejects_incompatible_connection_settings(overrides) -> None:
    with pytest.raises(ConnectorConfigurationError):
        connector(MagicMock(), config=configuration(**overrides))


@pytest.mark.usefixtures("connector_registry_drivers")
def test_default_registry_and_source_type_accept_unity_catalog() -> None:
    # Driver stubs expose every configured adapter, including generic ODBC and SQL warehouse enrichment.
    registry = create_default_registry()
    assert registry.registered_types() == (
        "databricks_sql_warehouse",
        "duckdb",
        "mariadb",
        "mongodb",
        "mysql",
        "odbc",
        "oracle",
        "postgresql",
        "soda",
        "sql_server",
        "unity_catalog",
    )
    from app.source_systems.connection_service import _require_compatible

    _require_compatible(
        SourceSystem(
            code="source", name="source", source_type="databricks_unity_catalog"
        ),
        "unity_catalog",
    )


def test_local_anonymous_http_uses_no_bearer_header():
    # The local open-source server permits metadata reads without Databricks credentials.
    rest = UnityCatalogRestClient(
        "localhost", 8081, "", timeout_seconds=2, protocol="http", authentication="none"
    )
    with patch.object(rest, "_send", return_value={"catalogs": []}) as send:
        assert list(rest.list_catalogs(max_results=1)) == []
    request = send.call_args.args[0]
    assert request.full_url.startswith("http://localhost:8081/")
    assert request.get_header("Authorization") is None


def test_local_catalog_id_is_retained():
    # Native catalog IDs survive the API's alternative field name and later rescans.
    asset = catalog_asset("local", {"name": "finance", "id": "stable-local-id"})
    assert asset.external_id == provider_identity("catalog", "stable-local-id")


def test_excluded_catalog_is_reported_without_child_enumeration():
    # Source configuration can show an excluded name without touching child schemas or tables.
    fake = MagicMock()
    fake.list_catalogs.return_value = iter([{"name": "archive"}])
    with patch(
        "app.unity_catalog.connector.connector.UnityCatalogRestClient",
        return_value=fake,
    ):
        connector = UnityCatalogMetadataConnector(
            configuration(), SecretStr("token"), "source"
        )
        connector.container_filter = lambda _item: False
        batches = list(connector.discover(DiscoveryScope()))
    assert [a.name for b in batches for a in b.assets] == ["archive"]
    fake.list_schemas.assert_not_called()
    fake.list_tables.assert_not_called()


def test_enumeration_failure_retains_pending_container_names():
    # A child permission failure must not discard its already observed catalog identity.
    fake = MagicMock()
    fake.list_catalogs.return_value = iter([{"name": "finance"}])
    fake.list_schemas.side_effect = ConnectorPermissionError()
    with patch(
        "app.unity_catalog.connector.connector.UnityCatalogRestClient",
        return_value=fake,
    ):
        connector = UnityCatalogMetadataConnector(
            configuration(), SecretStr("token"), "source"
        )
        batches = list(connector.discover(DiscoveryScope()))
        assert [item.name for batch in batches for item in batch.assets] == ["finance"]
        assert any(batch.warnings for batch in batches)
        assert not batches[-1].is_complete
        assert any(
            item.status == "forbidden"
            for batch in batches
            for item in batch.enumerations
        )


def test_scope_preview_lists_names_without_columns_definitions_or_detail_requests():
    # The review reuses provider pagination and completeness but cannot trigger a metadata import.
    source = fake_catalog_client()
    adapter = connector(source)
    adapter._include_view_definitions = True
    batches = list(adapter.preview_scope())
    kinds = [item.asset_type_code for batch in batches for item in batch.assets]
    assert kinds == ["catalog", "schema", "table", "view"]
    assert adapter._include_view_definitions is True
    assert all(
        "view_definition" not in (item.metadata_json or {})
        for batch in batches
        for item in batch.assets
    )
    assert source.list_tables.call_args.kwargs["include_columns"] is False
    source.get_table.assert_not_called()


def test_selected_catalog_sample_reports_each_kind_and_zero_visibility():
    # Exercise the same inline metadata contract as a scan, while limiting the claim to the sample.
    rest = client()
    actual = connector(rest)
    requests = []

    def handler(request):
        requests.append(request)
        assert request.url.params.get("include_browse") == "true"
        population = request.url.path.rsplit("/", 1)[-1]
        if population == "catalogs":
            return response({"catalogs": [{"name": "review"}]})
        assert request.url.params.get("catalog_name") == "review"
        if population == "schemas":
            return response({"schemas": [{"name": "sample"}]})
        assert request.url.params.get("omit_columns") == "false"
        return response(
            {
                "tables": [
                    {
                        "name": "table",
                        "table_type": "MANAGED",
                        "columns": [{"name": "id", "type_text": "BIGINT"}],
                    },
                    {"name": "view", "table_type": "VIEW", "columns": [{"name": "id"}]},
                ]
            }
        )

    with using_transport(rest, handler):
        result = actual.test_connection("review")
    assert result.success and result.catalogs_visible
    assert [(item.kind, item.status) for item in result.metadata_samples] == [
        ("table", "verified"),
        ("view", "limited"),
    ]
    assert result.metadata_samples[1].missing_fields == (
        "columns.type_name or columns.type_text",
    )
    assert len(requests) == 3
    with using_transport(rest, lambda request: response({})):
        result = actual.test_connection("review")
    assert (
        result.success
        and result.catalogs_visible is False
        and not result.metadata_samples
    )
