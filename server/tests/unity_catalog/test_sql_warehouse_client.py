"""Statement execution and metadata paging contracts are independent of paid warehouse availability."""

from typing import cast

import httpx2 as httpx
import pytest
from pydantic import SecretStr

from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.runtime_sql import RuntimeQueryError
from app.unity_catalog.sql_warehouse.client import (
    DatabricksSqlClient,
    DatabricksSqlError,
)
from app.unity_catalog.sql_warehouse.connector import DatabricksSqlWarehouseConnector


def result(rows, columns=("name", "comment")):
    # Mock provider pages have the same manifest and string/NULL cell representation as the real API.
    return {
        "statement_id": "statement-1",
        "status": {"state": "SUCCEEDED"},
        "manifest": {
            "truncated": False,
            "total_row_count": len(rows),
            "total_chunk_count": 1,
            "schema": {"columns": [{"name": name} for name in columns]},
        },
        "result": {
            "chunk_index": 0,
            "row_offset": 0,
            "row_count": len(rows),
            "data_array": rows,
        },
    }


def client(handler):
    # Synthetic tokens test authentication placement without relying on external credentials.
    return DatabricksSqlClient(
        "sample.cloud.databricks.com",
        443,
        SecretStr("synthetic-only"),
        UnityCatalogConnectionOptions(
            sql_enrichment_enabled=True, sql_warehouse_id="warehouse-1"
        ),
        transport=httpx.MockTransport(handler),
    )


def test_named_rows_polling_chunks_null_and_warehouse():
    calls = []

    def handler(request):
        # The initial pending statement must be polled and every result page consumed.
        calls.append(request)
        if request.method == "POST":
            return httpx.Response(
                200,
                json={"statement_id": "statement-1", "status": {"state": "PENDING"}},
            )
        if "/chunks/1" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "chunk_index": 1,
                    "row_offset": 1,
                    "row_count": 1,
                    "data_array": [["second", "note"]],
                },
            )
        data = result([["first", None]])
        data["manifest"].update(total_chunk_count=2, total_row_count=2)
        data["result"]["next_chunk_index"] = 1
        return httpx.Response(200, json=data)

    with_client = client(handler)
    try:
        assert with_client.execute(
            "SELECT name, comment FROM system.information_schema.catalogs"
        ) == [{"name": "first", "comment": None}, {"name": "second", "comment": "note"}]
        import json

        assert json.loads(calls[0].content)["warehouse_id"] == "warehouse-1"
        assert len(calls) == 3
    finally:
        with_client.close()


@pytest.mark.parametrize(
    "mutation",
    [
        "truncated",
        "missing_chunk",
        "wrong_offset",
        "external",
        "wrong_schema",
        "too_many",
    ],
)
def test_incomplete_result_never_passes(mutation):
    # No truncated or misaligned response may authorize a phase checkpoint.
    def handler(request):
        if request.url.path.endswith("/cancel"):
            return httpx.Response(200, json={})
        data = result([["one", None]])
        if mutation == "truncated":
            data["manifest"]["truncated"] = True
        if mutation == "missing_chunk":
            data["manifest"]["total_chunk_count"] = 2
        if mutation == "wrong_offset":
            data["result"]["row_offset"] = 3
        if mutation == "external":
            data["result"]["external_links"] = [
                {"external_link": "https://must-not-follow.invalid/secret"}
            ]
        if mutation == "wrong_schema":
            data["manifest"]["schema"]["columns"] = [{"name": "same"}, {"name": "same"}]
        if mutation == "too_many":
            data["manifest"]["total_row_count"] = 501
        return httpx.Response(200, json=data)

    value = client(handler)
    try:
        with pytest.raises(DatabricksSqlError):
            value.execute(
                "SELECT name, comment FROM system.information_schema.catalogs"
            )
    finally:
        value.close()


@pytest.mark.parametrize(
    "code,expected",
    [
        ("TABLE_OR_VIEW_NOT_FOUND", "unavailable"),
        ("PERMISSION_DENIED", "permission_denied"),
        ("OTHER", "query_failed"),
    ],
)
def test_optional_capability_errors_sanitized(code, expected):
    # Missing capabilities and denied access differ from successful empty pages; provider bodies never escape.
    def handler(request):
        if request.url.path.endswith("/cancel"):
            return httpx.Response(200, json={})
        return httpx.Response(
            200,
            json={
                "statement_id": "statement-1",
                "status": {
                    "state": "FAILED",
                    "error": {"error_code": code, "message": "private-token-and-sql"},
                },
            },
        )

    value = client(handler)
    try:
        with pytest.raises(DatabricksSqlError) as caught:
            value.execute("SELECT * FROM system.information_schema.table_tags")
        assert caught.value.code == expected
        assert "private" not in str(caught.value)
    finally:
        value.close()


def test_empty_success_and_cancelled_before_submission():
    # An empty inventory is a query outcome, never deletion authority.
    value = client(lambda request: httpx.Response(200, json=result([])))
    try:
        assert (
            value.execute(
                "SELECT name, comment FROM system.information_schema.catalogs"
            )
            == []
        )
        value.cancelled = lambda: True
        with pytest.raises(RuntimeQueryError, match="cancelled"):
            value.execute("SELECT name FROM system.information_schema.catalogs")
    finally:
        value.close()


def test_scoped_paging_and_sql_validation(monkeypatch):
    # Provider names bind as values; only allowlisted metadata views can become SQL identifiers.
    value = client(lambda request: httpx.Response(500))
    calls = []

    def execute(statement, parameters, **kwargs):
        calls.append((statement, parameters))
        return (
            [{"table_name": str(index)} for index in range(500)]
            if len(calls) == 1
            else []
        )

    monkeypatch.setattr(value, "execute", execute)
    connector = DatabricksSqlWarehouseConnector(client=value)
    try:
        pages = list(connector.information_pages("tables", "catalog'; DROP TABLE x"))
        assert [len(page) for page in pages] == [500, 0]
        assert "OFFSET 500" in calls[1][0]
        assert "DROP TABLE" not in calls[0][0]
        assert calls[0][1][0]["value"] == "catalog'; DROP TABLE x"
        with pytest.raises(KeyError):
            list(connector.information_pages("arbitrary", "main"))
    finally:
        value.close()


def test_files_reuse_paths_limits_and_never_download():
    # File identity and transport are shared with REST inventory; safety limits stop before unbounded traversal.
    from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
    from app.unity_catalog.sql_warehouse.files import DatabricksVolumeFileExtractor

    class Rest:
        def volume_directory_page(self, parent, token):
            # The fixture exposes one directory and one file, with no content download operation.
            return (
                [{"name": "nested", "is_directory": True}]
                if not parent.endswith("nested")
                else [
                    {
                        "name": "synthetic.txt",
                        "is_directory": False,
                        "file_size": 42,
                        "last_modified": 123,
                    }
                ]
            ), None

    pages = list(
        DatabricksVolumeFileExtractor(
            cast(UnityCatalogMetadataConnector, Rest()), 3, 10
        ).pages("unity_catalog://source/main/sales/:volume:files")
    )
    assert [item.asset_type_code for page in pages for item in page] == [
        "directory",
        "file",
    ]
    assert pages[1][0].metadata_json is not None
    assert pages[1][0].metadata_json["file_size"] == 42
    with pytest.raises(DatabricksSqlError):
        list(
            DatabricksVolumeFileExtractor(
                cast(UnityCatalogMetadataConnector, Rest()), 3, 1
            ).pages("unity_catalog://source/main/sales/:volume:files")
        )


def test_source_budget_wraps_statement_requests_but_not_cleanup():
    # Cancellation must remain possible after a source loses ownership or its budget callback starts rejecting work.
    events = []

    def handler(request):
        # Record transport order without allowing any provider access.
        events.append("http")
        return httpx.Response(200, json={})

    with_client = client(handler)
    with_client.before_request = lambda deadline: events.append("budget")
    try:
        with_client.request("GET", "/api/2.0/sql/statements/statement-1")
        assert events == ["budget", "http"]
        events.clear()
        with_client.request(
            "POST", "/api/2.0/sql/statements/statement-1/cancel", cleanup=True
        )
        assert events == ["http"]
    finally:
        with_client.close()


def test_statement_transport_rejects_non_statement_routes():
    # Statement clients use one workspace API family even when no network request has started.
    def handler(request):
        pytest.fail("Non-statement request reached the transport")

    with_client = client(handler)
    try:
        with pytest.raises(RuntimeQueryError, match="query_failed"):
            with_client.request("GET", "/api/2.0/sql/warehouses")
    finally:
        with_client.close()


def test_cancelled_submission_receipt_is_cancelled_at_provider():
    # Cancellation after acceptance must retain the statement ID long enough to cancel provider work.
    stopped = False
    paths = []

    def handler(request):
        # Flip cancellation only after the provider has accepted this submission.
        nonlocal stopped
        paths.append(request.url.path)
        if request.url.path.endswith("/cancel"):
            return httpx.Response(200, json={})
        stopped = True
        return httpx.Response(200, json=result([]))

    statement = DatabricksSqlClient(
        "sample.cloud.databricks.com",
        443,
        SecretStr("synthetic-only"),
        UnityCatalogConnectionOptions(sql_warehouse_id="warehouse-1"),
        is_cancelled=lambda: stopped,
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(RuntimeQueryError) as error:
            statement.execute("SELECT 1")
        assert error.value.code == "cancelled"
        assert paths == [
            "/api/2.0/sql/statements",
            "/api/2.0/sql/statements/statement-1/cancel",
        ]
    finally:
        statement.close()


def test_submission_receipt_delivery_still_obeys_deadline():
    # Deferring cancellation during receipt delivery must not permit an unbounded response stream.
    from time import monotonic

    class ExpiringReceipt(httpx.SyncByteStream):
        def __iter__(self):
            # Expire the original statement budget while its accepted receipt is still arriving.
            yield b'{"statement_id":"statement-1",'
            statement.deadline = monotonic() - 1
            yield b'"status":{"state":"SUCCEEDED"}}'

    requests = []

    def handler(request):
        # An ambiguous submission may not be blindly repeated after a delivery timeout.
        requests.append(request.url.path)
        return httpx.Response(200, stream=ExpiringReceipt())

    statement = client(handler)
    try:
        with pytest.raises(RuntimeQueryError) as error:
            statement.execute("SELECT 1")
        assert error.value.code == "timeout"
        assert requests == ["/api/2.0/sql/statements"]
    finally:
        statement.close()
