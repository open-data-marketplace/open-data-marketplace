"""Controlled provider failures exercise real pagination and normalized scope evidence."""

from unittest.mock import MagicMock, patch

import httpx2 as httpx
import pytest

from app.connectors.errors import (
    ConnectorCancelledError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorPermissionError,
)
from app.connectors.models import (
    DiscoveryBatch,
    DiscoveryEnumeration,
    DiscoveryScope,
    complete_column_population,
)
from app.source_systems.scan_history import record_batch_diagnostics
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.connector.staging import UnityStagedDiscovery
from app.unity_catalog.sync.staging_store import Population, StagingStore
from tests.connectors.unity_catalog.test_unity_catalog_connector import (
    client,
    connector,
    fake_catalog_client,
    response,
    using_transport,
)


def test_mixed_browse_and_select_access_keeps_healthy_scopes_and_skips_denied_scopes():
    # One permission-filtered inventory supports both access paths without probing hidden catalog names.
    rest = client()
    actual = connector(rest)
    requests = []

    def handler(request):
        requests.append(request)
        assert request.method == "GET"
        operation = request.url.path.rsplit("/", 1)[-1]
        assert request.url.params["include_browse"] == (
            "false" if operation == "select.healthy.select_table" else "true"
        )
        catalog = request.url.params.get("catalog_name")
        schema = request.url.params.get("schema_name")
        if operation == "catalogs":
            # The provider omits a third catalog for which neither permission path grants visibility.
            return response(
                {
                    "catalogs": [
                        {"name": "browse", "browse_only": True},
                        {"name": "select", "browse_only": False},
                        {"name": "lost_access", "browse_only": True},
                    ]
                }
            )
        if operation == "schemas":
            if catalog == "lost_access":
                return httpx.Response(403)
            return response({"schemas": [{"name": "denied"}, {"name": "healthy"}]})
        if operation == "tables":
            if schema == "denied":
                return httpx.Response(403)
            return response(
                {
                    "tables": [
                        {
                            "name": catalog + "_table",
                            "table_type": "MANAGED",
                            "browse_only": catalog == "browse",
                            "columns": [{"name": "id", "type_name": "LONG"}],
                        }
                    ]
                }
            )
        if operation == "select.healthy.select_table":
            return response(
                {
                    "catalog_name": "select",
                    "schema_name": "healthy",
                    "name": "select_table",
                    "table_type": "MANAGED",
                    "columns": [{"name": "id", "type_name": "LONG"}],
                }
            )
        pytest.fail("Discovery attempted a non-metadata endpoint")

    with using_transport(rest, handler):
        assert actual.test_connection().success
        assert [item.name for item in actual.discover_catalogs()] == [
            "browse",
            "select",
            "lost_access",
        ]
        batches = list(actual.discover(DiscoveryScope()))
    observed = [item for batch in batches for item in batch.assets]
    assert {item.name for item in observed if item.asset_type_code == "table"} == {
        "browse_table",
        "select_table",
    }
    evidence = {
        item.container_identity: item
        for batch in batches
        for item in batch.enumerations
    }
    prefix = "unity_catalog://databricks_prod/"
    # Both access paths import visible Columns, but only full detail provides a column receipt.
    assert {
        item.external_qualified_name
        for item in observed
        if item.asset_type_code == "column"
    } == {
        prefix + "browse/healthy/browse_table/id",
        prefix + "select/healthy/select_table/id",
    }
    for denied in ("browse/denied", "select/denied", "lost_access"):
        assert evidence[prefix + denied].status == "forbidden"
        assert evidence[prefix + denied].diagnostic == "permission_denied"
        assert not evidence[prefix + denied].covers(
            prefix + denied + "/old_table", "table"
        )
    for healthy in ("browse/healthy", "select/healthy"):
        # Visible rows are useful, but a permission-filtered Databricks listing cannot prove absence.
        assert evidence[prefix + healthy].status == "limited"
        assert not evidence[prefix + healthy].covers(
            prefix + healthy + "/old_table", "table"
        )
    assert complete_column_population(
        prefix + "select/healthy/select_table", list(evidence.values())
    )
    assert not complete_column_population(
        prefix + "browse/healthy/browse_table", list(evidence.values())
    )
    assert not batches[-1].is_complete
    assert all(
        request.url.params.get("catalog_name") != "invisible" for request in requests
    )
    assert all(
        request.url.params.get("catalog_name") != "lost_access"
        or request.url.path.endswith("/schemas")
        for request in requests
    )


@pytest.mark.parametrize("staged", [False, True])
@pytest.mark.parametrize(
    "detail_problem",
    [None, "denied", "wrong_id", "untyped", "browse_only", "projection_mismatch"],
)
def test_databricks_detail_controls_exact_column_evidence(staged, detail_problem):
    # Agreeing projections certify columns. List-only columns remain visible without certifying absence.
    rest = client()
    actual = connector(rest)
    listed: dict[str, object] = {
        "name": "orders",
        "table_id": "orders-id",
        "table_type": "VIEW",
        "columns": [{"name": "verified", "type_name": "LONG"}],
    }
    if detail_problem in {"browse_only", "projection_mismatch"}:
        listed["columns"] = [
            {"name": "verified", "type_name": "LONG"},
            {"name": "list_only", "type_name": "STRING"},
        ]

    if detail_problem == "browse_only":
        # A broad listing may expose names without permission to verify the corresponding columns.
        listed["browse_only"] = True

    def handler(request):
        operation = request.url.path.rsplit("/", 1)[-1]
        if operation == "catalogs":
            return response({"catalogs": [{"name": "main"}]})
        if operation == "schemas":
            return response({"schemas": [{"name": "sales"}]})
        if operation == "tables":
            return response({"tables": [listed]})
        assert operation == "main.sales.orders"
        assert request.url.params["include_browse"] == "false"
        assert request.url.params["omit_columns"] == "false"
        if detail_problem == "denied":
            return httpx.Response(403)
        return response(
            {
                **listed,
                "catalog_name": "main",
                "schema_name": "sales",
                "table_id": "other-id" if detail_problem == "wrong_id" else "orders-id",
                "columns": [
                    {"name": "verified"}
                    if detail_problem == "untyped"
                    else {"name": "verified", "type_name": "LONG"}
                ],
            }
        )

    schema = "unity_catalog://databricks_prod/main/sales"
    table = schema + "/orders"
    with using_transport(rest, handler):
        if staged:
            store = MagicMock(spec=StagingStore)
            store.context = MagicMock(
                scope=DiscoveryScope(), source_code="databricks_prod"
            )
            store.settings = MagicMock(
                max_page_rows=10, comparison_mode="off", native_schema_batch_size=0
            )
            actual_stage = UnityStagedDiscovery(store, actual)
            store.unit.side_effect = lambda operation: operation()
            actual_stage.discover_page(
                Population(1, 1, "tables", "main", "sales", schema, 0, None)
            )
            args = store.commit_page.call_args
            _, assets, children, _ = args.args
            evidence = [
                DiscoveryEnumeration(
                    container_identity=schema,
                    asset_type_codes=("table", "view", "column"),
                    status=args.kwargs["status"],
                ),
                *(
                    DiscoveryEnumeration.model_validate(
                        {
                            "container_identity": child["locator"],
                            "asset_type_codes": child["kinds"],
                            "status": child["status"],
                            "diagnostic": child["diagnostic"],
                        }
                    )
                    for child in children
                ),
            ]
        else:
            batches = list(actual.discover(DiscoveryScope()))
            assets = [asset for batch in batches for asset in batch.assets]
            evidence = [item for batch in batches for item in batch.enumerations]
    if detail_problem == "browse_only":
        # Both execution paths preserve limited visibility without certifying the listed columns.
        assert any(
            entry.container_identity == schema and entry.status == "limited"
            for entry in evidence
        )
    if detail_problem == "projection_mismatch":
        assert any(
            entry.container_identity == table and entry.status == "limited"
            for entry in evidence
        )
    assert complete_column_population(table, evidence) is (detail_problem is None)
    assert not any(item.covers(schema + "/unseen", "view") for item in evidence)
    assert [asset.name for asset in assets if asset.asset_type_code == "column"] == (
        ["verified"]
        if detail_problem is None
        else ["verified", "list_only"]
        if detail_problem in {"browse_only", "projection_mismatch"}
        else []
    )


def test_second_page_failure_has_no_completed_scope_and_continues_other_schemas():
    # Page-one observations remain usable without pretending that unseen page-two objects vanished.
    fake = fake_catalog_client()
    fake.list_schemas.return_value = iter([{"name": "broken"}, {"name": "healthy"}])
    actual = connector(fake)
    rest = UnityCatalogRestClient(
        "localhost", 8081, "", timeout_seconds=1, protocol="http", authentication="none"
    )

    def response(_path, query, **_kwargs):
        # Real client pagination, rather than a mocked success iterator, reaches the failing second request.
        if query.get("page_token"):
            raise ConnectorConnectionError()
        return {
            "tables": [{"name": "seen", "table_type": "VIEW", "columns": []}],
            "next_page_token": "second",
        }

    with patch.object(rest, "_get", side_effect=response):
        fake.list_tables.side_effect = lambda c, s, **kw: (
            rest.list_tables(c, s, **kw) if s == "broken" else iter([])
        )
        batches = list(actual.discover(DiscoveryScope()))
    scopes = {e.container_identity: e for b in batches for e in b.enumerations}
    assert scopes["unity_catalog://databricks_prod/main/broken"].status == "unavailable"
    assert scopes["unity_catalog://databricks_prod/main/healthy"].status == "complete"
    assert not batches[-1].is_complete
    assert any(a.name == "seen" for b in batches for a in b.assets)


@pytest.mark.parametrize(
    "error,status",
    [
        (ConnectorPermissionError, "forbidden"),
        (ConnectorDiscoveryError, "failed"),
        (ConnectorConnectionError, "unavailable"),
    ],
)
def test_unavailable_and_empty_populations_are_distinct(error, status):
    # A denied schema and a successful empty schema have different durable evidence.
    fake = fake_catalog_client()
    fake.list_schemas.return_value = iter([{"name": "held"}, {"name": "empty"}])
    fake.list_tables.side_effect = lambda _c, s, **_kw: (
        (_ for _ in ()).throw(error()) if s == "held" else iter([])
    )
    batches = list(connector(fake).discover(DiscoveryScope()))
    scopes = {e.container_identity: e.status for b in batches for e in b.enumerations}
    assert scopes["unity_catalog://databricks_prod/main/held"] == status
    assert scopes["unity_catalog://databricks_prod/main/empty"] == "complete"
    assert not batches[-1].is_complete


def test_omitted_empty_tables_complete_schema_discovery():
    # Empty Databricks responses must finish the schema rather than hold its coverage incomplete.
    fake = fake_catalog_client()
    rest = UnityCatalogRestClient(
        "localhost", 8081, "", timeout_seconds=1, protocol="http", authentication="none"
    )
    try:
        with patch.object(rest, "_get", return_value={}):
            fake.list_tables.side_effect = rest.list_tables
            batches = list(connector(fake).discover(DiscoveryScope()))
    finally:
        rest.close()
    scopes = {e.container_identity: e.status for b in batches for e in b.enumerations}
    assert scopes["unity_catalog://databricks_prod/main/sales"] == "complete"
    assert batches[-1].is_complete
    assert not any(batch.warnings for batch in batches)


@pytest.mark.parametrize("browse_only", [False, True])
def test_visibility_limits_are_not_retrieval_warnings(browse_only):
    # A successful permission-filtered scan preserves absence safeguards without reporting a retrieval problem.
    fake = fake_catalog_client()
    fake.authoritative_inventory = False
    fake.list_tables.return_value = iter(
        [{"name": "seen", "table_type": "VIEW", "browse_only": browse_only}]
    )
    batches = list(connector(fake).discover(DiscoveryScope(include_columns=False)))
    assert batches[-1].is_complete
    assert not any(batch.warnings for batch in batches)
    evidence = [item for batch in batches for item in batch.enumerations]
    assert any(item.status == "limited" for item in evidence)
    assert all(not item.covers("unseen", "table") for item in evidence)


@pytest.mark.parametrize(
    "status,diagnostic,has_warning",
    [
        ("limited", "visibility_unverified", False),
        ("limited", "browse_only_visibility", False),
        ("forbidden", "permission_denied", True),
    ],
)
def test_staged_replay_distinguishes_visibility_from_retrieval_failures(
    status, diagnostic, has_warning
):
    # Accepted staged evidence must use the same warning policy as direct discovery.
    store = MagicMock(spec=StagingStore)
    store.context = MagicMock(scope=DiscoveryScope())
    store.unit.side_effect = [None, None]
    evidence = DiscoveryEnumeration(
        container_identity=None,
        asset_type_codes=("catalog",),
        status=status,
        diagnostic=diagnostic,
    )
    store.replay.return_value = iter(
        [([], evidence.model_dump(mode="json"), ("enumeration", 1), True)]
    )
    actual = UnityStagedDiscovery(store, connector(fake_catalog_client()))
    with (
        patch("app.unity_catalog.sync.concurrency.coordinate"),
        patch("app.unity_catalog.sync.identity_validation.validate"),
        patch("app.unity_catalog.sync.comparison.calculate"),
    ):
        batches = list(actual.batches())
    assert len(batches) == 1
    assert bool(batches[0].warnings) is has_warning
    assert batches[0].enumerations == (evidence,)
    with (
        patch("app.source_systems.scan_history.ensure_scan_operation"),
        patch("app.source_systems.scan_history.add_diagnostic") as add,
    ):
        record_batch_diagnostics(
            MagicMock(),
            MagicMock(),
            DiscoveryBatch(enumerations=(evidence,), is_complete=False),
        )
    assert add.called is has_warning


def test_repeated_pagination_token_is_bounded_and_cancelled_is_not_empty():
    # A looping cursor fails after two requests; cancellation must never silently return an empty success.
    rest = UnityCatalogRestClient(
        "localhost", 8081, "", timeout_seconds=1, protocol="http", authentication="none"
    )
    with patch.object(
        rest, "_get", return_value={"catalogs": [], "next_page_token": "loop"}
    ) as get:
        with pytest.raises(ConnectorDiscoveryError):
            list(rest.list_catalogs())
        assert get.call_count == 2
    rest._is_cancelled = lambda: True
    with pytest.raises(ConnectorCancelledError):
        list(rest.list_catalogs())


def test_bad_object_does_not_block_later_objects_but_holds_schema_incomplete():
    # Inconsistent detail payloads cannot suppress valid siblings or authorize missing detection.
    fake = fake_catalog_client()
    fake.list_tables.return_value = iter(
        [
            {"name": "gone", "table_type": "VIEW", "columns": [{"nullable": False}]},
            {"name": "valid", "table_type": "VIEW", "columns": []},
        ]
    )
    batches = list(connector(fake).discover(DiscoveryScope()))
    names = [a.name for b in batches for a in b.assets]
    # A malformed child column does not erase the positively observed parent table.
    assert "valid" in names and "gone" in names
    assert not any(a.asset_type_code == "column" for b in batches for a in b.assets)
    assert not batches[-1].is_complete
    assert any(
        e.diagnostic == "column_metadata_unavailable"
        for b in batches
        for e in b.enumerations
    )


def test_completed_scope_survives_persisted_json_without_broadening_boundary():
    # Reconciliation consumes the same immutable evidence after a database JSON round trip.
    original = DiscoveryEnumeration(
        container_identity="unity_catalog://source/main/sales",
        asset_type_codes=("table", "view", "column"),
        status="complete",
    )
    stored = DiscoveryEnumeration.model_validate(original.model_dump(mode="json"))
    assert stored == original
    assert stored.covers("unity_catalog://source/main/sales/a/id", "column")
    assert not stored.covers("unity_catalog://source/main/sales_other/a", "table")
    assert not stored.model_copy(update={"status": "incomplete"}).covers(
        "unity_catalog://source/main/sales/a", "table"
    )


def test_bearer_client_refuses_plaintext_before_transport():
    # Saved settings must never deliver reusable credentials to an HTTP transport.
    from app.connectors.errors import ConnectorConfigurationError

    with pytest.raises(ConnectorConfigurationError):
        UnityCatalogRestClient(
            "localhost", 8081, "fixture", timeout_seconds=1, protocol="http"
        )


@pytest.mark.parametrize(
    ("limit", "page", "expected_requests"),
    [
        ("_MAX_LIST_PAGES", {"catalogs": [], "next_page_token": "continue"}, 1),
        ("_MAX_LIST_ROWS", {"catalogs": [{}, {}]}, 1),
        ("_MAX_PAGE_TOKEN_LENGTH", {"catalogs": [], "next_page_token": "too-long"}, 1),
    ],
)
def test_inventory_rejects_unbounded_provider_pages(
    monkeypatch, limit, page, expected_requests
):
    # Budget exhaustion must surface as incomplete discovery.
    from app.unity_catalog.connector import client

    monkeypatch.setattr(client, limit, 1)
    with patch.object(UnityCatalogRestClient, "_get", return_value=page) as get:
        rest = UnityCatalogRestClient(
            "localhost",
            8081,
            "",
            timeout_seconds=1,
            protocol="http",
            authentication="none",
        )
        with pytest.raises(ConnectorDiscoveryError):
            list(rest.list_catalogs())
        assert get.call_count == expected_requests
        assert get.call_args.kwargs["deadline"] > 0
        rest.close()
