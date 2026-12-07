"""Commit the development Administrator and discover the real local database first."""

import argparse
import logging
import re
import secrets
import subprocess
import sys
from datetime import UTC, datetime
from time import perf_counter, sleep

from fastapi import HTTPException
from pydantic import SecretStr, TypeAdapter
from sqlalchemy import URL, func, or_, select
from structlog.contextvars import get_contextvars

from app.core.database import model_registry  # noqa: F401

# isort: split
from app.audit.context import AuditContext, bind_audit_context
from app.audit.service import set_audit_actor
from app.connectors.postgresql.configuration import PostgreSQLConnectionOptions
from app.core.config import DATABASE_URL
from app.core.credentials import decrypt_password
from app.core.database.session import SessionLocal
from app.core.security import hash_password
from app.source_systems.connection_service import upsert_source_connection
from app.source_systems.jobs import enqueue_source_sync
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.scan_logging import emit_scan, scan_identity
from app.source_systems.schemas import (
    SourceSystemConnectionCreate,
    SourceSystemCreate,
)
from app.source_systems.service import create_source_system
from app.source_systems.sync_service import SessionFactory, run_source_system_sync
from app.users.model import User
from app.users.password_policy import LocalPassword
from scripts.progress import announce

ADMIN_USERNAME = "john.doe"
ADMIN_EMAIL = "john.doe@example.test"
LOCAL_SOURCE_CODE = "marketplace"


class _WorkerDiagnostics(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        # A committed claim identifies this child without exposing its private lease token.
        event = record.getMessage()
        if event in {"scan.started", "scan.resumed"}:
            generation = get_contextvars().get("execution_generation")
            if isinstance(generation, int):
                print(f"bootstrap_worker_generation={generation}", flush=True)
        elif event in {"scan.failed", "scan.failure_persistence_error"}:
            fields = getattr(record, "scan_fields", {})
            print(f"bootstrap_worker_error={fields['error_type']}", flush=True)


def bootstrap_administrator(factory: SessionFactory = SessionLocal) -> int:
    # Reruns never rotate credentials, elevate an account, or reactivate it.
    password: str | None = None
    with factory() as db, db.begin():
        matches = list(
            db.scalars(
                select(User).where(
                    or_(User.username == ADMIN_USERNAME, User.email == ADMIN_EMAIL)
                )
            )
        )
        if matches:
            if len(matches) != 1 or any(
                (
                    matches[0].username != ADMIN_USERNAME,
                    matches[0].email != ADMIN_EMAIL,
                    matches[0].firstname != "John",
                    matches[0].lastname != "Doe",
                    matches[0].role != "admin",
                    matches[0].is_disabled,
                    matches[0].identity_provider is not None,
                )
            ):
                raise RuntimeError(
                    "Bootstrap identity john.doe conflicts with an existing account. Ask an authorized Administrator to reconcile its identity, enabled state and admin role explicitly; no account was changed."
                )
            actor_id = matches[0].id
        else:
            # Guaranteed policy categories accompany cryptographically random entropy.
            password = TypeAdapter(LocalPassword).validate_python(
                "Aa1!" + secrets.token_urlsafe(32)
            )
            actor = User(
                username=ADMIN_USERNAME,
                email=ADMIN_EMAIL,
                firstname="John",
                lastname="Doe",
                role="admin",
                is_disabled=False,
                password=hash_password(password),
            )
            set_audit_actor(db, actor)
            db.add(actor)
            db.flush()
            actor_id = actor.id
    # Reveal only after commit, directly to the invoking terminal, never through logging.
    if password is not None:
        print(
            f"Initial Administrator committed. Login: {ADMIN_USERNAME}\nGenerated password: {password}\nSave this password securely; it will not be displayed again.",
            flush=True,
        )
    else:
        print(
            "Bootstrap Administrator john.doe already exists; password unchanged.",
            flush=True,
        )
    return actor_id


def local_connection(
    url: URL = DATABASE_URL, *, schema_name: str = "public"
) -> SourceSystemConnectionCreate:
    # Use SQLAlchemy's parsed URL: credentials must never be split or decoded a second time.
    if url.get_backend_name() != "postgresql" or not all(
        (url.host, url.database, url.username, url.password)
    ):
        raise RuntimeError(
            "Local PostgreSQL bootstrap requires DB_HOST, DB_NAME, DB_USER and a nonblank DB_PASSWORD. Configure password authentication for the existing connector."
        )
    return SourceSystemConnectionCreate(
        connector_type="postgresql",
        host=url.host or "",
        port=url.port or 5432,
        database_name=url.database,
        username=url.username or "",
        password=SecretStr(url.password or ""),
        ssl_mode="prefer",
        connection_options_json=PostgreSQLConnectionOptions(schemas=[schema_name]),
        is_enabled=True,
    )


def bootstrap_source(
    actor_id: int, code: str = LOCAL_SOURCE_CODE, factory: SessionFactory = SessionLocal
) -> int:
    with factory() as db:
        # Discover only this installation's schema, never unrelated/test schemas.
        schema_name = db.scalar(select(func.current_schema()))
        if not isinstance(schema_name, str) or not schema_name:
            raise RuntimeError(
                "Local PostgreSQL bootstrap requires a valid application schema in search_path."
            )
        data = local_connection(schema_name=schema_name)
        actor = db.get_one(User, actor_id)
        source = db.scalar(select(SourceSystem).where(SourceSystem.code == code))
        # Reuse an endpoint registration only when its stable code has been selected deliberately.
        endpoints = list(
            db.scalars(
                select(SourceSystemConnection).where(
                    SourceSystemConnection.connector_type == "postgresql",
                    SourceSystemConnection.host == data.host,
                    SourceSystemConnection.port == data.port,
                    SourceSystemConnection.database_name == data.database_name,
                )
            )
        )
        if any(
            source is None or endpoint.source_system_id != source.id
            for endpoint in endpoints
        ):
            raise RuntimeError(
                "The configured local database is already registered under another Source System code. Select that code with --source-system-code; resolve duplicate registrations explicitly."
            )
        if source is None:
            # Domainless enterprise capabilities are supported; no arbitrary domains are needed.
            created = create_source_system(
                SourceSystemCreate(
                    code=code,
                    name="Marketplace local PostgreSQL",
                    source_type="postgresql",
                    environment="development",
                    application_owner_id=actor.id,
                ),
                db,
                actor,
            )
            source = db.get_one(SourceSystem, created.id)
        if source.source_type != "postgresql" or not source.is_active:
            raise RuntimeError(
                "Bootstrap Source System must be an active PostgreSQL source; reconcile its stable code explicitly."
            )
        connection = source.connection
        if connection is not None and (
            connection.host,
            connection.port,
            connection.database_name,
            connection.connector_type,
        ) != (data.host, data.port, data.database_name, "postgresql"):
            raise RuntimeError(
                "Bootstrap Source System code identifies a different database. Select the correct code; the existing connection was preserved."
            )
        source_id = source.id
        # Preserve encrypted credentials unless configuration changed, permitting corrected reruns.
        if (
            connection is None
            or not connection.is_enabled
            or connection.username != data.username
            or not connection.encrypted_password
            or decrypt_password(connection.encrypted_password) != data.password
        ):
            if connection is not None:
                # Credential repair preserves explicit connector TLS and discovery settings.
                data = data.model_copy(
                    update={
                        "ssl_mode": connection.ssl_mode,
                        "connection_options_json": PostgreSQLConnectionOptions.model_validate(
                            connection.connection_options_json
                        )
                        if connection.connection_options_json is not None
                        else None,
                    }
                )
            upsert_source_connection(source_id, data, db, actor)
    print(f"Local PostgreSQL Source System committed (code {code}).", flush=True)
    return source_id


def scan_local_source(
    source_id: int, timeout: float, factory: SessionFactory = SessionLocal
) -> int:
    # Commit the queued job before invoking the real scanner in a bounded child process.
    with factory() as db, db.begin():
        bind_audit_context(db, AuditContext.for_system("seed-loader", source="system"))
        source = db.scalar(
            select(SourceSystem)
            .where(SourceSystem.id == source_id)
            .with_for_update(of=SourceSystem)
        )
        if source is None:
            raise RuntimeError("Bootstrap Source System is missing.")
        run = enqueue_source_sync(source, db)
        identity, run_id = scan_identity(run), run.id
    emit_scan("scan.queued", status="queued", **identity)
    started = perf_counter()
    announce(
        f"Discovery scan {run_id} / Database, Table, View and Column Assets "
        f"(timeout {timeout:g}s; worker output suppressed to protect credentials)"
    )
    timed_out = False
    worker_output: str | bytes | None = None
    worker_exit_code: int | None = None
    try:
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "scripts.seed_bootstrap",
                "--scan-run-id",
                str(run_id),
            ],
            check=True,
            timeout=timeout,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        worker_output = completed.stdout
    except subprocess.TimeoutExpired as error:
        timed_out = True
        worker_output = error.stdout
    except subprocess.CalledProcessError as error:
        worker_output = error.stdout
        worker_exit_code = error.returncode
    except OSError:
        announce("Discovery worker could not start; check the Python executable.")
    if isinstance(worker_output, bytes):
        worker_output = worker_output.decode("utf-8", errors="replace")
    output = worker_output or ""
    if worker_exit_code is not None:
        # Only the worker's bounded error protocol may reach terminal logs, never arbitrary child output.
        failure = re.search(
            r"(?m)^bootstrap_worker_error=([A-Za-z_][A-Za-z_0-9]{0,99})"
            r"(?: http_status=([45][0-9]{2}))?$",
            output,
        )
        if failure is not None:
            announce(f"Discovery worker stopped: {failure.group(0)}")
        else:
            announce(
                f"Discovery worker exited with status {worker_exit_code}; "
                "no safe worker diagnostic was available."
            )
    claim = re.search(r"(?m)^bootstrap_worker_generation=([1-9][0-9]*)$", output)
    worker_generation = int(claim.group(1)) if claim is not None else None
    while True:
        with factory() as db, db.begin():
            # Serialize recovery with worker claims; a competing worker owns its running or completed result.
            bind_audit_context(
                db, AuditContext.for_system("seed-loader", source="system")
            )
            db.scalar(
                select(SourceSystem)
                .where(SourceSystem.id == source_id)
                .with_for_update(of=SourceSystem)
            )
            run = db.get_one(SourceSystemSyncRun, run_id, with_for_update=True)
            if run.status == "queued" or (
                run.status == "running"
                and worker_generation is not None
                and run.execution_generation == worker_generation
            ):
                run.status = "failed"
                run.error_code = (
                    "bootstrap_timeout" if timed_out else "bootstrap_worker_failed"
                )
                run.error_message = (
                    "Bootstrap scan timed out"
                    if timed_out
                    else "Bootstrap scan process failed"
                )
                run.completed_at = datetime.now(UTC).replace(tzinfo=None)
            status, code, discovered = run.status, run.error_code, run.assets_discovered
        if status != "running":
            break
        remaining = timeout - (perf_counter() - started)
        if remaining <= 0:
            raise RuntimeError(
                f"Bootstrap scan {run_id} is still running after {timeout:g}s; "
                "its status and committed progress were preserved. Check scan history "
                "before retrying; later seeds were not started."
            )
        # Poll outside the transaction so the active worker can commit progress and its final status.
        sleep(min(1, remaining))
    if status != "succeeded" or not discovered:
        raise RuntimeError(
            f"Bootstrap scan {run_id} stopped ({status}; {code or 'no assets discovered'}). Check PostgreSQL access, ENCRYPTION_KEY and scanner configuration, then rerun. Later seeds were not started."
        )
    print(
        f"Bootstrap scan {run_id} succeeded: {discovered} Assets persisted before remaining seeds. "
        f"Elapsed: {perf_counter() - started:.1f}s.",
        flush=True,
    )
    return run_id


def main() -> None:
    # Internal worker receives only a committed job ID; configuration remains application-owned.
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan-run-id", required=True, type=int)
    args = parser.parse_args()
    # Scanner failures are already sanitized; retain their category even when execution returns a failed result.
    diagnostics = _WorkerDiagnostics()
    scanner_logger = logging.getLogger("app.source_systems.scan_logging")
    previous_level = scanner_logger.level
    scanner_logger.setLevel(logging.INFO)
    scanner_logger.addHandler(diagnostics)
    try:
        result = run_source_system_sync(args.scan_run_id)
    except Exception as error:  # noqa: BLE001 -- never expose provider messages or credentials at the CLI boundary
        status = (
            f" http_status={error.status_code}"
            if isinstance(error, HTTPException)
            else ""
        )
        print(f"bootstrap_worker_error={type(error).__name__}{status}", flush=True)
        raise SystemExit(1) from None
    finally:
        scanner_logger.removeHandler(diagnostics)
        scanner_logger.setLevel(previous_level)
    if result.status != "succeeded":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
