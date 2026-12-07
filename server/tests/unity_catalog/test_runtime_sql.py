"""Statement API contracts are exercised over controlled HTTP, never a live warehouse."""

import json
from datetime import datetime

import httpx2 as httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.source_systems.schemas import SourceSystemConnectionCreate
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.runtime_sql import COLUMNS, RuntimeQueryError, RuntimeSqlClient

START = datetime(2026, 11, 28)
END = datetime(2026, 11, 29)


def options(**values):
    # Existing connections remain SQL-free until runtime collection is explicitly enabled.
    return UnityCatalogConnectionOptions(
        import_runtime_lineage=True, sql_warehouse_id="warehouse-1", **values
    )


def succeeded(rows, *, chunks=1, truncated=False):
    # The controlled provider returns the same manifest contract as Databricks INLINE JSON_ARRAY.
    return {
        "statement_id": "statement-1",
        "status": {"state": "SUCCEEDED"},
        "manifest": {
            "truncated": truncated,
            "total_row_count": len(rows),
            "total_chunk_count": chunks,
            "schema": {"columns": [{"name": name} for name in COLUMNS]},
        },
        "result": {
            "chunk_index": 0,
            "row_offset": 0,
            "row_count": len(rows),
            "data_array": rows,
        },
    }


def client(handler, **kwargs):
    # The normal HTTPS transport path is retained with controlled, credential-free response bodies.
    return RuntimeSqlClient(
        "sample.cloud.databricks.com",
        443,
        SecretStr("synthetic-token"),
        options(),
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


def test_poll_and_every_chunk_with_parameters():
    requests = []
    row = ["main", "sales", "a", "main", "sales", "b", "2026-11-28T12:00:00Z"]

    def handler(request):
        # Warehouse selection belongs in the SQL submission body, not metadata requests.
        requests.append(request)
        if request.method == "POST":
            body = json.loads(request.content)
            assert body["warehouse_id"] == "warehouse-1"
            assert body["parameters"][0]["name"] == "window_start"
            assert (
                ":window_start" in body["statement"] and "2026" not in body["statement"]
            )
            return httpx.Response(
                200,
                json={"statement_id": "statement-1", "status": {"state": "PENDING"}},
            )
        if "/result/chunks/1" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "chunk_index": 1,
                    "row_offset": 1,
                    "row_count": 1,
                    "data_array": [row],
                },
            )
        data = succeeded([row, row], chunks=2)
        data["result"].update(row_count=1, data_array=[row], next_chunk_index=1)
        return httpx.Response(200, json=data)

    connection = client(handler)
    try:
        assert connection.query(START, END) == [row, row]
        assert len(requests) == 3
    finally:
        connection.close()


def test_successful_empty_is_distinct_from_failure():
    connection = client(lambda _: httpx.Response(200, json=succeeded([], chunks=0)))
    try:
        assert connection.query(START, END) == []
    finally:
        connection.close()


def test_view_ddl_polls_to_success_without_a_row_manifest():
    statement = "CREATE VIEW `catalog`.`schema`.`view` AS SELECT 1"

    def handler(request):
        if request.method == "POST":
            assert request.url.path == "/api/2.0/sql/statements"
            body = json.loads(request.content)
            assert body["warehouse_id"] == "warehouse-1"
            assert body["statement"] == statement
            return httpx.Response(
                200,
                json={"statement_id": "statement-1", "status": {"state": "PENDING"}},
            )
        assert request.url.path == "/api/2.0/sql/statements/statement-1"
        return httpx.Response(200, json={"status": {"state": "SUCCEEDED"}})

    connection = client(handler)
    try:
        connection.execute_view_ddl(statement)
    finally:
        connection.close()


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "authentication_failed"),
        (403, "permission_denied"),
        (404, "warehouse_error"),
        (500, "query_failed"),
    ],
)
def test_http_failures_are_sanitized(status, code):
    # No provider text or synthetic credential appears in the classified exception.
    connection = client(
        lambda _: httpx.Response(status, text="private body synthetic-token")
    )
    try:
        with pytest.raises(RuntimeQueryError) as error:
            connection.query(START, END)
        assert error.value.code == code
        assert "private" not in str(error.value) and "synthetic-token" not in str(
            error.value
        )
    finally:
        connection.close()


@pytest.mark.parametrize(
    "mutation", ["truncated", "missing_chunk", "wrong_schema", "row_count", "bad_state"]
)
def test_incomplete_results_never_pass(mutation):
    data = succeeded([])
    if mutation == "truncated":
        data["manifest"]["truncated"] = True
    elif mutation == "missing_chunk":
        data["manifest"]["total_chunk_count"] = 2
    elif mutation == "wrong_schema":
        data["manifest"]["schema"]["columns"] = []
    elif mutation == "row_count":
        data["manifest"]["total_row_count"] = 1
    else:
        data["status"]["state"] = "FAILED"
    requests = []

    def handler(request):
        # Failed complete-result verification must also attempt remote cancellation.
        requests.append(request.url.path)
        return httpx.Response(200, json=data)

    connection = client(handler)
    try:
        with pytest.raises(RuntimeQueryError):
            connection.query(START, END)
        assert requests[-1].endswith("/cancel")
    finally:
        connection.close()


def test_deadline_and_cancel_before_submission():
    # Requests do not escape after the caller's cancellation or deadline.
    for settings, code in [
        ({"is_cancelled": lambda: True}, "cancelled"),
        ({"timeout_seconds": 0}, "timeout"),
    ]:
        connection = client(lambda _: pytest.fail("unexpected SQL request"), **settings)
        try:
            with pytest.raises(RuntimeQueryError) as error:
                connection.query(START, END)
            assert error.value.code == code
        finally:
            connection.close()


@pytest.mark.parametrize(
    "values",
    [
        {"import_runtime_lineage": True},
        {"import_runtime_lineage": True, "sql_warehouse_id": "   "},
        {"import_runtime_lineage": True, "sql_warehouse_id": "w", "protocol": "http"},
        {
            "import_runtime_lineage": True,
            "sql_warehouse_id": "w",
            "authentication": "none",
        },
    ],
)
def test_runtime_configuration_requires_warehouse_and_https_token(values):
    # Required-field validation is authoritative even when callers bypass the Vue controls.
    with pytest.raises(ValidationError):
        UnityCatalogConnectionOptions.model_validate(values)


def test_oss_configuration_and_legacy_defaults():
    # Anonymous local scans and old saved options do not gain a warehouse requirement.
    assert not UnityCatalogConnectionOptions().import_runtime_lineage
    assert (
        UnityCatalogConnectionOptions(
            protocol="http", authentication="none"
        ).sql_warehouse_id
        is None
    )
    assert (
        UnityCatalogConnectionOptions(
            import_runtime_lineage=False, sql_warehouse_id=" "
        ).sql_warehouse_id
        is None
    )
    with pytest.raises(ValidationError):
        SourceSystemConnectionCreate(
            connector_type="unity_catalog",
            host="oss.example.test",
            port=443,
            is_enabled=True,
            connection_options_json=options(),
        )


def test_statement_transport_accepts_domain_owned_select_contract():
    # The transport reads an adapter-defined result and has no built-in lineage table or schema.
    from app.unity_catalog.statement_client import RuntimeSqlClient as StatementClient

    def handler(request):
        payload = json.loads(request.content)
        assert payload["statement"] == "SELECT current_user() AS actor"
        result = succeeded([["fixture-user"]])
        result["manifest"]["schema"]["columns"] = [{"name": "actor"}]
        return httpx.Response(200, json=result)

    transport = StatementClient(
        "sample.cloud.databricks.com",
        443,
        SecretStr("synthetic-token"),
        options(),
        transport=httpx.MockTransport(handler),
    )
    try:
        assert transport.execute_rows(
            "SELECT current_user() AS actor", expected_columns=("actor",)
        ) == [["fixture-user"]]
        assert not hasattr(transport, "query")
    finally:
        transport.close()


def test_runtime_connection_probe_checks_both_selected_capabilities():
    # Table and column access are separate permissions and must each be verified when selected.
    seen = []

    def handler(request):
        statement = json.loads(request.content)["statement"]
        seen.append(statement)
        result = succeeded([])
        result["manifest"]["schema"]["columns"] = [{"name": "event_time"}]
        return httpx.Response(200, json=result)

    adapter = client(handler)
    try:
        assert adapter.test(START) == []
        assert len(seen) == 2
        assert "system.access.table_lineage" in seen[0]
        assert "system.access.column_lineage" in seen[1]
    finally:
        adapter.close()
