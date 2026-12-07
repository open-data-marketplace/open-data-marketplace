"""Verify PostgreSQL comparison, native storage, and worker fencing contracts."""

import subprocess
import sys
from uuid import uuid4

import pytest
from sqlalchemy import Column, DateTime, Integer, MetaData, Table, insert, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import DatabaseSettings
from app.core.database.base import Base
from app.core.database.expressions import escape_like_literal
from app.core.database.locks import AdvisoryLock, advisory_key
from app.core.database.session import SessionLocal, application_engine, engine
from app.core.database.types import CaseInsensitiveString, SensitiveString, String
from tests.conftest import isolated_catalogue

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires PostgreSQL in an explicitly isolated *_test database",
)


def test_original_engine_sessions_and_worker_children_share_owned_schema(
    mysql_catalogue,
):
    # Imports made before fixtures, independent pools, and spawned workers must never revert to public.
    isolated, config = mysql_catalogue
    expected = config.attributes["fixture_schema"]
    assert isolated is engine
    assert SessionLocal.kw["bind"] is engine
    with engine.connect() as connection, SessionLocal() as db:
        assert connection.scalar(text("SELECT current_schema()")) == expected
        assert db.scalar(text("SELECT current_schema()")) == expected
        assert connection.scalar(text("SELECT count(*) FROM users")) is not None
    worker = application_engine(engine.url, DatabaseSettings())
    try:
        with worker.connect() as connection:
            assert connection.scalar(text("SELECT current_schema()")) == expected
    finally:
        worker.dispose()
    child = subprocess.run(
        [
            sys.executable,
            "-c",
            "from app.core.database.session import engine; from sqlalchemy import text; "
            "connection=engine.connect(); print(connection.scalar(text('SELECT current_schema()'))); "
            "connection.close(); engine.dispose()",
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    assert child.stdout.strip() == expected


def test_schema_routing_retires_schema_local_prepared_result_types(catalogue_routing):
    # Native enum results must not reuse prepared plans from a different fixture catalogue.
    with (
        isolated_catalogue("_prepared_first_test", migrate=False) as first,
        isolated_catalogue("_prepared_second_test", migrate=False) as second,
    ):
        backend_ids = []
        for catalogue in (first, second):
            with catalogue_routing(catalogue), engine.begin() as connection:
                connection.execute(text("CREATE TYPE routing_state AS ENUM ('ready')"))
                connection.execute(
                    text("CREATE TABLE routing_result (status routing_state)")
                )
                connection.execute(
                    text("INSERT INTO routing_result (status) VALUES ('ready')")
                )
                backend_ids.append(connection.scalar(text("SELECT pg_backend_pid()")))
                driver = connection.connection.driver_connection
                assert driver is not None
                # Explicit preparation makes this regression independent of psycopg's threshold.
                for _ in range(2):
                    with driver.execute(
                        "SELECT status FROM routing_result", prepare=True
                    ) as cursor:
                        assert cursor.fetchone() == ("ready",)
        assert len(set(backend_ids)) == 2
        # Restoring the first catalogue must also get a fresh physical connection.
        with catalogue_routing(first), engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT status FROM routing_result")) == "ready"
            )
            assert connection.scalar(text("SELECT pg_backend_pid()")) not in backend_ids


@pytest.fixture
def comparison_table(mysql_catalogue):
    # Each rollback owns its comparison rows; production tables and reference definitions stay untouched.
    isolated, _ = mysql_catalogue
    table = Table(
        "comparison_" + uuid4().hex,
        MetaData(),
        Column("id", Integer, primary_key=True),
        Column("ai", String(255), unique=True),
        Column("accent", CaseInsensitiveString(255), unique=True),
        Column("exact", SensitiveString(255), unique=True),
        Column(
            "created_at",
            DateTime,
            nullable=False,
            server_default=text("CURRENT_TIMESTAMP"),
        ),
        Column(
            "updated_at",
            DateTime,
            nullable=False,
            server_default=text("CURRENT_TIMESTAMP"),
        ),
    )
    with isolated.connect() as connection, connection.begin():
        table.create(connection)
        yield connection, table
        # PostgreSQL rolls back this test's DDL and data together.
        connection.rollback()


def test_collations_preserve_case_accent_and_exact_equality(comparison_table):
    # Catalogue names fold accents; comments/tags retain accents; external identifiers remain exact.
    connection, table = comparison_table
    connection.execute(insert(table).values(ai="Café", accent="Café", exact="Café"))
    assert connection.scalar(select(table.c.id).where(table.c.ai == "CAFE")) is not None
    assert (
        connection.scalar(select(table.c.id).where(table.c.accent == "CAFÉ"))
        is not None
    )
    assert connection.scalar(select(table.c.id).where(table.c.accent == "Cafe")) is None
    assert connection.scalar(select(table.c.id).where(table.c.exact == "CAFÉ")) is None
    assert (
        connection.scalar(select(table.c.id).where(table.c.exact == "Café")) is not None
    )


@pytest.mark.parametrize(
    ("field", "duplicate"),
    [("ai", "CAFE"), ("accent", "CAFÉ"), ("exact", "Café")],
)
def test_collations_enforce_matching_uniqueness(comparison_table, field, duplicate):
    # Unique keys must agree with the equality rules used to find an existing catalogue record.
    connection, table = comparison_table
    connection.execute(insert(table).values(**{field: "Café"}))
    with pytest.raises(IntegrityError) as failure, connection.begin_nested():
        connection.execute(insert(table).values(**{field: duplicate}))
    assert getattr(failure.value.orig, "sqlstate", None) == "23505"


@pytest.mark.parametrize(
    ("field", "query", "expected"),
    [
        ("ai", "CAFE", True),
        ("ai", "fé", True),
        ("ai", "CAFÉ", True),
        ("accent", "CAFÉ", True),
        ("accent", "Cafe", False),
        ("exact", "Café", True),
        ("exact", "CAFÉ", False),
        ("ai", "%_", False),
    ],
)
def test_pattern_search_is_deterministic_and_preserves_escaped_wildcards(
    comparison_table, field, query, expected
):
    # PostgreSQL 16 cannot LIKE nondeterministic ICU text directly; application comparators retain semantics.
    connection, table = comparison_table
    connection.execute(insert(table).values(**{field: "Café catalogue"}))
    found = connection.scalar(
        select(table.c.id).where(table.c[field].contains(query, autoescape=True))
    )
    assert (found is not None) is expected
    connection.execute(insert(table).values(**{field: "literal %_ entry"}))
    assert (
        connection.scalar(
            select(table.c.id).where(table.c[field].contains("%_", autoescape=True))
        )
        is not None
    )


def test_catalogue_search_treats_backslash_and_wildcards_as_literal(comparison_table):
    # Literal catalogue searches must distinguish punctuation from SQL pattern operators.
    connection, table = comparison_table
    phrase = r"prefix\%_suffix"
    connection.execute(insert(table), [{"ai": r"prefix\XYsuffix"}, {"ai": phrase}])
    pattern = f"%{escape_like_literal(r'\%_')}%"
    assert connection.scalars(
        select(table.c.ai).where(table.c.ai.ilike(pattern, escape="\\"))
    ).all() == [phrase]


def test_native_postgresql_types_and_session_utc(mysql_catalogue):
    # Every deployment exposes native named enums, JSONB, and microsecond UTC-naive storage.
    isolated, _ = mysql_catalogue
    with isolated.connect() as connection:
        assert connection.scalar(text("SHOW TIME ZONE")) == "UTC"
        assert (
            connection.scalar(
                text(
                    "SELECT count(*) FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace "
                    "WHERE n.nspname=current_schema() AND t.typtype='e'"
                )
            )
            == 72  # Includes the Use Case Activity type.
        )
        assert connection.scalar(
            text(
                "SELECT count(*) FROM information_schema.columns WHERE table_schema=current_schema() "
                "AND column_name IN ('created_at','updated_at') "
                "AND data_type='timestamp without time zone' AND datetime_precision=6 AND is_nullable='NO'"
            )
        ) == 2 * len(Base.metadata.tables)
        assert (
            connection.scalar(
                text(
                    "SELECT udt_name FROM information_schema.columns WHERE table_schema=current_schema() "
                    "AND table_name='semantic_model_registry' AND column_name='configuration_json'"
                )
            )
            == "jsonb"
        )


def test_raw_writes_refresh_microseconds_but_noops_and_explicit_preservation_do_not(
    mysql_catalogue,
):
    # Database triggers protect non-ORM writers, including case-only changes under ICU equality.
    isolated, _ = mysql_catalogue
    with isolated.connect() as connection, connection.begin():
        identifier, created, original = connection.execute(
            text(
                "INSERT INTO users (username,password,email,firstname) "
                "VALUES (:name,'unused','','Café') RETURNING id,created_at,updated_at"
            ),
            {"name": "timestamp-" + uuid4().hex},
        ).one()
        assert created.tzinfo is original.tzinfo is None
        connection.execute(text("SELECT pg_sleep(0.02)"))
        changed = connection.scalar(
            text("UPDATE users SET firstname='CAFÉ' WHERE id=:id RETURNING updated_at"),
            {"id": identifier},
        )
        assert changed is not None and changed > original
        assert (
            connection.scalar(
                text(
                    "UPDATE users SET firstname=firstname WHERE id=:id RETURNING updated_at"
                ),
                {"id": identifier},
            )
            == changed
        )
        # Narrow bookkeeping updates opt in explicitly, without disabling any publication guards.
        connection.execute(
            text("SELECT set_config('marketplace.preserve_updated_at', 'on', true)")
        )
        assert (
            connection.scalar(
                text(
                    "UPDATE users SET firstname='Preserved' WHERE id=:id RETURNING updated_at"
                ),
                {"id": identifier},
            )
            == changed
        )
        connection.execute(
            text("SELECT set_config('marketplace.preserve_updated_at', '', true)")
        )
        explicit = connection.scalar(
            text(
                "UPDATE users SET firstname='Explicit',updated_at=TIMESTAMP '2000-01-01' "
                "WHERE id=:id RETURNING updated_at"
            ),
            {"id": identifier},
        )
        assert explicit is not None and explicit.year == 2000
        assert (
            connection.scalar(
                text("SELECT created_at FROM users WHERE id=:id"), {"id": identifier}
            )
            == created
        )
        connection.rollback()


def test_unicode_casefold_and_sensitive_ilike(comparison_table):
    # ICU expansions and explicit case-insensitive identifier search must retain their original contract.
    connection, table = comparison_table
    connection.execute(insert(table).values(ai="Straße", exact="École"))
    assert (
        connection.scalar(select(table.c.id).where(table.c.ai.like("STRASSE")))
        is not None
    )
    assert (
        connection.scalar(select(table.c.id).where(table.c.exact.ilike("é%")))
        is not None
    )
    connection.execute(insert(table).values(ai="a%b_x"))
    connection.execute(insert(table).values(ai="axb_x"))
    assert (
        len(
            connection.scalars(
                select(table.c.id).where(table.c.ai.startswith("a%b", autoescape=True))
            ).all()
        )
        == 1
    )


def test_advisory_locks_are_session_scoped_and_reentrant(mysql_catalogue):
    # Commit and rollback must not let another worker enter a still-owned execution fence.
    isolated, _ = mysql_catalogue
    name = "fixture-lock-" + uuid4().hex
    assert advisory_key(name) != advisory_key(name + "-other")
    assert -(2**63) <= advisory_key(name) < 2**63
    with isolated.connect() as first, isolated.connect() as second:
        lock = AdvisoryLock.acquire(first, name)
        assert lock is not None and lock.owned()
        first.commit()
        assert lock.owned()
        assert AdvisoryLock.acquire(second, name) is None
        nested = AdvisoryLock.acquire(first, name)
        assert nested is not None
        nested.release()
        assert lock.owned()
        first.rollback()
        assert lock.owned()
        lock.release()
        replacement = AdvisoryLock.acquire(second, name)
        assert replacement is not None
        replacement.release()


def test_invalidated_lock_owner_cannot_reconnect_and_claim_ownership(mysql_catalogue):
    # Losing a physical PostgreSQL session invalidates its execution fence permanently.
    isolated, _ = mysql_catalogue
    with isolated.connect() as connection:
        lock = AdvisoryLock.acquire(connection, "lost-" + uuid4().hex)
        assert lock is not None
        connection.invalidate()
        assert not lock.owned()
        with pytest.raises(RuntimeError, match="Execution lock was lost"):
            lock.release()
        assert connection.invalidated
