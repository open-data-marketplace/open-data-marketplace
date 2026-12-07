"""Development bootstrap gates protect the ordinary reference seed workflow."""

import logging
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from pydantic import TypeAdapter
from sqlalchemy import URL
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.audit.context import MissingAuditContextError, current_audit_context
from app.connectors.postgresql.configuration import PostgreSQLConnectionOptions
from app.source_systems.model import SourceSystem, SourceSystemSyncRun
from app.source_systems.scan_logging import emit_scan, scan_log_context
from app.users.password_policy import LocalPassword
from scripts import seed_bootstrap as bootstrap
from scripts import seed_reference_data as reference


def test_connection_preserves_special_characters():
    # SQLAlchemy URL creation is the existing configuration contract, including literal percent characters.
    password = "a@:/?#%+\\'! secret"
    url = URL.create(
        "postgresql+psycopg",
        username="local+reader",
        password=password,
        host="127.0.0.1",
        port=33327,
        database="isolated_test",
    )
    connection = bootstrap.local_connection(url)
    assert connection.password is not None
    assert connection.password.get_secret_value() == password
    assert connection.username == "local+reader"
    assert connection.port == 33327
    assert connection.connector_type == "postgresql"
    assert connection.ssl_mode == "prefer"
    assert isinstance(connection.connection_options_json, PostgreSQLConnectionOptions)
    assert connection.connection_options_json.schemas == ["public"]
    assert connection.database_name == "isolated_test"
    assert password not in repr(connection)
    assert "password" not in connection.model_dump()


@pytest.mark.parametrize("password", [None, ""])
def test_connector_requires_configured_password(password):
    # Existing connector validation forbids passwordless scans; fail before creating a disconnected source.
    with pytest.raises(RuntimeError, match="nonblank DB_PASSWORD"):
        bootstrap.local_connection(
            URL.create(
                "postgresql+psycopg",
                username="root",
                password=password,
                host="localhost",
                database="isolated_test",
            )
        )


@pytest.mark.parametrize(
    "failed_step", ["migration", "administrator", "source", "scan"]
)
def test_failure_prevents_remaining_seed_phases(monkeypatch, failed_step):
    # Every bootstrap dependency gates all business-reference writes and reports a failing CLI status.
    monkeypatch.setattr(
        "sys.argv", ["seed", "--development-database", "isolated_test", "--confirm"]
    )
    monkeypatch.setattr(
        reference,
        "engine",
        SimpleNamespace(url=SimpleNamespace(database="isolated_test")),
    )
    monkeypatch.setattr(reference, "application_environment", lambda: "DEVELOPMENT")
    calls = []

    def operation(name):
        # Record execution so the test proves the first failing step terminates the workflow.
        def invoke(*args):
            calls.append(name)
            if name == failed_step:
                raise RuntimeError(f"{name} failed; repair configuration")
            return 1

        return invoke

    for attribute, name in [
        ("require_current_revision", "migration"),
        ("bootstrap_administrator", "administrator"),
        ("bootstrap_source", "source"),
        ("scan_local_source", "scan"),
    ]:
        monkeypatch.setattr(reference, attribute, operation(name))
    later = Mock(side_effect=AssertionError("Later seed must not run"))
    monkeypatch.setattr(reference, "seed", later)
    with pytest.raises(SystemExit, match=f"{failed_step} failed"):
        reference.main()
    assert (
        calls
        == ["migration", "administrator", "source", "scan"][
            : ["migration", "administrator", "source", "scan"].index(failed_step) + 1
        ]
    )
    later.assert_not_called()


def test_successful_bootstrap_precedes_reference_writes(monkeypatch):
    # Stop at the first reference operation after proving all bootstrap gates ran in sequence.
    monkeypatch.setattr(
        "sys.argv", ["seed", "--development-database", "isolated_test", "--confirm"]
    )
    monkeypatch.setattr(
        reference,
        "engine",
        SimpleNamespace(url=SimpleNamespace(database="isolated_test")),
    )
    events = []
    for attribute in (
        "require_current_revision",
        "bootstrap_administrator",
        "bootstrap_source",
        "scan_local_source",
    ):
        monkeypatch.setattr(
            reference, attribute, lambda *args, name=attribute: events.append(name) or 1
        )
    monkeypatch.setattr(reference, "application_environment", lambda: "DEVELOPMENT")

    def reference_seed(db):
        # Abort before using a database: this assertion covers orchestration independently of MySQL tests.
        events.append("reference")
        raise RuntimeError("reference sentinel")

    monkeypatch.setattr(reference, "seed", reference_seed)
    with pytest.raises(RuntimeError, match="reference sentinel"):
        reference.main()
    assert events == [
        "require_current_revision",
        "bootstrap_administrator",
        "bootstrap_source",
        "scan_local_source",
        "reference",
    ]


def test_generated_password_meets_policy():
    # The bootstrap prefix guarantees every required category for all random suffixes.
    assert TypeAdapter(LocalPassword).validate_python(
        "Aa1!" + bootstrap.secrets.token_urlsafe(32)
    )


@pytest.mark.parametrize("outcome", ["succeeded", "timeout", "worker_failed"])
def test_scan_binds_audit_context_to_each_transaction(monkeypatch, outcome, capsys):
    # Production CLI sessions have no test seed identity; both enqueue and recovery need explicit attribution.
    source = SourceSystem(id=1)
    run = SourceSystemSyncRun(
        id=2,
        source_system_id=1,
        status="succeeded" if outcome == "succeeded" else "queued",
        assets_discovered=3 if outcome == "succeeded" else 0,
    )
    enqueue_session, completion_session = Session(), Session()
    source_lookup = Mock(return_value=source)
    monkeypatch.setattr(enqueue_session, "scalar", source_lookup)
    monkeypatch.setattr(completion_session, "scalar", Mock(return_value=source))
    monkeypatch.setattr(completion_session, "get_one", Mock(return_value=run))
    sessions = iter([enqueue_session, completion_session])

    def enqueue(_source, db):
        context = current_audit_context(db)
        if context is None:
            raise MissingAuditContextError("Scan job requires trusted attribution")
        assert context.actor_kind == "system"
        assert context.actor_id == "seed-loader"
        assert context.source == "system"
        return run

    monkeypatch.setattr(bootstrap, "enqueue_source_sync", enqueue)
    worker = Mock(return_value=SimpleNamespace(stdout=""))
    if outcome == "timeout":
        worker.side_effect = subprocess.TimeoutExpired(["worker"], 10)
    elif outcome == "worker_failed":
        worker.side_effect = subprocess.CalledProcessError(1, ["worker"])
    monkeypatch.setattr(bootstrap.subprocess, "run", worker)
    if outcome == "succeeded":
        assert bootstrap.scan_local_source(1, 10, lambda: next(sessions)) == 2
    else:
        with pytest.raises(RuntimeError, match="Bootstrap scan 2 stopped"):
            bootstrap.scan_local_source(1, 10, lambda: next(sessions))
        assert run.status == "failed"
        assert run.error_code == (
            "bootstrap_timeout" if outcome == "timeout" else "bootstrap_worker_failed"
        )
    context = current_audit_context(completion_session)
    assert context is not None
    assert context.actor_kind == "system"
    assert context.actor_id == "seed-loader"
    assert context.source == "system"
    # PostgreSQL cannot lock the nullable connection side of the Source's joined relationship.
    locked_source = str(
        source_lookup.call_args.args[0].compile(dialect=postgresql.dialect())
    )
    assert "FOR UPDATE OF source_system" in locked_source
    output = capsys.readouterr().out
    assert "Discovery scan 2 / Database, Table, View and Column Assets" in output
    assert "timeout 10s; worker output suppressed" in output
    assert ("Bootstrap scan 2 succeeded" in output) == (outcome == "succeeded")


@pytest.mark.parametrize("claimed_status", ["running", "succeeded"])
def test_competing_worker_result_is_preserved(monkeypatch, claimed_status, capsys):
    # A background worker may claim the committed job before the seed's child has finished starting.
    source = SourceSystem(id=1)
    run = SourceSystemSyncRun(
        id=2,
        source_system_id=1,
        status=claimed_status,
        assets_discovered=3,
        execution_generation=8,
    )

    def factory():
        db = Session()
        monkeypatch.setattr(db, "scalar", Mock(return_value=source))
        monkeypatch.setattr(db, "get_one", Mock(return_value=run))
        return db

    monkeypatch.setattr(bootstrap, "enqueue_source_sync", Mock(return_value=run))
    monkeypatch.setattr(
        bootstrap.subprocess,
        "run",
        Mock(
            side_effect=subprocess.CalledProcessError(
                1,
                ["worker"],
                output=(
                    "private-provider-password\n"
                    "bootstrap_worker_generation=7\n"
                    "bootstrap_worker_error=HTTPException http_status=409\n"
                ),
            )
        ),
    )

    def complete(_seconds):
        run.status = "succeeded"

    pause = Mock(side_effect=complete)
    monkeypatch.setattr(bootstrap, "sleep", pause)
    assert bootstrap.scan_local_source(1, 10, factory) == 2
    assert run.status == "succeeded"
    assert pause.call_count == (1 if claimed_status == "running" else 0)
    output = capsys.readouterr().out
    assert "bootstrap_worker_error=HTTPException http_status=409" in output
    assert "private-provider-password" not in output


def test_wait_deadline_preserves_another_workers_running_scan(monkeypatch):
    # An operator's waiting deadline must not invalidate an active worker's lease or committed progress.
    source = SourceSystem(id=1)
    run = SourceSystemSyncRun(
        id=2, source_system_id=1, status="running", assets_discovered=3
    )

    def factory():
        db = Session()
        monkeypatch.setattr(db, "scalar", Mock(return_value=source))
        monkeypatch.setattr(db, "get_one", Mock(return_value=run))
        return db

    monkeypatch.setattr(bootstrap, "enqueue_source_sync", Mock(return_value=run))
    monkeypatch.setattr(
        bootstrap.subprocess,
        "run",
        Mock(side_effect=subprocess.TimeoutExpired(["worker"], 10)),
    )
    clock = iter([0, 10])
    monkeypatch.setattr(bootstrap, "perf_counter", lambda: next(clock))
    with pytest.raises(RuntimeError, match="still running.*progress were preserved"):
        bootstrap.scan_local_source(1, 10, factory)
    assert run.status == "running"
    assert run.assets_discovered == 3
    assert run.error_code is None


@pytest.mark.parametrize("timed_out", [False, True])
def test_terminated_own_worker_allows_a_retry(monkeypatch, timed_out):
    # A terminated child's matching claim can be failed safely without waiting for stale-job recovery.
    source = SourceSystem(id=1)
    run = SourceSystemSyncRun(
        id=2,
        source_system_id=1,
        status="running",
        assets_discovered=3,
        execution_generation=7,
    )

    def factory():
        db = Session()
        monkeypatch.setattr(db, "scalar", Mock(return_value=source))
        monkeypatch.setattr(db, "get_one", Mock(return_value=run))
        return db

    failure = (
        subprocess.TimeoutExpired(
            ["worker"], 10, output=b"bootstrap_worker_generation=7\n"
        )
        if timed_out
        else subprocess.CalledProcessError(
            1, ["worker"], output="bootstrap_worker_generation=7\n"
        )
    )
    monkeypatch.setattr(bootstrap, "enqueue_source_sync", Mock(return_value=run))
    monkeypatch.setattr(bootstrap.subprocess, "run", Mock(side_effect=failure))
    with pytest.raises(RuntimeError, match="Bootstrap scan 2 stopped"):
        bootstrap.scan_local_source(1, 10, factory)
    assert run.status == "failed"
    assert run.error_code == (
        "bootstrap_timeout" if timed_out else "bootstrap_worker_failed"
    )
    assert run.assets_discovered == 3


@pytest.mark.parametrize(
    ("error", "diagnostic"),
    [
        (
            HTTPException(status_code=409, detail="private-provider-password"),
            "bootstrap_worker_error=HTTPException http_status=409",
        ),
        (
            RuntimeError("private-provider-password"),
            "bootstrap_worker_error=RuntimeError",
        ),
    ],
)
def test_worker_reports_safe_error_without_provider_details(
    monkeypatch, capsys, error, diagnostic
):
    # Seed operators need the exception category, never source credentials or raw provider messages.
    monkeypatch.setattr("sys.argv", ["seed_bootstrap", "--scan-run-id", "2"])
    monkeypatch.setattr(bootstrap, "run_source_system_sync", Mock(side_effect=error))
    with pytest.raises(SystemExit) as stopped:
        bootstrap.main()
    assert stopped.value.code == 1
    assert capsys.readouterr().out.strip() == diagnostic


def test_worker_reports_safe_error_from_a_failed_scan(monkeypatch, capsys):
    # Handled database failures must not disappear behind the scanner's generic failed outcome.
    def failed_scan(_run_id):
        with scan_log_context(2, 1, None, "scanner", generation=7):
            emit_scan("scan.started", status="running")
            emit_scan(
                "scan.failed",
                logging.ERROR,
                error_type="OperationalError",
                error=RuntimeError("private-provider-password"),
            )
        return SimpleNamespace(status="failed")

    monkeypatch.setattr("sys.argv", ["seed_bootstrap", "--scan-run-id", "2"])
    monkeypatch.setattr(bootstrap, "run_source_system_sync", failed_scan)
    with pytest.raises(SystemExit) as stopped:
        bootstrap.main()
    assert stopped.value.code == 1
    assert capsys.readouterr().out.splitlines() == [
        "bootstrap_worker_generation=7",
        "bootstrap_worker_error=OperationalError",
    ]


def test_local_postgresql_source_uses_default_port_and_selected_schema():
    # Normal installs discover public, while isolated fixtures discover only their own application schema.
    url = URL.create(
        "postgresql+psycopg",
        host="localhost",
        database="marketplace_test",
        username="marketplace",
        password="fixture-password",
    )
    connection = bootstrap.local_connection(url, schema_name="marketplace_fixture_test")
    assert connection.port == 5432
    assert connection.connector_type == "postgresql"
    assert isinstance(connection.connection_options_json, PostgreSQLConnectionOptions)
    assert connection.connection_options_json.schemas == ["marketplace_fixture_test"]
