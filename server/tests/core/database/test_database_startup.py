"""A release may serve requests only after its database migrations are applied."""

import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from textwrap import dedent
from unittest.mock import MagicMock

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app import main
from app.core.database import migrations
from scripts import release_preflight


def test_fresh_script_can_dispatch_its_first_flush() -> None:
    # CLI seeds must initialize scan telemetry before lazy Asset validation runs.
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            dedent(
                """
                from unittest.mock import patch
                from app.core.database import model_registry
                from app.core.database.base import Base
                from app.core.database.session import SessionLocal

                # SQL enrichment receipts must be registered before any connector import or migration.
                assert {
                    "unity_sql_extraction_phase",
                    "unity_sql_extraction_checkpoint",
                    "unity_databricks_audit_event",
                } <= set(Base.metadata.tables)
                assert {
                    "SqlExtractionPhase", "SqlExtractionCheckpoint", "DatabricksAuditEvent"
                } <= set(model_registry.__all__)
                with SessionLocal() as db, patch.object(db, "connection"):
                    db.dispatch.before_flush(db, None, None)
                """
            ),
        ],
        cwd=Path(__file__).resolve().parents[3],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def required_heads() -> tuple[str, ...]:
    # Follow the actual migration graph so a future release needs no hard-coded test revision.
    configuration = Path(__file__).resolve().parents[3] / "alembic.ini"
    return tuple(ScriptDirectory.from_config(Config(str(configuration))).get_heads())


def test_migration_revisions_fit_version_column() -> None:
    # Every grouped baseline identity fits Alembic's standard bookkeeping.
    configuration = Path(__file__).resolve().parents[3] / "alembic.ini"
    scripts = ScriptDirectory.from_config(Config(str(configuration)))
    assert len(scripts.get_heads()) == 1
    for migration in scripts.walk_revisions():
        assert len(migration.revision) <= 32, migration.revision


@pytest.fixture
def revision_context(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    # Model a compatible catalogue without opening an application database.
    database = MagicMock()
    connection = database.connect.return_value.__enter__.return_value
    connection.scalar.return_value = "catalogue"
    connection.scalars.return_value.all.return_value = []
    context = MagicMock()
    monkeypatch.setattr(migrations, "engine", database)
    monkeypatch.setattr(
        migrations.MigrationContext, "configure", lambda *_, **__: context
    )
    context.get_current_heads.return_value = required_heads()
    return context


def test_current_database_is_accepted_from_any_working_directory(
    revision_context: MagicMock, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Process supervisors need not launch the application from server/.
    monkeypatch.chdir(tmp_path)
    assert migrations.require_current_revision() == required_heads()
    revision_context.get_current_heads.assert_called_once_with()


@pytest.mark.parametrize(
    "current",
    [(), ("older-release",), ("newer-release",), (*required_heads(), "extra-branch")],
)
def test_mismatched_revisions_abort_with_migration_instructions(
    revision_context: MagicMock, current: tuple[str, ...]
) -> None:
    # Missing, old, future and partially merged databases must all fail closed.
    revision_context.get_current_heads.return_value = current
    with pytest.raises(RuntimeError) as error:
        migrations.require_current_revision()
    message = str(error.value)
    assert "Server startup aborted" in message
    assert "database migration required before startup" in message
    assert (
        "From the repository root, run:\n"
        "  cd server\n"
        "  uv run --no-sync alembic upgrade head\n"
        "  uv run --no-sync alembic current\n"
    ) in message
    assert "same database settings as the server" in message
    assert "After the migration succeeds, restart the server" in message
    assert "uv run --no-sync uvicorn app.main:app --reload" in message
    assert "newer release, deploy the matching application version first" in message
    assert "from server/" in message
    assert all(head in message for head in required_heads())
    assert all(head in message for head in current)
    if not current:
        assert "unversioned (no applied migrations)" in message


def test_database_failure_is_sanitized(revision_context: MagicMock) -> None:
    # A failed database check must explain recovery without exposing driver or credential details.
    revision_context.get_current_heads.side_effect = OperationalError(
        "private query", {}, RuntimeError("private connection password")
    )
    with pytest.raises(RuntimeError, match="could not verify") as error:
        migrations.require_current_revision()
    assert "connectivity and permissions" in str(error.value)
    assert "cd server\n  uv run --no-sync alembic upgrade head" in str(error.value)
    assert "uv run --no-sync alembic current" in str(error.value)
    assert "uv run --no-sync uvicorn app.main:app --reload" in str(error.value)
    assert "private" not in str(error.value)
    assert error.value.__suppress_context__


def test_missing_migration_files_abort_clearly(
    revision_context: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A packaged application must ship its revision graph rather than accepting an unknown schema.
    from alembic.util import CommandError

    monkeypatch.setattr(
        migrations.ScriptDirectory,
        "from_config",
        MagicMock(side_effect=CommandError("missing migrations")),
    )
    with pytest.raises(RuntimeError, match="Include server/alembic.ini"):
        migrations.require_current_revision()
    revision_context.get_current_heads.assert_not_called()


def test_no_application_head_aborts(
    revision_context: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # An empty shipped migration graph must not match an equally empty database accidentally.
    scripts = MagicMock()
    scripts.get_heads.return_value = []
    monkeypatch.setattr(migrations.ScriptDirectory, "from_config", lambda _: scripts)
    with pytest.raises(RuntimeError, match="no Alembic migration head"):
        migrations.require_current_revision()
    revision_context.get_current_heads.assert_not_called()


def test_application_aborts_before_starting_providers(
    revision_context: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Exercise the assembled FastAPI lifespan, bypassing only database-free test isolation.
    revision_context.get_current_heads.return_value = ()
    monkeypatch.setattr(
        main, "require_current_revision", migrations.require_current_revision
    )
    agent = MagicMock()
    models = MagicMock()
    monkeypatch.setattr(main, "agent_lifespan", agent)
    monkeypatch.setattr(main, "model_lifespan", models)
    with (
        pytest.raises(RuntimeError, match="database migration required before startup"),
        TestClient(main.app),
    ):
        pytest.fail("The server accepted an unmigrated database")
    agent.assert_not_called()
    models.assert_not_called()


def test_application_starts_the_unity_view_worker_after_migration_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Catalog assignments govern eligibility; the worker participates in the normal API lifespan.
    events: list[str] = []

    @asynccontextmanager
    async def view_worker():
        events.append("started")
        yield
        events.append("stopped")

    monkeypatch.setattr(
        main, "require_current_revision", lambda: events.append("migrated")
    )
    monkeypatch.setattr(main, "unity_view_lifespan", view_worker)
    with TestClient(main.app) as client:
        assert client.get("/health").status_code == 200
        assert events == ["migrated", "started"]
    assert events == ["migrated", "started", "stopped"]


@pytest.mark.parametrize(
    "revision",
    [
        "0001_core_schema",
        "0002_catalogue_schema",
        "0003_relationship_constraints",
        "0004_database_protections",
        "0142_product_compatibility",
    ],
)
def test_partial_baseline_and_unsquashed_release_remain_blocked(
    revision_context: MagicMock,
    revision: str,
) -> None:
    # Partial baselines and old ledgers cannot serve requests before deliberate deployment.
    revision_context.get_current_heads.return_value = (revision,)
    with pytest.raises(RuntimeError) as error:
        migrations.require_current_revision()
    assert f"Current database revision(s): {revision}" in str(error.value)
    assert f"Required application revision(s): {', '.join(required_heads())}" in str(
        error.value
    )


def test_revision_inspection_explicitly_uses_read_only_transaction(
    revision_context: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Compatibility probes run in the same read-only snapshot as the ledger query.
    database = MagicMock()
    connection = database.connect.return_value.__enter__.return_value
    connection.scalar.return_value = "catalogue"
    connection.scalars.return_value.all.return_value = []
    monkeypatch.setattr(migrations, "engine", database)
    migrations.require_current_revision()
    assert str(connection.execute.call_args.args[0]) == (
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
    )
    assert connection.scalars.call_args.args[1] == {"schema": "catalogue"}


@pytest.mark.parametrize("current", [required_heads(), (), ("older",), ("newer",)])
def test_preflight_reports_fresh_readiness_and_nonzero_failures(
    revision_context: MagicMock,
    current: tuple[str, ...],
    capsys: pytest.CaptureFixture[str],
) -> None:
    import json

    revision_context.get_current_heads.return_value = current
    code = release_preflight.main()
    output = capsys.readouterr()
    if current == required_heads():
        assert code == 0
        assert json.loads(output.out)["ready"] is True
        assert not output.err
    else:
        assert code == 1
        assert json.loads(output.err)["ready"] is False
        assert not output.out


def test_preflight_does_not_expose_driver_failure(
    revision_context: MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    revision_context.get_current_heads.side_effect = OperationalError(
        "private query", {}, RuntimeError("postgresql://private-password")
    )
    assert release_preflight.main() == 1
    assert "private" not in capsys.readouterr().err
