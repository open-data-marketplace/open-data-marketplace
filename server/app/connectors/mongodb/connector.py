"""Database-scoped PyMongo discovery with opt-in, bounded transient sampling."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from time import perf_counter
from typing import NotRequired, TypedDict, cast

import pymongo
from bson import BSON, Binary, json_util
from pydantic import JsonValue, SecretStr
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import (
    ConfigurationError,
    ConnectionFailure,
    ExecutionTimeout,
    OperationFailure,
    PyMongoError,
)

from app.connectors.base import MetadataConnector
from app.connectors.egress import (
    SourceDestinationDenied,
    require_authenticated_source_tls,
    require_source_destination,
)
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorCancelledError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorError,
    ConnectorErrorCode,
    ConnectorPermissionError,
)
from app.connectors.lineage import LineageFile, LineageProvider
from app.connectors.models import (
    ConnectionTestResult,
    ConnectorCapabilities,
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
    DiscoveryEnumeration,
    DiscoveryScope,
    ScanWorkProgress,
)
from app.connectors.mongodb.configuration import (
    MongoDBConnectionOptions,
)
from app.connectors.mongodb.mapping import field_key, qualified_name, stable_id
from app.connectors.mongodb.structure import Structure, display
from app.source_systems.schemas import SourceSystemConnectionRead


class _ClientOptions(TypedDict):
    # Explicit driver options keep credentials separate while letting PyMongo parse standard seed addressing.
    username: str
    password: str
    authSource: str
    tls: bool
    serverSelectionTimeoutMS: int
    connectTimeoutMS: int
    socketTimeoutMS: int
    appname: str
    replicaSet: NotRequired[str]
    directConnection: NotRequired[bool]
    tlsCAFile: NotRequired[str]
    directConnection: NotRequired[bool]


class MongoDiscoveryDenied(ConnectorConfigurationError):
    """Explain how to configure a source under the exact deployment allowlist."""

    user_message = "MongoDB SRV discovery is incompatible with the source destination allowlist. Configure one approved MongoDB host and port."


class MongoTimeoutError(ConnectorConnectionError):
    error_code: ConnectorErrorCode = "request_timeout"
    user_message = "MongoDB operation exceeded its configured deadline; check reachability and discovery bounds"


class MongoCertificateError(ConnectorConnectionError):
    error_code: ConnectorErrorCode = "certificate_validation_failed"
    user_message = "MongoDB TLS verification failed; check the server certificate, CA path and hostname"


def source_error(error: PyMongoError) -> ConnectorError:
    # Provider exceptions can include hosts and document contents; only fixed classifications leave this adapter.
    if isinstance(error, OperationFailure):
        if error.code in {18, 334}:
            return ConnectorAuthenticationError()
        if error.code == 13:
            return ConnectorPermissionError()
    if any(word in str(error).lower() for word in ("certificate", "ssl", "tls")):
        return MongoCertificateError()
    if getattr(error, "timeout", False) or isinstance(error, ExecutionTimeout):
        return MongoTimeoutError()
    if isinstance(error, ConfigurationError):
        return ConnectorConfigurationError()
    if isinstance(error, ConnectionFailure):
        return ConnectorConnectionError()
    return ConnectorConnectionError()


class MongoDBMetadataConnector(MetadataConnector):
    def lineage_provider(
        self, fixture: "LineageFile | None" = None
    ) -> "LineageProvider":
        # Optional lineage reads the connector's native dependency metadata through the shared persistence boundary.
        from app.connectors.mongodb.lineage import provider

        return provider(self)

    def __init__(
        self,
        configuration: SourceSystemConnectionRead,
        password: SecretStr,
        *,
        source_system_code: str,
        batch_size: int = 100,
        connection_timeout: int = 10,
        is_cancelled: Callable[[], bool] | None = None,
    ) -> None:
        # Request handlers call the shared synchronous service off the async event loop; each scan owns its client.
        self._approved_endpoint = require_source_destination(
            configuration.host, configuration.port
        )
        self.configuration = configuration
        self.options = MongoDBConnectionOptions.model_validate(
            configuration.connection_options_json.model_dump()
            if configuration.connection_options_json
            else {}
        )
        require_authenticated_source_tls(verified=self.options.tls)
        # SRV resolution hands server selection to the driver and cannot honor one exact endpoint.
        if self._approved_endpoint is not None and self.options.srv:
            raise MongoDiscoveryDenied()
        # PyMongo interprets this suffix as a Unix socket rather than the approved TCP service.
        if self._approved_endpoint is not None and self._approved_endpoint[0].endswith(
            ".sock"
        ):
            raise SourceDestinationDenied()
        self.password = password
        self.source = source_system_code
        self.batch_size = max(1, min(batch_size, 500))
        self.cancelled = is_cancelled or (lambda: False)
        if not configuration.database_name or configuration.database_name in {
            "admin",
            "config",
            "local",
        }:
            raise ConnectorConfigurationError()

    @property
    def connector_type(self) -> str:
        # MongoDB is a document-store adapter, not a relational alias.
        return "mongodb"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        # Reference-looking fields and indexes never imply referential integrity or inferred lineage.
        return ConnectorCapabilities(
            supports_connection_test=True,
            supports_catalogs=False,
            supports_schemas=False,
            supports_tables=False,
            supports_views=True,
            supports_columns=False,
            supports_collections=True,
            supports_fields=True,
            supports_primary_keys=False,
            supports_foreign_keys=False,
            supports_indexes=True,
            supports_comments=True,
            supports_row_count=False,
            supports_incremental_scan=False,
        )

    def _check_cancelled(self) -> None:
        # Cancellation never certifies a scope for destructive missing reconciliation.
        if self.cancelled():
            raise ConnectorCancelledError()

    @contextmanager
    def _client(self) -> Iterator[MongoClient[dict[str, object]]]:
        # The official parser handles seed lists and replica sets; credentials never enter a URI.
        options = self.options
        host = self.configuration.host
        port: int | None = self.configuration.port
        if self._approved_endpoint is not None:
            # Give PyMongo exactly the checked endpoint, including IPv6 in the driver's bracket notation.
            host, port = self._approved_endpoint
            if ":" in host:
                host = f"[{host}]"
        elif options.srv:
            host, port = f"mongodb+srv://{host}/", None
        args: _ClientOptions = {
            "username": self.configuration.username,
            "password": self.password.get_secret_value(),
            "authSource": options.auth_source or self.configuration.database_name or "",
            "tls": options.tls,
            "serverSelectionTimeoutMS": options.server_selection_timeout_ms,
            "connectTimeoutMS": options.connect_timeout_ms,
            "socketTimeoutMS": options.socket_timeout_ms,
            "appname": "Marketplace metadata scanner",
        }
        # Single-server topology prevents PyMongo from opening authenticated member connections later.
        if self._approved_endpoint is not None:
            args["directConnection"] = True
        if options.replica_set:
            args["replicaSet"] = options.replica_set
        if options.tls_ca_file:
            args["tlsCAFile"] = options.tls_ca_file
        client: MongoClient[dict[str, object]] = MongoClient(
            host=host,
            port=port,
            connect=False,
            **args,
        )
        try:
            with pymongo.timeout(options.scan_timeout_seconds):
                yield client
        finally:
            client.close()

    def _safe(self, value: object) -> JsonValue:
        # Only declared metadata passes here; sampled documents are never serialized for persistence or diagnostics.
        raw = json_util.dumps(value, ensure_ascii=False)
        secret = self.password.get_secret_value()
        raw = raw.replace(secret, "[redacted]") if secret else raw
        if len(raw.encode()) > 65536:
            return {"metadata_truncated": True}
        return cast(JsonValue, json.loads(raw))

    def _inventory(
        self, database: Database[dict[str, object]]
    ) -> list[dict[str, object]]:
        # Exhausting the command cursor is required before collection enumeration can be certified complete.
        self._check_cancelled()
        with database.list_collections(
            cursor={"batchSize": min(self.batch_size, 100)},
            maxTimeMS=self.options.query_timeout_ms,
        ) as cursor:
            rows = []
            for row in cursor:
                self._check_cancelled()
                if not str(row.get("name", "")).startswith("system."):
                    rows.append(row)
            return rows

    def test_connection(self) -> ConnectionTestResult:
        # Ping authenticates the connection; a full metadata operation verifies this database's read visibility.
        started = perf_counter()
        try:
            with self._client() as client:
                database = client[self.configuration.database_name or ""]
                database.command("ping", maxTimeMS=self.options.query_timeout_ms)
                self._inventory(database)
                version = client.server_info().get("version")
            return ConnectionTestResult(
                success=True,
                checked_at=datetime.now(UTC).replace(tzinfo=None),
                server_version=str(version) if version else None,
                latency_ms=(perf_counter() - started) * 1000,
                sanitized_message="MongoDB authentication and database metadata access succeeded",
            )
        except PyMongoError as error:
            raise source_error(error) from None

    @staticmethod
    def _batch(
        assets: list[DiscoveredAsset],
        scope: DiscoveryScope,
        *,
        warnings: tuple[str, ...] = (),
        relationships: tuple[DiscoveredRelationship, ...] = (),
    ) -> DiscoveryBatch:
        # Shared persistence applies source policies, field ownership, governance, audits and scan fencing.
        edges = tuple(
            DiscoveredRelationship(
                relationship_type_code="contains",
                source_external_qualified_name=a.parent_external_qualified_name,
                target_external_qualified_name=a.external_qualified_name,
            )
            for a in assets
            if scope.include_relationships and a.parent_external_qualified_name
        )
        return DiscoveryBatch(
            assets=tuple(assets),
            relationships=edges + relationships,
            warnings=warnings,
            is_complete=False,
        )

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Database-scoped operations require no cluster-wide listDatabases or administrative privileges.
        name = self.configuration.database_name or ""
        if scope.databases is not None and name not in scope.databases:
            yield DiscoveryBatch(is_complete=True)
            return
        root = qualified_name(self.source, name)
        database_asset = DiscoveredAsset(
            asset_type_code="database",
            external_id=stable_id(self.source, "database", name),
            external_qualified_name=root,
            name=name,
        )
        try:
            with self._client() as client:
                database = client[name]
                inventory = self._inventory(database)
                yield self._batch([database_asset], scope)
                if not self.container_allowed(database_asset):
                    yield DiscoveryBatch(is_complete=True)
                    return
                selected = set(self.options.collections or [])
                if selected - {str(row.get("name")) for row in inventory}:
                    yield self._batch(
                        [], scope, warnings=("selected_collection_unavailable",)
                    )
                    return
                # The existing collection inventory establishes the available metadata work.
                datasets = [
                    row
                    for row in inventory
                    if (not selected or row.get("name") in selected)
                    and (
                        scope.include_views
                        if row.get("type") == "view"
                        else scope.include_collections
                    )
                ]
                if self.report_work:
                    yield DiscoveryBatch(
                        work=ScanWorkProgress(
                            unit="datasets"
                            if scope.include_collections and scope.include_views
                            else "views"
                            if scope.include_views
                            else "collections",
                            total=len(datasets),
                            completed=0,
                        ),
                        is_complete=False,
                    )
                for row in datasets:
                    self._check_cancelled()
                    yield from self._dataset(database, row, root, scope)
                # An observed namespace/UUID change makes the database incomplete, even if other datasets imported safely.
                current = self._inventory(database)

                def identity(rows: list[dict[str, object]]) -> list[tuple[str, str]]:
                    # UUIDs are compared only within this scan; view locators have no provider UUID.
                    return sorted(
                        (str(row.get("name")), str(row.get("info"))) for row in rows
                    )

                complete = identity(current) == identity(inventory)
                self._check_cancelled()
                yield DiscoveryBatch(
                    enumerations=(
                        DiscoveryEnumeration(
                            container_identity=root,
                            asset_type_codes=tuple(
                                kind
                                for kind, enabled in [
                                    ("collection", scope.include_collections),
                                    ("view", scope.include_views),
                                ]
                                if enabled
                            ),
                            status="complete" if complete else "incomplete",
                            diagnostic=None if complete else "invalid_metadata",
                        ),
                    ),
                    warnings=() if complete else ("source_changed_during_discovery",),
                    is_complete=True,
                )
        except PyMongoError as error:
            raise source_error(error) from None

    def _dataset(
        self,
        database: Database[dict[str, object]],
        row: dict[str, object],
        root: str,
        scope: DiscoveryScope,
    ) -> Iterator[DiscoveryBatch]:
        # Collection UUIDs keep identity independent of mutable names; views fall back to qualified locators.
        name = str(row["name"])
        is_view = row.get("type") == "view"
        options = row.get("options", {})
        options = options if isinstance(options, dict) else {}
        info = row.get("info", {})
        uuid = info.get("uuid") if isinstance(info, dict) else None
        provider_id = bytes(uuid).hex() if isinstance(uuid, Binary | bytes) else None
        locator = qualified_name(self.source, database.name, name)
        dataset_id = stable_id(self.source, "relation", provider_id or locator)
        base = DiscoveredAsset(
            asset_type_code="view" if is_view else "collection",
            name=name,
            external_id=dataset_id,
            external_qualified_name=locator,
            parent_external_qualified_name=root,
        )
        if not self.container_allowed(base):
            yield self._batch([base], scope)
            return
        structure = Structure(
            max_depth=self.options.max_depth,
            max_fields=self.options.max_fields,
            array_elements=self.options.array_elements,
        )
        validator = options.get("validator", {})
        validator = validator if isinstance(validator, dict) else {}
        if "$jsonSchema" in validator:
            structure.declare(validator["$jsonSchema"])
        if any(key != "$jsonSchema" for key in validator):
            structure.limits.add("unsupported_validator_expression")
        observed_at = datetime.now(UTC).isoformat()
        processed_bytes = 0
        if self.options.sampling and not is_view:
            # Deterministic natural-order prefixes avoid a full-collection $sample scan and do not claim randomness.
            with pymongo.timeout(self.options.query_timeout_ms / 1000):
                with database[name].find(
                    {},
                    batch_size=1,
                    limit=self.options.sample_documents,
                    max_time_ms=self.options.query_timeout_ms,
                ) as cursor:
                    for document in cursor:
                        self._check_cancelled()
                        size = len(BSON.encode(document))
                        if processed_bytes + size > self.options.max_sample_bytes:
                            structure.limits.add("maximum_sample_bytes")
                            break
                        processed_bytes += size
                        structure.observe(document)
        indexes = []
        if not is_view and scope.include_indexes:
            with (
                pymongo.timeout(self.options.query_timeout_ms / 1000),
                database[name].list_indexes() as cursor,
            ):
                for index in cursor:
                    self._check_cancelled()
                    indexes.append(
                        self._safe(
                            {
                                "name": index.get("name"),
                                "keys": list(index.get("key", {}).items()),
                                **{
                                    key: index[key]
                                    for key in (
                                        "unique",
                                        "sparse",
                                        "partialFilterExpression",
                                        "expireAfterSeconds",
                                        "collation",
                                        "hidden",
                                    )
                                    if key in index
                                },
                            }
                        )
                    )
        metadata = cast(
            dict[str, JsonValue],
            {
                "provider_type": str(row.get("type")),
                "identity_strategy": "collection_uuid"
                if provider_id
                else "qualified_locator",
                "provider_uuid": provider_id,
                "options": self._safe(options),
                "validator": self._safe(validator),
                "validation_level": str(options.get("validationLevel", "strict")),
                "validation_action": str(options.get("validationAction", "error")),
                "indexes": indexes,
                "structure_complete": False,
                "limitations": sorted(structure.limits),
                "sampling_enabled": self.options.sampling and not is_view,
                "sample_size": structure.document_count,
                "sample_bytes": processed_bytes,
                "sample_strategy": "bounded_natural_order_prefix"
                if self.options.sampling and not is_view
                else "not_sampled",
                "sampled_at": observed_at if structure.document_count else None,
                "view_source": self._safe(options.get("viewOn")) if is_view else None,
                "view_pipeline": self._safe(options.get("pipeline"))
                if is_view
                else None,
            },
        )
        description = validator.get("$jsonSchema", {})
        description = (
            description.get("description") if isinstance(description, dict) else None
        )
        base = base.model_copy(
            update={
                "metadata_json": metadata,
                **(
                    {"description": description} if isinstance(description, str) else {}
                ),
            }
        )
        yield self._batch(
            [base],
            scope,
            warnings=tuple("mongodb_" + limit for limit in sorted(structure.limits)),
        )
        if not scope.include_fields:
            return
        fields = []
        edges = []
        for path, evidence in structure.fields.items():
            props = structure.metadata(evidence)
            # Observed and declared snapshots are separate shallow-merge keys, preserving evidence absent in later scans.
            props = {
                "path": list(path),
                "parent_path": list(path[:-1]) if path[:-1] else None,
                **(
                    {
                        "declared": {
                            "types": sorted(evidence.declared),
                            "required": evidence.required,
                            "constraints": self._safe(evidence.constraints),
                        }
                    }
                    if evidence.declared or evidence.required is not None
                    else {}
                ),
                **(
                    {
                        "observed": {
                            **{
                                key: value
                                for key, value in props.items()
                                if key
                                not in {
                                    "path",
                                    "parent_path",
                                    "declared_types",
                                    "required",
                                    "constraints",
                                    "discovery_source",
                                }
                            },
                            "types": sorted(evidence.observed),
                            "observed_at": observed_at,
                        }
                    }
                    if evidence.observed
                    else {}
                ),
            }
            types = sorted(evidence.declared | evidence.observed)
            item = DiscoveredAsset(
                asset_type_code="field",
                name=display(path)[:255],
                external_id=stable_id(
                    self.source, "field", dataset_id + "|" + field_key(path)
                ),
                external_qualified_name=locator + "/fields/" + field_key(path),
                parent_external_qualified_name=locator,
                metadata_json=props,
                attributes={
                    "data_type": " | ".join(types) or "unknown",
                    "native_type": " | ".join(types) or "unknown",
                },
                **(
                    {"description": evidence.description}
                    if evidence.description
                    else {}
                ),
            )
            fields.append(item)
            if scope.include_relationships and path[:-1] in structure.fields:
                edges.append(
                    DiscoveredRelationship(
                        relationship_type_code="field_parent",
                        source_external_qualified_name=locator
                        + "/fields/"
                        + field_key(path[:-1]),
                        target_external_qualified_name=item.external_qualified_name,
                    )
                )
        for offset in range(0, len(fields), self.batch_size):
            self._check_cancelled()
            yield self._batch(fields[offset : offset + self.batch_size], scope)
        for offset in range(0, len(edges), self.batch_size):
            yield DiscoveryBatch(
                relationships=tuple(edges[offset : offset + self.batch_size]),
                is_complete=False,
            )
