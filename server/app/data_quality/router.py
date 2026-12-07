"""Public catalogue quality reads and authenticated quality management."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import PositiveInt

from app.assets.model import AssetStatus
from app.authorization import policy
from app.authorization.authentication import CurrentPrincipal
from app.authorization.principal import AgentPrincipal
from app.core.dependencies import CatalogueReader, CurrentUser, DatabaseSession
from app.data_quality import datasets, service
from app.data_quality.hierarchy import read_asset_aggregate
from app.data_quality.model import (
    DataQualityCheckSeverity,
    DataQualityCheckStatus,
    DataQualityExecutionStatus,
    DataQualityRagStatus,
)
from app.data_quality.schemas import (
    DataQualityAssessmentPage,
    DataQualityAssessmentRead,
    DataQualityAssetAggregate,
    DataQualityAssetSummary,
    DataQualityCheckCreate,
    DataQualityCheckPage,
    DataQualityCheckRead,
    DataQualityCheckSort,
    DataQualityCheckTrends,
    DataQualityCheckUpdate,
    DataQualityDatasetOwnerPage,
    DataQualityDatasetPage,
    DataQualityDomainOverviewPage,
    DataQualityExecutionCreate,
    DataQualityExecutionPage,
    DataQualityExecutionRead,
    DataQualityExecutionUpdate,
    DataQualityOverviewPage,
    DataQualityOverviewSummary,
    DataQualityProductAssessment,
    DataQualityResultPage,
    DataQualityResultRead,
    DataQualityScoreDetails,
    DataQualityTrend,
    PublicDataQualityAssetSummary,
    PublicDataQualityCheck,
    PublicDataQualityCheckPage,
    PublicDataQualityCheckTrends,
    PublicDataQualityExecution,
    PublicDataQualityExecutionPage,
    PublicDataQualityResult,
    PublicDataQualityResultPage,
    PublicDataQualityScoreDetails,
)
from app.discovery.catalogue import PublicCatalogue
from app.discovery.visibility import PublicVisibility
from app.external_agents.permissions import require_tool
from app.soda.router import evidence_router as soda_evidence_router


def quality_read_headers(response: Response) -> None:
    # Quality responses must not survive changes to deployment mode or the visitor's session.
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(prefix="/data-quality", tags=["Data Quality"])
read_router = APIRouter(
    tags=["Data Quality"],
    dependencies=[Depends(quality_read_headers)],
)
asset_router = APIRouter(
    tags=["Data Quality"], dependencies=[Depends(quality_read_headers)]
)
PageOffset = Annotated[int, Query(ge=0)]
PageLimit = Annotated[int, Query(ge=1, le=100)]


@read_router.get("/datasets", response_model=DataQualityDatasetPage)
def list_datasets(
    db: DatabaseSession,
    actor: CatalogueReader,
    search: Annotated[str, Query(max_length=255)] = "",
    quality_status: Literal["healthy", "needs_attention", "critical", "not_assessed"]
    | None = None,
    data_domain_id: Annotated[int | None, Query(gt=0)] = None,
    data_domain_ids: Annotated[list[PositiveInt] | None, Query()] = None,
    source_system_id: Annotated[int | None, Query(gt=0)] = None,
    owner_id: Annotated[int | None, Query(gt=0)] = None,
    sort_by: Literal["name", "last_scan_at"] = "last_scan_at",
    sort_direction: Literal["asc", "desc"] = "desc",
    offset: PageOffset = 0,
    limit: PageLimit = 25,
) -> DataQualityDatasetPage:
    # Catalogue visitors share bounded reads but anonymous visitors cannot search paths.
    return datasets.list_datasets(
        db,
        search=search,
        quality_status=quality_status,
        data_domain_id=data_domain_id,
        data_domain_ids=data_domain_ids,
        source_system_id=source_system_id,
        owner_id=owner_id,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
        include_qualified_name=actor is not None,
    )


@read_router.get("/datasets/owners", response_model=DataQualityDatasetOwnerPage)
def list_dataset_owners(
    db: DatabaseSession,
    actor: CatalogueReader,
    search: Annotated[str, Query(max_length=255)] = "",
    owner_id: Annotated[int | None, Query(gt=0)] = None,
    offset: PageOffset = 0,
    limit: PageLimit = 25,
) -> DataQualityDatasetOwnerPage:
    # Owner hydration and search expose only the Table inventory's safe person identities.
    return datasets.list_owners(
        db, search=search, owner_id=owner_id, offset=offset, limit=limit
    )


@asset_router.get(
    "/assets/{asset_id}/data-quality/aggregate",
    response_model=DataQualityAssetAggregate,
)
def read_hierarchical_quality(
    asset_id: int,
    db: DatabaseSession,
    actor: CatalogueReader,
    offset: PageOffset = 0,
    limit: PageLimit = 10,
) -> DataQualityAssetAggregate:
    return read_asset_aggregate(db, asset_id, offset=offset, limit=limit)


@read_router.get(
    "/assets/{asset_id}/score-details",
    response_model=DataQualityScoreDetails | PublicDataQualityScoreDetails,
)
def read_score_details(
    asset_id: int,
    db: DatabaseSession,
    actor: CatalogueReader,
    offset: PageOffset = 0,
    limit: Annotated[int, Query(ge=1, le=5)] = 5,
) -> DataQualityScoreDetails | PublicDataQualityScoreDetails:
    details = service.read_score_details(db, asset_id, offset=offset, limit=limit)
    return (
        PublicDataQualityScoreDetails.model_validate(details)
        if actor is None
        else details
    )


# Keep live provider evidence under the existing authenticated Quality URL.
router.include_router(soda_evidence_router)


@read_router.get(
    "/checks", response_model=DataQualityCheckPage | PublicDataQualityCheckPage
)
def list_checks(
    db: DatabaseSession,
    actor: CatalogueReader,
    asset_id: Annotated[int | None, Query(gt=0)] = None,
    include_descendants: bool = False,
    check_level: Literal["direct", "column"] | None = None,
    source_system_id: Annotated[int | None, Query(gt=0)] = None,
    data_domain_id: Annotated[int | None, Query(gt=0)] = None,
    data_domain_ids: Annotated[list[PositiveInt] | None, Query()] = None,
    asset_type_id: Annotated[int | None, Query(gt=0)] = None,
    check_type: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    provider: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    severity: DataQualityCheckSeverity | None = None,
    check_status: Annotated[
        DataQualityCheckStatus | None, Query(alias="status")
    ] = None,
    latest_outcome: Literal["pass", "warn", "fail", "error", "not_evaluated"]
    | None = None,
    search: Annotated[str, Query(max_length=255)] = "",
    sort_by: DataQualityCheckSort = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: PageOffset = 0,
    limit: PageLimit = 25,
) -> DataQualityCheckPage | PublicDataQualityCheckPage:
    page = service.list_checks(
        db,
        asset_id=asset_id,
        include_descendants=include_descendants,
        check_level=check_level,
        source_system_id=source_system_id,
        data_domain_id=data_domain_id,
        data_domain_ids=data_domain_ids,
        asset_type_id=asset_type_id,
        check_type=check_type,
        include_qualified_name=actor is not None,
        provider=provider if actor is not None else None,
        severity=severity,
        status=check_status,
        latest_outcome=latest_outcome,
        search=search,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
    )
    # Guests receive the explicit catalogue projection.
    return PublicDataQualityCheckPage.model_validate(page) if actor is None else page


@read_router.get(
    "/checks/trends",
    response_model=DataQualityCheckTrends | PublicDataQualityCheckTrends,
)
def read_check_trends(
    db: DatabaseSession,
    actor: CatalogueReader,
    check_ids: Annotated[list[int], Query(min_length=1, max_length=100)],
    days: Annotated[int, Query(ge=1, le=90)] = 30,
    recent_limit: Annotated[int | None, Query(ge=1, le=8)] = None,
) -> DataQualityCheckTrends | PublicDataQualityCheckTrends:
    if any(identity <= 0 for identity in check_ids):
        raise HTTPException(422, "Check IDs must be positive")
    page = service.read_check_trends(db, check_ids, days, recent_limit=recent_limit)
    # Guests receive the explicit catalogue projection.
    return PublicDataQualityCheckTrends.model_validate(page) if actor is None else page


@read_router.get(
    "/checks/{check_id}", response_model=DataQualityCheckRead | PublicDataQualityCheck
)
def read_check(
    check_id: int, db: DatabaseSession, actor: CatalogueReader
) -> DataQualityCheckRead | PublicDataQualityCheck:
    page = service.read_check(db, check_id)
    # Guests receive the explicit catalogue projection.
    return PublicDataQualityCheck.model_validate(page) if actor is None else page


@router.post(
    "/checks",
    response_model=DataQualityCheckRead,
    status_code=status.HTTP_201_CREATED,
)
def create_check(
    data: DataQualityCheckCreate, db: DatabaseSession, actor: CurrentUser
) -> DataQualityCheckRead:
    return service.create_check(db, actor, data)


@router.patch("/checks/{check_id}", response_model=DataQualityCheckRead)
def update_check(
    check_id: int,
    data: DataQualityCheckUpdate,
    db: DatabaseSession,
    actor: CurrentUser,
) -> DataQualityCheckRead:
    return service.update_check(db, actor, check_id, data)


@router.delete("/checks/{check_id}", response_model=None)
def delete_check(
    check_id: int, db: DatabaseSession, actor: CurrentUser
) -> Response | DataQualityCheckRead:
    result = service.delete_check(db, actor, check_id)
    if result is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    return result


@read_router.get(
    "/executions",
    response_model=DataQualityExecutionPage | PublicDataQualityExecutionPage,
)
def list_executions(
    db: DatabaseSession,
    actor: CatalogueReader,
    asset_id: Annotated[int | None, Query(gt=0)] = None,
    include_descendants: bool = False,
    provider: Annotated[str | None, Query(min_length=1, max_length=50)] = None,
    execution_status: DataQualityExecutionStatus | None = None,
    offset: PageOffset = 0,
    limit: PageLimit = 25,
) -> DataQualityExecutionPage | PublicDataQualityExecutionPage:
    page = service.list_executions(
        db,
        asset_id=asset_id,
        include_descendants=include_descendants,
        provider=provider if actor is not None else None,
        execution_status=execution_status,
        offset=offset,
        limit=limit,
    )
    # Guests receive the explicit catalogue projection.
    return (
        PublicDataQualityExecutionPage.model_validate(page) if actor is None else page
    )


@read_router.get(
    "/executions/{execution_id}",
    response_model=DataQualityExecutionRead | PublicDataQualityExecution,
)
def read_execution(
    execution_id: int, db: DatabaseSession, actor: CatalogueReader
) -> DataQualityExecutionRead | PublicDataQualityExecution:
    page = service.read_execution(db, execution_id)
    # Guests receive the explicit catalogue projection.
    return PublicDataQualityExecution.model_validate(page) if actor is None else page


@router.post(
    "/executions",
    response_model=DataQualityExecutionRead,
    status_code=status.HTTP_201_CREATED,
)
def ingest_execution(
    data: DataQualityExecutionCreate,
    db: DatabaseSession,
    actor: CurrentPrincipal,
) -> DataQualityExecutionRead:
    if not policy.is_admin(actor):
        if not isinstance(actor, AgentPrincipal):
            raise HTTPException(
                403, "Privileged Data Quality ingestion access is required"
            )
        require_tool(actor, "data_quality", "ingest")
    return service.create_execution(db, actor, data)


@router.patch("/executions/{execution_id}", response_model=DataQualityExecutionRead)
def update_execution(
    execution_id: int,
    data: DataQualityExecutionUpdate,
    db: DatabaseSession,
    actor: CurrentUser,
) -> DataQualityExecutionRead:
    if not policy.is_admin(actor):
        raise HTTPException(403, "Only admins can update execution status")
    return service.update_execution(db, actor, execution_id, data)


@read_router.get(
    "/checks/{check_id}/results",
    response_model=DataQualityResultPage | PublicDataQualityResultPage,
)
def list_check_results(
    check_id: int,
    db: DatabaseSession,
    actor: CatalogueReader,
    offset: PageOffset = 0,
    limit: PageLimit = 25,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    sort_direction: Literal["asc", "desc"] = "desc",
) -> DataQualityResultPage | PublicDataQualityResultPage:
    if (
        from_date is not None
        and to_date is not None
        and from_date.replace(tzinfo=from_date.tzinfo or UTC)
        > to_date.replace(tzinfo=to_date.tzinfo or UTC)
    ):
        raise HTTPException(422, "from_date must not be after to_date")
    items, total = service.list_check_results(
        db,
        check_id,
        offset=offset,
        limit=limit,
        from_date=from_date,
        to_date=to_date,
        sort_direction=sort_direction,
    )
    page = DataQualityResultPage(items=items, total=total, offset=offset, limit=limit)
    # Guests receive the explicit catalogue projection.
    return PublicDataQualityResultPage.model_validate(page) if actor is None else page


@read_router.get(
    "/results/{result_id}",
    response_model=DataQualityResultRead | PublicDataQualityResult,
)
def read_result(
    result_id: int, db: DatabaseSession, actor: CatalogueReader
) -> DataQualityResultRead | PublicDataQualityResult:
    page = service.read_result(db, result_id)
    # Guests receive the explicit catalogue projection.
    return PublicDataQualityResult.model_validate(page) if actor is None else page


@read_router.get(
    "/assets/{asset_id}/assessment",
    response_model=DataQualityAssessmentRead | None,
)
def read_asset_assessment(
    asset_id: int, db: DatabaseSession, actor: CatalogueReader
) -> DataQualityAssessmentRead | None:
    return service.read_current_assessment(db, asset_id)


@read_router.get("/assets/{asset_id}/history", response_model=DataQualityAssessmentPage)
def read_asset_assessment_history(
    asset_id: int,
    db: DatabaseSession,
    actor: CatalogueReader,
    offset: PageOffset = 0,
    limit: PageLimit = 25,
) -> DataQualityAssessmentPage:
    return service.list_assessment_history(db, asset_id, offset=offset, limit=limit)


@asset_router.get(
    "/assets/{asset_id}/data-quality",
    response_model=DataQualityAssetSummary | PublicDataQualityAssetSummary,
)
def read_asset_quality_alias(
    asset_id: int,
    db: DatabaseSession,
    actor: CatalogueReader,
    offset: PageOffset = 0,
    limit: PageLimit = 100,
) -> DataQualityAssetSummary | PublicDataQualityAssetSummary:
    details = service.read_asset_summary(db, asset_id, offset=offset, limit=limit)
    return (
        PublicDataQualityAssetSummary.model_validate(details)
        if actor is None
        else details
    )


@read_router.get(
    "/products/{product_id}/assessment",
    response_model=DataQualityProductAssessment,
)
def read_product_quality(
    product_id: int, db: DatabaseSession, actor: CatalogueReader
) -> DataQualityProductAssessment:
    # Quality does not publish an otherwise unpublished Data Product.
    if actor is None:
        PublicVisibility().require(db, "data_product", product_id)
    return service.read_product_assessment(db, product_id)


@read_router.get("/domains/overview", response_model=DataQualityDomainOverviewPage)
def read_domain_quality_overview(
    db: DatabaseSession,
    actor: CatalogueReader,
    search: Annotated[str, Query(max_length=255)] = "",
    rag_status: DataQualityRagStatus | None = None,
    sort_by: Literal["name", "score"] = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: PageOffset = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
    root_only: bool = False,
) -> DataQualityDomainOverviewPage:
    return service.read_domain_quality_overview(
        db,
        search=search,
        rag_status=rag_status,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
        public=actor is None,
        root_only=root_only,
    )


@read_router.get("/overview", response_model=DataQualityOverviewPage)
def read_quality_overview(
    db: DatabaseSession,
    actor: CatalogueReader,
    asset_type_id: Annotated[int | None, Query(gt=0)] = None,
    source_system_id: Annotated[int | None, Query(gt=0)] = None,
    source_types: Annotated[list[str] | None, Query()] = None,
    data_domain_id: Annotated[int | None, Query(gt=0)] = None,
    data_domain_ids: Annotated[list[PositiveInt] | None, Query()] = None,
    include_unassigned_domains: Annotated[
        bool,
        Query(
            description="Include Assets with no effective Data Domain; combine with data_domain_ids using OR, or select unassigned Assets alone when no IDs are supplied."
        ),
    ] = False,
    statuses: Annotated[list[AssetStatus] | None, Query()] = None,
    rag_status: DataQualityRagStatus | None = None,
    minimum_score: Annotated[Decimal | None, Query(ge=0, le=100)] = None,
    maximum_score: Annotated[Decimal | None, Query(ge=0, le=100)] = None,
    search: Annotated[str, Query(max_length=255)] = "",
    search_check_names: bool = True,
    monitored_only: bool = False,
    sort_by: Literal[
        "name", "score", "coverage", "last_execution_at", "rag_status", "active_checks"
    ] = "name",
    sort_direction: Literal["asc", "desc"] = "asc",
    offset: PageOffset = 0,
    limit: PageLimit = 25,
) -> DataQualityOverviewPage:
    if (
        minimum_score is not None
        and maximum_score is not None
        and minimum_score > maximum_score
    ):
        raise HTTPException(422, "Minimum score must not exceed maximum score")
    result = service.list_overview(
        db,
        asset_type_id=asset_type_id,
        source_system_id=source_system_id,
        source_types=source_types,
        data_domain_id=data_domain_id,
        data_domain_ids=data_domain_ids,
        include_unassigned_domains=include_unassigned_domains,
        statuses=statuses,
        rag_status=rag_status,
        minimum_score=minimum_score,
        maximum_score=maximum_score,
        search=search,
        search_check_names=search_check_names,
        monitored_only=monitored_only,
        sort_by=sort_by,
        sort_direction=sort_direction,
        offset=offset,
        limit=limit,
    )
    if actor is None:
        # Quality scores are public, not the embedded Asset's connector metadata.
        catalogue = PublicCatalogue(db)
        for item in result.items:
            item.asset_record = catalogue.asset(item.asset_record)
    return result


@read_router.get("/trend", response_model=DataQualityTrend)
def read_quality_trend(
    db: DatabaseSession,
    actor: CatalogueReader,
    asset_id: Annotated[int | None, Query(gt=0)] = None,
    include_descendants: bool = False,
    days: Annotated[int, Query(ge=1, le=90)] = 30,
    asset_type_id: Annotated[int | None, Query(gt=0)] = None,
    source_system_id: Annotated[int | None, Query(gt=0)] = None,
    data_domain_id: Annotated[int | None, Query(gt=0)] = None,
    data_domain_ids: Annotated[list[PositiveInt] | None, Query()] = None,
    statuses: Annotated[list[AssetStatus] | None, Query()] = None,
    search: Annotated[str, Query(max_length=255)] = "",
) -> DataQualityTrend:
    return service.read_quality_trend(
        db,
        asset_id=asset_id,
        include_descendants=include_descendants,
        days=days,
        asset_type_id=asset_type_id,
        source_system_id=source_system_id,
        data_domain_id=data_domain_id,
        data_domain_ids=data_domain_ids,
        statuses=statuses,
        search=search,
    )


@read_router.get("/summary", response_model=DataQualityOverviewSummary)
def read_quality_summary(
    db: DatabaseSession, actor: CatalogueReader
) -> DataQualityOverviewSummary:
    return service.read_overview_summary(db)


router.include_router(read_router)
