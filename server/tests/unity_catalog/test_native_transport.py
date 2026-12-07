"""Native pages reuse connections while retaining private statement and cancellation state."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import httpx2 as httpx
import pytest
from pydantic import SecretStr

from app.connectors.errors import ConnectorCancelledError
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.sql_warehouse import metadata


class Pool(httpx.MockTransport):
    def __init__(self, handler):
        # Observe pool ownership without opening a network connection.
        super().__init__(handler)
        self.closes = 0

    def close(self):
        # Only the owning reader may release connections after its statements finish.
        self.closes += 1
        super().close()


def response():
    # Exercise the real complete-result decoder, including its bounded named-row contract.
    return httpx.Response(
        200,
        json={
            "statement_id": "statement-1",
            "status": {"state": "SUCCEEDED"},
            "manifest": {
                "truncated": False,
                "total_row_count": 1,
                "total_chunk_count": 1,
                "schema": {"columns": [{"name": "value"}]},
            },
            "result": {
                "chunk_index": 0,
                "row_offset": 0,
                "row_count": 1,
                "data_array": [["ok"]],
            },
        },
    )


def reader(pool, cancelled=None):
    # Keep normal source validation and replace only provider I/O.
    instance = metadata.NativeMetadataReader(
        "sample.cloud.databricks.com",
        443,
        SecretStr("synthetic-token"),
        UnityCatalogConnectionOptions(
            authentication="bearer", protocol="https", sql_warehouse_id="warehouse-1"
        ),
        cancelled,
    )
    instance._sql_transport.close()
    instance._sql_transport = pool
    return instance


@pytest.mark.parametrize("concurrent", [False, True])
def test_pool_reuse_preserves_private_statement_clients(monkeypatch, concurrent):
    # Sequential and overlapping pages may share sockets, but not deadlines, byte counters or client lifecycle.
    barrier = Barrier(2) if concurrent else None
    requests, hooks, clients = [], [], []

    def handle(request):
        # Authentication and limits must remain attached to every independent statement request.
        requests.append(request)
        assert request.headers["Authorization"] == "Bearer synthetic-token"
        assert json.loads(request.content)["row_limit"] == 501
        if barrier:
            barrier.wait(timeout=5)
        return response()

    pool = Pool(handle)
    instance = reader(pool)
    instance.before_request = lambda deadline: hooks.append(deadline)
    original = metadata.DatabricksSqlClient

    def statement_client(*args, **kwargs):
        # Observe real statement clients rather than substituting their decoding or cleanup.
        client = original(*args, **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(metadata, "DatabricksSqlClient", statement_client)
    try:
        if concurrent:
            with ThreadPoolExecutor(max_workers=2) as workers:
                jobs = [
                    workers.submit(instance.query, "SELECT 1", []) for _ in range(2)
                ]
                results = [job.result(timeout=10) for job in jobs]
        else:
            results = [instance.query("SELECT 1", []) for _ in range(2)]
        assert results == [[{"value": "ok"}], [{"value": "ok"}]]
        assert len(clients) == len({id(client) for client in clients}) == 2
        assert all(client.client.is_closed for client in clients)
        assert all(client.received_bytes > 0 for client in clients)
        assert len(requests) == len(hooks) == 2
        assert pool.closes == 0
    finally:
        instance.close()
    assert pool.closes == 1


def test_cancelled_statement_cleanup_preserves_pool_for_recovery(monkeypatch):
    # Cancellation cleans up its own provider execution while the next page retains a usable source pool.
    cancelled, calls = Event(), []

    def handle(request):
        # The first submission loses ownership, then a later independent statement succeeds.
        calls.append(request.url.path)
        if request.url.path.endswith("/cancel"):
            return httpx.Response(200, json={})
        if len(calls) == 1:
            return httpx.Response(
                200,
                json={"statement_id": "statement-1", "status": {"state": "PENDING"}},
            )
        return response()

    original = metadata.DatabricksSqlClient.request

    def request(client, method, path, body=None, **kwargs):
        # Lose ownership after decoding the provider ID, so cancellation can target that exact execution.
        payload = original(client, method, path, body, **kwargs)
        if method == "POST" and path == "/api/2.0/sql/statements" and len(calls) == 1:
            cancelled.set()
        return payload

    monkeypatch.setattr(metadata.DatabricksSqlClient, "request", request)
    pool = Pool(handle)
    instance = reader(pool, cancelled.is_set)
    try:
        with pytest.raises(ConnectorCancelledError):
            instance.query("SELECT 1", [])
        assert calls == [
            "/api/2.0/sql/statements",
            "/api/2.0/sql/statements/statement-1/cancel",
        ]
        assert pool.closes == 0
        cancelled.clear()
        assert instance.query("SELECT 1", []) == [{"value": "ok"}]
    finally:
        instance.close()
    assert pool.closes == 1


def test_reader_uses_current_request_budget_callback():
    # A pooled reader must use the current quota and ownership callback for each independent statement.
    pool = Pool(lambda request: response())
    instance = reader(pool)
    callbacks = []
    try:
        instance.before_request = lambda deadline: callbacks.append("first")
        assert instance.query("SELECT 1", []) == [{"value": "ok"}]
        instance.before_request = lambda deadline: callbacks.append("second")
        assert instance.query("SELECT 1", []) == [{"value": "ok"}]
        assert callbacks == ["first", "second"]
        assert pool.closes == 0
    finally:
        instance.close()
    assert pool.closes == 1
