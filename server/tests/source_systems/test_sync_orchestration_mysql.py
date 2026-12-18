"""Orchestration transactions against isolated PostgreSQL, with deterministic sources."""

from collections.abc import Callable, Generator, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import delete, inspect, select, text, update
from sqlalchemy.dialects.postgresql import TIMESTAMP as PostgreSQLDateTime
from sqlalchemy.orm import Session

from app.core.database import model_registry  # noqa: F401

# isort: split

from app.assets import history_service
from app.assets import source_sync_service as sync
from app.assets.attribute_service import build_attributes
from app.assets.model import (
    Asset,
    AssetRelationship,
    AssetRelationshipType,
    AssetType,
)
from app.audit.context import AuditContext
from app.audit.service import set_audit_context
from app.connectors import ConnectorRegistry
from app.connectors.base import MetadataConnector
from app.connectors.errors import ConnectorConnectionError
from app.connectors.models import (
    ConnectionTestResult,
    DiscoveredAsset,
    DiscoveredRelationship,
    DiscoveryBatch,
    DiscoveryScope,
)
from app.connectors.mysql.connector import MYSQL_CAPABILITIES
from app.connectors.mysql.mapping import MySQLSyncPolicy, qualified_name
from app.core.credentials import encrypt_password
from app.core.database.session import SessionLocal, engine
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.sync_service import (
    OWNERSHIP_KEY,
    _claim,
    run_source_system_sync,
)
from tests.asset_history_fixtures import delete_test_assets
from tests.json_assertions import json_list, json_object, json_string

pytestmark = pytest.mark.skipif(
    not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL database whose name ends with _test",
)


class FakeConnector(MetadataConnector):
    def __init__(self, discovery: Callable[[DiscoveryScope], Iterator[DiscoveryBatch]]):
        self.discovery = discovery

    @property
    def connector_type(self):
        return "mysql"

    @property
    def capabilities(self):
        return MYSQL_CAPABILITIES

    def test_connection(self) -> ConnectionTestResult:
        raise AssertionError("Discovery must not require a separate connection test")

    def discover(self, scope: DiscoveryScope) -> Iterator[DiscoveryBatch]:
        yield from self.discovery(scope)


@dataclass
class Context:
    source_id: int
    code: str

    def item(self, code: str, *names: str, data_type: str = "int") -> DiscoveredAsset:
        return DiscoveredAsset(
            asset_type_code=code,
            name=names[-1],
            external_qualified_name=qualified_name(self.code, *names),
            parent_external_qualified_name=(
                qualified_name(self.code, *names[:-1]) if len(names) > 1 else None
            ),
            attributes={"data_type": data_type, "unknown_attribute": "retained"}
            if code == "column"
            else {},
            metadata_json={"native_comment": "source comment"},
        )

    def batches(self, database: str = "one", *, columns=("id",), table="t"):
        yield DiscoveryBatch(
            assets=(self.item("database", database),), is_complete=False
        )
        yield DiscoveryBatch(
            assets=(self.item("table", database, table),), is_complete=False
        )
        yield DiscoveryBatch(
            assets=tuple(
                self.item("column", database, table, name) for name in columns
            ),
            is_complete=False,
        )
        yield DiscoveryBatch(is_complete=True)

    def enqueue(self, scope: dict | None = None) -> int:
        with SessionLocal() as db, db.begin():
            run = SourceSystemSyncRun(
                source_system_id=self.source_id,
                trigger_type="manual",
                scope_json=scope,
            )
            db.add(run)
            db.flush()
            return run.id

    def run(
        self,
        batches=None,
        *,
        scope=None,
        callback=None,
        run_id: int | None = None,
        should_stop: Callable[[], bool] | None = None,
    ):
        registry = ConnectorRegistry()
        registry.register(
            "mysql",
            lambda **kwargs: FakeConnector(
                callback
                or (
                    lambda scope: iter(
                        batches if batches is not None else self.batches()
                    )
                )
            ),
            sync_policy_factory=MySQLSyncPolicy,
        )
        return run_source_system_sync(
            self.enqueue(scope) if run_id is None else run_id,
            registry=registry,
            should_stop=should_stop,
        )

    def assets(self) -> dict[str, Asset]:
        with SessionLocal() as db:
            result: dict[str, Asset] = {}
            for item in db.scalars(
                select(Asset).where(Asset.source_system_id == self.source_id)
            ):
                assert item.external_qualified_name is not None
                result[item.external_qualified_name] = item
            return result


def create_context() -> Context:
    # Use the same non-staged source for ordinary checks and disposable scale catalogues.
    code = f"sync_{uuid4().hex[:12]}"
    with SessionLocal() as db, db.begin():
        source = SourceSystem(code=code, name=code, source_type="mysql")
        db.add(source)
        db.flush()
        db.add(
            SourceSystemConnection(
                source_system_id=source.id,
                connector_type="mysql",
                host="localhost",
                port=3306,
                username="test",
                encrypted_password=encrypt_password(
                    SecretStr("synthetic-test-password")
                ),
                is_enabled=True,
            )
        )
        return Context(source.id, code)


@pytest.fixture
def context() -> Generator[Context, None, None]:
    # Keep ordinary orchestration tests independent even within a shared test catalogue.
    result = create_context()
    try:
        yield result
    finally:
        with SessionLocal() as db, db.begin():
            ids = select(Asset.id).where(Asset.source_system_id == result.source_id)
            db.execute(
                delete(AssetRelationship).where(
                    AssetRelationship.source_asset_id.in_(ids)
                    | AssetRelationship.target_asset_id.in_(ids)
                )
            )
            connection = db.connection()
            delete_test_assets(connection, list(connection.scalars(ids)))
            # Remove namespace references first, then detach inventory before deleting its owning runs.
            db.execute(
                update(DiscoveredContainer)
                .where(DiscoveredContainer.source_system_id == result.source_id)
                .values(parent_id=None)
            )
            db.execute(
                delete(DiscoveredContainer).where(
                    DiscoveredContainer.source_system_id == result.source_id
                )
            )
            db.execute(
                delete(SourceSystemSyncRun).where(
                    SourceSystemSyncRun.source_system_id == result.source_id
                )
            )
            db.execute(
                delete(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == result.source_id
                )
            )
            db.execute(delete(SourceSystem).where(SourceSystem.id == result.source_id))


def test_initial_repeated_scan_and_curated_metadata(context) -> None:
    initial = context.run()
    assert initial.status == "succeeded"
    assert (initial.assets_discovered, initial.assets_created) == (3, 3)
    assert initial.relationships_created == 2
    assert initial.attributes_updated == 1
    assert initial.assets_marked_missing == 0
    assert initial.heartbeat_at and initial.completed_at
    effective_scope = json_object(json_object(initial.scope_json)["effective"])
    assert tuple(
        json_string(value) for value in json_list(effective_scope["databases"])
    ) == ("one",)
    assets = context.assets()
    column = assets[qualified_name(context.code, "one", "t", "id")]
    stamp = column.metadata_updated_at
    with SessionLocal() as db, db.begin():
        # Retain the curated fixture transition before testing scanner preservation.
        set_audit_context(db, AuditContext.for_system("internal-maintenance"))
        asset = history_service.lock_asset(db, column.id)
        history_service.stage_existing(db, asset)
        asset.description = "Curated business description"
        asset.display_name = "Business identifier"
        asset.metadata_json = {
            **json_object(asset.metadata_json),
            "business": "keep",
        }
        history_service.finalize_history_unit(db)
    repeated = context.run()
    assert repeated.status == "succeeded"
    assert repeated.assets_created == repeated.assets_updated == 0
    assert repeated.assets_unchanged == 3
    assert repeated.attributes_updated == repeated.relationships_created == 0
    with SessionLocal() as db:
        asset = db.get(Asset, column.id)
        assert asset is not None
        assert asset.metadata_updated_at == stamp
        assert asset.description == "Curated business description"
        assert asset.display_name == "Business identifier"
        assert json_string(json_object(asset.metadata_json)["business"]) == "keep"
        assert asset.last_seen_at > column.last_seen_at
        values = build_attributes(asset, db)
        assert (
            next(
                item.value
                for item in values.items
                if item.attribute_type.code == "data_type"
            )
            == "int"
        )
        assert (
            json_string(
                json_object(
                    json_object(json_object(asset.metadata_json)[OWNERSHIP_KEY])[
                        "attributes"
                    ]
                )["unknown_attribute"]
            )
            == "retained"
        )


def test_changed_column_new_table_and_rename(context) -> None:
    context.run()
    before = context.assets()[qualified_name(context.code, "one", "t", "id")]
    batches = list(context.batches())
    batches[2] = DiscoveryBatch(
        assets=(context.item("column", "one", "t", "id", data_type="bigint"),),
        is_complete=False,
    )
    changed = context.run(batches)
    assert changed.status == "succeeded" and changed.assets_updated == 1
    assert changed.attributes_updated == 1
    with SessionLocal() as db:
        asset = db.get(Asset, before.id)
        assert asset is not None
        assert (
            next(
                item.value
                for item in build_attributes(asset, db).items
                if item.attribute_type.code == "data_type"
            )
            == "bigint"
        )
    renamed = context.run(context.batches(table="renamed"))
    assert renamed.status == "succeeded"
    assert renamed.assets_created == 2 and renamed.assets_marked_missing == 2
    assets = context.assets()
    assert assets[before.external_qualified_name].status == "missing"
    assert assets[qualified_name(context.code, "one", "renamed", "id")].id != before.id
    batches = list(context.batches(table="renamed"))
    batches.insert(
        -1,
        DiscoveryBatch(
            assets=(context.item("table", "one", "new_table"),),
            is_complete=False,
        ),
    )
    new = context.run(batches)
    assert new.status == "succeeded" and new.assets_created == 1


def test_removed_column_only_after_complete_success(context) -> None:
    context.run(context.batches(columns=("id", "gone")))
    result = context.run()
    assert result.status == "succeeded" and result.assets_marked_missing == 1
    gone = context.assets()[qualified_name(context.code, "one", "t", "gone")]
    assert gone.status == "missing"
    revived = context.run(context.batches(columns=("id", "gone")))
    assert revived.assets_created == 0
    assert context.assets()[gone.external_qualified_name].status == "active"


@pytest.mark.parametrize("failure", ["exception", "incomplete", "warning", "cleanup"])
def test_failed_partial_or_warning_scan_never_runs_missing_detection(
    context, monkeypatch, failure, caplog
) -> None:
    context.run(context.batches(columns=("id", "unseen")))

    def forbidden(*args, **kwargs):
        raise AssertionError("Missing detection must not run")

    monkeypatch.setattr(sync, "unseen_asset_windows", forbidden)

    def discover(scope):
        try:
            batches = list(context.batches())
            if failure == "warning":
                batches[0] = batches[0].model_copy(
                    update={"warnings": ("synthetic-test-password",)}
                )
            yield from batches[:-1]
            if failure == "exception":
                raise ConnectorConnectionError()
            if failure != "incomplete":
                yield batches[-1]
        finally:
            if failure == "cleanup":
                raise RuntimeError("synthetic-test-password")

    result = context.run(callback=discover)
    assert result.status == (
        "failed" if failure in {"exception", "cleanup"} else "partially_succeeded"
    )
    assert result.assets_marked_missing == 0
    assert "synthetic-test-password" not in result.model_dump_json()
    assert "synthetic-test-password" not in caplog.text
    assert (
        context.assets()[qualified_name(context.code, "one", "t", "unseen")].status
        == "active"
    )


def test_filtered_databases_and_table_view_column_scopes(context) -> None:
    batches = list(context.batches())[:-1] + list(context.batches("two"))
    assert context.run(batches).status == "succeeded"
    result = context.run(context.batches(columns=()), scope={"databases": ["one"]})
    assert result.assets_marked_missing == 1
    assert (
        context.assets()[qualified_name(context.code, "two", "t", "id")].status
        == "active"
    )
    batches = [
        DiscoveryBatch(assets=(context.item("database", "two"),), is_complete=False),
        DiscoveryBatch(is_complete=True),
    ]
    result = context.run(
        batches,
        scope={"databases": ["two"], "include_tables": False, "include_views": True},
    )
    assert result.assets_marked_missing == 0
    assert (
        context.assets()[qualified_name(context.code, "two", "t", "id")].status
        == "active"
    )


def test_batch_rollback_and_unknown_asset_type(context) -> None:
    batch = DiscoveryBatch(
        assets=(
            context.item("database", "one"),
            context.item("not_a_type", "one", "unknown"),
        ),
        is_complete=True,
    )
    result = context.run([batch])
    assert result.status == "failed"
    assert result.assets_discovered == result.assets_created == 0
    assert context.assets() == {}


def test_missing_contains_relationship_type(context) -> None:
    with SessionLocal() as db, db.begin():
        relationship_type = db.scalars(
            select(AssetRelationshipType).where(
                AssetRelationshipType.code == "contains"
            )
        ).one()
        type_id = relationship_type.id
        relationship_type.code = f"temporarily_hidden_{uuid4().hex[:12]}"
    try:
        result = context.run()
        assert result.status == "failed"
        assert result.error_code == "relationship_type_unavailable"
        assert result.assets_created == 1  # The prior database-only batch committed.
        assert len(context.assets()) == 1
    finally:
        with SessionLocal() as db, db.begin():
            relationship_type = db.get(AssetRelationshipType, type_id)
            assert relationship_type is not None
            relationship_type.code = "contains"
    assert context.run().status == "succeeded"


def test_database_backed_concurrent_claims(context) -> None:
    ids = [context.enqueue(), context.enqueue()]
    barrier = Barrier(2)

    def claim(run_id):
        barrier.wait(timeout=5)
        try:
            _claim(run_id, SessionLocal)
            return 200
        except HTTPException as error:
            return error.status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(claim, ids))
    # FIFO rejects the later request even if it briefly wins the Source mutex.
    # The first poll may also defer on that short lock; the next ordinary claim must progress.
    assert outcomes[0] in {200, 409} and outcomes[1] == 409
    if outcomes[0] == 409:
        _claim(ids[0], SessionLocal)
    with SessionLocal() as db:
        runs = list(
            db.scalars(
                select(SourceSystemSyncRun).where(SourceSystemSyncRun.id.in_(ids))
            )
        )
        assert sorted(run.status for run in runs) == ["queued", "running"]
        running = next(run for run in runs if run.status == "running")
        assert running.id == ids[0]
        assert running.started_at and running.heartbeat_at
    with pytest.raises(HTTPException) as error:
        _claim(running.id, SessionLocal)
    assert error.value.status_code == 409


def test_no_repository_transaction_during_remote_discovery(context) -> None:
    opened: list[Session] = []

    def factory():
        db = SessionLocal()
        opened.append(db)
        return db

    def discover(scope):
        for batch in context.batches():
            assert not any(db.in_transaction() for db in opened)
            yield batch
        assert not any(db.in_transaction() for db in opened)

    registry = ConnectorRegistry()
    registry.register(
        "mysql",
        lambda **kwargs: FakeConnector(discover),
        sync_policy_factory=MySQLSyncPolicy,
    )
    result = run_source_system_sync(
        context.enqueue(), registry=registry, session_factory=factory
    )
    assert result.status == "succeeded"


def test_existing_manual_relationship_and_governance_metadata_survive(context) -> None:
    context.run()
    with SessionLocal() as db, db.begin():
        ids = list(
            db.scalars(
                select(Asset.id).where(Asset.source_system_id == context.source_id)
            )
        )
        edge = db.scalars(
            select(AssetRelationship).where(AssetRelationship.source_asset_id.in_(ids))
        ).first()
        assert edge is not None
        edge.metadata_json = {"curated": "do not erase"}
        edge_id = edge.id
    assert context.run().status == "succeeded"
    with SessionLocal() as db:
        edge = db.get(AssetRelationship, edge_id)
        assert edge is not None
        assert json_object(edge.metadata_json) == {"curated": "do not erase"}


def test_real_postgresql_connector_to_repository_end_to_end(context) -> None:
    # Scan only this isolated PostgreSQL catalogue; fake MySQL scenarios keep their separate coverage.
    with SessionLocal() as db, db.begin():
        source = db.get_one(SourceSystem, context.source_id)
        source.source_type = "postgresql"
        connection = db.scalars(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == context.source_id
            )
        ).one()
        url = engine.url
        assert url.host is not None
        assert url.username is not None
        connection.host = url.host
        connection.connector_type = "postgresql"
        connection.port = url.port or 5432
        connection.username = url.username
        connection.database_name = url.database
        connection.encrypted_password = encrypt_password(SecretStr(url.password or ""))
        connection.ssl_mode = "disable"
        connection.connection_options_json = {
            "schemas": [db.scalar(text("SELECT current_schema()"))]
        }
    first = run_source_system_sync(context.enqueue())
    assert first.status == "succeeded"
    assert first.assets_created > 0 and first.columns_discovered > 0
    assert first.attributes_updated > first.columns_discovered
    assert first.assets_marked_missing == 0
    again = run_source_system_sync(context.enqueue())
    assert again.status == "succeeded"
    assert again.assets_unchanged + again.assets_updated == first.assets_created
    assert again.assets_updated <= first.tables_discovered
    assert again.assets_created == again.relationships_created == 0
    # Scanning this repository writes rows in the scanned database: table size
    # estimates can legitimately change, while structural identities stay stable.


def test_head_schema_preserves_assets_runs_and_timestamp_precision(context) -> None:
    # The complete migration chain defines the schema supported by today's application.
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    with engine.begin() as connection:
        # Use the fixture's active schema even if an earlier test changed the process search path.
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    result = context.run()
    before = {asset.id for asset in context.assets().values()}
    # Reapplying deployment migrations must preserve catalogue identities and scan history.
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
        command.check(config)
    assert {asset.id for asset in context.assets().values()} == before
    with SessionLocal() as db:
        run = db.get(SourceSystemSyncRun, result.id)
        assert run is not None
        assert run.status == "succeeded"
    # Validate timestamp precision and ORM alignment on the final deployment schema only.
    for table, column in (
        ("asset", "last_seen_at"),
        ("source_system_sync_run", "started_at"),
    ):
        inspected = next(
            c for c in inspect(engine).get_columns(table) if c["name"] == column
        )
        assert isinstance(inspected["type"], PostgreSQLDateTime)
        assert not inspected["type"].timezone
        # Implicit PostgreSQL precision still preserves microseconds in persisted scan evidence.
        with engine.connect() as connection:
            assert (
                connection.scalar(
                    text(
                        "SELECT datetime_precision FROM information_schema.columns "
                        "WHERE table_schema=current_schema() "
                        "AND table_name=:table AND column_name=:column"
                    ),
                    {"table": table, "column": column},
                )
                == 6
            )


def test_existing_qualified_name_only_identity_is_reused(context) -> None:
    name = qualified_name(context.code, "one")
    with SessionLocal() as db, db.begin():
        source_system = db.get(SourceSystem, context.source_id)
        assert source_system is not None
        asset = sync.upsert_asset_from_source(
            db,
            source_system=source_system,
            asset_type=db.scalars(
                select(AssetType).where(AssetType.code == "database")
            ).one(),
            name="one",
            external_qualified_name=name,
            description="Curated",
        ).asset
        asset_id = asset.id
    result = context.run()
    assert result.status == "succeeded" and result.assets_created == 2
    assert context.assets()[name].id == asset_id
    assert context.assets()[name].description == "Curated"


def test_filtered_view_columns_do_not_mark_table_columns_missing(context) -> None:
    batches = list(context.batches())[:-1]
    batches.extend(
        [
            DiscoveryBatch(
                assets=(context.item("view", "one", "v"),), is_complete=False
            ),
            DiscoveryBatch(
                assets=(context.item("column", "one", "v", "id"),), is_complete=False
            ),
            DiscoveryBatch(is_complete=True),
        ]
    )
    assert context.run(batches).status == "succeeded"
    result = context.run(
        [
            DiscoveryBatch(
                assets=(
                    context.item("database", "one"),
                    context.item("view", "one", "v"),
                ),
                is_complete=False,
            ),
            DiscoveryBatch(is_complete=True),
        ],
        scope={"include_tables": False},
    )
    assert result.status == "succeeded" and result.assets_marked_missing == 1
    assert (
        context.assets()[qualified_name(context.code, "one", "v", "id")].status
        == "missing"
    )
    assert (
        context.assets()[qualified_name(context.code, "one", "t", "id")].status
        == "active"
    )


@pytest.mark.parametrize(
    "condition", ["inactive_source", "disabled_connection", "bad_credentials"]
)
def test_unavailable_source_fails_safely(context, condition) -> None:
    with SessionLocal() as db, db.begin():
        if condition == "inactive_source":
            source_system = db.get(SourceSystem, context.source_id)
            assert source_system is not None
            source_system.is_active = False
        else:
            configuration = db.scalars(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.source_system_id == context.source_id
                )
            ).one()
            if condition == "disabled_connection":
                configuration.is_enabled = False
            else:
                configuration.encrypted_password = "invalid-synthetic-ciphertext"
    result = context.run()
    assert result.status == "failed" and result.completed_at
    assert result.assets_discovered == result.assets_marked_missing == 0
    assert "invalid-synthetic-ciphertext" not in result.model_dump_json()


def test_stale_running_claim_remains_exclusive(context) -> None:
    from datetime import timedelta

    run_id = context.enqueue()
    _claim(run_id, SessionLocal)
    with SessionLocal() as db, db.begin():
        run = db.get(SourceSystemSyncRun, run_id)
        assert run is not None and run.heartbeat_at is not None
        run.heartbeat_at -= timedelta(days=1)
    with pytest.raises(HTTPException) as error:
        _claim(context.enqueue(), SessionLocal)
    assert error.value.status_code == 409


def test_generic_relationship_constraints_are_not_bypassed(context) -> None:
    batch = DiscoveryBatch(
        assets=(
            context.item("database", "one"),
            context.item("column", "one", "t", "id"),
            context.item("table", "one", "t"),
        ),
        relationships=(
            DiscoveredRelationship(
                relationship_type_code="contains",
                source_external_qualified_name=qualified_name(
                    context.code, "one", "t", "id"
                ),
                target_external_qualified_name=qualified_name(context.code, "one"),
            ),
        ),
        is_complete=True,
    )
    result = context.run([batch])
    assert result.status == "failed"
    assert result.error_code == "metamodel_validation_failed"
    assert not context.assets()


def test_column_type_change_clears_only_previously_reported_structural_attributes(
    context,
) -> None:
    batches = list(context.batches())
    batches[2] = DiscoveryBatch(
        assets=(
            context.item("column", "one", "t", "id").model_copy(
                update={
                    "attributes": {"data_type": "decimal", "precision": 12, "scale": 3}
                }
            ),
        ),
        is_complete=False,
    )
    assert context.run(batches).status == "succeeded"
    changed = context.run()
    assert changed.status == "succeeded"
    assert changed.attributes_updated == 3
    column = context.assets()[qualified_name(context.code, "one", "t", "id")]
    with SessionLocal() as db:
        asset = db.get(Asset, column.id)
        assert asset is not None
        attributes = {
            item.attribute_type.code: item.value
            for item in build_attributes(asset, db).items
        }
        assert attributes["data_type"] == "int"
        assert attributes["precision"] is None and attributes["scale"] is None


def test_unknown_connector_is_resolved_before_decryption(context, monkeypatch) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError(
            "No credentials should be decrypted for an unknown connector"
        )

    monkeypatch.setattr("app.source_systems.sync_service.decrypt_password", forbidden)
    result = run_source_system_sync(context.enqueue(), registry=ConnectorRegistry())
    assert result.status == "failed" and result.error_code == "invalid_configuration"


def test_inactive_attribute_definition_is_not_written(context) -> None:
    from app.assets.model import AssetAttributeType

    with SessionLocal() as db, db.begin():
        definition = db.scalars(
            select(AssetAttributeType)
            .join(AssetType)
            .where(
                AssetType.code == "column",
                AssetAttributeType.code == "data_type",
            )
        ).one()
        definition_id = definition.id
        definition.is_active = False
    try:
        result = context.run()
        assert result.status == "succeeded" and result.attributes_updated == 0
    finally:
        with SessionLocal() as db, db.begin():
            definition = db.get(AssetAttributeType, definition_id)
            assert definition is not None
            definition.is_active = True


def test_qualified_name_identities_remain_case_sensitive(context) -> None:
    result = context.run(
        [
            DiscoveryBatch(
                assets=(
                    context.item("database", "one"),
                    context.item("table", "one", "Case"),
                    context.item("table", "one", "case"),
                ),
                is_complete=True,
            )
        ]
    )
    assert result.status == "succeeded" and result.assets_created == 3
    assets = context.assets()
    assert (
        assets[qualified_name(context.code, "one", "Case")].id
        != assets[qualified_name(context.code, "one", "case")].id
    )
