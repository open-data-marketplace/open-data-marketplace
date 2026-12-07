from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status

from app.application_domains.scope import owner_domain_ids
from app.authorization import policy
from app.connectors.models import ConnectionTestResult
from app.core.dependencies import CurrentUser, DatabaseSession
from app.soda.router import router as soda_router
from app.source_systems import (
    deletion_service,
    operations_service,
    public_service,
    service,
)
from app.source_systems.access import can_operate_source_system
from app.source_systems.move_router import router as move_router
from app.source_systems.operations_router import router as operations_router
from app.source_systems.overview_service import read_overview
from app.source_systems.queue_router import router as queue_router
from app.source_systems.scan_history_router import router as scan_history_router
from app.source_systems.schemas import (
    Code,
    PublicSourceSystemDetailRead,
    SourceRelationshipCountRead,
    SourceSystemCodeAvailability,
    SourceSystemConnectionTest,
    SourceSystemCreate,
    SourceSystemDetailRead,
    SourceSystemFilterOptions,
    SourceSystemHostCheck,
    SourceSystemHostCheckResult,
    SourceSystemManagementOptions,
    SourceSystemOverviewRead,
    SourceSystemPageResponse,
    SourceSystemRead,
    SourceSystemSortKey,
    SourceSystemUpdate,
)
from app.unity_catalog.lineage.router import router as lineage_operations_router
from app.unity_catalog.marketplace_catalogs import router as marketplace_catalog_router
from app.unity_catalog.runtime_router import router as runtime_lineage_router
from app.unity_catalog.sql_warehouse.router import router as sql_warehouse_router

router = APIRouter()
router.include_router(scan_history_router)
router.include_router(queue_router)
router.include_router(move_router)
router.include_router(operations_router)
router.include_router(marketplace_catalog_router)

router.include_router(sql_warehouse_router)
router.include_router(lineage_operations_router)


# Soda retains its existing position before general Source System routes.
router.include_router(soda_router)


@router.post("/source-systems/connection/test", response_model=ConnectionTestResult)
def test_draft_connection(
    data: SourceSystemConnectionTest,
    current_user: CurrentUser,
    db: DatabaseSession,
    catalog: Annotated[str | None, Query(min_length=1, max_length=255)] = None,
    warehouse_discovery: Literal["optional", "required"] | None = None,
) -> ConnectionTestResult:
    """Source managers may test unsaved configuration; no records or secrets are stored."""
    return operations_service.test_draft_connection(
        data, current_user, db, catalog, warehouse_discovery=warehouse_discovery
    )


@router.get("/source-systems", response_model=SourceSystemPageResponse)
def list_source_systems(
    db: DatabaseSession,
    current_user: CurrentUser,
    search: Annotated[str, Query(max_length=255)] = "",
    source_types: Annotated[list[str] | None, Query()] = None,
    environments: Annotated[list[str] | None, Query()] = None,
    active: bool | None = None,
    managed: bool = False,
    data_domain_id: Annotated[
        Annotated[int, Query(gt=0)] | Literal["null"] | None,
        Query(
            description="Omit for all systems; use null for Enterprise Shared Capability or a positive data-domain ID."
        ),
    ] = None,
    application_domain_id: Annotated[
        Annotated[int, Query(gt=0)] | Literal["null"] | None,
        Query(
            description="Omit for all systems; use null for No Application Domain or a positive application-domain ID."
        ),
    ] = None,
    sort_by: SourceSystemSortKey = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> SourceSystemPageResponse:
    return service.list_source_systems(
        db,
        search=search,
        source_types=source_types,
        environments=environments,
        active=active,
        managed_domain_ids=owner_domain_ids(db, current_user)
        if managed and not policy.is_admin(current_user)
        else None,
        filter_group_user_id=current_user.id if managed else None,
        data_domain_id=data_domain_id,
        application_domain_id=application_domain_id,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
    )


@router.get("/source-systems/filter-options", response_model=SourceSystemFilterOptions)
def read_filter_options(
    db: DatabaseSession, current_user: CurrentUser
) -> SourceSystemFilterOptions:
    return service.read_filter_options(db)


@router.get(
    "/source-systems/management-options", response_model=SourceSystemManagementOptions
)
def source_management_options(
    db: DatabaseSession, current_user: CurrentUser
) -> SourceSystemManagementOptions:
    # Place management choices before the source identity route and recompute them on each request.
    return service.source_management_options(db, current_user)


@router.get(
    "/source-systems/code-availability", response_model=SourceSystemCodeAvailability
)
def check_source_code(
    db: DatabaseSession,
    current_user: CurrentUser,
    code: Annotated[Code, Query()],
    system_id: Annotated[int | None, Query(gt=0)] = None,
) -> SourceSystemCodeAvailability:
    """Validate global code availability before enabling setup save; writes still enforce uniqueness."""
    return service.check_source_code(code, system_id, db, current_user)


@router.post("/source-systems/host-check", response_model=SourceSystemHostCheckResult)
def check_source_host(
    data: SourceSystemHostCheck,
    db: DatabaseSession,
    current_user: CurrentUser,
    response: Response,
) -> SourceSystemHostCheckResult:
    # Keep infrastructure addresses out of URL parameters and return only whether one is in use.
    response.headers["Cache-Control"] = "no-store"
    return SourceSystemHostCheckResult(
        already_registered=service.is_source_host_registered(
            data.host, db, current_user
        )
    )


@router.get(
    "/source-systems/{system_id}",
    response_model=SourceSystemDetailRead | PublicSourceSystemDetailRead,
)
def read_source_system(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    include_relationship_count: bool = True,
) -> SourceSystemDetailRead | PublicSourceSystemDetailRead:
    # Keep the Source System in the session identity map for the inventory reads after authorization.
    system = service.get_source_system(system_id, db)
    if not can_operate_source_system(db, current_user, system):
        return public_service.read_detail(
            system_id, db, include_relationship_count=include_relationship_count
        )
    return service.read_source_system_detail(
        system_id, db, include_relationship_count=include_relationship_count
    )


@router.get(
    "/source-systems/{system_id}/overview", response_model=SourceSystemOverviewRead
)
def source_overview(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
) -> SourceSystemOverviewRead:
    # Source catalogue readers receive safe summary facts, never scan configuration.
    system = service.get_source_system(system_id, db)
    return read_overview(
        system_id,
        days,
        db,
        catalogue_only=not can_operate_source_system(db, current_user, system),
    )


@router.post(
    "/source-systems",
    response_model=SourceSystemRead,
    status_code=status.HTTP_201_CREATED,
)
def create_source_system(
    data: SourceSystemCreate, db: DatabaseSession, current_user: CurrentUser
) -> SourceSystemRead:
    return service.create_source_system(data, db, current_user)


@router.patch("/source-systems/{system_id}", response_model=SourceSystemRead)
def update_source_system(
    system_id: int,
    data: SourceSystemUpdate,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> SourceSystemRead:
    return service.update_source_system(system_id, data, db, current_user)


@router.delete("/source-systems/{system_id}", response_model=SourceSystemRead)
def deactivate_source_system(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> SourceSystemRead:
    return service.deactivate_source_system(system_id, db, current_user)


@router.delete("/source-systems/{system_id}/permanent", status_code=204)
def delete_source_system(
    system_id: int,
    db: DatabaseSession,
    current_user: CurrentUser,
    retain_assets: bool = False,
) -> None:
    # Administrators explicitly remove the source catalogue; ordinary DELETE retains deactivation.
    deletion_service.delete_source_system(
        system_id, db, current_user, retain_assets=retain_assets
    )


@router.get(
    "/source-systems/{system_id}/relationship-count",
    response_model=SourceRelationshipCountRead,
)
def read_relationship_count(
    system_id: int, db: DatabaseSession, current_user: CurrentUser
) -> SourceRelationshipCountRead:
    # Catalogue readers retain the same authorization as source detail; no management rights are granted here.
    return service.read_relationship_count(system_id, db)


# Runtime checks share the Source configuration authorization boundary.

router.include_router(runtime_lineage_router)
