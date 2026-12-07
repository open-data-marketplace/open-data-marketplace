"""PostgreSQL deadlines, lock waits, and shutdown use fixture-owned test schemas.

The legacy filename is retained for existing test selectors; external MySQL adapter
contracts live separately and do not define application connection behavior.
"""

import asyncio
from threading import Event
from time import monotonic
from uuid import uuid4

import pytest
from psycopg import Error as PostgreSQLError
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

from app.agent import admission
from app.agent.model import AgentGenerationLease
from app.agent.settings import AgentSettings
from app.core.config import DatabaseSettings
from app.core.database.session import SessionLocal, application_engine, engine
from app.semantic_index.indexing.resources import offload
from app.users.model import User

pytestmark = pytest.mark.skipif(
    engine.url.host not in {"127.0.0.1", "localhost"}
    or not (engine.url.database or "").endswith("_test"),
    reason="requires a disposable loopback PostgreSQL _test database at Alembic head",
)


def test_session_limits_survive_physical_reconnect(mysql_catalogue):
    # Replaced physical connections must receive PostgreSQL limits and UTC session settings.
    isolated, config = mysql_catalogue
    with isolated.connect() as connection:
        default_idle_timeout = connection.scalar(
            text("SHOW idle_in_transaction_session_timeout")
        )
    configured = application_engine(isolated.url, DatabaseSettings())
    try:
        for _ in range(2):
            with configured.connect() as connection:
                assert connection.scalar(text("SHOW statement_timeout")) == "5s"
                assert connection.scalar(text("SHOW lock_timeout")) == "3s"
                assert (
                    connection.scalar(text("SHOW idle_in_transaction_session_timeout"))
                    == default_idle_timeout
                )
                assert connection.scalar(text("SHOW TIME ZONE")) == "UTC"
                assert (
                    connection.scalar(text("SELECT current_schema()"))
                    == config.attributes["fixture_schema"]
                )
                connection.invalidate()
        assert isinstance(configured.pool, QueuePool)
        assert configured.pool.checkedout() == 0
    finally:
        configured.dispose()


def test_closed_transport_discards_connection_and_releases_checkout(mysql_catalogue):
    # A severed libpq connection must never be returned to the pool for another request.
    isolated, _ = mysql_catalogue
    configured = application_engine(isolated.url, DatabaseSettings())
    try:
        with configured.connect() as connection:
            assert connection.scalar(text("SELECT 1")) == 1
            connection.commit()
            raw = connection.connection.dbapi_connection
            assert raw is not None
            raw.close()
            with pytest.raises(DBAPIError) as error:
                connection.execute(text("SELECT 1"))
            assert error.value.connection_invalidated
            assert connection.invalidated
        assert isinstance(configured.pool, QueuePool)
        assert configured.pool.checkedout() == 0
        with configured.connect() as recovered:
            assert recovered.scalar(text("SELECT 1")) == 1
            assert recovered.scalar(text("SHOW lock_timeout")) == "3s"
    finally:
        configured.dispose()


def test_row_lock_timeout_rolls_back_whole_business_transaction(mysql_catalogue):
    isolated, _ = mysql_catalogue
    # Lock contention must roll back all earlier business writes in the transaction.
    name = "p1004_" + uuid4().hex
    configured = application_engine(
        isolated.url,
        DatabaseSettings(
            read_timeout_seconds=3, select_timeout_ms=2000, lock_timeout_seconds=1
        ),
    )
    try:
        with isolated.begin() as setup:
            setup.execute(
                text(f"CREATE TABLE {name} (id INT PRIMARY KEY, value INT NOT NULL)")
            )
            setup.execute(text(f"INSERT INTO {name} VALUES (1, 0), (2, 0)"))
        with isolated.begin() as blocker:
            blocker.execute(text(f"UPDATE {name} SET value=1 WHERE id=1"))
            start = monotonic()
            with pytest.raises(DBAPIError) as error:
                with sessionmaker(configured)() as db, db.begin():
                    db.execute(text(f"UPDATE {name} SET value=2 WHERE id=2"))
                    db.execute(text(f"UPDATE {name} SET value=2 WHERE id=1"))
            assert isinstance(error.value.orig, PostgreSQLError)
            assert error.value.orig.sqlstate == "55P03"
            assert 0.5 <= monotonic() - start < 4
        with configured.connect() as connection:
            assert connection.scalar(text(f"SELECT value FROM {name} WHERE id=2")) == 0
        assert isinstance(configured.pool, QueuePool)
        assert configured.pool.checkedout() == 0
    finally:
        with isolated.begin() as cleanup:
            cleanup.execute(text(f"DROP TABLE IF EXISTS {name}"))
        configured.dispose()


def test_cancelled_request_drains_database_then_releases_generation_lease(
    committed_catalogue,
):
    # Request cancellation waits for the bounded statement and then releases the durable Agent lease.
    isolated = committed_catalogue
    with SessionLocal() as db:
        user = User(username="pg-timeout-" + uuid4().hex, email="", password="unused")
        db.add(user)
        db.commit()
        identifier = user.id
    configured = application_engine(
        isolated.url,
        DatabaseSettings(
            read_timeout_seconds=2, select_timeout_ms=500, lock_timeout_seconds=1
        ),
    )
    entered = Event()

    def query():
        # A real long-running query proves cancellation drains the thread rather than abandoning SQL.
        with configured.connect() as connection:
            entered.set()
            connection.scalar(text("SELECT pg_sleep(10)"))

    async def scenario():
        # Always finish admission teardown, including when a cancelled query raises its deadline error.
        dependency = admission.generation_admission()
        slot = await anext(dependency)
        try:
            await slot.acquire(identifier, AgentSettings())
            task = asyncio.create_task(offload(query))
            assert await asyncio.to_thread(entered.wait, 5)
            task.cancel()
            with pytest.raises(DBAPIError):
                await task
        finally:
            await dependency.aclose()

    try:
        start = monotonic()
        asyncio.run(scenario())
        assert monotonic() - start < 7
        assert isinstance(configured.pool, QueuePool)
        assert configured.pool.checkedout() == 0
        with SessionLocal() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(AgentGenerationLease)
                    .where(AgentGenerationLease.principal_id == identifier)
                )
                == 0
            )
    finally:
        configured.dispose()
        with SessionLocal() as db, db.begin():
            db.execute(
                delete(AgentGenerationLease).where(
                    AgentGenerationLease.principal_id == identifier
                )
            )
            db.execute(delete(User).where(User.id == identifier))


def test_select_execution_budget_leaves_connection_usable(mysql_catalogue):
    isolated, _ = mysql_catalogue
    # Server-side SELECT interruption should permit rollback/reuse instead of losing the transport.
    configured = application_engine(
        isolated.url,
        DatabaseSettings(
            read_timeout_seconds=2, select_timeout_ms=100, lock_timeout_seconds=1
        ),
    )
    try:
        with configured.connect() as connection:
            start = monotonic()
            with pytest.raises(DBAPIError) as error:
                connection.execute(text("SELECT pg_sleep(10)"))
            assert isinstance(error.value.orig, PostgreSQLError)
            assert error.value.orig.sqlstate == "57014"
            assert not error.value.connection_invalidated
            assert monotonic() - start < 3
            connection.rollback()
            assert connection.scalar(text("SELECT 1")) == 1
        assert isinstance(configured.pool, QueuePool)
        assert configured.pool.checkedout() == 0
    finally:
        configured.dispose()


def test_exhausted_pool_has_a_finite_checkout_wait(mysql_catalogue):
    isolated, _ = mysql_catalogue
    # Pool saturation cannot retain an offloaded waiter indefinitely before network timeouts apply.
    from sqlalchemy.exc import TimeoutError as PoolTimeout

    settings = DatabaseSettings(pool_timeout_seconds=1)
    configured = application_engine(isolated.url, settings)
    connections = []
    try:
        # Saturate the actual configured connection ceiling before measuring the next checkout.
        for _ in range(settings.pool_size + settings.max_overflow):
            connections.append(configured.connect())
        start = monotonic()
        with pytest.raises(PoolTimeout):
            configured.connect()
        assert 0.5 <= monotonic() - start < 3
    finally:
        for connection in connections:
            connection.close()
        assert isinstance(configured.pool, QueuePool)
        assert configured.pool.checkedout() == 0
        configured.dispose()


def test_worker_shutdown_drains_database_deadline(mysql_catalogue):
    # Worker shutdown drains bounded in-flight SQL rather than abandoning its executor thread.
    from unittest.mock import MagicMock

    from app.semantic_index.indexing.settings import WorkerSettings
    from app.semantic_index.indexing.worker import SemanticIndexWorker

    isolated, _ = mysql_catalogue
    configured = application_engine(
        isolated.url, DatabaseSettings(select_timeout_ms=300)
    )
    entered, drained = Event(), Event()

    def query():
        # The deadline, not worker teardown, terminates the in-flight database operation.
        try:
            with configured.connect() as connection:
                entered.set()
                connection.scalar(text("SELECT pg_sleep(10)"))
        finally:
            drained.set()

    async def scenario():
        # Exercise the existing shutdown grace and cancellation/draining implementation unchanged.
        async def process(_identifier):
            await offload(query)

        worker = SemanticIndexWorker(
            WorkerSettings(indexing_enabled=True, worker_shutdown_timeout_seconds=0.05),
            MagicMock(),
            MagicMock(process=process),
        )
        worker._claim = lambda: [1]
        task = asyncio.create_task(worker.tick())
        assert await asyncio.to_thread(entered.wait, 5)
        worker.stop()
        await task
        assert drained.is_set()

    try:
        start = monotonic()
        asyncio.run(scenario())
        assert monotonic() - start < 7
        assert isinstance(configured.pool, QueuePool)
        assert configured.pool.checkedout() == 0
    finally:
        configured.dispose()
