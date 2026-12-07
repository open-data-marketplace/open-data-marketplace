"""Controlled driver failures and sampling boundaries; successful live reads are tested separately."""

from contextlib import contextmanager
from unittest.mock import patch

import pytest

pytest.importorskip(
    "pymongo",
    reason="MongoDB connector tests require the pymongo driver and its BSON support",
    exc_type=ModuleNotFoundError,
)

from bson import Binary
from pydantic import SecretStr, ValidationError
from pymongo.errors import (
    ConfigurationError,
    ExecutionTimeout,
    OperationFailure,
    ServerSelectionTimeoutError,
)

from app.connectors import DiscoveryScope, create_default_registry
from app.connectors.egress import SourceDestinationDenied
from app.connectors.errors import ConnectorCancelledError, ConnectorError
from app.connectors.mongodb.configuration import MongoDBConnectionOptions
from app.connectors.mongodb.connector import (
    MongoDBMetadataConnector,
    MongoDiscoveryDenied,
    source_error,
)
from app.connectors.mongodb.mapping import MongoDBSyncPolicy
from tests.connectors.mysql.test_mysql_connector import (
    configuration as base_configuration,
)


def configuration(**changes):
    # Real demo credentials never enter controlled fixtures or expected error text.
    return base_configuration(
        **{
            "connector_type": "mongodb",
            "host": "localhost",
            "port": 27017,
            "database_name": "demo",
            "username": "reader",
            "ssl_mode": None,
            "connection_options_json": {"tls": False},
            **changes,
        }
    )


class Cursor:
    def __init__(self, rows, failure=None):
        # A cursor can fail after earlier pages, rather than substituting a misleading successful empty response.
        self.rows = rows
        self.failure = failure
        self.closed = False

    def __enter__(self):
        # Context-managed native cursors own their cleanup even on cancellation.
        return self

    def __exit__(self, *args):
        # Failed/partial reads still close the cursor.
        self.closed = True

    def __iter__(self):
        # Error injection happens after a genuine controlled first batch.
        yield from self.rows
        if self.failure:
            raise self.failure


class Database:
    name = "demo"

    def __init__(self):
        # Provider metadata and values stay independent, allowing metadata-only reads to be verified explicitly.
        self.rows = [
            {
                "name": "customers",
                "type": "collection",
                "info": {"uuid": Binary(b"1" * 16)},
                "options": {
                    "validator": {
                        "$jsonSchema": {"properties": {"name": {"bsonType": "string"}}}
                    }
                },
            },
            {
                "name": "view",
                "type": "view",
                "options": {
                    "viewOn": "customers",
                    "pipeline": [{"$project": {"name": 1}}],
                },
                "info": {},
            },
        ]
        self.documents = [
            {
                "name": "private-document-value",
                "mixed": None,
                "array": [{"amount": 1}, {"amount": 2}],
            }
        ]
        self.finds = 0
        self.failure = None
        self.cursors = []

    def list_collections(self, **kwargs):
        # Batch size is a cursor option; all pages must succeed before enumeration is complete.
        assert kwargs["cursor"]["batchSize"] <= 100
        cursor = Cursor(self.rows, self.failure)
        self.cursors.append(cursor)
        return cursor

    def __getitem__(self, name):
        # Views must never be passed into find() or list_indexes() during document inference.
        assert name == "customers"
        return self

    def find(self, *args, **kwargs):
        # The bound is a limit on document reads, with one-document batches and a server query deadline.
        self.finds += 1
        assert (
            kwargs["batch_size"] == 1
            and kwargs["max_time_ms"] > 0
            and kwargs["limit"] <= 1000
        )
        return Cursor(self.documents[: kwargs["limit"]])

    def list_indexes(self):
        # Compound index ordering/options are declared metadata, never primary/foreign-key inference.
        return Cursor(
            [
                {
                    "name": "compound",
                    "key": {"name": 1, "other": -1},
                    "unique": True,
                    "sparse": True,
                }
            ]
        )


def controlled(monkeypatch, options=None):
    # Only transport is controlled; real normalization, evidence merging contracts and identity policy are used.
    adapter = MongoDBMetadataConnector(
        configuration(connection_options_json={"tls": False, **(options or {})}),
        SecretStr("synthetic-secret"),
        source_system_code="source",
    )
    database = Database()

    @contextmanager
    def client():
        # Production closes actual clients; here the native-shaped database cursor cleanup remains observable.
        yield {"demo": database}

    monkeypatch.setattr(adapter, "_client", client)
    return adapter, database


@pytest.mark.usefixtures("connector_registry_drivers")
def test_metadata_only_declared_structure_views_and_no_document_reads(monkeypatch):
    # Metadata-only discovery never calls find, while a view's declared pipeline remains metadata only.
    adapter, database = controlled(monkeypatch)
    batches = list(adapter.discover(DiscoveryScope()))
    assert database.finds == 0 and all(c.closed for c in database.cursors)
    assets = [a for b in batches for a in b.assets]
    assert {a.asset_type_code for a in assets} == {
        "database",
        "collection",
        "view",
        "field",
    }
    assert [a.name for a in assets if a.asset_type_code == "field"] == ["name"]
    assert all(
        edge.relationship_type_code not in {"foreign_key", "data_flow"}
        for batch in batches
        for edge in batch.relationships
    )
    assert "mongodb" in create_default_registry().registered_types()
    assert batches[-1].enumerations[0].status == "complete"


def test_sampling_privacy_type_identity_and_array_bounds(monkeypatch):
    # Observed fields do not use values or inferred types as identity; views remain unsampled.
    adapter, database = controlled(monkeypatch, {"sampling": True, "array_elements": 1})
    batches = list(adapter.discover(DiscoveryScope()))
    fields = {
        a.name: a for b in batches for a in b.assets if a.asset_type_code == "field"
    }
    assert database.finds == 1 and "array[].amount" in fields
    assert "private-document-value" not in str(
        [a.metadata_json for a in fields.values()]
    )
    identity = fields["mixed"].external_id
    database.documents = [{"mixed": 12}]
    repeated = [
        a
        for b in adapter.discover(DiscoveryScope())
        for a in b.assets
        if a.name == "mixed"
    ]
    assert repeated[0].external_id == identity
    policy = MongoDBSyncPolicy("source", DiscoveryScope(), {})
    assert not policy.includes_missing(
        "field",
        repeated[0].external_qualified_name,
        {"connector_type": "mongodb"},
        {"demo"},
    )


def test_uuid_rename_and_replacement_identity(monkeypatch):
    # A supported same-UUID rename preserves provider identity, while name reuse with another UUID stays distinct.
    adapter, database = controlled(monkeypatch)
    original = next(
        a
        for b in adapter.discover(DiscoveryScope())
        for a in b.assets
        if a.asset_type_code == "collection"
    )
    database.rows[0]["name"] = "renamed"
    # No document reads are needed for this identity-only comparison; indexes use the native shape.
    monkeypatch.setattr(database, "__getitem__", lambda key: database, raising=False)
    monkeypatch.setattr(Database, "__getitem__", lambda self, key: self)
    renamed = next(
        a
        for b in adapter.discover(DiscoveryScope())
        for a in b.assets
        if a.asset_type_code == "collection"
    )
    assert (
        renamed.external_id == original.external_id
        and renamed.external_qualified_name != original.external_qualified_name
    )
    database.rows[0]["name"] = "customers"
    database.rows[0]["info"] = {"uuid": Binary(b"2" * 16)}
    replacement = next(
        a
        for b in adapter.discover(DiscoveryScope())
        for a in b.assets
        if a.asset_type_code == "collection"
    )
    assert replacement.external_id != original.external_id


@pytest.mark.parametrize(
    "failure",
    [
        OperationFailure("private-document-value", code=13),
        ServerSelectionTimeoutError("private-document-value"),
        ExecutionTimeout("private-document-value", code=50),
    ],
)
def test_partial_enumeration_never_certifies_removal(monkeypatch, failure):
    # Page one plus a failed next page is incomplete; prior assets and lineage cannot be reconciled away.
    adapter, database = controlled(monkeypatch)
    database.failure = failure
    batches = []
    with pytest.raises(ConnectorError):
        batches.extend(adapter.discover(DiscoveryScope()))
    assert not any(e.status == "complete" for b in batches for e in b.enumerations)
    assert all(c.closed for c in database.cursors)


def test_selection_byte_limit_and_cancellation(monkeypatch):
    # Scope selection precedes child reads, oversized samples truncate, and cancellation never emits success.
    adapter, database = controlled(
        monkeypatch, {"collections": ["view"], "sampling": True}
    )
    list(adapter.discover(DiscoveryScope()))
    assert database.finds == 0
    adapter.options.collections = None
    adapter.options.max_sample_bytes = 1024
    database.documents = [{"secret": "private" * 1000}]
    assets = [a for b in adapter.discover(DiscoveryScope()) for a in b.assets]
    collection = next(a for a in assets if a.asset_type_code == "collection")
    assert collection.metadata_json
    limits = collection.metadata_json["limitations"]
    assert isinstance(limits, list) and "maximum_sample_bytes" in limits
    adapter.cancelled = lambda: True
    with pytest.raises(ConnectorCancelledError):
        list(adapter.discover(DiscoveryScope()))


@pytest.mark.parametrize(
    "failure,code",
    [
        (OperationFailure("secret", code=18), "authentication_failed"),
        (OperationFailure("secret", code=13), "permission_denied"),
        (ExecutionTimeout("secret", code=50), "request_timeout"),
        (ConfigurationError("secret"), "invalid_configuration"),
        (
            ServerSelectionTimeoutError("TLS certificate secret"),
            "certificate_validation_failed",
        ),
    ],
)
def test_sanitized_failures(failure, code):
    # Native exception text, URIs and document values must not reach API diagnostics.
    result = source_error(failure)
    assert result.error_code == code and "secret" not in str(result)


def test_driver_credentials_transport_and_cleanup(monkeypatch):
    monkeypatch.setenv("ENV", "DEVELOPMENT")
    monkeypatch.delenv("SOURCE_EGRESS_ALLOWLIST", raising=False)
    # The official host parser receives standard seed lists, with a separate secret and no TLS bypass option.
    adapter = MongoDBMetadataConnector(
        configuration(
            host="one:27017,two:27017",
            connection_options_json={
                "replica_set": "rs",
                "auth_source": "auth",
                "tls": True,
            },
        ),
        SecretStr("synthetic:@/#?"),
        source_system_code="source",
    )
    with patch("app.connectors.mongodb.connector.MongoClient") as create:
        with pytest.raises(RuntimeError):
            with adapter._client():
                raise RuntimeError("controlled failure")
        args = create.call_args.kwargs
        assert (
            args["host"] == "one:27017,two:27017"
            and args["replicaSet"] == "rs"
            and args["authSource"] == "auth"
        )
        assert args["password"] == "synthetic:@/#?" and args["tls"] is True
        assert "tlsAllowInvalidCertificates" not in args
        create.return_value.close.assert_called_once()
    with pytest.raises(ValidationError):
        MongoDBConnectionOptions(sample_documents=1001)


def test_live_work_uses_collection_selection_and_view_flags(monkeypatch):
    # A collection-only scan uses the existing inventory without sampling documents for its count.
    adapter, database = controlled(monkeypatch)
    adapter.report_work = True
    batches = list(adapter.discover(DiscoveryScope(include_views=False)))
    work = next(batch.work for batch in batches if batch.work is not None)
    assert work.unit == "collections"
    assert work.total == sum(
        item.asset_type_code == "collection"
        for batch in batches
        for item in batch.assets
    )
    assert work.total > 0 and work.completed == 0 and database.finds == 0


@pytest.mark.parametrize(
    ("environment", "host", "allowlist", "driver_host", "replica_set"),
    [
        (
            "PRODUCTION",
            "PRIMARY.example",
            '["primary.example:27017"]',
            "primary.example",
            None,
        ),
        (
            "PRODUCTION",
            "2001:0db8::1",
            '["[2001:db8::1]:27017"]',
            "[2001:db8::1]",
            "cluster",
        ),
        (
            "DEVELOPMENT",
            "primary.example",
            '["primary.example:27017"]',
            "primary.example",
            "cluster",
        ),
    ],
)
def test_allowlisted_connections_use_the_exact_endpoint_and_direct_topology(
    monkeypatch, environment, host, allowlist, driver_host, replica_set
):
    # The driver is configured once for a single endpoint, even when verifying replica-set membership.
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("SOURCE_EGRESS_ALLOWLIST", allowlist)
    adapter = MongoDBMetadataConnector(
        configuration(
            host=host, connection_options_json={"tls": True, "replica_set": replica_set}
        ),
        SecretStr("fixture"),
        source_system_code="source",
    )
    from pymongo import MongoClient

    with patch(
        "app.connectors.mongodb.connector.MongoClient", wraps=MongoClient
    ) as create:
        # Construct the real PyMongo client with connect=False and inspect its mode without opening a socket.
        with adapter._client() as client:
            assert client.options.direct_connection is True
            assert client.options.replica_set_name == replica_set
        assert create.call_args.kwargs["host"] == driver_host
        assert create.call_args.kwargs["port"] == 27017
        assert create.call_args.kwargs["connect"] is False


@pytest.mark.parametrize("environment", ["DEVELOPMENT", "PRODUCTION"])
def test_allowlist_rejects_srv_before_creating_a_client(monkeypatch, environment):
    # Saved configuration and draft connection tests both pass through this constructor.
    monkeypatch.setenv("ENV", environment)
    monkeypatch.setenv("SOURCE_EGRESS_ALLOWLIST", '["seed.example:27017"]')
    with patch("app.connectors.mongodb.connector.MongoClient") as create:
        with pytest.raises(MongoDiscoveryDenied):
            MongoDBMetadataConnector(
                configuration(
                    host="seed.example",
                    connection_options_json={"tls": True, "srv": True},
                ),
                SecretStr("fixture"),
                source_system_code="source",
            )
        create.assert_not_called()


@pytest.mark.parametrize(
    ("host", "port"),
    [
        ("primary.example", 27018),
        ("primary.example,other.example", 27017),
        ("primary.sock", 27017),
    ],
)
def test_allowlisted_mongodb_requires_a_single_tcp_destination(monkeypatch, host, port):
    # Allowing a TCP name never permits a different port, multiple seeds, or a Unix socket.
    monkeypatch.setenv("ENV", "PRODUCTION")
    monkeypatch.setenv(
        "SOURCE_EGRESS_ALLOWLIST", '["primary.example:27017","primary.sock:27017"]'
    )
    with pytest.raises(SourceDestinationDenied):
        MongoDBMetadataConnector(
            configuration(host=host, port=port, connection_options_json={"tls": True}),
            SecretStr("fixture"),
            source_system_code="source",
        )


def test_unrestricted_development_retains_srv_configuration(monkeypatch):
    # Only deployments without an egress allowlist retain the driver's discovery behavior.
    monkeypatch.setenv("ENV", "DEVELOPMENT")
    monkeypatch.delenv("SOURCE_EGRESS_ALLOWLIST", raising=False)
    adapter = MongoDBMetadataConnector(
        configuration(
            host="seed.example", connection_options_json={"tls": True, "srv": True}
        ),
        SecretStr("fixture"),
        source_system_code="source",
    )
    with patch("app.connectors.mongodb.connector.MongoClient") as create:
        with adapter._client():
            pass
    assert create.call_args.kwargs["host"] == "mongodb+srv://seed.example/"
    assert create.call_args.kwargs["port"] is None
    assert "directConnection" not in create.call_args.kwargs
