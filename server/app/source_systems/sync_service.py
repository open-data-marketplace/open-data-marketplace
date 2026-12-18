"""Batch-transaction orchestration; discovery never holds a repository transaction."""

import logging
from collections import Counter
from collections.abc import Callable, Generator, Iterator, Sequence
from contextlib import ExitStack, closing, contextmanager
from dataclasses import replace
from datetime import timedelta
from time import monotonic
from uuid import uuid4

from fastapi import HTTPException
from pydantic import SecretStr, TypeAdapter
from sqlalchemy import or_, select, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.assets import source_sync_service as sync
from app.assets.model import (
    Asset,
    AssetType,
)
from app.assets.service import _utcnow
from app.assets.source_batch import SourceBatch, current_batch
from app.audit.context import AuditContext, bind_audit_context
from app.audit.scan_activity import scan_session
from app.authorization.contribution_catalogue import ContributionAction as CA
from app.authorization.contributions import (
    ContributionScope,
    require_background_contribution,
)
from app.connectors import ConnectorRegistry, create_default_registry
from app.connectors.base import MetadataConnector
from app.connectors.errors import (
    ConnectorCancelledError,
    ConnectorConfigurationError,
    ConnectorError,
    ConnectorIdentityError,
    ConnectorTypeEvolutionError,
)
from app.connectors.models import (
    DiscoveredAsset,
    DiscoveryBatch,
    DiscoveryEnumeration,
    DiscoveryScope,
)
from app.core.config import EncryptionConfigurationError, JobSettings, job_settings
from app.core.credentials import CredentialDecryptionError, decrypt_password
from app.core.database.session import SessionLocal
from app.source_systems.connection_service import _require_compatible
from app.source_systems.execution_lease import (
    DiscoveryDeferred,
    FilterConfigurationChanged,
    LeaseLost,
    RunLease,
    ScanCancelled,
    database_now,
    fenced_run,
    maintain_lease,
    pinned_filter_group_revisions,
    retry_unit,
)
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.progress import Phase, record_activity, record_discovery_work
from app.source_systems.scan_application import (
    OWNERSHIP_KEY,
    TYPE_COUNTERS,
    apply_asset,
    apply_relationships,
)
from app.source_systems.scan_context import RunContext, SyncFailure
from app.source_systems.scan_context import namespace_chain as _chain
from app.source_systems.scan_coverage import (
    WARNING,
    build_scope_record,
    catalog_scan_scope,
    record_container_coverage,
)
from app.source_systems.scan_diagnostics import VISIBILITY_LIMITS, VISIBILITY_NOTICE
from app.source_systems.scan_evaluator import evaluate
from app.source_systems.scan_logging import ScanProgressLog, emit_scan
from app.source_systems.scan_model import DiscoveredContainer, ScanPolicy
from app.source_systems.scan_schemas import (
    NAMESPACE_KINDS,
)
from app.source_systems.scan_service import (
    assignment_windows,
    chain_for_name,
    policy_settings,
    resolve_scope_assets,
    upsert_discovered_container,
)
from app.source_systems.schemas import (
    SourceSystemConnectionRead,
    SourceSystemSyncRunRead,
    anonymous_connection,
)
from app.source_systems.telemetry import (
    coordinated,
    measure_scan,
    measured_phase,
    phase,
)

logger = logging.getLogger(__name__)
SessionFactory = Callable[[], Session]


@coordinated("claim")
def _claim(
    run_id: int,
    factory: SessionFactory,
    settings: JobSettings | None = None,
    should_stop: Callable[[], bool] = lambda: False,
) -> RunLease:
    with factory() as db, db.begin():
        # The source row serializes claims; current nonlocking reads avoid locking another source's running-job index range.
        db.connection(execution_options={"isolation_level": "READ COMMITTED"})
        source_id = db.scalar(
            select(SourceSystemSyncRun.source_system_id).where(
                SourceSystemSyncRun.id == run_id
            )
        )
        if source_id is None:
            raise HTTPException(status_code=404, detail="Sync run not found")
        # All claimants lock the parent first, including distinct queued runs.
        source = db.scalar(
            select(SourceSystem)
            .where(SourceSystem.id == source_id)
            .with_for_update(skip_locked=True, of=SourceSystem)
            .execution_options(populate_existing=True)
        )
        if source is None:
            # Another safe unit or administrator owns this source briefly; polling must defer rather than crash.
            raise HTTPException(
                status_code=409, detail="Source system is busy; retry the queued scan"
            )
        run = db.scalars(
            select(SourceSystemSyncRun)
            .where(SourceSystemSyncRun.id == run_id)
            .with_for_update()
        ).one()
        from app.unity_catalog.sync.concurrency import blocked_parent

        if db.scalar(select(blocked_parent()).where(SourceSystemSyncRun.id == run_id)):
            raise HTTPException(
                status_code=409, detail="Catalog discovery is still pending"
            )
        if run.status != "queued":
            raise HTTPException(status_code=409, detail="Sync run is not queued")
        # Source-first locking plus FIFO blocks later requests even while a staged parent is parked.
        from app.source_systems.jobs import earlier_source_request

        if db.scalar(
            select(earlier_source_request()).where(SourceSystemSyncRun.id == run_id)
        ):
            raise HTTPException(409, "Waiting for an earlier Source scan")
        if run.requested_by_id is not None:
            from app.authorization.policy import is_admin
            from app.source_systems.access import can_operate_source_system
            from app.users.model import User

            requester = db.get(User, run.requested_by_id)
            # Owning a Source still permits its configured scan, but never an administrator-only scope override.
            original_scope = (run.scope_json or {}).get("requested", run.scope_json)
            if (
                requester is None
                or requester.is_disabled
                or not can_operate_source_system(db, requester, source)
                or (bool(original_scope) and not is_admin(requester))
                or (run.job_kind == "quality" and not is_admin(requester))
            ):
                run.status = "failed"
                run.inventory_complete = False
                from app.source_systems.scan_history import record_failure

                record_failure(db, run, "request_authority_revoked")
                run.error_code = "request_authority_revoked"
                run.error_message = (
                    "Scan requester no longer has Source operation authority."
                )
                run.completed_at = database_now(db)
                record_activity(
                    run,
                    "failed",
                    "Scan requester no longer has Source operation authority.",
                )
                db.commit()
                raise HTTPException(
                    409, "Scan requester no longer has Source operation authority."
                )
        # Claim attribution retains the application request while execution remains a scanner action.
        from app.external_applications.scan_service import execution_receipt

        execution_receipt(db, run.id)
        other = db.scalar(
            select(SourceSystemSyncRun.id).where(
                SourceSystemSyncRun.source_system_id == source_id,
                SourceSystemSyncRun.status == "running",
                SourceSystemSyncRun.id != run_id,
            )
        )
        if other is not None:
            raise HTTPException(
                status_code=409, detail="A sync run is already running for this source"
            )
        from app.source_systems.scan_history import ensure_scan_operation
        from app.source_systems.scan_performance import pin_configuration

        pin_configuration(db, run)
        operation = ensure_scan_operation(db, run)
        attempts = operation.context.get("execution_attempts", 0)
        operation.context = {
            **operation.context,
            "execution_attempts": int(attempts) + 1 if isinstance(attempts, int) else 1,
        }
        if run.performance_settings is not None:
            from app.source_systems.telemetry import current_scan
            from app.source_systems.telemetry_store import register

            if (measurement := current_scan.get()) is not None:
                register(measurement)
        now = database_now(db)
        source.execution_generation += 1
        lease = RunLease(
            run.id,
            source_id,
            source.execution_generation,
            str(uuid4()),
            (settings or job_settings()).stale_run_seconds,
            should_stop,
            log_correlation_id=run.log_correlation_id,
            resumed=run.started_at is not None,
            filter_group_revisions=pinned_filter_group_revisions(run.mapping_snapshot)
            if source.source_type in {"unity_catalog", "databricks_unity_catalog"}
            and run.job_kind in {"sync", "sql_enrichment", "lineage"}
            else None,
        )
        run.status = "running"
        # A resumed staged run keeps its observation timestamp and counters; cursor replay cannot double-apply work.
        saved = dict(run.scope_json or {})
        mode = saved.get(
            "unity_discovery_mode",
            (settings or job_settings()).unity_discovery_mode
            if source.source_type in {"unity_catalog", "databricks_unity_catalog"}
            else "legacy",
        )
        requested_scope = saved.get(
            "requested",
            {
                key: value
                for key, value in saved.items()
                if key != "unity_discovery_mode"
            },
        )
        if source.source_type in {"unity_catalog", "databricks_unity_catalog"}:
            run.scope_json = {
                **saved,
                "requested": requested_scope,
                "unity_discovery_mode": mode,
            }
        if run.job_kind in {"sql_enrichment", "lineage"}:
            mode = "legacy"
            run.scope_json = {
                **(run.scope_json or {}),
                "unity_discovery_mode": "legacy",
            }
        if mode == "staged":
            # Only durable Unity ownership opts into the submitted recovery bound.
            from app.source_systems.scan_performance import staged_lease_seconds

            lease = replace(
                lease,
                seconds=staged_lease_seconds(db, run.id, settings or job_settings()),
            )
        lease = replace(lease, staged=mode == "staged")
        run.started_at = (run.started_at or now) if mode == "staged" else now
        run.heartbeat_at = now
        record_activity(
            run,
            "preparing",
            "Worker started. Preparing matched quality collection."
            if run.job_kind == "quality"
            else "Worker started. Preparing source metadata discovery.",
        )
        run.execution_generation, run.lease_token = lease.generation, lease.token
        run.lease_expires_at = now + timedelta(seconds=lease.seconds)
    return lease


def _running(
    db: Session, run_id: int, lease: RunLease, *, load_payload: bool = False
) -> SourceSystemSyncRun:
    # A status check alone is insufficient after takeover; the durable fence guards every write transaction.
    if run_id != lease.run_id:
        raise LeaseLost()
    run = fenced_run(db, lease, load_payload=load_payload)
    if not lease.staged and not db.scalar(
        select(SourceSystem.is_active).where(SourceSystem.id == run.source_system_id)
    ):
        raise SyncFailure("inactive_source", "Source system is not active")
    return run


@measured_phase("preparation")
def prepare_scan(
    run_id: int,
    *,
    lease: RunLease,
    session_factory: SessionFactory,
    registry: ConnectorRegistry,
    settings: JobSettings,
) -> tuple[RunContext, MetadataConnector]:
    """Prepare a claimed Source System scan for a coordinator or Unity catalog worker.

    Supply the current claim for this run and a factory for fresh scanner sessions.
    The coordinator persists the resolved scope under its commit fence. A catalog
    worker must hold a live child attempt in the accepted discovery epoch. It reads
    the parent's pinned inputs and rolls back without publishing scope changes.

    A stale or stopped claim raises LeaseLost or ScanCancelled at the entry fence.
    The preparation session closes before connector construction. The caller owns
    the returned connector, maintains the lease and must still fence subsequent
    work. The detached context alone never authorizes a write.
    """
    with session_factory() as db, db.begin():
        db.info["scan_commit_purpose"] = "prepare"
        run = _running(db, run_id, lease, load_payload=True)
        system = db.get(SourceSystem, run.source_system_id)
        if system is None or not system.is_active:
            raise SyncFailure("inactive_source", "Source system is not active")
        connection = db.scalar(
            select(SourceSystemConnection).where(
                SourceSystemConnection.source_system_id == system.id,
                SourceSystemConnection.is_enabled.is_(True),
            )
        )
        if connection is None or (
            not connection.encrypted_password
            and not anonymous_connection(
                SourceSystemConnectionRead.model_validate(connection)
            )
        ):
            raise SyncFailure(
                "connection_unavailable",
                "Enabled connection with credentials is required",
            )
        _require_compatible(system, connection.connector_type)
        configuration = SourceSystemConnectionRead.model_validate(connection)
        saved_scope = run.scope_json or {}
        if (
            saved_scope.get("unity_discovery_mode") == "staged"
            and configuration.connector_type != "unity_catalog"
        ):
            # A retained staged run can never fall back to another connector or execution path.
            raise ConnectorConfigurationError()
        requested = DiscoveryScope.model_validate(
            saved_scope.get("requested", saved_scope)
        )
        if requested.databases is None and configuration.database_name is not None:
            requested = requested.model_copy(
                update={"databases": (configuration.database_name,)}
            )
        if run.job_kind == "discovery":
            requested = requested.model_copy(
                update={
                    "include_collections": False,
                    "include_fields": False,
                    "include_tables": False,
                    "include_views": False,
                    "include_columns": False,
                    "include_relationships": False,
                }
            )
        published = (
            db.get(ScanPolicy, run.scan_policy_id) if run.scan_policy_id else None
        )
        # Pin ownership mode as well as filters; pre-upgrade queues must not silently gain more catalog scope.
        from app.source_systems.filter_group_schemas import DelegationSnapshot

        pinned = (
            DelegationSnapshot.model_validate(run.mapping_snapshot)
            if run.mapping_snapshot is not None
            else None
        )
        evaluation = policy_settings(
            db,
            published,
            compose=False,
            source=system,
            connection_defaults=pinned.connection_domain_owned
            if pinned is not None
            else False,
        )
        if (
            evaluation.catalog_opt_in
            and published is not None
            and published.status != "published"
        ):
            raise SyncFailure(
                "unpublished_scan_policy", "Asset scans require a published scan policy"
            )
        if pinned is not None:
            from dataclasses import replace

            evaluation = replace(evaluation, delegation=pinned)
        policy = registry.create_sync_policy(
            configuration.connector_type,
            source_system_code=system.code,
            scope=requested,
            options=configuration.connection_options_json.model_dump(exclude_none=True)
            if configuration.connection_options_json is not None
            else {},
        )
        if configuration.connector_type == "unity_catalog":
            from app.source_systems.telemetry import current_scan
            from app.source_systems.telemetry_store import register

            if (measurement := current_scan.get()) is not None:
                register(measurement)
        assert run.started_at is not None
        profile = create_default_registry().configuration(configuration.connector_type)
        context = RunContext(
            run.id,
            system.id,
            system.code,
            run.started_at,
            requested,
            configuration,
            policy,
            lease,
            run.scan_policy_id,
            evaluation,
            pinned.source_domain_id if pinned is not None else system.data_domain_id,
            run.job_kind,
            run.lineage_snapshot,
            tuple(profile.container_kinds) if profile else ("database",),
            performance_settings=run.performance_settings,
        )
        from app.source_systems.connection_identity import configuration_key

        discovery_mode = (
            str(saved_scope.get("unity_discovery_mode", "legacy"))
            if configuration.connector_type == "unity_catalog"
            else "legacy"
        )
        prior_roots: tuple[str, ...] = ()
        if discovery_mode == "staged":
            effective = saved_scope.get("effective", {})
            if isinstance(effective, dict):
                prior = effective.get(context.policy.root_scope_name, [])
                prior_roots = (
                    tuple(value for value in prior if isinstance(value, str))
                    if isinstance(prior, list)
                    else ()
                )
        from dataclasses import replace

        from app.unity_catalog.connector.mapping import UnityCatalogSyncPolicy

        if (
            isinstance(context.policy, UnityCatalogSyncPolicy)
            and run.job_kind == "sync"
        ):
            # The persisted connection options participate in the staged configuration fingerprint.
            context = replace(
                context,
                policy=replace(
                    context.policy,
                    include_volumes=context.policy.options.get("include_volumes")
                    is True,
                ),
            )

        context = replace(
            context,
            discovery_mode=discovery_mode,
            connection_key=configuration_key(system, connection),
            batch_size=settings.batch_size,
            prior_scope_roots=prior_roots,
            prior_warning=bool(saved_scope.get("warnings"))
            if discovery_mode == "staged"
            else False,
        )
        if context.discovery_mode == "staged":
            from app.core.config import unity_catalog_http_settings
            from app.unity_catalog.sync.staging_store import digest

            context = replace(
                context,
                staging_input_hash=digest(
                    [
                        # Old staged listings never supplied the current visibility proof.
                        "unity-visibility-v1",
                        unity_catalog_http_settings().authoritative_oss_port,
                        context.connection_key,
                        context.scope.model_dump(mode="json"),
                        run.scan_policy_id,
                        run.mapping_snapshot,
                        run.lineage_snapshot,
                    ]
                ),
            )
        if discovery_mode == "staged":
            # This Unity-only application contract is independent of database connector batch sizing and discovery page size.
            from app.core.config import unity_staging_settings

            application_settings = unity_staging_settings()
            pinned_settings = context.performance_settings or {}
            from app.core.config import UnityStagingSettings

            # An absent Unity row override retains the pre-existing explicit JobSettings behavior for smaller fixtures/connectors.
            requested_rows = (
                pinned_settings.get("application_batch_size")
                if pinned_settings.get("application_batch_override")
                else settings.batch_size
            )
            limits = UnityStagingSettings.model_validate(
                {
                    "application_batch_size": requested_rows,
                    "application_batch_bytes": pinned_settings.get(
                        "application_batch_bytes"
                    )
                    or application_settings.application_batch_bytes,
                }
            )
            context = replace(
                context,
                batch_size=limits.application_batch_size or settings.batch_size,
                application_batch_bytes=limits.application_batch_bytes,
            )
        native_metadata = system.source_type == "databricks_unity_catalog"
        ciphertext = connection.encrypted_password
        if lease.child_id is None:
            run.scope_json = {
                **(saved_scope if context.discovery_mode == "staged" else {}),
                **build_scope_record(
                    context, set(context.prior_scope_roots), context.prior_warning
                ),
            }
        if lease.child_id is not None:
            # A child only prepares immutable inputs; parent setup already persisted the scope and owns publication.
            if db.new or db.deleted or any(db.is_modified(row) for row in db.dirty):
                raise SyncFailure(
                    "invalid_preparation",
                    "Catalog preparation attempted to change durable state",
                )
            db.rollback()
    # No repository transaction or Session survives into connector construction.
    if configuration.connector_type not in registry.registered_types():
        raise ConnectorConfigurationError()
    connector = registry.create(
        configuration.connector_type,
        configuration=configuration,
        password=decrypt_password(ciphertext) if ciphertext else SecretStr(""),
        source_system_code=context.source_code,
        batch_size=settings.batch_size,
        is_cancelled=lease.stop_provider_read,
        connection_timeout=settings.connection_timeout_seconds,
    )

    if native_metadata and context.job_kind == "sync":
        # Native Sources keep shared staging and identity rules while SQL supplies structural metadata.
        from app.unity_catalog.configuration import UnityCatalogConnectionOptions
        from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector
        from app.unity_catalog.sql_warehouse.metadata import NativeMetadataReader

        if not isinstance(connector, UnityCatalogMetadataConnector) or not isinstance(
            configuration.connection_options_json, UnityCatalogConnectionOptions
        ):
            raise ConnectorConfigurationError()
        connector._client.close()
        connector._client = NativeMetadataReader(
            configuration.host,
            configuration.port,
            decrypt_password(ciphertext) if ciphertext else SecretStr(""),
            configuration.connection_options_json,
            lease.stop_provider_read,
            connection_timeout=settings.connection_timeout_seconds,
            catalogs=context.scope.catalogs,
        )

    # Stop mandatory exclusions and held leaf scopes; catalogs may still contain explicitly included children.
    def container_filter(item: DiscoveredAsset) -> bool:
        from app.source_systems.scan_evaluator import may_enumerate_children

        return may_enumerate_children(
            context.evaluation,
            _chain(context, system, item.external_qualified_name, item.asset_type_code),
            context.source_domain_id,
        )

    connector.container_filter = container_filter
    connector.report_work = context.job_kind != "discovery"
    if context.job_kind == "discovery":
        from app.unity_catalog.connector.connector import UnityCatalogMetadataConnector

        if isinstance(connector, UnityCatalogMetadataConnector):
            # Namespace discovery must never open volume storage.
            connector.scan_volumes = False
    if context.performance_settings is not None:
        from app.source_systems.telemetry import current_scan

        if (measurement := current_scan.get()) is not None:
            from app.core.config import unity_staging_settings

            measurement.comparison["execution_settings"] = {
                "jobs": settings.model_dump(mode="json"),
                "staging": unity_staging_settings().model_dump(mode="json"),
                "lease_seconds": lease.seconds,
                "mode": context.discovery_mode,
                "effective_source_request_rate": context.performance_settings.get(
                    "request_rate"
                ),
            }
    return context, connector


def _enumerations(run: SourceSystemSyncRun) -> list[DiscoveryEnumeration]:
    # Persisted scope evidence is validated before it can authorize lifecycle reconciliation.
    return TypeAdapter(list[DiscoveryEnumeration]).validate_python(
        (run.scope_json or {}).get("enumerations", [])
    )


@measured_phase("application")
def _batch(
    context: RunContext,
    batch: DiscoveryBatch,
    scope_roots: set[str],
    warning: bool,
    factory: SessionFactory,
    staging_checkpoint: tuple[str, int] | None = None,
) -> dict[str, int] | None:
    with (
        factory() as db,
        ExitStack() as release_context,
        db.begin(),
        ExitStack() as application_options,
    ):
        # Release transaction-local graphs after commit/rollback; closed batches must not retain old Sessions and deferred work.
        for key in (
            "unity_application",
            "source_import_batch",
            "unity_comparison_batch",
            "unity_comparison_verify",
            "unity_application_batch",
            "scope_history",
            "scan_scope_tracker",
        ):
            release_context.callback(db.info.pop, key, None)
        db.info["scan_commit_purpose"] = "application"
        db.info["include_excluded_assets"] = True
        db.info["scan_evaluation"] = context.evaluation
        if context.discovery_mode == "staged":
            # Record only bounded numeric batch evidence; an acknowledgement is counted only by the successful commit hook.
            from time import perf_counter

            from app.source_systems.telemetry import current_scan
            from app.unity_catalog.sync.application import payload_bytes

            size = payload_bytes(batch)
            if (
                len(batch.assets) > context.batch_size
                or size > context.application_batch_bytes
            ):
                from app.unity_catalog.sync.staging_store import StagingLimit

                raise StagingLimit()
            measurement = current_scan.get()
            db.info["unity_application_batch"] = {
                "kind": "metadata"
                if batch.assets
                else "enumeration"
                if batch.enumerations
                else "terminal",
                "rows": len(batch.assets),
                "populations": len(batch.enumerations),
                "payload_bytes": size,
                "before": dict(measurement.database) if measurement is not None else {},
            }
            acquiring = perf_counter()
            db.connection()
            if measurement is not None:
                from app.source_systems.telemetry import coordination_metric

                elapsed = perf_counter() - acquiring
                coordination_metric("application_connection_acquire_seconds", elapsed)
                measurement.coordination[
                    "max_application_connection_acquire_seconds"
                ] = max(
                    measurement.coordination.get(
                        "max_application_connection_acquire_seconds", 0
                    ),
                    elapsed,
                )
        run = _running(db, context.run_id, context.lease)
        from app.unity_catalog.sync.enumeration_evidence import compact
        from app.unity_catalog.sync.scope_progress import (
            CompactScopeTracker,
            ScopeTracker,
            scope_activity_suffix,
        )

        scope_tracker = (
            (CompactScopeTracker(db, run, batch) if compact(run) else ScopeTracker(run))
            if context.configuration.connector_type == "unity_catalog"
            and (
                run.assets_discovered == 0
                or (run.progress_json or {}).get("scope_details_available") is True
            )
            else None
        )
        if scope_tracker is not None:
            db.info["scan_scope_tracker"] = scope_tracker
        db.info["asset_history_provenance"] = {
            "stage": "application",
            "checkpoint": list(staging_checkpoint) if staging_checkpoint else None,
        }
        if staging_checkpoint is not None:
            from app.unity_catalog.sync.staging_store import advance_application

            if not advance_application(db, run.id, staging_checkpoint):
                db.info.pop("unity_application_batch", None)
                return
        from app.source_systems.scope_history import ScopeHistoryBatch

        scope_history = ScopeHistoryBatch(
            db,
            run,
            db.get_one(SourceSystem, context.source_id),
            context.namespace_kinds,
        )
        db.info["scope_history"] = scope_history
        from pydantic import TypeAdapter

        from app.source_systems.filter_group_schemas import GroupRunResults

        results = TypeAdapter(dict[str, GroupRunResults]).validate_python(
            (run.scope_json or {}).get("filter_group_results", {})
        )
        counts: Counter[str] = Counter()
        # One sorted scope check protects the entire atomic batch without adding a settings query for every Asset.
        contribution_scopes: list[ContributionScope] = []
        # Only Unity opts into bounded transaction-local preloads; other connectors keep their existing path.
        from app.unity_catalog.sync.application import UnityApplication, enabled

        bulk = enabled(db, context)
        if bulk and batch.assets:
            # Bulk preload and application flush explicitly; reads must not write provisional decisions before their final receipt.
            application_options.enter_context(db.no_autoflush)
        if context.configuration.connector_type == "unity_catalog" and not bulk:
            db.info["source_import_batch"] = SourceBatch(db, context.source_id, batch)
        from app.unity_catalog.sync.comparison import before_batch

        before_batch(db, context, batch)
        with phase("application_context"):
            application = (
                UnityApplication(db, context, batch) if bulk and batch.assets else None
            )
        if application is not None:
            release_context.callback(application.pending.clear)
            release_context.callback(application.pending_inventory.clear)
        from app.assets.history_service import (
            finalize_history_unit,
            stage_existing_many,
        )

        history_batch = current_batch(db, context.source_id)
        if history_batch is not None:
            stage_existing_many(
                db,
                [
                    asset
                    for identifier, asset in history_batch.by_id.items()
                    if application is None or identifier not in application.snapshots
                ],
                change_source="scan",
            )
        elif batch.assets:
            # Other connectors share one locked preimage/value preload, not one history query per object.
            tokens = [item.external_id for item in batch.assets if item.external_id]
            locators = [
                item.external_qualified_name
                for item in batch.assets
                if item.external_id is None and item.external_qualified_name
            ]
            retained = list(
                db.scalars(
                    select(Asset)
                    .where(
                        Asset.source_system_id == context.source_id,
                        or_(
                            Asset.external_id.in_(tokens),
                            Asset.external_id.is_(None)
                            & Asset.external_qualified_name.collate("C").in_(locators),
                        ),
                    )
                    .order_by(Asset.id)
                    .with_for_update(of=Asset)
                    .execution_options(
                        include_excluded_assets=True, populate_existing=True
                    )
                )
            )
            stage_existing_many(db, retained, change_source="scan")
        pending_groups = []
        # Bounded local ordering supports parent/child objects within one batch.
        order = context.policy.asset_order
        for item in sorted(
            batch.assets, key=lambda item: order.get(item.asset_type_code, 3)
        ):
            # Validate connector shape even for objects which policy holds out of import.
            context.policy.identity(item)
            from app.external_applications.scan_execution import observation

            observation(db, context.run_id, item)
            source = db.get_one(SourceSystem, context.source_id)
            chain = _chain(
                context, source, item.external_qualified_name, item.asset_type_code
            )
            decision = evaluate(context.evaluation, chain, context.source_domain_id)
            scope_history.listed(item, eligible=decision.eligible)
            group_result = (
                results.setdefault(str(decision.filter_group_id), GroupRunResults())
                if decision.filter_group_id is not None
                else None
            )
            if group_result is not None and item.asset_type_code in {
                "catalog",
                "database",
                "schema",
            }:
                group_result.containers_seen += 1
                group_result.containers_excluded += not decision.eligible
                group_result.pending += decision.pending
                group_result.conflicts += decision.conflict
            if item.asset_type_code in {"catalog", "database", "schema"}:
                upsert_discovered_container(
                    db,
                    context.source_id,
                    context.run_id,
                    context.started_at,
                    item,
                    chain,
                )
                counts["containers_discovered"] += 1
                counts["containers_excluded"] += not decision.eligible
                counts["domain_conflicts"] += decision.conflict
                if context.job_kind == "discovery":
                    counts[TYPE_COUNTERS[item.asset_type_code]] += 1
            # Enumerated roots can contain explicitly included children even when the root follows an exclude default.
            if item.asset_type_code == context.policy.root_asset_type:
                scope_roots.add(context.policy.scope_root(item.external_qualified_name))
            if context.job_kind == "discovery" or not decision.eligible:
                continue
            before = counts.copy()
            apply_asset(
                db, context, item, counts, contribution_scopes, (chain, decision)
            )
            if application is not None:
                pending_groups.append(group_result)
            if group_result is not None:
                for field in (
                    "assets_discovered",
                    "assets_created",
                    "assets_updated",
                    "assets_unchanged",
                    "domain_changes",
                ):
                    setattr(
                        group_result,
                        field,
                        getattr(group_result, field) + counts[field] - before[field],
                    )
        if application is not None:
            application.flush_column_creations(db)
            # One attribute phase runs after all parent-first Asset decisions; its counters share the same receipt.
            for action, group in zip(application.pending, pending_groups, strict=True):
                before = counts.copy()
                action()
                if group is not None:
                    for field in (
                        "assets_discovered",
                        "assets_created",
                        "assets_updated",
                        "assets_unchanged",
                    ):
                        setattr(
                            group,
                            field,
                            getattr(group, field) + counts[field] - before[field],
                        )
        db.flush()
        if context.job_kind == "discovery":
            pass
        elif context.scope.include_relationships:
            apply_relationships(db, context, batch, counts, contribution_scopes)
        elif batch.relationships:
            raise SyncFailure(
                "out_of_scope", "Discovery returned excluded relationships"
            )
        if contribution_scopes:
            require_background_contribution(db, CA.MATERIALIZE, contribution_scopes)
        if application is not None:
            application.flush_observations(db)
        for field, value in counts.items():
            setattr(run, field, getattr(run, field) + value)
        if scope_tracker is not None:
            scope_tracker.finish(batch)
        scope_history.enumerated(batch)
        if (
            context.job_kind != "discovery"
            and context.configuration.connector_type != "unity_catalog"
        ):
            record_discovery_work(run, batch)
        # These messages become visible only when this entire metadata batch commits.
        kinds = Counter(item.asset_type_code for item in batch.assets)
        found = (
            ", ".join(f"{count} {kind}" for kind, count in sorted(kinds.items()))
            or "no objects"
        )
        activity_phase: Phase = (
            "saving"
            if context.lease.staged and context.job_kind != "discovery"
            else "reading"
        )
        scope_suffix = scope_activity_suffix(
            [
                *(item.external_qualified_name for item in batch.assets),
                *(item.container_identity for item in batch.enumerations),
            ]
        )
        record_activity(
            run, activity_phase, f"Received metadata batch{scope_suffix}: {found}."
        )
        if context.job_kind != "discovery":
            record_activity(
                run,
                "saving",
                f"Saved batch{scope_suffix}: {counts['assets_created']} created, {counts['assets_updated']} updated, {counts['assets_unchanged']} unchanged.",
            )
        if batch.enumerations:
            states = Counter(item.status for item in batch.enumerations)
            summary = ", ".join(
                f"{count} {state}" for state, count in sorted(states.items())
            )
            record_activity(
                run,
                activity_phase,
                f"Container enumeration{scope_activity_suffix(item.container_identity for item in batch.enumerations)}: {summary}.",
                level="warning"
                if any(
                    item.status
                    not in {"complete", "limited", "excluded", "not_requested"}
                    for item in batch.enumerations
                )
                else "info",
            )
        if not context.lease.staged:
            from app.source_systems.scan_history import record_batch_diagnostics

            record_batch_diagnostics(db, run, batch)
        if batch.warnings:
            record_activity(run, activity_phase, WARNING, level="warning")
        if not context.lease.staged:
            run.heartbeat_at = _utcnow()
        if compact(run):
            # Enumeration receipts are authoritative; the run stores only bounded routing/display information.
            scope_record = {
                **(run.scope_json or {}),
                "warnings": [WARNING] if warning else [],
                "filter_group_results": {
                    key: value.model_dump(mode="json") for key, value in results.items()
                },
            }
            if scope_record != run.scope_json:
                run.scope_json = scope_record
        else:
            run.scope_json = {
                **build_scope_record(context, scope_roots, warning),
                "enumerations": [
                    item.model_dump(mode="json")
                    for item in (*_enumerations(run), *batch.enumerations)
                ],
                "filter_group_results": {
                    key: value.model_dump(mode="json") for key, value in results.items()
                },
            }
        finalize_history_unit(db)
    return counts


def _eligible_missing_assets(
    candidates: Sequence[Asset],
    context: RunContext,
    source: SourceSystem,
    enumerations: list[DiscoveryEnumeration],
    missing_roots: set[str],
    absent_containers: set[str],
    root_population_complete: bool,
) -> list[Asset]:
    # Only connector-owned metadata inside the certified scope can transition to missing.
    scoped = []
    for asset in candidates:
        owner = (asset.metadata_json or {}).get(OWNERSHIP_KEY, {})
        if not isinstance(owner, dict) or not context.policy.includes_missing(
            asset.asset_type.code,
            asset.external_qualified_name or "",
            owner,
            missing_roots,
        ):
            continue
        name = asset.external_qualified_name or ""
        covered = (
            root_population_complete and asset.asset_type.code == "catalog"
        ) or any(
            name == parent or name.startswith(parent + "/")
            for parent in absent_containers
        )
        if (
            enumerations
            and not covered
            and not any(
                item.covers(name, asset.asset_type.code) for item in enumerations
            )
        ):
            continue
        decision = evaluate(
            context.evaluation,
            chain_for_name(
                source,
                asset.external_qualified_name,
                asset.asset_type.code,
            ),
            context.source_domain_id,
        )
        if decision.eligible and asset.scan_eligible:
            scoped.append(asset)
    return scoped


def _reconcile_missing(
    db: Session,
    context: RunContext,
    run: SourceSystemSyncRun,
    source: SourceSystem,
    enumerations: list[DiscoveryEnumeration],
    missing_roots: set[str],
    absent_containers: set[str],
    root_population_complete: bool,
) -> None:
    from app.assets.history_service import WINDOW_SIZE, finalize_history_unit
    from app.source_systems.scope_history import ScopeHistoryBatch

    # Limit the locked population to the types and roots authorized by this scan.
    type_ids = list(
        db.scalars(
            select(AssetType.id).where(
                AssetType.code.in_(context.policy.included_types),
            )
        )
    )
    prefixes = context.policy.roots(missing_roots)

    run.assets_marked_missing = 0
    # Read, check and seal one ordered window at a time under the same claim.
    with closing(
        sync.unseen_asset_windows(
            db,
            context.source_id,
            sync_started_at=context.started_at,
            window_size=WINDOW_SIZE,
            asset_type_ids=type_ids,
            qualified_name_roots=prefixes if missing_roots else [],
        )
    ) as windows:
        for candidates in windows:
            if context.lease.should_stop():
                raise ScanCancelled()
            window = _eligible_missing_assets(
                candidates,
                context,
                source,
                enumerations,
                missing_roots,
                absent_containers,
                root_population_complete,
            )
            if not window:
                continue
            identifiers = [asset.id for asset in window]
            ScopeHistoryBatch(
                db,
                run,
                source,
                context.namespace_kinds,
            ).missing(window)
            run.assets_marked_missing += sync.mark_assets_missing(db, window)
            db.execute(
                update(DiscoveredContainer)
                .where(
                    DiscoveredContainer.source_system_id == context.source_id,
                    DiscoveredContainer.imported_asset_id.in_(identifiers),
                )
                .values(
                    enumeration_complete=False,
                    diagnostics={
                        "state": "missing",
                        "run_id": context.run_id,
                    },
                )
            )
            finalize_history_unit(
                db,
                asset_ids=identifiers,
                seal_source_id=context.source_id,
            )


@measured_phase("finalization")
@measured_phase("reconciliation")
def _finish(
    context: RunContext,
    scope_roots: set[str],
    complete: bool,
    warning: bool,
    factory: SessionFactory,
    *,
    prepared: bool = False,
) -> None:
    from app.assets.history_service import WINDOW_SIZE, finalize_history_unit

    with factory() as db, db.begin():
        db.info["asset_history_provenance"] = {"stage": "missing"}
        run = _running(db, context.run_id, context.lease)
        catalog_scope = (
            catalog_scan_scope(db, context)
            if context.evaluation.catalog_opt_in and context.job_kind != "discovery"
            else None
        )
        zero_scope = (
            catalog_scope is not None
            and catalog_scope["eligible_count"] == 0
            and complete
            and not warning
        )
        if catalog_scope is not None and (not complete or warning):
            catalog_scope["no_op_reason"] = None
            catalog_scope["message"] = (
                "Catalog eligibility could not be fully resolved; review scan warnings."
            )
        from app.external_applications.scan_execution import require_target

        require_target(db, context.run_id)
        # Scoped connectors can reconcile healthy siblings in a partial run; legacy connectors keep their global gate.
        from app.external_applications.scan_execution import execution_receipt
        from app.unity_catalog.sync.enumeration_evidence import compact, for_locators

        compact_run = prepared and compact(run)
        if compact_run and catalog_scope is not None:
            # Retain summary counts; accepted populations hold the complete catalog decisions.
            catalog_scope.pop("selected_catalogs", None)
            catalog_scope.pop("decisions", None)
        application_receipt = execution_receipt(db, run.id) if compact_run else None
        enumerations = list(
            {
                (item.container_identity, item.asset_type_codes): item
                for item in (
                    for_locators(db, run, [application_receipt.qualified_name])
                    if application_receipt is not None
                    else []
                    if compact_run
                    else _enumerations(run)
                )
            }.values()
        )
        if (
            not compact_run
            and not enumerations
            and complete
            and not warning
            and context.job_kind == "sync"
        ):
            # Legacy adapters' final success marker certifies their requested roots, never today's retained rows.
            enumerations = [
                DiscoveryEnumeration(
                    container_identity=root.rstrip("/"),
                    asset_type_codes=tuple(context.policy.included_types),
                    status="complete",
                )
                for root in context.policy.roots(scope_roots)
            ]
        if not prepared:
            # Retain this fenced Source throughout evaluation and scope history writes.
            source = db.get_one(SourceSystem, context.source_id)
            # Positive parent absence covers retained descendants; permissions and requested scopes are still checked per Asset.
            missing_roots, absent_containers, root_population_complete = (
                context.policy.missing_boundaries(
                    db, context.source_id, context.run_id, enumerations, scope_roots
                )
            )
            if context.job_kind != "discovery" and (
                any(item.status == "complete" for item in enumerations)
                if enumerations
                else complete and not warning
            ):
                _reconcile_missing(
                    db,
                    context,
                    run,
                    source,
                    enumerations,
                    missing_roots,
                    absent_containers,
                    root_population_complete,
                )
            # Enumeration completeness is independent of domain conflicts and the default import action.
            containers = select(DiscoveredContainer).where(
                DiscoveredContainer.source_system_id == context.source_id,
                DiscoveredContainer.kind.in_((*NAMESPACE_KINDS, "table", "view")),
            )
            # Flush dirty coverage records between fetches so the Session can release them.
            with db.scalars(
                containers.execution_options(yield_per=WINDOW_SIZE)
            ) as inventory:
                for batch in inventory.partitions(WINDOW_SIZE):
                    if context.lease.should_stop():
                        raise ScanCancelled()
                    for container in batch:
                        record_container_coverage(
                            db,
                            context,
                            container,
                            enumerations,
                            complete,
                            warning,
                            source=source,
                        )
                    db.flush()
        else:
            from app.unity_catalog.sync.finalization import require_terminal

            require_terminal(db, context)
        if zero_scope and run.assets_marked_missing and catalog_scope is not None:
            # Complete root discovery can prove a previously admitted catalog disappeared.
            zero_scope = False
            catalog_scope["no_op_reason"] = None
            catalog_scope["message"] = (
                "No eligible catalogs were found. Previously included Assets proven "
                "absent were marked missing."
            )
        db.info["scan_terminal"] = True
        # A successful scan can still lack authority to treat unseen Assets as removed.
        visibility_limited = any(
            item.status == "limited" and item.diagnostic in VISIBILITY_LIMITS
            for item in enumerations
        )
        if compact_run:
            from app.unity_catalog.sync.staging_model import (
                StagedDiscovery,
                StagedPopulation,
            )

            visibility_limited = bool(
                db.scalar(
                    select(StagedPopulation.id)
                    .join(
                        StagedDiscovery,
                        (StagedDiscovery.run_id == StagedPopulation.run_id)
                        & (StagedDiscovery.epoch == StagedPopulation.epoch),
                    )
                    .where(
                        StagedPopulation.run_id == run.id,
                        StagedPopulation.status == "limited",
                        StagedPopulation.diagnostic.in_(VISIBILITY_LIMITS),
                    )
                    .limit(1)
                )
            )
        if visibility_limited:
            record_activity(run, "completed", VISIBILITY_NOTICE, level="info")
        run.status = "succeeded" if complete and not warning else "partially_succeeded"
        run.inventory_complete = complete and not warning and not visibility_limited
        if not complete:
            run.error_code = "incomplete_discovery"
            run.error_message = "Discovery ended without a complete success marker"
        elif warning:
            run.error_code = "discovery_warnings"
            run.error_message = WARNING
        elif run.domain_conflicts:
            run.status = "partially_succeeded"
            run.error_code = "domain_conflicts"
            run.error_message = (
                "Conflicting container domain assignments were held out of import"
            )
        if run.error_code:
            from app.source_systems.scan_diagnostics import failure_message
            from app.source_systems.scan_history import ensure_scan_operation
            from app.source_systems.scan_history_model import ScanDiagnostic

            operation = ensure_scan_operation(db, run)
            # A known grouped cause is more useful than the generic incomplete outcome.
            cause = db.scalar(
                select(ScanDiagnostic.code)
                .where(
                    ScanDiagnostic.operation_id == operation.id,
                    ScanDiagnostic.code.not_in(
                        ("unknown_failure", "incomplete_discovery")
                    ),
                )
                .order_by(ScanDiagnostic.occurrences.desc(), ScanDiagnostic.id)
                .limit(1)
            )
            if cause is None and not db.scalar(
                select(ScanDiagnostic.id)
                .where(ScanDiagnostic.operation_id == operation.id)
                .limit(1)
            ):
                from app.source_systems.scan_history import add_diagnostic

                add_diagnostic(db, operation, "finalization", "warning", run.error_code)
            # An explicit terminal cause takes precedence over earlier recovery warnings.
            if run.error_code == "domain_conflicts":
                cause = run.error_code
            run.error_message = failure_message(cause or run.error_code)
        if run.lineage_result and run.lineage_result.get("status") not in {
            "disabled",
            "success",
        }:
            # Asset import remains committed even when optional lineage could not complete.
            run.status = "partially_succeeded"
        record_activity(
            run,
            "completed",
            str(catalog_scope["message"])
            if zero_scope and run.status == "succeeded" and catalog_scope is not None
            else "Metadata scan completed."
            if run.status == "succeeded"
            else "Metadata scan partially completed; review warnings.",
            level="warning" if run.status == "partially_succeeded" else "info",
        )
        run.completed_at = run.heartbeat_at = _utcnow()
        run.scope_json = {
            **build_scope_record(context, scope_roots, warning),
            **(
                {
                    key: value
                    for key, value in (run.scope_json or {}).items()
                    if key == "enumeration_storage"
                }
                if compact_run
                else {
                    "enumerations": [
                        item.model_dump(mode="json") for item in enumerations
                    ]
                }
            ),
            "filter_group_results": (run.scope_json or {}).get(
                "filter_group_results", {}
            ),
            **({"catalog_scope": catalog_scope} if catalog_scope is not None else {}),
        }
        from app.external_applications.scan_execution import finalize

        finalize(db, run, complete, warning, enumerations)
        from app.data_products.compatibility_service import assess_completed_scan

        # Commit scan completion, exact-release findings and current Product health as one safe unit.
        if not prepared and not zero_scope:
            assess_completed_scan(run, db, enumerations)
        if context.discovery_mode == "staged":
            from app.unity_catalog.sync.comparison import finish as finish_comparison
            from app.unity_catalog.sync.staging_model import StagedDiscovery

            finish_comparison(db, context)

            # Terminal coverage and cleanup eligibility commit with the existing finalization transaction.
            state = db.get_one(StagedDiscovery, run.id)
            state.phase = "finished"
            if prepared:
                from app.unity_catalog.sync.finalization import advance

                advance(db, context, state, phase="complete", required_complete=True)
        finalize_history_unit(db)
        if run.job_kind == "sync" and (
            run.trigger_type == "scheduled"
            or context.configuration.connector_type == "unity_catalog"
            and db.get_one(SourceSystem, context.source_id).source_type
            == "databricks_unity_catalog"
        ):
            # Automatic REST scans queue their opt-in SQL companion through the existing Source queue.
            from app.unity_catalog.configuration import UnityCatalogConnectionOptions

            options = context.configuration.connection_options_json
            if (
                isinstance(options, UnityCatalogConnectionOptions)
                and options.sql_enrichment_enabled
            ):
                from app.source_systems.jobs import enqueue_source_sync

                enqueue_source_sync(
                    db.get_one(SourceSystem, context.source_id),
                    db,
                    trigger_type=run.trigger_type,
                    requested_by_id=run.requested_by_id,
                    job_kind="sql_enrichment",
                    requested_scope=context.scope.model_dump(mode="json"),
                )
        status = run.status
        observed, created, updated, unchanged = (
            run.assets_discovered,
            run.assets_created,
            run.assets_updated,
            run.assets_unchanged,
        )
    if catalog_scope is not None:
        emit_scan(
            "scan.scope_resolved",
            source_system_id=context.source_id,
            scan_job_id=context.run_id,
            published_policy_id=catalog_scope["published_policy_id"],
            published_policy_version=catalog_scope["published_policy_version"],
            published_include_rule_count=catalog_scope["published_include_rule_count"],
            published_exclude_rule_count=catalog_scope["published_exclude_rule_count"],
            discovered_catalog_count=catalog_scope["discovered_catalog_count"],
            eligible_count=catalog_scope["eligible_count"],
            excluded_count=catalog_scope["excluded_count"],
            unmatched_count=catalog_scope["unmatched_count"],
            conflict_count=catalog_scope["conflict_count"],
            no_op_reason=catalog_scope["no_op_reason"],
        )
    # The finalization transaction owns success, including deliberately partial outcomes.
    emit_scan(
        "scan.completed",
        status=status,
        assets_observed=observed,
        assets_created=created,
        assets_updated=updated,
        assets_unchanged=unchanged,
    )


@contextmanager
def _discovery(
    connector: MetadataConnector, scope: DiscoveryScope
) -> Generator[Iterator[DiscoveryBatch]]:
    batches = connector.discover(scope)
    try:
        yield batches
    finally:
        close = getattr(batches, "close", None)
        if close is not None:
            close()


def _scanner_session() -> Session:
    """Open a worker session whose writes are attributed to the source-system scanner."""
    db = SessionLocal()
    bind_audit_context(db, AuditContext.for_system("source-system-scanner"))
    db.info["include_excluded_assets"] = True
    return db


def run_source_system_sync(
    sync_run_id: int,
    *,
    registry: ConnectorRegistry | None = None,
    session_factory: SessionFactory = _scanner_session,
    settings: JobSettings | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> SourceSystemSyncRunRead:
    # One structured summary measures ordinary worker execution without storing provider or SQL payloads.
    factory = session_factory

    # Apply the same exclusion to ordinary workers and isolated/recovery session factories.
    def operational_session() -> Session:
        db = scan_session(factory)
        bind_audit_context(db, AuditContext.for_system("source-system-scanner"))
        return db

    with ExitStack() as logs, measure_scan(sync_run_id) as measurement:
        # Claim timing stays inside telemetry, while its final summary inherits the resolved identity.
        resolved = settings or job_settings()
        stopping = should_stop or (lambda: False)
        lease = _claim(sync_run_id, operational_session, resolved, stopping)
        logs.enter_context(lease.log_context("scanner"))
        emit_scan("scan.resumed" if lease.resumed else "scan.started", status="running")
        with maintain_lease(lease, operational_session) as require_owner:
            result = _execute_sync(
                sync_run_id,
                registry=registry,
                session_factory=operational_session,
                settings=resolved,
                should_stop=stopping,
                require_owner=require_owner,
                lease=lease,
            )
        measurement.status = result.status
        if result.started_at is not None:
            measurement.queue_seconds = (
                result.started_at - result.created_at
            ).total_seconds()
            if result.completed_at is not None:
                measurement.execution_seconds = (
                    result.completed_at - result.started_at
                ).total_seconds()
        measurement.assets.update(
            observed=result.assets_discovered,
            created=result.assets_created,
            changed=result.assets_updated,
            unchanged=result.assets_unchanged,
            marked_missing=result.assets_marked_missing,
        )
        return result


def _milestone(
    context: RunContext, phase: Phase, message: str, factory: SessionFactory
) -> None:
    """Progress-only safe units use the same fence and bounded deadlock retry policy as metadata."""

    def save() -> None:
        # No remote I/O or Asset mutation occurs in this short observation transaction.
        with factory() as db, db.begin():
            db.info["scan_commit_purpose"] = "progress"
            record_activity(_running(db, context.run_id, context.lease), phase, message)

    retry_unit(context.lease, save)


def _apply_mapping_assignments(
    context: RunContext, factory: SessionFactory, require_owner: Callable[[], None]
) -> None:
    # Catalog publication saves rules only; the next metadata scan applies them to retained Assets.
    if (
        context.job_kind != "sync"
        or not context.evaluation.settings.catalog_review_enabled
    ):
        return
    from app.assets.history_service import finalize_history_unit, stage_existing_many

    registry = create_default_registry()
    after_id = 0

    def apply_window() -> int | None:
        # Each fenced window commits independently so long sources remain cancellable and recoverable.
        with factory() as db, db.begin():
            db.info["scan_commit_purpose"] = "mapping_assignments"
            db.info["scan_evaluation"] = context.evaluation
            _running(db, context.run_id, context.lease)
            assets = next(
                assignment_windows(db, context.source_id, after_id=after_id), []
            )
            if not assets:
                return None
            pending = [
                asset
                for asset in assets
                if asset.assignment_policy_id != context.scan_policy_id
            ]
            stage_existing_many(db, pending, change_source="scan")
            source = db.get_one(SourceSystem, context.source_id)
            decisions = []
            for asset in pending:
                decision = evaluate(
                    context.evaluation,
                    chain_for_name(
                        source,
                        asset.external_qualified_name,
                        asset.asset_type.code,
                        registry=registry,
                    ),
                    context.source_domain_id,
                )
                decisions.append((asset, decision))
            resolve_scope_assets(db, decisions, context.scan_policy_id)
            db.flush()
            finalize_history_unit(
                db,
                asset_ids=[asset.id for asset in pending],
                seal_source_id=context.source_id,
            )
            return assets[-1].id

    while True:
        require_owner()
        next_id = retry_unit(context.lease, apply_window)
        if next_id is None:
            return
        after_id = next_id


def _execute_sync(
    sync_run_id: int,
    *,
    registry: ConnectorRegistry | None,
    session_factory: SessionFactory,
    settings: JobSettings,
    should_stop: Callable[[], bool],
    require_owner: Callable[[], None],
    lease: RunLease,
) -> SourceSystemSyncRunRead:
    connector: MetadataConnector | None = None
    context: RunContext | None = None
    quality = False
    try:
        with session_factory() as db:
            quality = (
                db.scalar(
                    select(SourceSystemSyncRun.job_kind).where(
                        SourceSystemSyncRun.id == sync_run_id
                    )
                )
                == "quality"
            )
        if quality:
            from app.soda.scan_service import execute_quality_scan

            return execute_quality_scan(lease, session_factory, require_owner)
        context, connector = prepare_scan(
            sync_run_id,
            lease=lease,
            session_factory=session_factory,
            registry=registry or create_default_registry(),
            settings=settings,
        )
        if context.job_kind in {"sql_enrichment", "lineage"}:
            # SQL enriches existing Unity identities under the same queue/lease without structural reconciliation.
            from app.unity_catalog.connector.connector import (
                UnityCatalogMetadataConnector,
            )
            from app.unity_catalog.sql_warehouse.service import execute

            if not isinstance(connector, UnityCatalogMetadataConnector):
                raise ConnectorConfigurationError()
            if context.job_kind == "lineage":
                from app.unity_catalog.lineage.service import execute as execute_lineage

                execute_lineage(context, session_factory, require_owner, should_stop)
            else:
                execute(context, connector, session_factory, require_owner, should_stop)
            connector.close()
            connector = None
            with session_factory() as db:
                return SourceSystemSyncRunRead.model_validate(
                    db.get_one(SourceSystemSyncRun, sync_run_id)
                )
        _apply_mapping_assignments(context, session_factory, require_owner)
        complete = False
        warning = context.prior_warning
        scope_roots = set(context.prior_scope_roots)
        staged = None
        if context.discovery_mode == "staged":
            from app.core.config import unity_staging_settings
            from app.unity_catalog.connector.connector import (
                UnityCatalogMetadataConnector,
            )
            from app.unity_catalog.connector.staging import UnityStagedDiscovery
            from app.unity_catalog.sync.staging_store import StagingStore

            if not isinstance(connector, UnityCatalogMetadataConnector):
                raise ConnectorConfigurationError()
            staged = UnityStagedDiscovery(
                StagingStore(context, session_factory, unity_staging_settings()),
                connector,
            )
        progress_log = ScanProgressLog()
        finalizing = False
        if staged is not None:
            from app.unity_catalog.sync.staging_model import StagedDiscovery

            with session_factory() as db:
                saved = db.get(StagedDiscovery, context.run_id)
                finalizing = bool(saved and saved.finalization)
                if finalizing:
                    assert saved is not None
                    complete = bool(saved.finalization.get("complete"))
                    warning = bool(saved.finalization.get("warning"))
            if finalizing:
                staged.store.unit(staged.store.initialize)
                if saved is not None and saved.dispatch.get("enabled"):
                    from app.unity_catalog.sync.concurrency import install_budget

                    install_budget(staged)

                from app.unity_catalog.connector.staging import StagedLineage

                staged.connector._staged_lineage = StagedLineage(staged.store)
        # Generators must close before finalization; cleanup errors also preclude missing.
        with (
            closing(staged.batches())
            if staged is not None
            else _discovery(connector, context.scope) as batches
        ):
            if staged is not None and not finalizing:
                _milestone(
                    context,
                    "reading",
                    "Reading accepted staged discovery.",
                    session_factory,
                )
            while not finalizing:
                if should_stop():
                    raise SyncFailure(
                        "worker_shutdown", "Worker stopped at a batch boundary"
                    )
                # Report remote reading at batch boundaries, never per column or inside source I/O.
                if staged is None:
                    _milestone(
                        context,
                        "reading",
                        "Reading the next batch using the configured discovery options.",
                        session_factory,
                    )
                try:
                    with phase("discovery"):
                        batch = next(batches)
                except StopIteration:
                    break
                require_owner()
                if should_stop():
                    raise SyncFailure(
                        "worker_shutdown", "Worker stopped at a batch boundary"
                    )
                if complete:
                    raise SyncFailure(
                        "invalid_completion",
                        "Discovery emitted data after its completion marker",
                    )
                warning = warning or bool(batch.warnings)
                batch_started = monotonic()
                committed_counts = retry_unit(
                    lease,
                    lambda batch=batch, warning=warning: _batch(
                        context,
                        batch,
                        scope_roots,
                        warning,
                        session_factory,
                        **(
                            {"staging_checkpoint": staged.checkpoint}
                            if staged is not None
                            else {}
                        ),
                    ),
                )
                if committed_counts is not None and context.job_kind != "discovery":
                    progress_log.batch(committed_counts, batch_started)
                complete = batch.is_complete
        if complete and connector.connector_type == "unity_catalog":
            from app.unity_catalog.connector.connector import (
                UnityCatalogMetadataConnector,
            )
            from app.unity_catalog.connector.tag_scan import (
                supports_tags,
                synchronize_tags,
            )

            if isinstance(connector, UnityCatalogMetadataConnector) and supports_tags(
                context
            ):
                _milestone(
                    context,
                    "reading",
                    "Synchronizing direct Unity Catalog tags.",
                    session_factory,
                )
                with phase("tags"):
                    synchronize_tags(
                        context, connector, session_factory, require_owner, should_stop
                    )
        if staged is not None:
            from app.unity_catalog.sync.finalization import prepare_metadata

            prepare_metadata(staged.store, scope_roots, complete, warning)
        from app.source_systems.lineage_service import collect_lineage

        _milestone(
            context,
            "lineage",
            "Checking optional lineage collection for eligible existing Assets.",
            session_factory,
        )
        lineage_done = False
        if staged is not None:
            from app.unity_catalog.sync.staging_model import StagedDiscovery

            with session_factory() as db:
                lineage_done = db.get_one(StagedDiscovery, context.run_id).lineage_done
        if not lineage_done and connector.connector_type != "unity_catalog":
            collect_lineage(
                context,
                connector,
                session_factory,
                # Limited visibility still permits collecting positive declared dependencies
                # between observed Unity endpoints after pagination has completed.
                metadata_complete=complete
                and (not warning or connector.connector_type == "unity_catalog"),
                is_cancelled=should_stop,
                require_owner=require_owner,
            )
        if staged is not None:
            from app.unity_catalog.sync.finalization import prepare_compatibility

            # Independent Unity lineage jobs do not run here; account for that deliberate skip before finalization.
            if not lineage_done and connector.connector_type == "unity_catalog":
                with staged.store.transaction() as (db, _run):
                    db.get_one(StagedDiscovery, context.run_id).lineage_done = True
            prepare_compatibility(staged.store)
        connector.close()
        connector = None
        require_owner()
        if should_stop():
            raise SyncFailure("worker_shutdown", "Worker stopped at a batch boundary")
        _milestone(
            context,
            "reconciling",
            "Finalizing completed metadata scopes and reconciling inventory.",
            session_factory,
        )
        if staged is None:
            emit_scan(
                "scan.finalization_started", phase="reconciliation", status="running"
            )
        retry_unit(
            lease,
            lambda: _finish(
                context,
                scope_roots,
                complete,
                warning,
                session_factory,
                prepared=staged is not None,
            ),
        )
    except DiscoveryDeferred:
        # Durable child work owns discovery while the public parent remains queued and recoverable.
        with session_factory() as db:
            return SourceSystemSyncRunRead.model_validate(
                db.get_one(SourceSystemSyncRun, sync_run_id)
            )
    except Exception as error:  # noqa: BLE001 -- job boundary records a sanitized failure
        from app.core.database.errors import sqlstate

        if (
            context is not None
            and context.discovery_mode == "staged"
            and isinstance(error, DBAPIError)
            and (
                error.connection_invalidated
                or sqlstate(error) is None
                or (sqlstate(error) or "").startswith("08")
            )
        ):
            # An unknown commit outcome is resolved from durable receipts after lease expiry, never guessed or logged raw.
            emit_scan(
                "scan.interrupted", logging.WARNING, reason_code="ambiguous_commit"
            )
            raise LeaseLost() from None
        # Existing public failure text stays fixed; log only safe frame locations for unexpected faults.
        from app.external_applications.scan_service import (
            ScanAuthorizationLost,
            finish_receipt,
        )
        from app.unity_catalog.sync.comparison import ComparisonMismatch

        if isinstance(
            error,
            (
                LeaseLost,
                ScanCancelled,
                ScanAuthorizationLost,
                FilterConfigurationChanged,
            ),
        ):
            code, _message = error.code, error.message
        elif (
            isinstance(error, HTTPException)
            and isinstance(error.detail, dict)
            and error.detail.get("code") == "DOMAIN_CONTRIBUTION_DISABLED"
        ):
            code, _message = (
                "domain_contribution_disabled",
                "Catalogue contributions are disabled for an affected Data Domain; the current batch was rolled back.",
            )
        elif isinstance(error, ConnectorCancelledError):
            # Interrupting a provider read is the same cancelled worker outcome as stopping at a batch boundary.
            code, _message = (
                "worker_shutdown",
                "Worker stopped before metadata retrieval completed",
            )
        elif isinstance(error, SyncFailure):
            code, _message = error.code, str(error)
        elif isinstance(
            error,
            (ConnectorIdentityError, ConnectorTypeEvolutionError, ComparisonMismatch),
        ):
            code, _message = type(error).__name__, error.user_message
        elif isinstance(error, ConnectorError):
            from app.source_systems.scan_diagnostics import (
                exception_code,
                failure_message,
            )

            code = exception_code(error)
            _message = failure_message(code)
        elif isinstance(
            error, (EncryptionConfigurationError, CredentialDecryptionError)
        ):
            code, _message = (
                "credentials_unavailable",
                "Source credentials could not be decrypted",
            )
        elif isinstance(error, HTTPException):
            code, _message = (
                "quality_ingestion_rejected"
                if quality
                else "metamodel_validation_failed",
                "Quality evidence could not be ingested; verify catalog eligibility and contribution permissions."
                if quality
                else "Discovered metadata violates the configured metamodel",
            )
        else:
            code, _message = (
                "quality_scan_failed" if quality else "sync_failed",
                "Quality evidence collection failed"
                if quality
                else "Source metadata synchronization failed",
            )
        committed_status = None
        requeued = None
        try:
            with session_factory() as db, db.begin():
                run = fenced_run(db, lease, terminal=True, allow_stopped=True)
                if run.status == "running":
                    run.status = "cancelled" if code == "worker_shutdown" else "failed"
                    if (
                        code == "worker_shutdown"
                        and (run.scope_json or {}).get("unity_discovery_mode")
                        == "staged"
                    ):
                        # Graceful worker shutdown preserves queued, recoverable work instead of discarding checkpoints.
                        run.status = "queued"
                        run.error_code = run.error_message = None
                        run.completed_at = None
                        record_activity(
                            run,
                            "queued",
                            "Durable Unity scan retained; queued for worker recovery.",
                        )
                        requeued = SourceSystemSyncRunRead.model_validate(run)
                    else:
                        from app.source_systems.scan_diagnostics import (
                            failure_message,
                            safe_code,
                        )
                        from app.source_systems.scan_history import record_failure

                        run.error_code, run.error_message = (
                            code,
                            failure_message(code)
                            if safe_code(code) != "unknown_failure"
                            else _message,
                        )
                        run.inventory_complete = False
                        record_failure(db, run, code)
                        if context is not None and context.discovery_mode == "staged":
                            from app.unity_catalog.sync.staging_model import (
                                StagedDiscovery,
                            )

                            comparison_state = db.get(StagedDiscovery, run.id)
                            if (
                                comparison_state is not None
                                and comparison_state.comparison.get("mode")
                                not in (None, "off")
                            ):
                                comparison_state.comparison = {
                                    **comparison_state.comparison,
                                    "status": "failed",
                                    "error_code": code,
                                }
                        record_activity(
                            run,
                            "cancelled" if run.status == "cancelled" else "failed",
                            "Worker stopped safely."
                            if run.status == "cancelled"
                            else "Metadata scan failed; review scan history for diagnostics.",
                            level="error",
                        )
                        run.completed_at = run.heartbeat_at = database_now(db)
                        finish_receipt(db, run)
                    committed_status = run.status
        except LeaseLost:
            # Recovery/new ownership owns terminal state now; an old worker cannot overwrite it.
            emit_scan("scan.interrupted", logging.WARNING, reason_code="ownership_lost")
        except Exception as persistence_error:
            # The failed-state write did not acknowledge. Preserve the original exception chain for diagnosis.
            emit_scan(
                "scan.failure_persistence_error",
                logging.ERROR,
                error=persistence_error,
                error_type=type(persistence_error).__name__,
            )
            raise
        else:
            if committed_status == "failed":
                unexpected = not isinstance(
                    error,
                    (
                        LeaseLost,
                        ScanCancelled,
                        ScanAuthorizationLost,
                        ConnectorError,
                        HTTPException,
                        SyncFailure,
                        ComparisonMismatch,
                        EncryptionConfigurationError,
                        CredentialDecryptionError,
                    ),
                )
                emit_scan(
                    "scan.failed",
                    logging.ERROR,
                    status="failed",
                    reason_code=code,
                    error_type=type(error).__name__,
                    error=error if unexpected else None,
                )
            elif committed_status is not None:
                emit_scan("scan.interrupted", status=committed_status, reason_code=code)
            if requeued is not None:
                return requeued
    finally:
        # Error cleanup cannot conceal the original sanitized failure or authorize missing detection.
        if connector is not None:
            try:
                connector.close()
            except Exception:
                logger.warning(
                    "event=scan_resource_cleanup_failed run_id=%s", sync_run_id
                )
    with session_factory() as db:
        # Source deletion revokes ownership and removes the run while remote reads may still unwind.
        # Treat that cancellation as lost work rather than crashing the background worker.
        run = db.get(SourceSystemSyncRun, sync_run_id)
        if run is None:
            raise HTTPException(409, "Source job was removed by source system deletion")
        result = SourceSystemSyncRunRead.model_validate(run)
        return result
