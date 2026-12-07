"""Immediate Unity Catalog name inventory without a worker queue or child traversal."""

from typing import Literal

from fastapi import HTTPException
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit.scan_activity import scan_activity
from app.audit.service import set_audit_actor
from app.connectors import create_default_registry
from app.connectors.errors import ConnectorError
from app.core.config import EncryptionConfigurationError, job_settings
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.source_systems.connection_identity import configuration_key
from app.source_systems.connection_service import _load
from app.source_systems.execution_lease import database_now
from app.source_systems.model import (
    SourceSystemSyncRun,
)
from app.source_systems.operations_service import _ready
from app.source_systems.progress import record_activity
from app.source_systems.scan_history_model import ScanOperation
from app.source_systems.scan_logging import (
    emit_scan,
    scan_identity,
)
from app.source_systems.scan_model import DiscoveredContainer
from app.source_systems.scan_service import chain_for_name, upsert_discovered_container
from app.source_systems.schemas import SourceSystemSyncRunRead
from app.users.model import User


def discover_catalogs(
    system_id: int,
    db: Session,
    actor: User,
    origin: Literal["manual", "api"] = "manual",
) -> SourceSystemSyncRunRead:
    # Authorization precedes durable logging; denied callers cannot manufacture Source history.
    with scan_activity(db):
        set_audit_actor(db, actor)
        source, _ = _load(system_id, db, actor)
        from app.source_systems.scan_diagnostics import exception_code, failure_message
        from app.source_systems.scan_history import (
            begin_listing,
            finish_listing,
            listing_measurement,
        )

        operation = begin_listing(db, source, actor.id, "catalog_discovery", origin)
        operation_id = operation.id
        with listing_measurement():
            try:
                return _discover_catalogs(system_id, db, actor, operation_id, origin)
            except Exception as error:
                # Roll back inventory changes, then commit failure independently of the HTTP error transaction.
                db.rollback()
                code = (
                    "setup_changed"
                    if isinstance(error, HTTPException) and error.status_code == 409
                    else "request_authority_revoked"
                    if isinstance(error, HTTPException) and error.status_code == 403
                    else exception_code(error)
                )
                finish_listing(db, operation_id, code=code)
                if isinstance(
                    error,
                    (
                        ConnectorError,
                        CredentialDecryptionError,
                        EncryptionConfigurationError,
                    ),
                ):
                    raise HTTPException(
                        503 if isinstance(error, EncryptionConfigurationError) else 502,
                        failure_message(code),
                        headers={
                            "X-Scan-Operation-ID": str(operation_id),
                            "X-Scan-Correlation-ID": operation.correlation_id or "",
                        },
                    ) from None
                raise


def _discover_catalogs(
    system_id: int,
    db: Session,
    actor: User,
    operation_id: int,
    origin: Literal["manual", "api"],
) -> SourceSystemSyncRunRead:
    """One request fetches catalog pages, then atomically persists only validated container names."""
    set_audit_actor(db, actor)
    source, stored, config = _ready(system_id, db, actor, lock=False)
    if config.connector_type != "unity_catalog":
        raise HTTPException(
            422, "Immediate catalog discovery is available for Unity Catalog only"
        )
    key = configuration_key(source, stored)
    source_code = source.code
    ciphertext = stored.encrypted_password
    actor_id, session_version = actor.id, actor.session_version
    # Browsing catalog names never cancels queued work or fences an active scan.
    started = database_now(db)
    db.commit()
    try:
        # Provider URLs, authentication and pagination stay inside the existing connector adapter.
        settings = job_settings()
        connector = create_default_registry().create(
            config.connector_type,
            configuration=config,
            password=decrypt_password(ciphertext) if ciphertext else SecretStr(""),
            source_system_code=source_code,
            batch_size=settings.batch_size,
            connection_timeout=settings.connection_timeout_seconds,
        )
        try:
            from app.source_systems.scan_history import read_listing

            catalogs = read_listing(db, operation_id, connector.discover_catalogs())
        finally:
            connector.close()
    except (EncryptionConfigurationError, ConnectorError, CredentialDecryptionError):
        # The outer operation boundary persists the classified cause before returning safe guidance.
        raise

    # No transaction spans provider I/O; only changed configuration or authority invalidates this listing.
    current_actor = db.get(User, actor_id, populate_existing=True)
    if (
        current_actor is None
        or current_actor.is_disabled
        or current_actor.session_version != session_version
    ):
        raise HTTPException(403, "Source configuration access changed")
    source, stored = _load(system_id, db, current_actor, for_update=True)
    if stored is None or configuration_key(source, stored) != key:
        raise HTTPException(
            409, "Source setup changed during discovery. Discover catalogs again."
        )
    # Immediate inventory writes a scan receipt within the same HTTP request.
    run = SourceSystemSyncRun(
        log_correlation_id=db.get_one(ScanOperation, operation_id).correlation_id,
        source_system_id=system_id,
        trigger_type=origin,
        inventory_complete=True,
        job_kind="discovery",
        status="succeeded",
        scan_policy_id=source.active_scan_policy_id,
        started_at=started,
        completed_at=database_now(db),
        containers_discovered=len(catalogs),
        databases_discovered=len(catalogs),
        scope_json={
            "effective": {"catalogs_only": True, "asset_type_codes": ["catalog"]}
        },
    )
    db.add(run)
    db.flush()
    for item in catalogs:
        # A name listing must not reset the running scan's coverage, diagnostics or inventory ownership.
        existing = db.scalar(
            select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == system_id,
                DiscoveredContainer.canonical_identity == item.external_qualified_name,
            )
        )
        if existing is not None:
            existing.last_seen_at = max(existing.last_seen_at, started)
            continue
        # New catalog names use the shared inventory writer without importing Assets or child metadata.
        upsert_discovered_container(
            db,
            system_id,
            run.id,
            started,
            item,
            chain_for_name(source, item.external_qualified_name, "catalog"),
        )
    record_activity(
        run,
        "completed",
        f"Listed {len(catalogs)} catalogs. No schemas or Assets were fetched or imported.",
    )
    identity = scan_identity(run)
    from app.source_systems.scan_history import finish_listing

    finish_listing(db, operation_id, count=len(catalogs), run_id=run.id)
    # Immediate inventory has a committed result, but never enters the worker queue.
    emit_scan("scan.completed", status="succeeded", phase="inventory", **identity)
    return SourceSystemSyncRunRead.model_validate(run)
