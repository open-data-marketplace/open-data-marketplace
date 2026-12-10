"""Read-only catalog, schema, table/view and column discovery for Unity Catalog."""

from collections import deque
from collections.abc import Callable, Iterator, Mapping
from datetime import UTC, datetime
from hashlib import sha256
from tempfile import SpooledTemporaryFile
from time import perf_counter
from typing import Literal

from pydantic import SecretStr, TypeAdapter, ValidationError

from app.connectors.base import MetadataConnector
from app.connectors.errors import (
    ConnectorAuthenticationError,
    ConnectorCancelledError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorError,
    ConnectorPermissionError,
)
from app.connectors.lineage import LineageFile, LineageProvider
from app.connectors.models import (
    ConnectionMetadataSample,
    ConnectionTestResult,
    ConnectionWarehouse,
    ConnectorCapabilities,
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
    DiscoveryEnumeration,
    DiscoveryScope,
)
from app.source_systems.schemas import (
    Code,
    SourceSystemConnectionCreate,
    SourceSystemConnectionRead,
)
from app.source_systems.telemetry import current_scan, phase
from app.unity_catalog.configuration import UnityCatalogConnectionOptions
from app.unity_catalog.connector.client import UnityCatalogRestClient
from app.unity_catalog.connector.mapping import (
    catalog_asset,
    column_assets,
    missing_metadata_fields,
    object_kind,
    population_visibility,
    provider_table_name,
    schema_asset,
    table_asset,
)
from app.unity_catalog.connector.volumes import (
    ENTRY_TYPES,
    LOCAL_VOLUME_ROOT,
    PAGE_SIZE,
    entry_asset,
    local_directory_page,
    volume_asset,
    volume_path,
)

UNITY_CATALOG_CAPABILITIES = ConnectorCapabilities(
    supports_connection_test=True,
    supports_catalogs=True,
    supports_schemas=True,
    supports_tables=True,
    supports_views=True,
    supports_columns=True,
    supports_primary_keys=False,
    supports_foreign_keys=False,
    supports_indexes=False,
    supports_comments=True,
    supports_row_count=False,
    supports_incremental_scan=False,
)


class UnityCatalogMetadataConnector(MetadataConnector):
    def lineage_provider(self, fixture: LineageFile | None = None) -> LineageProvider:
        # Declared provider dependencies and explicit test files remain distinct evidence sources.
        from app.connectors.lineage import (
            FileLineageProvider,
        )
        from app.unity_catalog.lineage.rest import UnityDependencyLineageProvider

        return (
            FileLineageProvider(fixture)
            if fixture is not None
            else UnityDependencyLineageProvider(
                self._client,
                self._source_system_code,
                self._lineage_metadata
                if self._staged_lineage is None
                else self._staged_lineage,
            )
        )

    @property
    def connector_type(self) -> str:
        return "unity_catalog"

    @property
    def capabilities(self) -> ConnectorCapabilities:
        return UNITY_CATALOG_CAPABILITIES

    def __init__(
        self,
        configuration: SourceSystemConnectionRead,
        password: SecretStr,
        source_system_code: str,
        *,
        batch_size: int = 100,
        is_cancelled: Callable[[], bool] | None = None,
        connection_timeout: int = 10,
    ) -> None:
        try:
            config = SourceSystemConnectionRead.model_validate(
                configuration
            ).model_copy(deep=True)
            SourceSystemConnectionCreate.model_validate(
                {
                    field: getattr(config, field)
                    for field in (
                        "connector_type",
                        "host",
                        "port",
                        "database_name",
                        "username",
                        "connection_options_json",
                        "ssl_mode",
                        "is_enabled",
                    )
                }
            )
            source_code = TypeAdapter(Code).validate_python(source_system_code)
        except ValidationError:
            raise ConnectorConfigurationError() from None
        options = config.connection_options_json or UnityCatalogConnectionOptions()
        if not isinstance(options, UnityCatalogConnectionOptions):
            # Historic empty MySQL-shaped options are still accepted as the secure default.
            options = UnityCatalogConnectionOptions()
        if (
            config.connector_type != "unity_catalog"
            or not config.is_enabled
            or config.database_name is not None
            or (
                config.ssl_mode in {"disabled", "preferred"}
                and options.protocol != "http"
            )
            or (options.authentication == "bearer" and options.protocol != "https")
            or not isinstance(password, SecretStr)
            or (
                options.authentication == "bearer"
                and not password.get_secret_value().strip()
            )
            or isinstance(batch_size, bool)
            or not isinstance(batch_size, int)
            or not 1 <= batch_size <= 1000
            or isinstance(connection_timeout, bool)
            or not isinstance(connection_timeout, int)
            or not 1 <= connection_timeout <= 300
        ):
            raise ConnectorConfigurationError()
        self.scan_volumes = options.include_volumes
        # Loopback OSS setups use shared storage; authenticated workspaces use the Files API.
        self._local_volume_root = (
            LOCAL_VOLUME_ROOT.resolve()
            if config.host.lower() in {"localhost", "127.0.0.1"}
            and options.protocol == "http"
            and options.authentication == "none"
            else None
        )
        self._include_view_definitions = options.include_view_definitions
        self._lineage_metadata: dict[str, dict[str, object]] = {}
        self._staged_lineage: Mapping[str, dict[str, object]] | None = None
        self._source_system_code = source_code
        self._batch_size = batch_size
        self._is_cancelled = is_cancelled
        try:
            self._client = UnityCatalogRestClient(
                config.host,
                config.port,
                password.get_secret_value()
                if options.authentication == "bearer"
                else "",
                timeout_seconds=connection_timeout,
                protocol=options.protocol,
                authentication=options.authentication,
                is_cancelled=is_cancelled,
            )
        except ConnectorConfigurationError:
            raise

    def read_tags(self, entity_type: str, entity_name: str) -> dict[str, str | None]:
        # Both Unity readers share the authoritative per-entity tag interface.
        return self._client.read_entity_tags(entity_type, entity_name)

    def read_bulk_tags(
        self, entities: dict[int, tuple[str, tuple[str, ...]]]
    ) -> dict[int, dict[str, str | None]] | None:
        # Keep the optional warehouse path on the native adapter.
        from app.unity_catalog.sql_warehouse.metadata import NativeMetadataReader
        from app.unity_catalog.sql_warehouse.tags import information_schema_tags

        if isinstance(self._client, NativeMetadataReader):
            return information_schema_tags(self._client, entities)
        return None

    def close(self) -> None:
        # Optional lineage shares this pool; the orchestrator closes it after both operations finish.
        self._client.close()

    def discover_catalogs(self) -> Iterator[DiscoveredAsset]:
        """Read only catalog pages; schemas, tables and columns are deliberately not traversed."""
        for data in self._client.list_catalogs(max_results=100):
            # The mapping picker retains identities only, so comments never accumulate across pages.
            identity = {
                key: data[key] for key in ("name", "catalog_id", "id") if key in data
            }
            yield catalog_asset(self._source_system_code, identity)

    def table_columns(
        self,
        catalog: str,
        schema: str,
        item: DiscoveredAsset,
        listed: dict[str, object],
    ) -> tuple[dict[str, object], Literal["complete", "incomplete", "limited"] | None]:
        # Only an exact, non-browse detail response can certify this table's columns.
        client = self._client
        if (
            not isinstance(client, UnityCatalogRestClient)
            or not client.verifies_table_columns
        ):
            return listed, None
        # BROWSE can expose positive Column metadata without certifying the full population.
        if listed.get("browse_only") is True:
            return listed, None
        # A failed full-detail read cannot use its listing as authoritative column metadata.
        without_columns = {
            key: value for key, value in listed.items() if key != "columns"
        }
        parts = (catalog, schema, item.name)
        try:
            detail = client.get_table(provider_table_name(parts), include_columns=True)
        except ConnectorCancelledError:
            raise
        except ConnectorError:
            return without_columns, "incomplete"
        if (
            tuple(detail.get(key) for key in ("catalog_name", "schema_name", "name"))
            != parts
            or detail.get("table_type") != listed.get("table_type")
            or (
                listed.get("table_id") is not None
                and detail.get("table_id") != listed["table_id"]
            )
            or detail.get("browse_only", False) is not False
            or missing_metadata_fields(detail)
        ):
            return without_columns, "incomplete"
        # Databricks can list columns that the corresponding detail endpoint omits.
        # Keep positive observations from both, but never infer absence from conflicting projections.
        detailed_columns = detail["columns"]
        assert isinstance(detailed_columns, list)
        detailed_names = {column["name"] for column in detailed_columns}
        listed_columns = listed.get("columns")
        if isinstance(listed_columns, list) and not missing_metadata_fields(listed):
            listing_only = [
                column
                for column in listed_columns
                if column["name"] not in detailed_names
            ]
            if listing_only:
                return {
                    **listed,
                    "columns": [*detailed_columns, *listing_only],
                }, "limited"
        return {**listed, "columns": detailed_columns}, "complete"

    def preview_scope(self) -> Iterator[DiscoveryBatch]:
        # Reuse normalized enumeration and completeness safeguards, without columns, definitions or lineage collection.
        previous = self._include_view_definitions
        scan_volumes = self.scan_volumes
        self.scan_volumes = False
        self._include_view_definitions = False
        try:
            yield from self.discover(
                DiscoveryScope(include_columns=False, include_relationships=False)
            )
        finally:
            self._include_view_definitions = previous
            self.scan_volumes = scan_volumes

    def list_sql_warehouses(self) -> tuple[ConnectionWarehouse, ...]:
        # Connection setup shares the authenticated REST transport used for the catalog test.
        return self._client.list_sql_warehouses()

    def test_connection(self, catalog: str | None = None) -> ConnectionTestResult:
        started = perf_counter()
        # Catalog access is a separate result from the selected catalog's sampled metadata.
        visible = (
            next(iter(self._client.list_catalogs(max_results=1)), None) is not None
        )
        samples = self._sample_metadata(catalog) if catalog and visible else ()
        return ConnectionTestResult(
            success=True,
            checked_at=datetime.now(UTC).replace(tzinfo=None),
            latency_ms=(perf_counter() - started) * 1000,
            sanitized_message="Connected successfully",
            catalogs_visible=visible,
            metadata_samples=samples,
        )

    def _sample_metadata(self, catalog: str) -> tuple[ConnectionMetadataSample, ...]:
        # Bound the sample to eight requests across schemas and tables. Use the scan's normal request shape.
        pending: deque[tuple[Literal["schemas", "tables"], str | None, str | None]] = (
            deque([("schemas", None, None)])
        )
        samples: dict[str, ConnectionMetadataSample] = {}
        unidentified: tuple[str, ...] = ()
        unavailable: Literal["unavailable", "access_denied"] = "unavailable"
        for _ in range(8):
            if not pending or len(samples) == 2:
                break
            operation, schema, token = pending.popleft()
            try:
                rows, following = self._client.read_page(
                    operation, catalog=catalog, schema=schema, token=token
                )
            except ConnectorAuthenticationError:
                raise
            except ConnectorPermissionError:
                unavailable = "access_denied"
                continue
            except ConnectorError:
                continue
            if following is not None and following != token:
                pending.append((operation, schema, following))
            if operation == "schemas":
                for row in rows:
                    # Invalid schema metadata is never used to construct a provider request.
                    if isinstance(name := row.get("name"), str) and name:
                        pending.appendleft(("tables", name, None))
                continue
            assert schema is not None
            for row in rows:
                kind = object_kind(row.get("table_type"))
                missing = missing_metadata_fields(row)
                if kind is None:
                    unidentified = missing
                    continue
                if kind in samples:
                    continue
                try:
                    table_asset(
                        self._source_system_code,
                        catalog,
                        schema,
                        row,
                        include_relationships=False,
                    )
                except (ConnectorDiscoveryError, ValidationError):
                    missing = missing or ("invalid object or column fields",)
                samples[kind] = ConnectionMetadataSample(
                    kind=kind,
                    status="limited" if missing else "verified",
                    missing_fields=missing,
                )
        # A row without a type cannot be reported as a verified sample for either object kind.
        return tuple(
            samples.get(kind)
            or ConnectionMetadataSample(
                kind=kind,
                status="limited" if unidentified else unavailable,
                missing_fields=unidentified,
            )
            for kind in ("table", "view")
        )

    def volume_directory_page(
        self, locator: str, token: str | None
    ) -> tuple[list[dict[str, object]], str | None]:
        # Follow one directory layer through the configured provider without downloading files.
        if self._cancelled():
            raise ConnectorCancelledError()
        path = volume_path(locator)
        if self._local_volume_root is not None:
            return local_directory_page(
                self._local_volume_root,
                self._client.volume_location(path),
                path[3:],
                token,
            )
        return self._client.directory_page(path, token, page_size=PAGE_SIZE)

    def _cancelled(self) -> bool:
        return self._is_cancelled is not None and self._is_cancelled()

    @staticmethod
    def _batch(assets: list[DiscoveredAsset]) -> DiscoveryBatch:
        return DiscoveryBatch(
            assets=tuple(assets),
            relationships=tuple(
                DiscoveredRelationship(
                    relationship_type_code=asset.parent_relationship_type_code,
                    source_external_qualified_name=asset.parent_external_qualified_name,
                    target_external_qualified_name=asset.external_qualified_name,
                )
                for asset in assets
                if asset.parent_external_qualified_name is not None
            ),
            is_complete=False,
        )

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Preserve the global identity barrier while sharing application units across small namespace populations.
        yield from self._coalesce(self._validated(scope))

    def _coalesce(self, batches: Iterator[DiscoveryBatch]) -> Iterator[DiscoveryBatch]:
        # Small namespaces and coverage receipts need not each incur a separate fenced application transaction.
        pending: DiscoveryBatch | None = None
        for batch in batches:
            if batch.work is not None or any(
                entry.status not in {"complete", "limited", "excluded", "not_requested"}
                for entry in batch.enumerations
            ):
                # Progress and failed/cancelled populations retain their own visible safe-unit boundary.
                if pending is not None:
                    yield pending
                    pending = None
                yield batch
                continue
            if pending is not None and (
                len(pending.assets) + len(batch.assets) > self._batch_size
                or len(pending.enumerations) + len(batch.enumerations)
                > self._batch_size
            ):
                yield pending
                pending = None
            pending = (
                batch
                if pending is None
                else DiscoveryBatch(
                    assets=(*pending.assets, *batch.assets),
                    relationships=(*pending.relationships, *batch.relationships),
                    enumerations=(*pending.enumerations, *batch.enumerations),
                    warnings=(*pending.warnings, *batch.warnings),
                    is_complete=batch.is_complete,
                )
            )
            if (
                pending.is_complete
                or len(pending.assets) >= self._batch_size
                or len(pending.enumerations) >= self._batch_size
            ):
                # Completion is never moved ahead of metadata, and partial exhaustion stays partial.
                yield pending
                pending = None
        if pending is not None:
            yield pending

    def _validated(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Preflight the observation stream on bounded-memory temporary storage before any identity can move.
        claims: dict[str, tuple[str, str]] = {}
        locators: dict[str, str] = {}
        ambiguous: set[str] = set()
        with SpooledTemporaryFile(
            max_size=1_048_576, mode="w+t", encoding="utf-8"
        ) as staging:
            with phase("staging"):
                for batch in self._discover(scope):
                    for item in batch.assets:
                        token = item.external_id or item.external_qualified_name
                        signature = (
                            item.external_qualified_name,
                            sha256(
                                item.model_dump_json(exclude_unset=True).encode()
                            ).hexdigest(),
                        )
                        previous = claims.setdefault(token, signature)
                        previous_token = locators.setdefault(
                            item.external_qualified_name, token
                        )
                        if previous != signature:
                            ambiguous.update(
                                (previous[0], item.external_qualified_name)
                            )
                        if previous_token != token:
                            ambiguous.add(item.external_qualified_name)
                    # Staging must preserve omitted fields; materializing defaults would turn unavailable comments into clears.
                    staging.write(batch.model_dump_json(exclude_unset=True) + "\n")
            staging.seek(0)
            emitted: set[str] = set()
            for line in staging:
                batch = DiscoveryBatch.model_validate_json(line)

                def held(name: str) -> bool:
                    # Columns of an ambiguous parent have no reliable identity either.
                    return any(
                        name == prefix or name.startswith(prefix + "/")
                        for prefix in ambiguous
                    )

                assets = []
                for item in batch.assets:
                    token = item.external_id or item.external_qualified_name
                    if not held(item.external_qualified_name) and token not in emitted:
                        assets.append(item)
                        emitted.add(token)
                # Held identities cannot turn a complete root listing into false proof of parent absence.
                enumerations = tuple(
                    item.model_copy(
                        update={
                            "status": "incomplete",
                            "diagnostic": "ambiguous_identity",
                        }
                    )
                    if (item.container_identity is None and ambiguous)
                    or (
                        item.container_identity
                        and any(
                            name.startswith(item.container_identity + "/")
                            or name == item.container_identity
                            for name in ambiguous
                        )
                    )
                    else item
                    for item in batch.enumerations
                )
                measurement = current_scan.get()
                if measurement is not None:
                    measurement.assets["unique_assets_observed"] = len(emitted)
                yield batch.model_copy(
                    update={
                        "assets": tuple(assets),
                        "relationships": tuple(
                            edge
                            for edge in batch.relationships
                            if not held(edge.source_external_qualified_name)
                            and not held(edge.target_external_qualified_name)
                        ),
                        "enumerations": enumerations,
                        "is_complete": batch.is_complete and not ambiguous,
                        "warnings": (
                            *batch.warnings,
                            "Ambiguous source identities held out of import",
                        )
                        if ambiguous
                        else batch.warnings,
                    }
                )

    def _discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        # Completion belongs to each enumerated population, never to the last successful page alone.
        if scope.databases is not None:
            raise ConnectorConfigurationError()
        self._lineage_metadata.clear()
        pending: list[DiscoveredAsset] = []
        incomplete = False
        selected_catalogs = set(scope.catalogs) if scope.catalogs is not None else None
        selected_schemas = set(scope.schemas) if scope.schemas is not None else None
        object_types = tuple(
            kind
            for kind, enabled in (
                ("table", scope.include_tables),
                ("view", scope.include_views),
                (
                    "column",
                    scope.include_columns
                    and (scope.include_tables or scope.include_views),
                ),
            )
            if enabled
        )

        def flush() -> Iterator[DiscoveryBatch]:
            # Commit observed objects even if a later page or sibling population is inaccessible.
            if pending:
                yield self._batch(pending)
                pending.clear()

        def result(
            identity: str | None,
            kinds: tuple[str, ...],
            error: Exception | None = None,
            *,
            status: str = "complete",
            diagnostic: str | None = None,
        ) -> DiscoveryBatch:
            # Fixed codes disclose the failure category without provider messages, SQL or hidden object names.
            nonlocal incomplete
            if isinstance(error, ConnectorCancelledError):
                status, diagnostic = "cancelled", "discovery_cancelled"
            elif isinstance(error, ConnectorPermissionError):
                status, diagnostic = "forbidden", "permission_denied"
            elif isinstance(error, ConnectorConnectionError):
                status, diagnostic = (
                    "unavailable",
                    "source_unavailable"
                    if error.error_code == "connection_unavailable"
                    else error.error_code,
                )
            elif isinstance(error, ConnectorError):
                status, diagnostic = (
                    "failed",
                    error.error_code
                    if error.error_code != "test_failed"
                    else "enumeration_failed",
                )
            elif error is not None:
                status, diagnostic = "failed", "enumeration_failed"
            bad = status not in {"complete", "excluded", "not_requested"}
            incomplete |= bad and status != "limited"
            return DiscoveryBatch(
                enumerations=(
                    DiscoveryEnumeration.model_validate(
                        {
                            "container_identity": identity,
                            "asset_type_codes": kinds,
                            "status": status,
                            "diagnostic": diagnostic,
                        }
                    ),
                ),
                warnings=(
                    (
                        "Discovery cancelled"
                        if status == "cancelled"
                        else "Container enumeration incomplete"
                    ),
                )
                if bad and status != "limited"
                else (),
                is_complete=False,
            )

        def check_cancelled() -> None:
            # Cancellation cannot masquerade as a successful empty iterator.
            if self._cancelled():
                raise ConnectorCancelledError()

        def objects(
            catalog: DiscoveredAsset, schema: DiscoveredAsset
        ) -> Iterator[DiscoveryBatch]:
            # A malformed or vanished object holds this schema incomplete, but does not block its siblings.
            problem: str | None = None
            browse_only = False
            try:
                for value in self._client.list_tables(
                    catalog.name,
                    schema.name,
                    include_columns=scope.include_columns,
                    max_results=50,
                ):
                    check_cancelled()
                    browse_only |= value.get("browse_only") is True
                    try:
                        kind = object_kind(value.get("table_type"))
                        if kind is None:
                            problem = "unsupported_object_type"
                            continue
                        if kind not in object_types:
                            continue
                        item = table_asset(
                            self._source_system_code,
                            catalog.name,
                            schema.name,
                            value,
                            include_relationships=scope.include_relationships,
                            include_view_definitions=self._include_view_definitions,
                        )
                        column_status = None
                        listed = value
                        if scope.include_columns:
                            value, column_status = self.table_columns(
                                catalog.name, schema.name, item, value
                            )
                        columns = (
                            list(
                                column_assets(
                                    self._source_system_code,
                                    catalog.name,
                                    schema.name,
                                    value,
                                    include_relationships=scope.include_relationships,
                                )
                            )
                            if scope.include_columns
                            and value.get("columns") is not None
                            else []
                        )
                        if (
                            scope.include_columns
                            and column_status is None
                            and missing_metadata_fields(listed)
                        ):
                            problem = "column_metadata_unavailable"
                        self._lineage_metadata[item.external_qualified_name] = {
                            key: value[key]
                            for key in (
                                "table_type",
                                "table_id",
                                "metastore_id",
                                "view_dependencies",
                            )
                            if key in value
                        }
                        for observed in (item, *columns):
                            pending.append(observed)
                            if len(pending) >= self._batch_size:
                                yield from flush()
                        if column_status:
                            yield result(
                                item.external_qualified_name,
                                ("column",),
                                status=column_status,
                                diagnostic="column_metadata_unavailable"
                                if column_status == "incomplete"
                                else "visibility_unverified"
                                if column_status == "limited"
                                else None,
                            )
                    except (
                        ConnectorDiscoveryError,
                        ValidationError,
                        TypeError,
                        ValueError,
                        KeyError,
                    ):
                        problem = "invalid_metadata"
                yield from flush()
                status, diagnostic = population_visibility(
                    self._client.authoritative_inventory, browse_only=browse_only
                )
                yield result(
                    schema.external_qualified_name,
                    object_types,
                    status="incomplete" if problem else status,
                    diagnostic=problem or diagnostic,
                )
            except (
                ConnectorError,
                ConnectorDiscoveryError,
                ValidationError,
                TypeError,
                ValueError,
                KeyError,
            ) as error:
                yield from flush()
                yield result(schema.external_qualified_name, object_types, error)
                if isinstance(error, ConnectorCancelledError):
                    raise

        def storage(
            catalog: DiscoveredAsset, schema: DiscoveredAsset
        ) -> Iterator[DiscoveryBatch]:
            # Each directory certifies only its own children, independently of tabular discovery.
            work: list[tuple[str, tuple[str, ...]]] = [
                (schema.external_qualified_name, ("volume",))
            ]
            while work:
                parent, kinds = work.pop()
                token: str | None = None
                seen_tokens: set[str] = set()
                browse_only = False
                try:
                    while True:
                        check_cancelled()
                        if kinds == ("volume",):
                            rows, token = self._client.read_page(
                                "volumes",
                                catalog=catalog.name,
                                schema=schema.name,
                                token=token,
                            )
                            observed = [
                                volume_asset(
                                    self._source_system_code,
                                    catalog.name,
                                    schema.name,
                                    row,
                                    relationships=scope.include_relationships,
                                )
                                for row in rows
                            ]
                        else:
                            rows, token = self.volume_directory_page(parent, token)
                            observed = [
                                entry_asset(
                                    parent,
                                    row,
                                    relationships=scope.include_relationships,
                                )
                                for row in rows
                            ]
                        browse_only |= any(
                            row.get("browse_only") is True for row in rows
                        )
                        if observed:
                            yield self._batch(observed)
                        work.extend(
                            (item.external_qualified_name, ENTRY_TYPES)
                            for item in observed
                            if item.asset_type_code != "file"
                        )
                        if token is None:
                            break
                        if token in seen_tokens:
                            raise ConnectorDiscoveryError()
                        seen_tokens.add(token)
                    status, diagnostic = population_visibility(
                        self._client.authoritative_inventory, browse_only=browse_only
                    )
                    yield result(parent, kinds, status=status, diagnostic=diagnostic)
                except (ConnectorError, ValidationError, ValueError, OSError) as error:
                    yield result(parent, kinds, error)
                    if isinstance(error, ConnectorCancelledError):
                        raise

        root_browse_only = False
        root_invalid = False
        try:
            check_cancelled()
            for catalog_data in self._client.list_catalogs(max_results=100):
                check_cancelled()
                root_browse_only |= catalog_data.get("browse_only") is True
                try:
                    catalog = catalog_asset(self._source_system_code, catalog_data)
                except (ConnectorDiscoveryError, ValidationError):
                    # Keep traversing valid catalog siblings even when one row cannot establish identity.
                    root_invalid = True
                    continue
                if (
                    selected_catalogs is not None
                    and catalog.name not in selected_catalogs
                ):
                    continue
                pending.append(catalog)
                if len(pending) >= self._batch_size:
                    yield from flush()
                if not self.container_allowed(catalog):
                    yield from flush()
                    yield result(
                        catalog.external_qualified_name, ("schema",), status="excluded"
                    )
                    continue
                schema_browse_only = False
                schema_invalid = False
                try:
                    for schema_data in self._client.list_schemas(
                        catalog.name, max_results=100
                    ):
                        check_cancelled()
                        schema_browse_only |= schema_data.get("browse_only") is True
                        try:
                            schema = schema_asset(
                                self._source_system_code,
                                catalog.name,
                                schema_data,
                                include_relationships=scope.include_relationships,
                            )
                        except (ConnectorDiscoveryError, ValidationError):
                            # An unidentifiable schema blocks absence claims, while visible siblings can still be scanned.
                            schema_invalid = True
                            continue
                        if (
                            selected_schemas is not None
                            and schema.name not in selected_schemas
                        ):
                            continue
                        pending.append(schema)
                        if len(pending) >= self._batch_size:
                            yield from flush()
                        if not self.container_allowed(schema):
                            yield from flush()
                            yield result(
                                schema.external_qualified_name,
                                object_types,
                                status="excluded" if object_types else "not_requested",
                            )
                            continue
                        if object_types:
                            yield from objects(catalog, schema)
                        else:
                            yield result(
                                schema.external_qualified_name,
                                (),
                                status="not_requested",
                            )
                        if self.scan_volumes:
                            yield from flush()
                            yield from storage(catalog, schema)
                    yield from flush()
                    status, diagnostic = population_visibility(
                        self._client.authoritative_inventory,
                        browse_only=schema_browse_only,
                    )
                    yield result(
                        catalog.external_qualified_name,
                        ("schema",),
                        status="incomplete" if schema_invalid else status,
                        diagnostic="invalid_metadata" if schema_invalid else diagnostic,
                    )
                except (
                    ConnectorError,
                    ConnectorDiscoveryError,
                    ValidationError,
                    TypeError,
                    ValueError,
                    KeyError,
                ) as error:
                    yield from flush()
                    yield result(catalog.external_qualified_name, ("schema",), error)
                    if isinstance(error, ConnectorCancelledError):
                        raise
            yield from flush()
            status, diagnostic = population_visibility(
                self._client.authoritative_inventory, browse_only=root_browse_only
            )
            yield result(
                None,
                ("catalog",),
                status="incomplete" if root_invalid else status,
                diagnostic="invalid_metadata" if root_invalid else diagnostic,
            )
            check_cancelled()
        except (
            ConnectorError,
            ConnectorDiscoveryError,
            ValidationError,
            TypeError,
            ValueError,
            KeyError,
        ) as error:
            yield from flush()
            yield result(None, ("catalog",), error)
        yield DiscoveryBatch(is_complete=not incomplete)
