"""Verify PostgreSQL baselines only in fixture-owned schemas of an isolated *_test database."""

import json
from importlib import import_module

import pytest
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.assets.default_metamodel import (
    DEFAULT_ASSET_TYPES,
    DEFAULT_ATTRIBUTE_TYPES,
    DEFAULT_CONTAINS_PAIRS,
    DEFAULT_DATA_FLOW_PAIRS,
)
from app.classifications.definitions import CLASSIFICATIONS
from app.core.database import model_registry  # noqa: F401
from app.core.database.session import engine
from app.external_agents.model import AgentInvocation
from app.use_cases.strategic_definitions import DRIVERS

pytestmark = pytest.mark.skipif(
    engine.dialect.name != "postgresql"
    or not (engine.url.database or "").endswith("_test"),
    reason="requires an isolated PostgreSQL _test database",
)

REFERENCE_TABLES = {
    "asset_type",
    "asset_attribute_type",
    "asset_relationship_type",
    "asset_relationship_type_constraint",
    "classifications",
    "strategic_driver",
    "agent_generation_capacity",
    "branding_profile",
}


@pytest.fixture
def baseline_catalogue(
    migration_catalogue: tuple[Engine, Config],
) -> tuple[Engine, Config]:
    # No opt-in environment variable can authorize reversal of a developer's real catalogue.
    return migration_catalogue


def trigger_definitions(isolated: Engine) -> list[tuple]:
    # Include trigger order and bodies: equal counts alone cannot prove the guards survived.
    with isolated.connect() as connection:
        return [
            tuple(row)
            for row in connection.execute(
                text(
                    "SELECT c.relname, t.tgname, pg_get_triggerdef(t.oid), "
                    "pg_get_functiondef(t.tgfoid) FROM pg_trigger t "
                    "JOIN pg_class c ON c.oid=t.tgrelid "
                    "JOIN pg_namespace n ON n.oid=c.relnamespace "
                    "WHERE n.nspname=current_schema() AND NOT t.tgisinternal "
                    "ORDER BY c.relname,t.tgname"
                )
            )
        ]


def foreign_key_count(isolated: Engine) -> int:
    # Foreign keys belong to the relationship phase, after every referenced table exists.
    with isolated.connect() as connection:
        return int(
            connection.scalar(
                text(
                    "SELECT COUNT(*) FROM information_schema.referential_constraints "
                    "WHERE constraint_schema=current_schema()"
                )
            )
            or 0
        )


def assert_reference_only(isolated: Engine) -> None:
    # A fresh installation contains platform definitions, never demo users or catalogue evidence.
    names = set(inspect(isolated).get_table_names()) - {"alembic_version"}
    # Published Product reviews and scanner evidence still belong to the baseline.
    assert len(names) == 146
    assert REFERENCE_TABLES <= names
    quote = isolated.dialect.identifier_preparer.quote_identifier
    with isolated.connect() as connection:
        populated = {
            name
            for name in names
            if connection.scalar(text(f"SELECT COUNT(*) FROM {quote(name)}"))
        }
    assert populated == REFERENCE_TABLES | {"application_feature_scope"}


def test_fresh_baseline_matches_all_registered_models(baseline_catalogue) -> None:
    # Consolidate historical table-by-table DDL probes into the complete current schema contract.
    isolated, config = baseline_catalogue
    # The deployment workflow restores index collations before comparing every registered model.
    command.check(config)
    with isolated.connect() as connection:
        assert (
            connection.scalar(text("SELECT version_num FROM alembic_version"))
            == ScriptDirectory.from_config(config).get_current_head()
        )
    # Asset history and shared business meaning retain their own guards alongside scanner protections.
    assert len(trigger_definitions(isolated)) == 195
    assert_reference_only(isolated)


def test_required_reference_definitions_are_complete(baseline_catalogue) -> None:
    # All controlled vocabularies and technical metamodel pairs exist without a demo bootstrap.
    isolated, _config = baseline_catalogue
    with isolated.connect() as connection:
        assert set(
            connection.execute(text("SELECT code, name, description FROM asset_type"))
        ) == set(DEFAULT_ASSET_TYPES)
        assert set(
            connection.execute(
                text(
                    "SELECT t.code, a.code, a.name, a.data_type, a.description "
                    "FROM asset_attribute_type a JOIN asset_type t ON t.id=a.asset_type_id"
                )
            )
        ) == set(DEFAULT_ATTRIBUTE_TYPES)
        assert set(
            connection.execute(
                text(
                    "SELECT r.code,s.code,t.code FROM asset_relationship_type_constraint c "
                    "JOIN asset_relationship_type r ON r.id=c.relationship_type_id "
                    "JOIN asset_type s ON s.id=c.source_asset_type_id "
                    "JOIN asset_type t ON t.id=c.target_asset_type_id"
                )
            )
        ) == {
            *(
                ("contains", source, target)
                for source, target in DEFAULT_CONTAINS_PAIRS
            ),
            *(
                ("data_flow", source, target)
                for source, target in DEFAULT_DATA_FLOW_PAIRS
            ),
            ("field_parent", "field", "field"),
            ("foreign_key", "table", "table"),
        }
        assert set(
            connection.execute(
                text('SELECT code,name,"rank",description FROM classifications')
            )
        ) == {
            (item.code, item.name, item.rank, item.description)
            for item in CLASSIFICATIONS
        }
        assert set(
            connection.execute(text("SELECT code,name FROM strategic_driver"))
        ) == {(code.value, name) for code, name in DRIVERS}
        assert list(
            connection.scalars(text("SELECT id FROM agent_generation_capacity"))
        ) == [1]
        profile = connection.execute(
            text('SELECT id, "values", revision, updated_by FROM branding_profile')
        ).one()
        assert profile.id == 1 and profile.revision == 0 and profile.updated_by is None
        values = json.loads(profile[1]) if isinstance(profile[1], str) else profile[1]
        assert values == {}


def test_grouped_phases_and_empty_round_trip(baseline_catalogue) -> None:
    # Only this fixture-owned, reference-only schema may be reversed.
    from scripts.compare_database_schemas import capture_schema, compare_schemas

    isolated, config = baseline_catalogue
    assert_reference_only(isolated)
    with isolated.connect() as connection:
        before = capture_schema(connection)
    original_triggers = trigger_definitions(isolated)
    command.downgrade(config, "base")
    assert set(inspect(isolated).get_table_names()) <= {"alembic_version"}
    assert trigger_definitions(isolated) == []

    command.upgrade(config, "pg_0001_core_schema")
    assert inspect(isolated).get_table_names()
    assert foreign_key_count(isolated) == 0
    assert all(
        row[1] == "zzz_touch_updated_at" for row in trigger_definitions(isolated)
    )
    command.upgrade(config, "pg_0002_catalogue_schema")
    assert len(inspect(isolated).get_table_names()) == 147
    assert foreign_key_count(isolated) == 0
    assert len(trigger_definitions(isolated)) == 135
    assert all(
        row[1] == "zzz_touch_updated_at" for row in trigger_definitions(isolated)
    )
    command.upgrade(config, "pg_0003_relationship_constraints")
    relationships = import_module("migrations.versions.0003_relationship_constraints")
    expected_foreign_keys = len(relationships.FOREIGN_KEYS)
    assert foreign_key_count(isolated) == expected_foreign_keys
    assert len(trigger_definitions(isolated)) == 135
    assert all(
        row[1] == "zzz_touch_updated_at" for row in trigger_definitions(isolated)
    )
    command.upgrade(config, "pg_0004_database_protections")
    # All protections are installed before inserting required reference data.
    protections = import_module("migrations.versions.0004_database_protections")
    historical = trigger_definitions(isolated)
    assert {row[:2] for row in historical if row[1] != "zzz_touch_updated_at"} == {
        (table, trigger) for table, trigger, _ in protections.TRIGGERS
    }
    assert sum(row[1] == "zzz_touch_updated_at" for row in historical) == 135
    command.upgrade(config, "head")
    assert trigger_definitions(isolated) == original_triggers
    assert_reference_only(isolated)
    with isolated.connect() as connection:
        assert compare_schemas(before, capture_schema(connection)) == []


def test_required_reference_sequences_are_owned_and_safe(baseline_catalogue) -> None:
    # Explicit platform identities must never collide with the next ordinary insert.
    isolated, _config = baseline_catalogue
    with isolated.connect() as connection:
        for table in sorted(REFERENCE_TABLES):
            sequence = connection.scalar(
                text("SELECT pg_get_serial_sequence(:table,'id')"), {"table": table}
            )
            assert sequence is not None
            quoted = isolated.dialect.identifier_preparer.quote_identifier(
                sequence.rsplit(".", 1)[1]
            )
            last, called = connection.execute(
                text(f"SELECT last_value,is_called FROM {quoted}")
            ).one()
            maximum = connection.scalar(text(f'SELECT max(id) FROM "{table}"'))
            assert called and last == maximum
            assert last + 1 > maximum


def test_failed_relationship_phase_rolls_back_all_ddl_and_revision(
    baseline_catalogue,
) -> None:
    # A late conflicting index must not leave earlier relationships or access paths half-installed.
    from scripts.compare_database_schemas import capture_schema, compare_schemas

    isolated, config = baseline_catalogue
    command.downgrade(config, "pg_0002_catalogue_schema")
    with isolated.begin() as connection:
        connection.execute(
            text("CREATE INDEX ix_use_case_keyword_text ON use_case (id)")
        )
        before = capture_schema(connection)
    with pytest.raises(ProgrammingError) as failure:
        command.upgrade(config, "head")
    assert getattr(failure.value.orig, "sqlstate", None) == "42P07"
    with isolated.begin() as connection:
        assert (
            connection.scalar(text("SELECT version_num FROM alembic_version"))
            == "pg_0002_catalogue_schema"
        )
        assert compare_schemas(before, capture_schema(connection)) == []
        connection.execute(text("DROP INDEX ix_use_case_keyword_text"))
    assert foreign_key_count(isolated) == 0
    command.upgrade(config, "head")
    command.check(config)


@pytest.mark.parametrize(
    "statement",
    [
        "INSERT INTO users (username,password,email) VALUES ('baseline-user','unused','')",
        "INSERT INTO audit_record "
        "(timestamp,actor_kind,operation,object_type,object_id,description) "
        "VALUES (CURRENT_TIMESTAMP,'system','import','baseline','1','Retained audit history')",
        "INSERT INTO mcp_invocation "
        "(caller_kind,tool_name,correlation_id,outcome,status_code,duration_ms) "
        "VALUES ('agent','baseline-probe','baseline-attribution','success',200,1)",
    ],
    ids=["account", "audit-history", "invocation-attribution"],
)
def test_populated_downgrade_preserves_every_guard_and_retained_row(
    baseline_catalogue: tuple[Engine, Config], statement: str
) -> None:
    # Account data and independently retained receipts each prohibit a destructive baseline reversal.
    from scripts.compare_database_schemas import capture_schema, compare_schemas

    isolated, config = baseline_catalogue
    guards = trigger_definitions(isolated)
    with isolated.connect() as connection:
        transaction = connection.begin()
        original_connection = config.attributes["connection"]
        config.attributes["connection"] = connection
        try:
            # The guard sees its own uncommitted evidence; test accounts and receipts never persist.
            connection.execute(text(statement))
            before = capture_schema(connection)
            rows_before = {
                name: list(connection.execute(text(f"SELECT * FROM {name}")))
                for name in ("users", "audit_record", AgentInvocation.__tablename__)
            }
            with pytest.raises(
                RuntimeError, match="Cannot downgrade the baseline while"
            ):
                command.downgrade(config, "base")
            assert (
                connection.scalar(text("SELECT version_num FROM alembic_version"))
                == ScriptDirectory.from_config(config).get_current_head()
            )
            assert compare_schemas(before, capture_schema(connection)) == []
            for name, rows in rows_before.items():
                assert list(connection.execute(text(f"SELECT * FROM {name}"))) == rows
        finally:
            try:
                transaction.rollback()
            finally:
                # Restore fixture ownership even when a failed database operation also breaks rollback.
                config.attributes["connection"] = original_connection
    assert trigger_definitions(isolated) == guards


def test_reference_classification_pairs_are_database_enforced(
    baseline_catalogue,
) -> None:
    # Valid-looking codes cannot silently acquire a different confidentiality priority.
    isolated, _config = baseline_catalogue
    with isolated.connect() as connection:
        transaction = connection.begin()
        try:
            with pytest.raises(DBAPIError) as failure:
                connection.execute(
                    text("UPDATE classifications SET \"rank\"=99 WHERE code='PUBLIC'")
                )
            assert getattr(failure.value.orig, "sqlstate", None) == "23514"
            assert "ck_classifications_definition" in str(failure.value.orig)
        finally:
            transaction.rollback()


@pytest.mark.parametrize("autocommit", [False, True])
@pytest.mark.parametrize("reject", [False, True])
def test_migration_timezone_preserves_caller_without_transaction_warnings(
    monkeypatch: pytest.MonkeyPatch, autocommit: bool, reject: bool
) -> None:
    # Operators get UTC migration behavior without changing a caller's timezone or emitting transaction warnings.
    from psycopg.errors import Diagnostic

    from tests.conftest import isolated_catalogue

    with isolated_catalogue("_timezone_test", migrate=False) as (_isolated, config):
        connection = config.attributes["connection"]
        if not autocommit:
            connection.execution_options(isolation_level="READ COMMITTED")
        connection.execute(text("SET TIME ZONE 'Europe/Amsterdam'"))
        connection.commit()
        driver = connection.connection.driver_connection
        assert driver is not None
        warnings: list[str] = []

        def notice(diagnostic: Diagnostic) -> None:
            # Capture server notices so a successful SQL command cannot conceal a PostgreSQL warning.
            if diagnostic.severity_nonlocalized == "WARNING":
                warnings.append(diagnostic.message_primary or "PostgreSQL warning")

        original = MigrationContext.run_migrations

        def run_migrations(context: MigrationContext, **kwargs: object) -> None:
            # Check the effective timezone inside the actual migration execution boundary.
            assert connection.scalar(text("SHOW TIME ZONE")) == "UTC"
            if reject:
                raise RuntimeError("timezone rejection probe")
            original(context, **kwargs)

        monkeypatch.setattr(MigrationContext, "run_migrations", run_migrations)
        driver.add_notice_handler(notice)
        try:
            if reject:
                with pytest.raises(RuntimeError, match="timezone rejection probe"):
                    command.upgrade(config, "head")
                connection.rollback()
            else:
                command.upgrade(config, "head")
                connection.commit()
            assert connection.scalar(text("SHOW TIME ZONE")) == "Europe/Amsterdam"
            assert not warnings
        finally:
            driver.remove_notice_handler(notice)
