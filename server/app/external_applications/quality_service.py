"""Trigger mapped Soda evidence collection without granting source administration."""

from urllib.parse import quote, unquote

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assets.model import Asset, AssetType
from app.audit.service import set_audit_actor
from app.authorization.principal import ApplicationPrincipal
from app.external_applications.quality_schemas import (
    ApplicationQualityScope,
    QualityMapping,
    QualityMappingPage,
    QualityScanJob,
    QualityScanSubmit,
)
from app.external_applications.scan_authorization import digest
from app.external_applications.scan_service import require_operation
from app.external_applications.service import current_application
from app.soda.configuration import SodaConnectionOptions
from app.soda.scan_service import CONFIGURATION_FIELDS, eligible_catalogs
from app.source_systems.model import (
    SourceSystem,
    SourceSystemConnection,
    SourceSystemSyncRun,
)
from app.source_systems.schemas import SourceSystemConnectionRead
from app.source_systems.sync_service import SyncFailure


def unavailable() -> HTTPException:
    return HTTPException(
        404,
        {
            "code": "QUALITY_SCOPE_UNAVAILABLE",
            "message": "Catalog quality scope is unavailable",
        },
    )


def _mappings(db: Session, domain_id: int) -> list[QualityMapping]:
    # Ownership filtering precedes pagination; unknown Soda datasources cannot establish a Data Domain.
    rows: list[QualityMapping] = []
    connections = db.execute(
        select(SourceSystem, SourceSystemConnection)
        .join(SourceSystemConnection)
        .where(
            SourceSystem.source_type == "soda",
            SourceSystem.is_active.is_(True),
            SourceSystem.is_deleting.is_(False),
            SourceSystemConnection.is_enabled.is_(True),
        )
        .order_by(SourceSystem.id)
    )
    for source, connection in connections:
        configuration = SourceSystemConnectionRead.model_validate(connection)
        options = configuration.connection_options_json
        if (
            not isinstance(options, SodaConnectionOptions)
            or not options.target_connections
        ):
            continue
        targets = db.scalars(
            select(SourceSystem)
            .join(SourceSystemConnection)
            .where(
                SourceSystem.id.in_(
                    [target.source_system_id for target in options.target_connections]
                ),
                SourceSystem.is_active.is_(True),
                SourceSystem.is_deleting.is_(False),
                SourceSystemConnection.is_enabled.is_(True),
                SourceSystemConnection.connector_type == "unity_catalog",
            )
            .order_by(SourceSystem.id)
        )
        available = eligible_catalogs(configuration, db)
        prefixes = {
            target.id: f"unity_catalog://{quote(target.code, safe='')}/"
            for target in targets
        }
        assets = db.scalars(
            select(Asset)
            .join(AssetType)
            .where(
                Asset.source_system_id.in_(prefixes),
                Asset.effective_domain_id == domain_id,
                Asset.status.in_(("active", "deprecated")),
                AssetType.code == "catalog",
            )
            .order_by(Asset.source_system_id, Asset.id)
        )
        for asset in assets:
            target_id = asset.source_system_id
            if target_id is None or target_id not in prefixes:
                continue
            prefix = prefixes[target_id]
            locator = asset.external_qualified_name or ""
            if (
                not locator.startswith(prefix)
                or "/" in locator[len(prefix) :]
                or not locator[len(prefix) :]
            ):
                continue
            identities = [
                identity
                for identity, catalog in available.items()
                if catalog.id == asset.id
            ]
            identity = identities[0] if len(identities) == 1 else None
            rows.append(
                QualityMapping(
                    catalog_name=unquote(locator[len(prefix) :]),
                    catalog_asset_id=asset.id,
                    source_system_id=source.id,
                    target_source_system_id=target_id,
                    datasource_id=identity,
                    datasource_name=options.datasource_names.get(identity)
                    if identity
                    else None,
                    status="included" if identity else "excluded",
                    label="Included in scans" if identity else "Excluded from scans",
                )
            )
    return rows


def list_mappings(
    db: Session, actor: ApplicationPrincipal, offset: int, limit: int
) -> QualityMappingPage:
    require_operation(db, actor, "data_quality_mapping_read")
    rows = _mappings(db, actor.domain_id)
    return QualityMappingPage(
        domain_id=actor.domain_id,
        items=rows[offset : offset + limit],
        total=len(rows),
        offset=offset,
        limit=limit,
    )


def _revision(db: Session, mapping: QualityMapping, *, lock: bool = False) -> str:
    # Credentials stay private; their version and current physical ownership bind the queued selection.
    target = db.get(
        SourceSystem,
        mapping.target_source_system_id,
        populate_existing=True,
        with_for_update={"of": SourceSystem} if lock else False,
    )
    asset = db.get(
        Asset,
        mapping.catalog_asset_id,
        populate_existing=True,
        with_for_update={"of": Asset} if lock else False,
    )
    connection = db.scalar(
        select(SourceSystemConnection)
        .where(SourceSystemConnection.source_system_id == mapping.source_system_id)
        .execution_options(populate_existing=True)
    )
    target_connection = db.scalar(
        select(SourceSystemConnection).where(
            SourceSystemConnection.source_system_id == mapping.target_source_system_id,
            SourceSystemConnection.is_enabled.is_(True),
            SourceSystemConnection.connector_type == "unity_catalog",
        )
    )
    if (
        target is None
        or asset is None
        or connection is None
        or target_connection is None
    ):
        raise unavailable()
    return digest(
        [
            mapping.model_dump(mode="json"),
            target.code,
            target.is_active,
            target.is_deleting,
            target.data_domain_id,
            asset.external_qualified_name,
            asset.resolve_domain_id(),
            asset.scan_eligible,
            asset.status,
            SourceSystemConnectionRead.model_validate(connection).model_dump(
                mode="json", include=CONFIGURATION_FIELDS
            ),
        ]
    )


def projection(
    run: SourceSystemSyncRun, scope: ApplicationQualityScope
) -> QualityScanJob:
    return QualityScanJob(
        id=run.id,
        status=run.status,
        status_url=f"/application/data-quality/scan-jobs/{run.id}",
        catalog_name=scope.catalog_name,
        catalog_asset_id=scope.catalog_asset_id,
        source_system_id=scope.source_system_id,
        target_source_system_id=scope.target_source_system_id,
        datasource_id=scope.datasource_id,
        queued_at=run.created_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        metrics=run.quality_metrics_json or {},
        error_code="QUALITY_SCAN_FAILED"
        if run.status == "failed"
        else "SCAN_CANCELLED"
        if run.status == "cancelled"
        else None,
    )


def submit(
    db: Session, actor: ApplicationPrincipal, data: QualityScanSubmit
) -> QualityScanJob:
    require_operation(db, actor, "data_quality_scan_submit")
    matches = [
        row
        for row in _mappings(db, actor.domain_id)
        if row.catalog_name == data.catalog_name
    ]
    if not matches:
        raise unavailable()
    if len(matches) != 1 or matches[0].datasource_id is None:
        raise HTTPException(
            409,
            {
                "code": "QUALITY_MAPPING_UNAVAILABLE",
                "message": "Catalog requires one eligible Soda datasource mapping",
            },
        )
    mapping = matches[0]
    try:
        # Match the worker's source-first lock order and repeat current credentials/ownership before enqueue.
        source = db.get(
            SourceSystem,
            mapping.source_system_id,
            populate_existing=True,
            with_for_update={"of": SourceSystem},
        )
        if source is None:
            raise unavailable()
        actor = require_operation(db, actor, "data_quality_scan_submit", lock=True)
        revision = _revision(db, mapping, lock=True)
        current = [
            row
            for row in _mappings(db, actor.domain_id)
            if row.catalog_name == data.catalog_name
        ]
        if current != [mapping]:
            raise unavailable()
        assert mapping.datasource_id is not None
        scope = ApplicationQualityScope(
            application_id=actor.application_id,
            credential_id=actor.credential_id,
            domain_id=actor.domain_id,
            catalog_asset_id=mapping.catalog_asset_id,
            catalog_name=mapping.catalog_name,
            source_system_id=mapping.source_system_id,
            target_source_system_id=mapping.target_source_system_id,
            datasource_id=mapping.datasource_id,
            scope_revision=revision,
        )
        from app.source_systems.jobs import enqueue_source_sync
        from app.source_systems.scan_logging import emit_scan, scan_identity

        set_audit_actor(db, actor)
        run = enqueue_source_sync(
            source,
            db,
            trigger_type="api",
            job_kind="quality",
            requested_scope=scope.model_dump(mode="json"),
            coalescing_authority={
                "kind": "external_application",
                "application_id": actor.application_id,
                "credential_id": actor.credential_id,
                "domain_id": actor.domain_id,
                "scope_revision": revision,
            },
        )
        result = projection(run, scope)
        identity = scan_identity(run)
        db.commit()
        emit_scan("scan.queued", status="queued", **identity)
        return result
    except Exception:
        db.rollback()
        raise


def _scope(run: SourceSystemSyncRun) -> ApplicationQualityScope:
    try:
        return ApplicationQualityScope.model_validate(run.scope_json)
    except ValidationError:
        raise unavailable() from None


def _authorized_mapping(
    db: Session, scope: ApplicationQualityScope, *, lock: bool = False
) -> None:
    matches = [
        row
        for row in _mappings(db, scope.domain_id)
        if row.catalog_asset_id == scope.catalog_asset_id
        and row.source_system_id == scope.source_system_id
        and row.datasource_id == scope.datasource_id
    ]
    if (
        len(matches) != 1
        or _revision(db, matches[0], lock=lock) != scope.scope_revision
    ):
        raise unavailable()


def read_job(db: Session, actor: ApplicationPrincipal, run_id: int) -> QualityScanJob:
    require_operation(db, actor, "data_quality_scan_job_read")
    run = db.get(SourceSystemSyncRun, run_id)
    if run is None or run.job_kind != "quality":
        raise unavailable()
    scope = _scope(run)
    if (
        scope.application_id != actor.application_id
        or scope.domain_id != actor.domain_id
    ):
        raise unavailable()
    _authorized_mapping(db, scope)
    return projection(run, scope)


def authorize_execution(
    db: Session, run: SourceSystemSyncRun
) -> ApplicationQualityScope | None:
    # Manual administrator scans remain unchanged; scoped jobs must never fall back to scanning all UUIDs.
    if run.scope_json is None:
        if run.trigger_type == "api" and run.requested_by_id is None:
            raise SyncFailure(
                "application_quality_authorization_changed",
                "Application quality scan scope is unavailable",
            )
        return None
    try:
        scope = _scope(run)
        if scope.source_system_id != run.source_system_id:
            raise unavailable()
        current_application(
            db,
            scope.application_id,
            scope.credential_id,
            scope.domain_id,
            {"data_quality_scan_submit"},
            lock=True,
        )
        _authorized_mapping(db, scope, lock=True)
        return scope
    except HTTPException:
        raise SyncFailure(
            "application_quality_authorization_changed",
            "Application quality scan authority or catalog mapping changed",
        ) from None
