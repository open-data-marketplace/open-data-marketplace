"""Sequential durable page discovery reuses Unity normalization and ordinary Asset batches."""

from collections.abc import Generator, Iterator, Mapping
from functools import partial
from typing import TYPE_CHECKING

from pydantic import JsonValue, TypeAdapter, ValidationError
from sqlalchemy import func, select

from app.connectors.errors import (
    ConnectorCancelledError,
    ConnectorConfigurationError,
    ConnectorConnectionError,
    ConnectorDiscoveryError,
    ConnectorError,
    ConnectorPermissionError,
)
from app.connectors.models import DiscoveredAsset, DiscoveryBatch, DiscoveryEnumeration
from app.source_systems.telemetry import phase
from app.unity_catalog.connector.client import PageTokenRejected
from app.unity_catalog.connector.fingerprints import fingerprint
from app.unity_catalog.connector.mapping import (
    catalog_asset,
    column_assets,
    missing_metadata_fields,
    object_kind,
    population_visibility,
    schema_asset,
    table_asset,
)
from app.unity_catalog.connector.volumes import ENTRY_TYPES, entry_asset, volume_asset
from app.unity_catalog.sync.staging_model import (
    StagedDiscovery,
    StagedPage,
)
from app.unity_catalog.sync.staging_store import (
    Population,
    StagingLimit,
    StagingStore,
    population,
)

if TYPE_CHECKING:
    from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector


class StagedLineage(Mapping[str, dict[str, object]]):
    def __init__(self, store: StagingStore):
        # Immutable accepted metadata is fetched on demand, without accumulating a source-sized dictionary.
        self.store = store

    def __getitem__(self, key: str) -> dict[str, object]:
        # The short read closes before a lineage provider can issue an optional remote detail request.
        with self.store.factory() as db:
            value = db.scalar(
                select(StagedPage.lineage[key])
                .join(StagedDiscovery, StagedDiscovery.run_id == StagedPage.run_id)
                .where(
                    StagedPage.run_id == self.store.context.run_id,
                    StagedPage.epoch == StagedDiscovery.epoch,
                    StagedPage.lineage.op("?")(key),
                )
                .order_by(StagedPage.id.desc())
                .limit(1)
            )
            if not isinstance(value, dict):
                raise KeyError(key)
            return dict(value)

    def _keys(self):
        # Page projections define the same table/view key space as the former in-memory metadata dictionary.
        return (
            select(func.jsonb_object_keys(StagedPage.lineage).collate("C").label("key"))
            .join(StagedDiscovery, StagedDiscovery.run_id == StagedPage.run_id)
            .where(
                StagedPage.run_id == self.store.context.run_id,
                StagedPage.epoch == StagedDiscovery.epoch,
            )
            .subquery()
        )

    def __iter__(self) -> Iterator[str]:
        # Distinct keyset chunks preserve Mapping semantics without accumulating source-sized keys in Python.
        keys = self._keys()
        cursor: str | None = None
        while True:
            query = select(keys.c.key).distinct().order_by(keys.c.key).limit(500)
            if cursor is not None:
                query = query.where(keys.c.key > cursor)
            with self.store.factory() as db:
                rows = db.scalars(query).all()
            if not rows:
                return
            for name in rows:
                cursor = name
                yield name

    def __len__(self) -> int:
        # Repeated page projections count once and exclude catalog/schema/column observations without lineage keys.
        keys = self._keys()
        with self.store.factory() as db:
            return db.scalar(select(func.count(func.distinct(keys.c.key)))) or 0


class UnityStagedDiscovery:
    def __init__(self, store: StagingStore, connector: "UnityCatalogMetadataConnector"):
        # One adapter owns one selected execution path; it never invokes legacy discovery as well.
        self.store, self.connector = store, connector
        self.checkpoint: tuple[str, int] | None = None
        self.scope = store.context.scope
        self._prepared_schemas: set[tuple[int, str, str]] = set()
        # Unity scopes use catalogs; preserve the legacy rejection of database-connector filters.
        if self.scope.databases is not None:
            raise ConnectorConfigurationError()
        self.object_types = [
            kind
            for kind, enabled in (
                ("table", self.scope.include_tables),
                ("view", self.scope.include_views),
                (
                    "column",
                    self.scope.include_columns
                    and (self.scope.include_tables or self.scope.include_views),
                ),
            )
            if enabled
        ]

    def normalize(self, checkpoint: Population, values: list[dict[str, object]]):
        # Identical mapping functions preserve field omission, null, empty values and canonical identities.
        if len(values) > self.store.settings.max_page_rows:
            raise StagingLimit()
        assets: list[DiscoveredAsset] = []
        children: list[dict[str, object]] = []
        lineage: dict[str, dict[str, JsonValue]] = {}
        problem: str | None = None
        for value in values:
            try:
                if checkpoint.operation == "catalogs":
                    item = catalog_asset(self.store.context.source_code, value)
                    if (
                        self.scope.catalogs is not None
                        and item.name not in self.scope.catalogs
                    ):
                        continue
                    assets.append(item)
                    children.append(
                        population(
                            "schemas",
                            item.name,
                            None,
                            item.external_qualified_name,
                            ["schema"],
                            "pending"
                            if self.connector.container_allowed(item)
                            else "excluded",
                        )
                    )
                elif checkpoint.operation == "schemas":
                    assert checkpoint.catalog is not None
                    item = schema_asset(
                        self.store.context.source_code,
                        checkpoint.catalog,
                        value,
                        include_relationships=self.scope.include_relationships,
                    )
                    if (
                        self.scope.schemas is not None
                        and item.name not in self.scope.schemas
                    ):
                        continue
                    assets.append(item)
                    status = (
                        "not_requested"
                        if not self.object_types
                        else "pending"
                        if self.connector.container_allowed(item)
                        else "excluded"
                    )
                    children.append(
                        population(
                            "tables",
                            checkpoint.catalog,
                            item.name,
                            item.external_qualified_name,
                            self.object_types,
                            status,
                        )
                    )
                    if self.connector.scan_volumes:
                        children.append(
                            population(
                                "volumes",
                                checkpoint.catalog,
                                item.name,
                                item.external_qualified_name,
                                ["volume"],
                                "pending"
                                if self.connector.container_allowed(item)
                                else "excluded",
                            )
                        )
                elif checkpoint.operation in {"volumes", "directories"}:
                    # Each storage entry is staged with its real parent and each directory gets a durable cursor.
                    assert (
                        checkpoint.catalog is not None and checkpoint.schema is not None
                    )
                    assert checkpoint.locator is not None
                    item = (
                        volume_asset(
                            self.store.context.source_code,
                            checkpoint.catalog,
                            checkpoint.schema,
                            value,
                            relationships=self.scope.include_relationships,
                        )
                        if checkpoint.operation == "volumes"
                        else entry_asset(
                            checkpoint.locator,
                            value,
                            relationships=self.scope.include_relationships,
                        )
                    )
                    assets.append(item)
                    if item.asset_type_code != "file":
                        children.append(
                            population(
                                "directories",
                                checkpoint.catalog,
                                checkpoint.schema,
                                item.external_qualified_name,
                                list(ENTRY_TYPES),
                            )
                        )
                else:
                    assert (
                        checkpoint.catalog is not None and checkpoint.schema is not None
                    )
                    kind = object_kind(value.get("table_type"))
                    if kind is None:
                        problem = "unsupported_object_type"
                        continue
                    if kind not in self.object_types:
                        continue
                    item = table_asset(
                        self.store.context.source_code,
                        checkpoint.catalog,
                        checkpoint.schema,
                        value,
                        include_relationships=self.scope.include_relationships,
                        include_view_definitions=self.connector._include_view_definitions,
                    )
                    column_status = None
                    listed = value
                    if self.scope.include_columns:
                        value, column_status = self.connector.table_columns(
                            checkpoint.catalog, checkpoint.schema, item, value
                        )
                    raw_columns = value.get("columns")
                    if (
                        isinstance(raw_columns, list)
                        and len(raw_columns) > self.store.settings.max_page_rows
                    ):
                        raise StagingLimit()
                    columns = []
                    if self.scope.include_columns and value.get("columns") is not None:
                        for column in column_assets(
                            self.store.context.source_code,
                            checkpoint.catalog,
                            checkpoint.schema,
                            value,
                            include_relationships=self.scope.include_relationships,
                        ):
                            columns.append(column)
                            if (
                                len(columns) + len(assets) + 1
                                > self.store.settings.max_page_rows
                            ):
                                raise StagingLimit()
                    if (
                        self.scope.include_columns
                        and column_status is None
                        and missing_metadata_fields(listed)
                    ):
                        problem = "column_metadata_unavailable"
                    assets.extend([item, *columns])
                    if column_status:
                        child = population(
                            "columns",
                            checkpoint.catalog,
                            checkpoint.schema,
                            item.external_qualified_name,
                            ["column"],
                            column_status,
                        )
                        child["diagnostic"] = (
                            "column_metadata_unavailable"
                            if column_status == "incomplete"
                            else "visibility_unverified"
                            if column_status == "limited"
                            else None
                        )
                        children.append(child)
                    lineage[item.external_qualified_name] = TypeAdapter(
                        dict[str, JsonValue]
                    ).validate_python(
                        {
                            key: value[key]
                            for key in (
                                "table_type",
                                "table_id",
                                "metastore_id",
                                "view_dependencies",
                            )
                            if key in value
                        }
                    )
                    if self.store.settings.comparison_mode != "off":
                        # Retain already fetched source facts for fingerprints; never request additional metadata authority.
                        lineage[item.external_qualified_name].update(
                            TypeAdapter(dict[str, JsonValue]).validate_python(
                                {
                                    key: value[key]
                                    for key in (
                                        "storage_location",
                                        "data_source_format",
                                        "properties",
                                    )
                                    if key in value
                                }
                            )
                        )
                        if isinstance(raw_columns, list):
                            # Column order is meaningful, but provider observation timestamps are not schema facts.
                            with phase("source_fingerprinting"):
                                lineage[item.external_qualified_name][
                                    "columns_fingerprint"
                                ] = fingerprint(
                                    TypeAdapter(list[JsonValue]).validate_python(
                                        [
                                            {
                                                key: field
                                                for key, field in column.items()
                                                if key
                                                in {
                                                    "name",
                                                    "column_id",
                                                    "type_name",
                                                    "type_text",
                                                    "nullable",
                                                    "type_precision",
                                                    "type_scale",
                                                    "position",
                                                    "comment",
                                                }
                                            }
                                            for column in raw_columns
                                        ]
                                    )
                                )
                        lineage[item.external_qualified_name][
                            "columns_availability"
                        ] = (
                            "absent"
                            if "columns" not in value
                            else "null"
                            if raw_columns is None
                            else "empty"
                            if raw_columns == []
                            else "present"
                        )
                        if kind == "view":
                            lineage[item.external_qualified_name][
                                "view_definition_availability"
                            ] = (
                                "redacted"
                                if not self.connector._include_view_definitions
                                else "present"
                                if "view_definition" in value
                                else "absent"
                            )
                if len(assets) > self.store.settings.max_page_rows:
                    raise StagingLimit()
            except StagingLimit:
                raise
            except (
                ConnectorDiscoveryError,
                ValidationError,
                TypeError,
                ValueError,
                KeyError,
            ):
                problem = "invalid_metadata"
                if checkpoint.operation != "tables":
                    break
        return assets, children, lineage, problem

    def discover_page(self, checkpoint: Population) -> int | None:
        # Every scheduler uses the same page receipts, normalization and conservative error handling.
        try:
            with phase("discovery"):
                if checkpoint.operation == "directories":
                    assert checkpoint.locator is not None
                    values, token = self.connector.volume_directory_page(
                        checkpoint.locator, checkpoint.token
                    )
                else:
                    from app.unity_catalog.sql_warehouse.metadata import (
                        NativeMetadataReader,
                    )

                    if (
                        checkpoint.operation == "tables"
                        and self.scope.include_columns
                        and checkpoint.catalog is not None
                        and checkpoint.schema is not None
                        and self.store.settings.native_schema_batch_size > 0
                        and (checkpoint.epoch, checkpoint.catalog, checkpoint.schema)
                        not in self._prepared_schemas
                        and isinstance(self.connector._client, NativeMetadataReader)
                    ):
                        schemas = self.store.pending_table_schemas(
                            checkpoint,
                            min(
                                self.store.settings.native_schema_batch_size,
                                self.store.settings.discovery_quantum_pages,
                            ),
                        )
                        self._prepared_schemas = {
                            (checkpoint.epoch, checkpoint.catalog, name)
                            for name in schemas
                        }
                        self.connector._client.prepare_schema_batch(
                            checkpoint.catalog, schemas
                        )
                    values, token = self.connector._client.read_page(
                        checkpoint.operation,
                        catalog=checkpoint.catalog,
                        schema=checkpoint.schema,
                        token=checkpoint.token,
                        include_columns=self.scope.include_columns,
                    )
            assets, children, lineage, problem = self.normalize(checkpoint, values)
            # Preserve selective visibility even when the page has a continuation.
            status, diagnostic = population_visibility(
                self.connector._client.authoritative_inventory,
                browse_only=any(row.get("browse_only") is True for row in values),
            )
            return self.store.unit(
                partial(
                    self.store.commit_page,
                    checkpoint,
                    assets,
                    children,
                    token,
                    status=(
                        "incomplete" if checkpoint.operation == "tables" else "failed"
                    )
                    if problem
                    else status,
                    diagnostic="enumeration_failed"
                    if problem and checkpoint.operation != "tables"
                    else problem or diagnostic,
                    lineage=lineage,
                )
            )
        except PageTokenRejected:
            self.store.unit(self.store.restart_epoch)
            return None
        except (StagingLimit, ConnectorCancelledError):
            raise
        except ConnectorError as error:
            # Failure certifies only this population as incomplete; healthy sibling listings remain independent.
            status, diagnostic = (
                ("forbidden", "permission_denied")
                if isinstance(error, ConnectorPermissionError)
                else (
                    (
                        "unavailable",
                        "source_unavailable"
                        if error.error_code == "connection_unavailable"
                        else error.error_code,
                    )
                    if isinstance(error, ConnectorConnectionError)
                    else (
                        "failed",
                        error.error_code
                        if error.error_code != "test_failed"
                        else "enumeration_failed",
                    )
                )
            )
            return self.store.unit(
                partial(
                    self.store.commit_page,
                    checkpoint,
                    [],
                    [],
                    None,
                    status=status,
                    diagnostic=diagnostic,
                )
            )

    def batches(self) -> Generator[DiscoveryBatch, None, None]:
        # All selected-scope pages are durably validated before the first Asset batch is replayed.
        self.store.unit(self.store.initialize)
        from app.unity_catalog.sync.concurrency import coordinate

        coordinate(self)
        while (checkpoint := self.store.unit(self.store.next_population)) is not None:
            if self.connector._cancelled():
                raise ConnectorCancelledError()
            self.discover_page(checkpoint)
        from app.unity_catalog.sync.identity_validation import validate

        validate(self.store)
        self.connector._staged_lineage = StagedLineage(self.store)
        # The accepted-epoch comparison never replaces the proven Asset application below.
        from app.unity_catalog.sync.comparison import calculate

        with phase("comparison"):
            calculate(self.store)
        for assets, enumeration, checkpoint, complete in self.store.replay():
            # Application checkpoints are committed by the existing Asset transaction, never by this iterator.
            self.checkpoint = checkpoint
            with phase("replay"):
                batch = self.connector._batch(assets)
                # Accepted populations retain separate completeness evidence inside one atomic replay prefix.
                raw = enumeration.get("group", [enumeration]) if enumeration else []
                assert isinstance(raw, list)
                evidence = tuple(
                    DiscoveryEnumeration.model_validate(row) for row in raw
                )
                bad = any(
                    row.status
                    not in {"complete", "limited", "excluded", "not_requested"}
                    for row in evidence
                )
                ready = batch.model_copy(
                    update={
                        "enumerations": evidence,
                        "is_complete": complete,
                        "warnings": ("Container enumeration incomplete",)
                        if bad or (checkpoint is None and not complete)
                        else (),
                    }
                )
            yield ready
