"""Keep HTTP transports and PostgreSQL test catalogues isolated.

Legacy ``*_mysql.py`` selectors are retained for compatibility; application
integration tests now run on PostgreSQL. MySQL/MariaDB connector inputs still
describe external providers, with live MySQL fixtures requiring MYSQL_TEST_URL.
"""

import asyncio
import os
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import ORMExecuteState, Session
from starlette.routing import Mount

from app import main
from app.audit import security
from app.audit.context import AuditContext
from app.core.database.session import SessionLocal, engine
from app.core.rate_limiting import request_throttle
from app.mcp.tools import mcp

# Automatic background delivery must never escape fixture-owned PostgreSQL schemas.
os.environ["UNITY_STAGING_TELEMETRY_PERSIST"] = "false"

_application_fixture_schema: str | None = None


@contextmanager
def application_catalogue_routing(catalogue: tuple[Engine, Config]) -> Iterator[None]:
    # API sessions, independent audit writers, and worker children must see the same owned catalogue.
    global _application_fixture_schema
    isolated, config = catalogue
    previous_schema = _application_fixture_schema
    previous_options = os.environ.get("PGOPTIONS")
    previous_bind = SessionLocal.kw["bind"]
    previous_url = engine.url
    # Prepared result types retain schema-local enum OIDs; never reuse sockets across catalogues.
    engine.dispose()
    _application_fixture_schema = config.attributes["fixture_schema"]
    os.environ["PGOPTIONS"] = str(isolated.url.query["options"])
    engine.url = isolated.url
    SessionLocal.configure(bind=engine)
    try:
        yield
    finally:
        # Retire the departing catalogue's prepared statements before restoring its parent.
        engine.dispose()
        SessionLocal.configure(bind=previous_bind)
        engine.url = previous_url
        _application_fixture_schema = previous_schema
        if previous_options is None:
            os.environ.pop("PGOPTIONS", None)
        else:
            os.environ["PGOPTIONS"] = previous_options


@pytest.fixture
def catalogue_routing() -> Callable[
    [tuple[Engine, Config]], AbstractContextManager[None]
]:
    # Tests changing catalogue ownership must use the same routing state as the checkout listener.
    return application_catalogue_routing


@pytest.fixture(scope="session", autouse=True)
def application_catalogue() -> Iterator[None]:
    # Even legacy tests importing the original engine must never fall back to *_test.public.
    if engine.dialect.name != "postgresql" or not (engine.url.database or "").endswith(
        "_test"
    ):
        yield
        return

    def select_catalogue(connection, _record, _proxy) -> None:
        # A checkout follows the currently active fixture, not whichever schema last used this socket.
        if _application_fixture_schema is None:
            return
        quoted = engine.dialect.identifier_preparer.quote_identifier(
            _application_fixture_schema
        )
        previous = connection.autocommit
        connection.autocommit = True
        try:
            with connection.cursor() as cursor:
                cursor.execute(f"SET search_path TO {quoted}")
                cursor.execute("SET TIME ZONE 'UTC'")
        finally:
            connection.autocommit = previous

    with isolated_catalogue("_application_test") as catalogue:
        event.listen(engine, "checkout", select_catalogue)
        try:
            with application_catalogue_routing(catalogue):
                yield
        finally:
            event.remove(engine, "checkout", select_catalogue)
            engine.dispose()


@pytest.fixture(scope="module")
def external_mysql_engine() -> Iterator[Engine]:
    # External-provider integration is separate from the PostgreSQL application catalogue.
    configured = os.environ.get("MYSQL_TEST_URL")
    if not configured:
        pytest.skip(
            "External MySQL adapter requires MYSQL_TEST_URL for a MySQL *_test database"
        )
    url = make_url(configured)
    if url.get_backend_name() != "mysql" or not (url.database or "").endswith("_test"):
        pytest.fail(
            "MYSQL_TEST_URL must identify an isolated MySQL *_test provider database"
        )
    provider = create_engine(url)
    try:
        yield provider
    finally:
        provider.dispose()


@pytest.fixture
def connector_registry_drivers() -> None:
    # Default-registry consumers need every adapter's driver, not just the source under test.
    for driver in ("duckdb", "oracledb", "psycopg", "pyodbc", "pymongo"):
        module = pytest.importorskip(
            driver,
            reason=f"Default connector registry tests require the {driver} driver",
            exc_type=ImportError,
        )
        if (
            driver == "pyodbc"
            and "ODBC Driver 18 for SQL Server" not in module.drivers()
        ):
            pytest.skip(
                "Full connector registry tests require SQL Server ODBC Driver 18"
            )


def _seed(db: Session) -> None:
    """Give test fixtures that write directly through the ORM a trusted seed identity.

    Tests that exercise fail-closed behaviour set ``audit_strict`` on the session, and
    production code never registers this listener.
    """
    if (
        db.info.get("audit_strict")
        or db.info.get("audit_context") is not None
        or db.info.get("audit_actor") is not None
    ):
        return
    db.info["audit_context"] = AuditContext.for_system("seed-loader", source="system")


@event.listens_for(Session, "before_flush", insert=True)
def seed_flush_context(db: Session, _ctx: object, _instances: object) -> None:
    _seed(db)


@event.listens_for(Session, "do_orm_execute", insert=True)
def seed_execute_context(state: ORMExecuteState) -> None:
    if state.is_insert or state.is_update or state.is_delete:
        _seed(state.session)


@pytest.fixture(autouse=True)
def seeded_context_yields_to_real_actor(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fixture-seeded identity is replaced by the first real actor a test binds."""
    from app.audit import service

    original = service.bind_audit_context

    def bind(db: Session, context: AuditContext) -> None:
        current = db.info.get("audit_context")
        if current is not None and current.actor_id == "seed-loader":
            db.info.pop("audit_context", None)
        original(db, context)

    monkeypatch.setattr(service, "bind_audit_context", bind)


@pytest.fixture(autouse=True)
def isolate_request_budgets():
    # Keep one test's request and refusal budgets from suppressing another test's receipts.
    request_throttle.cache_clear()
    security.reset_throttle()
    yield
    security.reset_throttle()
    request_throttle.cache_clear()


@pytest.fixture(autouse=True)
def isolate_database_startup_in_unit_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    # Database-free API tests exercise mocked dependencies; PostgreSQL suites retain the real startup gate.
    if not (engine.url.database or "").endswith("_test"):
        monkeypatch.setattr(main, "require_current_revision", lambda: None)
        # Database-free HTTP tests must not append denial receipts to a developer's configured database.
        # Isolated PostgreSQL suites retain the real independent writer and its durability checks.
        monkeypatch.setattr(
            security, "write_audit_event", lambda *_args, **_kwargs: None
        )


@pytest.fixture(autouse=True)
def isolate_semantic_providers(monkeypatch: pytest.MonkeyPatch) -> None:
    # Tests opt into embedding and vector services with their own fixtures.
    monkeypatch.setenv("EMBEDDING_SERVICE_BACKEND", "qwen3_local")
    monkeypatch.setenv("EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP", "false")
    monkeypatch.setenv("EMBEDDING_MODEL_LOAD_ON_STARTUP", "false")
    # An empty URL also prevents subprocesses from inheriting the development .env endpoint.
    monkeypatch.setenv("QDRANT_URL", "")


@pytest.fixture(autouse=True)
def isolate_metadata_worker_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    # HTTP/unit tests must never consume a developer's queued scans; worker tests opt in explicitly.
    monkeypatch.setenv("SYNC_WORKER_AUTOSTART", "false")


@pytest.fixture(autouse=True)
def isolate_semantic_background_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    # HTTP tests must not consume development semantic jobs or call configured embedding providers.
    monkeypatch.setenv("SEMANTIC_BACKGROUND_ENABLED", "false")


@pytest.fixture(autouse=True)
def isolate_ai_mapping_worker_startup(monkeypatch: pytest.MonkeyPatch) -> None:
    # HTTP/unit tests must not consume a developer's saved analyses; lifecycle tests opt in.
    monkeypatch.setenv("AI_MAPPING_WORKER_AUTOSTART", "false")
    monkeypatch.setenv("PRODUCT_REVIEW_WORKER_AUTOSTART", "false")


@pytest.fixture
def supervised_mapping_worker(monkeypatch: pytest.MonkeyPatch):
    """Exercise a real mapper child on fixture-owned PostgreSQL without external AI calls."""
    from app.glossaries.ai_mapping.model import MappingAnalysis
    from app.glossaries.ai_mapping.worker_supervisor import ai_mapping_worker_lifespan
    from app.glossaries.collection_mapping.model import CollectionMappingAnalysis
    from app.logical_data_models.ai_mapping.model import PhysicalMappingAnalysis

    def consume(
        isolated: Engine,
        model: type[MappingAnalysis]
        | type[CollectionMappingAnalysis]
        | type[PhysicalMappingAnalysis],
        analysis_id: int,
    ) -> None:
        database = isolated.url.database or ""
        assert isolated.dialect.name == "postgresql" and database.endswith("_test")
        monkeypatch.setenv("DB_NAME", database)
        monkeypatch.setenv("PGOPTIONS", str(isolated.url.query["options"]))
        monkeypatch.setenv("AI_MAPPING_WORKER_AUTOSTART", "true")
        monkeypatch.setenv("SYNC_WORKER_POLL_SECONDS", "0.05")
        monkeypatch.setenv("MARKETPLACE_AGENT_ENABLED", "false")

        async def scenario() -> None:
            async with ai_mapping_worker_lifespan() as owner:
                assert owner is not None and owner.process is not None
                pid = owner.process.pid
                assert pid != os.getpid()
                deadline = time.monotonic() + 30
                while time.monotonic() < deadline:
                    with Session(isolated) as db:
                        row = db.get_one(model, analysis_id)
                        if row.status not in {"queued", "running"}:
                            # A disabled provider proves queue consumption without transmitting metadata.
                            assert row.status == "failed"
                            assert row.failure_code == "provider_unavailable"
                            assert row.total_batches > 0
                            break
                    await asyncio.sleep(0.05)
                else:
                    pytest.fail("API-supervised mapper did not consume the analysis")
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)

        asyncio.run(scenario())

    return consume


@pytest.fixture(autouse=True)
def fresh_mcp_transport(monkeypatch: pytest.MonkeyPatch) -> None:
    # Each TestClient startup needs a new MCP session manager, just like a new API process.
    transport = mcp.http_app(path="/")
    monkeypatch.setattr(main, "mcp_app", transport)
    for route in main.app.routes:
        if isinstance(route, Mount) and route.path == main.mcp_settings.path:
            monkeypatch.setattr(route, "app", transport)


@contextmanager
def isolated_catalogue(
    suffix: str, *, migrate: bool = True
) -> Iterator[tuple[Engine, Config]]:
    # Destructive metadata fixtures own their schema, never another suite's immutable evidence.
    database = engine.url.database or ""
    if engine.dialect.name != "postgresql" or not database.endswith("_test"):
        pytest.fail(
            "Migration catalogue requires an isolated PostgreSQL _test database"
        )
    name = "marketplace_fixture_" + uuid4().hex
    quoted = engine.dialect.identifier_preparer.quote_identifier(name)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        # Never adopt an existing schema, public, or a developer's demo catalogue.
        connection.execute(text(f"CREATE SCHEMA {quoted}"))
    isolated = create_engine(
        engine.url.update_query_dict(
            {"options": f"-csearch_path={name} -ctimezone=UTC"}
        ),
        execution_options={"schema_translate_map": {None: name}},
    )
    try:
        # Rejected rollback probes must not retain a stale snapshot of independently committed test rows.
        with isolated.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
            config.attributes["connection"] = connection
            config.attributes["fixture_schema"] = name
            if migrate:
                command.upgrade(config, "head")
            # Complete the bootstrap before opening independent test sessions.
            connection.commit()
            yield isolated, config
    finally:
        isolated.dispose()
        with engine.begin() as connection:
            assert name.startswith("marketplace_fixture_") and len(name) == 52
            # Removing a multi-million-row owned fixture is operator DDL, not scanner work; local limits cannot leak to application sessions.
            connection.execute(text("SET LOCAL statement_timeout='30s'"))
            connection.execute(text("SET LOCAL lock_timeout='2s'"))
            connection.execute(text(f"DROP SCHEMA {quoted} CASCADE"))


@pytest.fixture
def migration_catalogue() -> Iterator[tuple[Engine, Config]]:
    # Historical reversal is isolated even when the surrounding suite has published releases.
    with isolated_catalogue("_migration_" + uuid4().hex[:8] + "_test") as catalogue:
        yield catalogue


@pytest.fixture(scope="module")
def mysql_catalogue(application_catalogue) -> Iterator[tuple[Engine, Config]]:
    # A module can curate metamodels or seed data without inheriting another module's rows.
    with isolated_catalogue("_isolated_test") as catalogue:
        with application_catalogue_routing(catalogue):
            yield engine, catalogue[1]


@pytest.fixture(scope="module")
def committed_catalogue(mysql_catalogue: tuple[Engine, Config]) -> Iterator[Engine]:
    isolated, _config = mysql_catalogue
    # Keep one engine identity so existing SQL observers and independent writers share the fixture.
    yield isolated
