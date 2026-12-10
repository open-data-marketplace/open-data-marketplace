"""Prove live preflight is read-only and failed migration chains stay incompatible."""

import json
from pathlib import Path

import pytest
from alembic import command
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import event, text

from app.core.database import migrations
from scripts import release_preflight, validate_release
from tests.conftest import isolated_catalogue


def test_live_revision_check_uses_read_only_transaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with isolated_catalogue("_release_preflight_test") as (engine, _):
        configure = MigrationContext.configure

        def observed(connection, *, opts):
            assert connection.scalar(text("SHOW transaction_read_only")) == "on"
            assert (
                connection.scalar(text("SHOW transaction_isolation"))
                == "repeatable read"
            )
            return configure(connection, opts=opts)

        monkeypatch.setattr(migrations, "engine", engine)
        monkeypatch.setattr(migrations.MigrationContext, "configure", observed)
        assert migrations.require_current_revision()


def test_reused_intermediate_ledger_rejects_an_older_catalogue(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Recreate the ledger and affected tables from before the later catalogue capabilities.
    with isolated_catalogue("_legacy_release_test", migrate=False) as (engine, config):
        release_head = ScriptDirectory.from_config(config).get_current_head()
        with engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE alembic_version (version_num varchar(32) PRIMARY KEY)"
                )
            )
            connection.execute(
                text("INSERT INTO alembic_version VALUES (:release_head)"),
                {"release_head": release_head},
            )
            connection.execute(text("CREATE TABLE asset (id integer PRIMARY KEY)"))
            connection.execute(
                text("CREATE TABLE source_filter_group (id integer PRIMARY KEY)")
            )
            connection.execute(text("CREATE TABLE users (id integer PRIMARY KEY)"))
            connection.execute(text("INSERT INTO users VALUES (1)"))
        monkeypatch.setattr(migrations, "engine", engine)

        assert release_preflight.main() == 1
        output = capsys.readouterr()
        assert output.out == ""
        payload = json.loads(output.err)
        assert payload["ready"] is False
        assert "database revision matches" in payload["error"]
        assert "asset.marketplace_retired_at" in payload["error"]
        assert "source_filter_group.domain_id" in payload["error"]
        assert "users.start_domain_id" in payload["error"]
        assert (
            "application_feature_scope.glossary_business_terms_enabled"
            in payload["error"]
        )
        assert (
            "domain_feature_scope.glossary_business_terms_enabled" in payload["error"]
        )
        assert "separately reviewed transition" in payload["error"]
        assert "alembic upgrade head" not in payload["error"]
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT id FROM users")) == 1
            assert (
                connection.scalar(text("SELECT version_num FROM alembic_version"))
                == release_head
            )


def test_matching_ledger_rejects_a_column_with_an_incompatible_type(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A same-named column with an incompatible physical definition cannot satisfy preflight.
    with isolated_catalogue("_incompatible_release_test") as (engine, _):
        with engine.begin() as connection:
            connection.execute(text("ALTER TABLE users DROP COLUMN start_domain_id"))
            connection.execute(
                text("ALTER TABLE users ADD COLUMN start_domain_id text")
            )
        monkeypatch.setattr(migrations, "engine", engine)
        with pytest.raises(
            migrations.MigrationCompatibilityError, match=r"users\.start_domain_id"
        ):
            migrations.require_current_revision()


def test_matching_ledger_rejects_retired_catalogue_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # A previous unreleased catalogue can share the current ledger and still need a clean rebuild.
    with isolated_catalogue("_retired_catalogue_test") as (engine, _):
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE design_import_job (id integer)"))
            connection.execute(text("INSERT INTO design_import_job VALUES (1)"))
        monkeypatch.setattr(migrations, "engine", engine)
        with pytest.raises(
            migrations.MigrationCompatibilityError,
            match="obsolete table design_import_job",
        ):
            migrations.require_current_revision()
        with engine.connect() as connection:
            assert connection.scalar(text("SELECT id FROM design_import_job")) == 1


def test_failed_migration_cannot_make_preflight_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with isolated_catalogue("_failed_release_test", migrate=False) as (engine, config):

        def reject_index(_connection, _cursor, statement, _parameters, _context, _many):
            if statement.startswith("CREATE INDEX"):
                raise RuntimeError("injected migration failure")

        event.listen(engine, "before_cursor_execute", reject_index)
        try:
            with pytest.raises(RuntimeError, match="injected migration failure"):
                command.upgrade(config, "head")
        finally:
            event.remove(engine, "before_cursor_execute", reject_index)
        monkeypatch.setattr(migrations, "engine", engine)
        with pytest.raises(migrations.MigrationCompatibilityError, match="unversioned"):
            migrations.require_current_revision()
        with engine.connect() as connection:
            assert (
                connection.scalar(text("SELECT to_regclass('alembic_version')")) is None
            )


def test_real_isolated_startup_cleans_only_its_owned_schema(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Qualify the startup harness independently of blocked artifact downloads.
    monkeypatch.setenv("EMBEDDING_MODEL_DOWNLOAD_ON_STARTUP", "false")
    monkeypatch.setenv("EMBEDDING_MODEL_LOAD_ON_STARTUP", "false")
    monkeypatch.setenv("MARKETPLACE_AGENT_ENABLED", "false")
    schema = validate_release.run_isolated_startup(Path(__file__).resolve().parents[3])
    with migrations.engine.connect() as connection:
        assert (
            connection.scalar(
                text("SELECT count(*) FROM pg_namespace WHERE nspname=:schema"),
                {"schema": schema},
            )
            == 0
        )
