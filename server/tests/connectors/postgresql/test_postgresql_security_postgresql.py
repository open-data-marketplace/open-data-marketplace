"""Real PostgreSQL discovery and shared queue recovery use only fixture-owned catalogues."""

from contextlib import contextmanager
from time import monotonic, sleep
from uuid import uuid4

import psycopg
from psycopg import sql
from pydantic import SecretStr
from sqlalchemy import select

from app.assets.model import Asset
from app.connectors.errors import ConnectorTimeoutError
from app.connectors.metadata_limits import MAX_METADATA_FIELD_BYTES
from app.connectors.postgresql import queries
from app.connectors.postgresql.connection import SourceConnection
from app.core.config import JobSettings
from app.core.credentials import encrypt_password
from app.source_systems import jobs, sync_service
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from tests.connectors.postgresql.test_postgresql_security import unresponsive_postgresql
from tests.source_systems.test_scan_policy_mysql import pytestmark as pytestmark
from tests.source_systems.test_scan_policy_mysql import world as world


@contextmanager
def provider_catalogue(world):
    # Own a separate external-source schema in the same disposable PostgreSQL _test database; never use application tables.
    _db, factory, _actor, _source, _domains = world
    url = factory.kw["bind"].url
    assert url.host in {"127.0.0.1", "localhost"} and (url.database or "").endswith(
        "_test"
    )
    name = "provider_" + uuid4().hex
    settings = dict(
        host=url.host,
        port=url.port,
        user=url.username,
        password=url.password,
        dbname=url.database,
    )
    with psycopg.connect(**settings, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
        connection.execute(
            sql.SQL("CREATE TABLE {}.fixture (id int PRIMARY KEY, note text)").format(
                sql.Identifier(name)
            )
        )
        try:
            yield settings, name, connection
        finally:
            connection.execute(
                sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name))
            )


def register(world, source, settings, schema, *, port=None, timeout=5000):
    # Only encrypted synthetic fixture credentials are persisted, through the same Source connection model as ordinary scans.
    db = world[0]
    source.source_type = "postgresql"
    connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == source.id
        )
    )
    if connection is None:
        connection = SourceSystemConnection(
            source_system_id=source.id,
            connector_type="postgresql",
            host="127.0.0.1",
            username="fixture",
            port=1,
        )
        db.add(connection)
    connection.connector_type = "postgresql"
    connection.host = settings["host"]
    connection.port = port or settings["port"]
    connection.username = settings["user"]
    connection.database_name = settings["dbname"]
    connection.encrypted_password = encrypt_password(
        SecretStr(settings["password"] or "")
    )
    connection.ssl_mode = "disable"
    connection.is_enabled = True
    connection.connection_options_json = {
        "schemas": [schema],
        "statement_timeout": timeout,
        "include_view_definitions": True,
    }
    db.commit()


def test_stalled_source_releases_shared_worker_for_a_healthy_source(world, monkeypatch):
    # Both jobs use the real registry, queue selector, heartbeat owner and persistence path.
    db, factory, actor, stalled, domains = world
    monkeypatch.setattr(jobs, "SessionLocal", factory)
    monkeypatch.setattr(sync_service, "SessionLocal", factory)
    with (
        provider_catalogue(world) as (settings, schema, _provider),
        unresponsive_postgresql() as (port, queried, disconnected),
    ):
        register(world, stalled, settings, schema, port=port, timeout=150)
        healthy = SourceSystem(
            code="healthy_" + uuid4().hex[:12],
            name="Healthy fixture",
            source_type="postgresql",
            data_domain_id=domains[0].id,
        )
        db.add(healthy)
        db.commit()
        register(world, healthy, settings, schema)
        first = jobs.enqueue_source_sync(stalled, db, requested_by_id=actor.id)
        db.commit()
        second = jobs.enqueue_source_sync(healthy, db, requested_by_id=actor.id)
        db.commit()
        assert jobs.process_next_sync(settings=JobSettings())
        db.expire_all()
        refused = db.get_one(SourceSystemSyncRun, first.id)
        assert refused.status == "failed" and refused.error_code == "request_timeout"
        assert queried.is_set() and disconnected.wait(1)
        assert jobs.process_next_sync(settings=JobSettings())
        db.expire_all()
        finished = db.get_one(SourceSystemSyncRun, second.id)
        assert finished.status == "succeeded", (
            finished.error_code,
            finished.error_message,
        )
        assert (
            db.scalar(
                select(Asset.id).where(
                    Asset.source_system_id == healthy.id, Asset.name == "fixture"
                )
            )
            is not None
        )


def test_stopping_during_a_blocked_read_records_a_cancelled_run(world):
    # Driver-level interruption must retain the existing cancelled workflow state, rather than becoming a generic failure.
    db, factory, actor, source, _domains = world
    with (
        provider_catalogue(world) as (settings, schema, _provider),
        unresponsive_postgresql() as (port, queried, disconnected),
    ):
        register(world, source, settings, schema, port=port)
        run = jobs.enqueue_source_sync(source, db, requested_by_id=actor.id)
        db.commit()
        result = sync_service.run_source_system_sync(
            run.id, session_factory=factory, should_stop=queried.is_set
        )
        assert result.status == "cancelled" and result.error_code == "worker_shutdown"
        assert disconnected.wait(1)


def test_oversized_comments_are_withheld_before_driver_decode_and_preserve_missing_assets(
    world,
):
    # A refused enumeration must preserve old Columns even when the source has removed one since its last successful scan.
    db, factory, actor, source, _domains = world
    with provider_catalogue(world) as (settings, schema, provider):
        register(world, source, settings, schema)
        initial = jobs.enqueue_source_sync(source, db, requested_by_id=actor.id)
        db.commit()
        assert (
            sync_service.run_source_system_sync(
                initial.id, session_factory=factory
            ).status
            == "succeeded"
        )
        before = set(
            db.scalars(select(Asset.id).where(Asset.source_system_id == source.id))
        )
        provider.execute(
            sql.SQL("COMMENT ON TABLE {}.fixture IS {}").format(
                sql.Identifier(schema), sql.Literal("界" * 22000)
            )
        )
        provider.execute(
            sql.SQL("ALTER TABLE {}.fixture DROP COLUMN note").format(
                sql.Identifier(schema)
            )
        )
        schema_row = provider.execute(
            "SELECT oid FROM pg_namespace WHERE nspname=%s", (schema,)
        ).fetchone()
        assert schema_row is not None
        bounded = provider.execute(queries.RELATIONS, (schema_row[0],)).fetchone()
        assert bounded is not None and bounded[5] is True and bounded[4] is None
        retry = jobs.enqueue_source_sync(source, db, requested_by_id=actor.id)
        db.commit()
        refused = sync_service.run_source_system_sync(retry.id, session_factory=factory)
        assert refused.status == "failed" and refused.error_code == "enumeration_failed"
        db.expire_all()
        retained = list(
            db.scalars(select(Asset).where(Asset.source_system_id == source.id))
        )
        assert {item.id for item in retained} == before
        assert all(item.status == "active" for item in retained)


def test_oversized_column_defaults_and_view_definitions_do_not_cross_the_wire(world):
    # PostgreSQL itself enforces free-text projections before the worker receives or copies those fields.
    with provider_catalogue(world) as (_settings, schema, provider):
        text = "x" * (MAX_METADATA_FIELD_BYTES + 1)
        provider.execute(
            sql.SQL("ALTER TABLE {}.fixture ALTER COLUMN note SET DEFAULT {}").format(
                sql.Identifier(schema), sql.Literal(text)
            )
        )
        provider.execute(
            sql.SQL("CREATE VIEW {}.large_view AS SELECT {}::text AS note").format(
                sql.Identifier(schema), sql.Literal(text)
            )
        )
        relation_row = provider.execute(
            "SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relname='fixture'",
            (schema,),
        ).fetchone()
        assert relation_row is not None
        column = provider.execute(queries.COLUMNS, (relation_row[0],)).fetchall()[1]
        assert column[6] is None and column[-1] is True
        view_row = provider.execute(
            "SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname=%s AND c.relname='large_view'",
            (schema,),
        ).fetchone()
        assert view_row is not None
        assert provider.execute(queries.DEFINITION, (view_row[0],)).fetchone() == (
            None,
            True,
        )


def test_whole_scan_deadline_is_not_reset_by_successful_queries(world):
    # A stream of fast successful queries must not extend one Source's fixed share of the worker.
    with provider_catalogue(world) as (settings, _schema, _provider):
        with SourceConnection.connect(
            **settings, sslmode="disable", autocommit=True
        ) as connection:
            connection.operation_seconds = 1
            connection.deadline = monotonic() + 0.15
            completed = 0
            try:
                while True:
                    connection.execute("SELECT 1")
                    completed += 1
                    sleep(0.03)
            except ConnectorTimeoutError:
                assert completed > 1 and connection.closed
