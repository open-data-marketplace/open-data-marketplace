"""Authorize and retain application requests around the existing source scan queue."""

from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from app.audit.context import AuditContext
from app.audit.scan_activity import scan_activity
from app.audit.service import set_audit_actor
from app.authorization.principal import ApplicationPrincipal
from app.connectors.models import DiscoveryScope
from app.external_applications.scan_authorization import (
    authorize_catalog,
    digest,
    unavailable,
)
from app.external_applications.scan_model import ApplicationCatalogScanRequest
from app.external_applications.scan_schemas import (
    CatalogScanCounts,
    CatalogScanJob,
    CatalogScanLineage,
    CatalogScanMetadata,
    CatalogScanReadiness,
    CatalogScanSubmit,
    ScanScopePage,
)
from app.external_applications.service import current_application
from app.source_systems.lineage_schemas import LineageOutcome
from app.source_systems.model import (
    SourceScanSubmission,
    SourceSystem,
    SourceSystemSyncRun,
)
from app.source_systems.telemetry import coordinated, coordination_metric


def require_operation(
    db: Session, actor: ApplicationPrincipal, permission: str, *, lock: bool = False
) -> ApplicationPrincipal:
    # Service entry points repeat the HTTP dependency's exact registration and credential boundary.
    return current_application(
        db,
        actor.application_id,
        actor.credential_id,
        actor.domain_id,
        {permission},
        lock=lock,
    )


def list_scope(
    db: Session, actor: ApplicationPrincipal, offset: int, limit: int
) -> ScanScopePage:
    # Never paginate or count hidden catalog names before applying the complete authorization predicate.
    require_operation(db, actor, "catalog_scan_scope_read")
    if offset < 0 or not 1 <= limit <= 100:
        raise HTTPException(422, "Invalid pagination")
    from app.external_applications.scan_scope import list_scope as persisted_scope

    return persisted_scope(db, actor.domain_id, offset, limit)


def _owned(
    db: Session, actor: ApplicationPrincipal, public_id: str, *, current: bool = False
) -> ApplicationCatalogScanRequest:
    # A public UUID or shared Data Domain never grants access to another application's job.
    statement = select(ApplicationCatalogScanRequest).where(
        ApplicationCatalogScanRequest.public_id == public_id,
        ApplicationCatalogScanRequest.application_id == actor.application_id,
        ApplicationCatalogScanRequest.original_domain_id == actor.domain_id,
    )
    receipt = db.scalar(statement.with_for_update() if current else statement)
    if receipt is None:
        raise unavailable()
    authorize_catalog(
        db, actor.domain_id, receipt.source_system_id, receipt.catalog_id, lock=current
    )
    return receipt


def projection(
    db: Session, receipt: ApplicationCatalogScanRequest, *, current: bool = False
) -> CatalogScanJob:
    # Build a fresh allowlist; raw provider errors, snapshots and execution leases are never serialized.
    run = (
        db.get(
            SourceSystemSyncRun,
            receipt.run_id,
            populate_existing=True,
            with_for_update=current,
        )
        if receipt.run_id
        else None
    )
    if run is None:
        # Tombstones retain consumed keys but disclose nothing about a deleted or reassigned scope.
        raise unavailable()
    lineage = LineageOutcome.model_validate(run.lineage_result or {})
    from app.unity_catalog.sync.generation_coverage import finalization_pending

    return CatalogScanJob(
        id=UUID(receipt.public_id),
        status=run.status,
        status_url=f"/application/catalog-scan-jobs/{receipt.public_id}",
        source_system_id=receipt.source_system_id,
        catalog_id=receipt.catalog_id,
        queued_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        metadata=CatalogScanMetadata(
            outcome=receipt.metadata_outcome,
            target_observed=receipt.target_observed,
            complete=receipt.metadata_complete,
            counts=CatalogScanCounts(
                **{key: getattr(run, key) for key in CatalogScanCounts.model_fields}
            ),
        ),
        lineage=CatalogScanLineage(
            status=lineage.status,
            complete=lineage.complete,
        ),
        readiness=CatalogScanReadiness(
            ready_for_publication_validation=receipt.metadata_complete
            and not finalization_pending(db, receipt.source_system_id)
            and run.status in {"succeeded", "partially_succeeded"},
            assessed_at=receipt.assessed_at,
        ),
        error_code="METADATA_SCAN_FAILED"
        if run.status == "failed"
        else "SCAN_CANCELLED"
        if run.status == "cancelled"
        else "METADATA_INCOMPLETE"
        if receipt.metadata_outcome == "partial"
        else None,
    )


def read_job(
    db: Session, actor: ApplicationPrincipal, public_id: str
) -> CatalogScanJob:
    # Polling rechecks current grants, original domain and current catalog visibility on every request.
    require_operation(db, actor, "catalog_scan_job_read")
    return projection(db, _owned(db, actor, public_id))


def _submission_receipt(
    db: Session, application_id: int, key_hash: str
) -> tuple[ApplicationCatalogScanRequest | None, SourceScanSubmission | None]:
    # Exact indexed, nonlocking reads discover the consumed key's Source without blocking its worker receipt.
    receipt = db.scalar(
        select(ApplicationCatalogScanRequest)
        .where(
            ApplicationCatalogScanRequest.application_id == application_id,
            ApplicationCatalogScanRequest.key_sha256 == key_hash,
        )
        .options(
            load_only(
                ApplicationCatalogScanRequest.id,
                ApplicationCatalogScanRequest.source_system_id,
            )
        )
        .execution_options(populate_existing=True)
    )
    alias = db.scalar(
        select(SourceScanSubmission)
        .where(
            SourceScanSubmission.key_namespace == f"application:{application_id}",
            SourceScanSubmission.key_sha256
            == digest(f"application:{application_id}:{key_hash}"),
        )
        .options(
            load_only(
                SourceScanSubmission.id,
                SourceScanSubmission.application_request_id,
                SourceScanSubmission.request_digest,
            )
        )
        .execution_options(populate_existing=True)
    )
    if alias is not None:
        # Coalesced keys and deletion tombstones retain their original canonical receipt and authorization boundary.
        receipt = db.scalar(
            select(ApplicationCatalogScanRequest)
            .where(
                ApplicationCatalogScanRequest.id == alias.application_request_id,
                ApplicationCatalogScanRequest.application_id == application_id,
            )
            .options(
                load_only(
                    ApplicationCatalogScanRequest.id,
                    ApplicationCatalogScanRequest.source_system_id,
                )
            )
            .execution_options(populate_existing=True)
        )
        if receipt is None:
            raise unavailable()
    return receipt, alias


def _lock_submission(
    db: Session, actor: ApplicationPrincipal, requested_source_id: int, key_hash: str
) -> tuple[
    ApplicationPrincipal,
    ApplicationCatalogScanRequest | None,
    SourceScanSubmission | None,
]:
    # A consumed key locks its original Source, not the conflicting payload's Source, before application/receipt locks.
    for _ in range(2):
        receipt, _alias = _submission_receipt(db, actor.application_id, key_hash)
        source_id = (
            receipt.source_system_id if receipt is not None else requested_source_id
        )
        db.get(
            SourceSystem,
            source_id,
            with_for_update={"of": SourceSystem},
            populate_existing=True,
        )
        actor = require_operation(db, actor, "catalog_scan_submit", lock=True)
        receipt, alias = _submission_receipt(db, actor.application_id, key_hash)
        if receipt is not None:
            if receipt.source_system_id != source_id:
                # A concurrent first submission won while we waited. Release all locks before retargeting once.
                db.rollback()
                continue
            receipt = db.get_one(
                ApplicationCatalogScanRequest,
                receipt.id,
                with_for_update=True,
                populate_existing=True,
            )
            if receipt.source_system_id != source_id:
                # Unexpected external mutation must not leave a receipt locked under another Source's authority.
                db.rollback()
                continue
        return actor, receipt, alias
    # Keys never change Source after creation; repeated retargeting contradicts the durable request contract.
    raise RuntimeError("Application scan key changed Source while acquiring ownership")


def submit(
    db: Session, actor: ApplicationPrincipal, data: CatalogScanSubmit, key: str
) -> tuple[CatalogScanJob, bool]:
    # Source-first locking preserves worker/configuration ordering; the application row serializes retry keys.
    require_operation(db, actor, "catalog_scan_submit")
    if not key.strip() or len(key) > 128:
        raise HTTPException(
            422,
            {
                "code": "IDEMPOTENCY_KEY",
                "message": "Provide a nonblank Idempotency-Key of at most 128 characters",
            },
        )
    try:
        key_hash, request_hash = digest(key), digest(data.model_dump(mode="json"))
        actor, receipt, alias = _lock_submission(
            db, actor, data.source_system_id, key_hash
        )
        if receipt is not None:
            # Consumed keys must not disclose a formerly authorized job after domain reassignment or scope revocation.
            if receipt.original_domain_id != actor.domain_id:
                raise unavailable()
            authorize_catalog(
                db, actor.domain_id, receipt.source_system_id, receipt.catalog_id
            )
            if (
                alias.request_digest if alias else receipt.request_sha256
            ) != request_hash:
                raise HTTPException(
                    409,
                    {
                        "code": "IDEMPOTENCY_CONFLICT",
                        "message": "This key was used for another request",
                    },
                )
            # The winner may have committed after authentication opened a MySQL snapshot.
            owned = _owned(db, actor, receipt.public_id, current=True)
            result = projection(db, owned, current=True).model_copy(
                update={
                    "submission_id": alias.id if alias else None,
                    "submission_outcome": "replayed",
                    "submission_message": f"This submission was already accepted — request #{owned.public_id}.",
                }
            )
            db.commit()
            return result, result.status in {"queued", "running"}
        authorized = authorize_catalog(
            db, actor.domain_id, data.source_system_id, data.catalog_id, lock=True
        )
        if data.expected_scope_revision != authorized.revision:
            raise HTTPException(
                409,
                {
                    "code": "SCAN_SCOPE_CHANGED",
                    "message": "Retrieve the authorized catalog scope again",
                },
            )
        from app.source_systems.jobs import enqueue_source_sync
        from app.source_systems.scan_logging import emit_scan, scan_identity

        set_audit_actor(db, actor)
        # Sharing is confined to the same credential and exact live authorization snapshot.
        run = enqueue_source_sync(
            authorized.source,
            db,
            trigger_type="api",
            request_key=f"application:{actor.application_id}:{key_hash}",
            submission_namespace=f"application:{actor.application_id}",
            submission_intent=request_hash,
            coalescing_authority={
                "kind": "external_application",
                "application_id": actor.application_id,
                "credential_id": actor.credential_id,
                "domain_id": actor.domain_id,
                "scope_revision": authorized.revision,
                "inputs": authorized.inputs,
            },
            requested_scope=DiscoveryScope(
                catalogs=(authorized.catalog.name,)
            ).model_dump(mode="json"),
        )
        if run.submission_outcome == "coalesced":
            receipt = db.scalars(
                select(ApplicationCatalogScanRequest).where(
                    ApplicationCatalogScanRequest.run_id == run.id,
                    ApplicationCatalogScanRequest.application_id
                    == actor.application_id,
                    ApplicationCatalogScanRequest.credential_id == actor.credential_id,
                )
            ).one()
            _link_submission(db, run, receipt)
            result = projection(db, receipt).model_copy(
                update={
                    "submission_id": run.submission_id,
                    "submission_outcome": "coalesced",
                    "submission_message": f"An equivalent scan is already queued — request #{receipt.public_id}.",
                }
            )
            db.commit()
            return result, True
        receipt = ApplicationCatalogScanRequest(
            public_id=str(uuid4()),
            application_id=actor.application_id,
            original_domain_id=actor.domain_id,
            credential_id=actor.credential_id,
            source_system_id=authorized.source.id,
            catalog_id=authorized.catalog.id,
            catalog_name=authorized.catalog.name,
            qualified_name=authorized.catalog.qualified_name,
            provider_identity=authorized.catalog.external_id,
            scope_revision=authorized.revision,
            authorization_inputs=authorized.inputs,
            key_sha256=key_hash,
            request_sha256=request_hash,
            run_id=run.id,
        )
        db.add(receipt)
        db.flush()
        _link_submission(db, run, receipt)
        result = projection(db, receipt).model_copy(
            update={
                "submission_id": run.submission_id,
                "submission_outcome": "created",
                "submission_message": f"Scan queued — request #{receipt.public_id}.",
            }
        )
        identity = scan_identity(run)
        db.commit()
        emit_scan("scan.queued", status="queued", **identity)
        return result, True
    except Exception:
        # A busy rejection, failed response construction or commit must never consume a retry key.
        db.rollback()
        raise


def _link_submission(
    db: Session, run: SourceSystemSyncRun, receipt: ApplicationCatalogScanRequest
) -> None:
    # Keep every consumed key attached to its durable public receipt even if Source deletion clears run_id.
    if run.submission_id is None:
        raise RuntimeError("Accepted application scan lacks submission evidence")
    with scan_activity(db):
        db.get_one(
            SourceScanSubmission, run.submission_id
        ).application_request_id = receipt.id


class ScanAuthorizationLost(Exception):
    # Fixed diagnostic text cannot reveal another domain, hidden object or private provider payload.
    code = "application_scan_authorization_changed"
    message = "Application scan authorization or catalog identity changed; request a source-managed scan if needed"


def execution_receipt(db: Session, run_id: int) -> ApplicationCatalogScanRequest | None:
    # Runs without an application receipt retain their established manual/scheduled behavior.
    if db.info.get("application_scan_without_receipt") == run_id:
        return None
    cached = db.info.get("application_scan_receipt")
    if isinstance(cached, ApplicationCatalogScanRequest) and cached.run_id == run_id:
        receipt = cached
    else:
        receipt = db.scalar(
            select(ApplicationCatalogScanRequest)
            .where(ApplicationCatalogScanRequest.run_id == run_id)
            .with_for_update()
        )
        if receipt is None:
            db.info["application_scan_without_receipt"] = run_id
        else:
            # Ownership inputs are immutable after atomic enqueue; live grants/credentials are still reread at every fence.
            db.info["application_scan_receipt"] = receipt
    # Claims and safe worker units retain scanner attribution with the originating request correlation.
    context = db.info.get("audit_context")
    if (
        receipt is not None
        and isinstance(context, AuditContext)
        and context.actor_kind == "system"
    ):
        db.info["audit_context"] = replace(
            context,
            correlation_id=receipt.public_id,
            references=(("application_scan_request", receipt.public_id),),
        )
    return receipt


@coordinated("authorization")
def authorize_execution(
    db: Session, run_id: int
) -> ApplicationCatalogScanRequest | None:
    # Called by the existing lease fence at safe boundaries and immediately before committing metadata.
    receipt = execution_receipt(db, run_id)
    if receipt is None:
        coordination_metric("authorization_without_application")
        return None
    coordination_metric("authorization_application_checks")
    try:
        current_application(
            db,
            receipt.application_id,
            receipt.credential_id,
            receipt.original_domain_id,
            {"catalog_scan_submit"},
            lock=True,
        )
        authorized = authorize_catalog(
            db,
            receipt.original_domain_id,
            receipt.source_system_id,
            receipt.catalog_id,
            lock=True,
        )
        if authorized.revision != receipt.scope_revision:
            raise unavailable()
        run = db.get_one(SourceSystemSyncRun, run_id)
        if run.status == "running" and receipt.metadata_outcome == "queued":
            receipt.metadata_outcome = "running"
        stored = run.scope_json or {}
        scope = DiscoveryScope.model_validate(stored.get("requested", stored))
        if (
            scope != DiscoveryScope(catalogs=(receipt.catalog_name,))
            or run.scan_policy_id != authorized.policy.id
        ):
            raise unavailable()
        if (run.mapping_snapshot or {}) != authorized.inputs["mapping"]:
            raise unavailable()
    except HTTPException:
        raise ScanAuthorizationLost() from None
    return receipt


def finish_receipt(
    db: Session, run: SourceSystemSyncRun, *, complete: bool = False
) -> None:
    # Metadata outcome is recorded in the same transaction as scanner receipts and terminal run status.
    receipt = execution_receipt(db, run.id)
    if receipt is None:
        return
    receipt.metadata_complete = (
        complete
        and receipt.target_observed
        and run.status in {"succeeded", "partially_succeeded"}
    )
    receipt.metadata_outcome = (
        "complete"
        if receipt.metadata_complete
        else "failed"
        if run.status == "failed"
        else "cancelled"
        if run.status == "cancelled"
        else "partial"
    )
    receipt.assessed_at = datetime.now(UTC).replace(tzinfo=None)
    receipt.terminal_receipt = {
        "status": run.status,
        "metadata_outcome": receipt.metadata_outcome,
        "metadata_complete": receipt.metadata_complete,
        "counts": {key: getattr(run, key) for key in CatalogScanCounts.model_fields},
    }


def tombstone_source(db: Session, source_id: int) -> None:
    # Source removal retains consumed retry keys while making historical jobs unavailable to applications.
    for receipt in db.scalars(
        select(ApplicationCatalogScanRequest)
        .where(ApplicationCatalogScanRequest.source_system_id == source_id)
        .with_for_update()
    ):
        receipt.metadata_complete = False
        receipt.metadata_outcome = "cancelled"
        receipt.assessed_at = datetime.now(UTC).replace(tzinfo=None)
        receipt.terminal_receipt = {"status": "cancelled", "code": "SOURCE_UNAVAILABLE"}
