"""Expose Soda integration operations through the existing HTTP contracts."""

from typing import Annotated

from fastapi import APIRouter, Path, Response

from app.authorization import policy
from app.core.dependencies import CurrentUser, DatabaseSession
from app.soda import catalog_scope as soda_catalog_scope
from app.soda import evidence as soda_evidence
from app.soda import mapping_removal as soda_mapping_removal
from app.soda import mapping_service as soda_service
from app.soda import reconciliation as soda_reconciliation
from app.soda import scan_service as soda_scan_service
from app.soda.schemas import (
    DataQualityAssetSodaEvidenceRead,
    SodaCatalogChoice,
    SodaCatalogMappingDraft,
    SodaCatalogMappingRead,
    SodaDatasourceOption,
    SodaImportPreview,
    SodaMappingRemoval,
    SodaMappingTestResult,
    SodaMetadataRequest,
    SodaReconciliationConfirm,
    SodaReconciliationPreview,
    SodaReconciliationPreviewRequest,
    SodaReconciliationResult,
    SodaUnityTarget,
)

# Parent routers retain their existing prefixes, tags and registration order.
router = APIRouter()
evidence_router = APIRouter()


@router.post(
    "/source-systems/soda/datasources", response_model=list[SodaDatasourceOption]
)
def soda_datasources(
    data: SodaMetadataRequest, db: DatabaseSession, current_user: CurrentUser
) -> list[SodaDatasourceOption]:
    return soda_service.list_datasources(data, db, current_user)


@router.get(
    "/source-systems/{system_id}/soda/datasources",
    response_model=list[SodaDatasourceOption],
)
def saved_soda_datasources(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> list[SodaDatasourceOption]:
    return soda_service.saved_datasources(system_id, db, current_user)


@router.get(
    "/source-systems/soda/target-connections", response_model=list[SodaUnityTarget]
)
def soda_unity_targets(
    db: DatabaseSession, current_user: CurrentUser
) -> list[SodaUnityTarget]:
    policy.require_admin(current_user)
    return soda_catalog_scope.unity_targets(db)


@router.get(
    "/source-systems/soda/target-connections/{target_id}/catalogs",
    response_model=list[SodaCatalogChoice],
)
def soda_target_catalogs(
    target_id: int, db: DatabaseSession, current_user: CurrentUser
) -> list[SodaCatalogChoice]:
    policy.require_admin(current_user)
    return soda_catalog_scope.choices(db, target_id)


@router.get(
    "/source-systems/{system_id}/soda/catalog-mapping",
    response_model=SodaCatalogMappingRead,
)
def soda_catalog_mapping(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> SodaCatalogMappingRead:
    return soda_service.read_catalog_mapping(system_id, db, current_user)


@router.post(
    "/source-systems/{system_id}/soda/catalog-mapping/test",
    response_model=SodaMappingTestResult,
)
def preview_soda_catalog_mapping(
    system_id: int,
    data: SodaCatalogMappingDraft,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SodaMappingTestResult:
    return soda_service.edit_catalog_mapping(
        system_id, data, db, current_user, save=False
    )


@router.put(
    "/source-systems/{system_id}/soda/catalog-mapping",
    response_model=SodaCatalogMappingRead,
)
def save_soda_catalog_mapping(
    system_id: int,
    data: SodaCatalogMappingDraft,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SodaCatalogMappingRead:
    return soda_service.edit_catalog_mapping(
        system_id, data, db, current_user, save=True
    )


@router.post(
    "/source-systems/{system_id}/soda/catalog-mapping/{datasource_id}/break",
    response_model=SodaCatalogMappingRead,
)
def break_soda_catalog_mapping(
    system_id: int,
    datasource_id: str,
    data: SodaMappingRemoval,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SodaCatalogMappingRead:
    return soda_mapping_removal.break_mapping(
        system_id, datasource_id, data, db, current_user
    )


@router.get(
    "/source-systems/{system_id}/soda/datasources/{datasource_id}/import-preview",
    response_model=SodaImportPreview,
)
def soda_import_preview(
    system_id: int,
    datasource_id: Annotated[str, Path(min_length=1, max_length=255)],
    db: DatabaseSession,
    current_user: CurrentUser,
    response: Response,
) -> SodaImportPreview:
    # Preview is live provider data and must not be cached in a shared response.
    response.headers["Cache-Control"] = "no-store"
    return soda_scan_service.preview_import(db, current_user, system_id, datasource_id)


@router.post(
    "/source-systems/{system_id}/soda/datasources/{datasource_id}/reconciliation/preview",
    response_model=SodaReconciliationPreview,
)
def soda_reconciliation_preview(
    system_id: int,
    datasource_id: Annotated[str, Path(min_length=1, max_length=255)],
    data: SodaReconciliationPreviewRequest,
    db: DatabaseSession,
    current_user: CurrentUser,
    response: Response,
) -> SodaReconciliationPreview:
    # Live and supplied inventories both produce read-only review results.
    response.headers["Cache-Control"] = "no-store"
    return soda_reconciliation.preview_reconciliation(
        db, current_user, system_id, datasource_id, data.snapshot_check_ids
    )


@router.post(
    "/source-systems/{system_id}/soda/datasources/{datasource_id}/reconciliation/retire",
    response_model=SodaReconciliationResult,
)
def soda_reconciliation_retire(
    system_id: int,
    datasource_id: Annotated[str, Path(min_length=1, max_length=255)],
    data: SodaReconciliationConfirm,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SodaReconciliationResult:
    # The server repeats the inventory read and checks the reviewed candidate set.
    return soda_reconciliation.retire_missing_checks(
        db, current_user, system_id, datasource_id, data.confirmation
    )


@evidence_router.get(
    "/assets/{asset_id}/soda-evidence",
    response_model=DataQualityAssetSodaEvidenceRead,
)
def read_asset_soda_evidence(
    asset_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
) -> DataQualityAssetSodaEvidenceRead:
    # Provider payloads are session-bound and must not be cached.
    response.headers["Cache-Control"] = "no-store"
    return soda_evidence.read_asset_soda_evidence(db, actor, asset_id)
