"""Client deadlines and metadata budgets use controlled local Source endpoints only."""

import socket
import struct
from contextlib import contextmanager
from threading import Event, Thread
from time import monotonic

import pytest

from app.connectors.errors import (
    ConnectorCancelledError,
    ConnectorDiscoveryError,
    ConnectorTimeoutError,
)
from app.connectors.metadata_limits import MAX_METADATA_FIELD_BYTES
from app.connectors.models import DiscoveryScope
from app.connectors.postgresql.connection import SourceConnection
from app.connectors.postgresql.settings import (
    PostgreSQLDiscoverySettings,
    postgresql_discovery_settings,
)
from tests.connectors.postgresql.test_postgresql_connector import adapter


@contextmanager
def unresponsive_postgresql():
    # Complete a minimal PostgreSQL startup, then ignore query progress and cancellation acknowledgements.
    ready, queried, disconnected, stop = Event(), Event(), Event(), Event()
    errors = []
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.settimeout(3)

    def message(kind: bytes, body: bytes) -> bytes:
        # The fixture emits only standard startup frames, never remote credentials or catalogue payloads.
        return kind + struct.pack("!I", len(body) + 4) + body

    def serve() -> None:
        # A real driver must return when the application closes the socket, even though the peer never cancels a query.
        try:
            with listener.accept()[0] as peer:
                peer.settimeout(0.1)
                startup = bytearray()
                while (
                    len(startup) < 4
                    or len(startup) < struct.unpack("!I", startup[:4])[0]
                ):
                    startup.extend(peer.recv(4096))
                peer.sendall(
                    message(b"R", struct.pack("!I", 0))
                    + message(b"S", b"server_version\x0016.0\x00")
                    + message(b"S", b"client_encoding\x00UTF8\x00")
                    + message(b"S", b"standard_conforming_strings\x00on\x00")
                    + message(b"K", struct.pack("!II", 1, 1))
                    + message(b"Z", b"I")
                )
                ready.set()
                while not stop.is_set():
                    try:
                        payload = peer.recv(4096)
                    except TimeoutError:
                        continue
                    if not payload:
                        disconnected.set()
                        return
                    queried.set()
        except Exception as error:
            errors.append(error)
        finally:
            ready.set()

    thread = Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield listener.getsockname()[1], queried, disconnected
        assert not errors, errors
    finally:
        stop.set()
        listener.close()
        thread.join(timeout=4)
        assert not thread.is_alive()


def source_connection(port: int) -> SourceConnection:
    # This never connects to the configured application database or any registered external source.
    return SourceConnection.connect(
        host="127.0.0.1",
        port=port,
        dbname="fixture",
        user="fixture",
        password="synthetic",
        sslmode="disable",
        connect_timeout=1,
        autocommit=True,
    )


def test_unresponsive_source_is_closed_without_server_cooperation():
    # A server-owned statement timeout is deliberately absent; the client alone must release the worker.
    with unresponsive_postgresql() as (port, queried, disconnected):
        with source_connection(port) as connection:
            connection.operation_seconds = 0.15
            started = monotonic()
            with pytest.raises(ConnectorTimeoutError):
                connection.execute("SELECT 1")
            assert monotonic() - started < 1
            assert queried.is_set() and connection.closed
            assert disconnected.wait(1)


def test_cancellation_interrupts_a_blocked_driver_read():
    # Cancellation must reach a stalled source without waiting for the generator to yield a metadata batch.
    with unresponsive_postgresql() as (port, queried, disconnected):
        with source_connection(port) as connection:
            connection.operation_seconds = 2
            connection.cancelled = queried.is_set
            started = monotonic()
            with pytest.raises(ConnectorCancelledError):
                connection.execute("SELECT 1")
            assert monotonic() - started < 1 and connection.closed
            assert disconnected.wait(1)


def test_whole_scan_deadline_cannot_be_extended_by_another_operation():
    # The shared lease heartbeat cannot extend the connection's fixed whole-scan deadline.
    with unresponsive_postgresql() as (port, queried, disconnected):
        with source_connection(port) as connection:
            connection.operation_seconds = 2
            connection.deadline = monotonic() + 0.15
            started = monotonic()
            with pytest.raises(ConnectorTimeoutError):
                connection.execute("SELECT 1")
            assert monotonic() - started < 1 and queried.is_set()
            assert connection.closed and disconnected.wait(1)


def test_ownership_revocation_closes_a_blocked_source_connection():
    # A heartbeat's lost-lease exception must close the network read before leaving the driver boundary.
    class OwnershipLost(Exception):
        pass

    with unresponsive_postgresql() as (port, queried, disconnected):
        with source_connection(port) as connection:
            connection.operation_seconds = 2

            def cancelled():
                # The worker's ownership callback raises rather than returning a cancellation flag.
                if queried.is_set():
                    raise OwnershipLost()
                return False

            connection.cancelled = cancelled
            with pytest.raises(OwnershipLost):
                connection.execute("SELECT 1")
            assert connection.closed and disconnected.wait(1)


@pytest.mark.parametrize("query_kind", ["database", "column", "definition"])
def test_oversized_source_metadata_never_certifies_discovery(monkeypatch, query_kind):
    # Cover both source-side refusal flags and a peer that returns oversized text despite the bounded query.
    from app.connectors.postgresql import queries
    from tests.connectors.postgresql.test_postgresql_connector import Rows

    connector, catalog = adapter(
        monkeypatch, connection_options_json={"include_view_definitions": True}
    )
    original = catalog.execute

    def execute(query, parameters=()):
        # All unaffected catalogue and structural queries still use the existing controlled provider.
        if query_kind == "database" and query == queries.DATABASE:
            return Rows(
                [
                    {
                        "oid": 1,
                        "name": "fixture",
                        "description": None,
                        "__metadata_oversized": True,
                    }
                ]
            )
        if query_kind == "column" and query == queries.COLUMNS:
            rows = original(query, parameters).rows
            rows[0]["description"] = "x" * (MAX_METADATA_FIELD_BYTES + 1)
            return Rows(rows)
        if query_kind == "definition" and query == queries.DEFINITION:
            return Rows([{"definition": None, "__metadata_oversized": True}])
        return original(query, parameters)

    monkeypatch.setattr(catalog, "execute", execute)
    seen = []
    with pytest.raises(ConnectorDiscoveryError):
        for batch in connector.discover(DiscoveryScope()):
            seen.append(batch)
    assert not any(batch.is_complete for batch in seen)


def test_total_source_metadata_budget_is_independent_of_row_count(monkeypatch):
    # Many individually valid rows must still stop before building an unbounded whole-scan inventory.
    connector, _catalog = adapter(monkeypatch)
    connector.limits = PostgreSQLDiscoverySettings(max_scan_bytes=1024)
    seen = []
    with pytest.raises(ConnectorDiscoveryError):
        for batch in connector.discover(DiscoveryScope()):
            seen.append(batch)
    assert not any(batch.is_complete for batch in seen)


def test_large_valid_columns_are_split_by_bytes_instead_of_failing_a_batch(monkeypatch):
    # Large but permitted descriptions and defaults must remain scannable without assembling an oversized persistence batch.
    from app.connectors.postgresql import queries
    from tests.connectors.postgresql.test_postgresql_connector import Rows

    connector, catalog = adapter(monkeypatch)
    connector.batch_size = 1000
    original = catalog.execute

    def execute(query, parameters=()):
        # Keep each source row within its budget while making a full row-count batch exceed the combined budget.
        if query == queries.COLUMNS:
            template = original(query, parameters).rows[0]
            return Rows(
                [
                    {
                        **template,
                        "name": f"ID_{index}",
                        "position": index + 1,
                        "description": "x" * 60000,
                        "default_expression": "y" * 60000,
                    }
                    for index in range(24)
                ]
            )
        return original(query, parameters)

    monkeypatch.setattr(catalog, "execute", execute)
    batches = list(connector.discover(DiscoveryScope()))
    column_batches = [
        batch
        for batch in batches
        if batch.assets and batch.assets[0].asset_type_code == "column"
    ]
    assert (
        batches[-1].is_complete
        and sum(len(batch.assets) for batch in column_batches) == 120
    )
    assert max(len(batch.assets) for batch in column_batches) < 16
    assert all(
        len(batch.model_dump_json().encode("utf-8")) < 4 * 1024 * 1024
        for batch in batches
    )


def test_operator_bounds_are_validated_without_changing_source_credentials(monkeypatch):
    # Invalid or infinite deployment limits must not disable deadline enforcement.
    monkeypatch.setenv("POSTGRESQL_SCAN_TIMEOUT_SECONDS", "inf")
    postgresql_discovery_settings.cache_clear()
    try:
        with pytest.raises(ValueError):
            postgresql_discovery_settings()
    finally:
        postgresql_discovery_settings.cache_clear()
