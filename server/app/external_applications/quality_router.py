"""Explicit application bearer endpoints for domain-owned quality evidence."""

from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.core.dependencies import DatabaseSession
from app.data_quality.schemas import DataQualityResultPage, DataQualityResultRead
from app.external_applications import quality_evidence_service as evidence
from app.external_applications import quality_service as service
from app.external_applications.authentication import CurrentApplicationPrincipal
from app.external_applications.quality_evidence_schemas import (
    ApplicationCheckCreate,
    ApplicationCheckPage,
    ApplicationCheckRead,
    ApplicationResultPublish,
)
from app.external_applications.quality_schemas import (
    QualityMappingPage,
    QualityScanJob,
    QualityScanSubmit,
)
from app.external_applications.scan_router import budget

router = APIRouter(
    prefix="/application/data-quality", tags=["Application data quality"]
)


@router.get("/mappings", response_model=QualityMappingPage)
def mappings(
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> QualityMappingPage:
    budget(actor, response)
    return service.list_mappings(db, actor, offset, limit)


@router.post("/scan-jobs", response_model=QualityScanJob, status_code=202)
def submit(
    data: QualityScanSubmit,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> QualityScanJob:
    budget(actor, response, submit=True)
    job = service.submit(db, actor, data)
    response.headers["Location"] = job.status_url
    return job


@router.get("/scan-jobs/{run_id}", response_model=QualityScanJob)
def read(
    run_id: int,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> QualityScanJob:
    budget(actor, response)
    return service.read_job(db, actor, run_id)


@router.get("/checks", response_model=ApplicationCheckPage)
def checks(
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    asset_id: Annotated[int | None, Query(gt=0)] = None,
    search: Annotated[str, Query(max_length=255)] = "",
) -> ApplicationCheckPage:
    budget(actor, response)
    return evidence.list_checks(
        db, actor, offset=offset, limit=limit, asset_id=asset_id, search=search
    )


@router.get("/checks/{check_id}", response_model=ApplicationCheckRead)
def check_detail(
    check_id: int,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationCheckRead:
    budget(actor, response)
    return evidence.check_detail(db, actor, check_id)


@router.post(
    "/checks",
    response_model=ApplicationCheckRead,
    status_code=201,
    responses={
        200: {
            "model": ApplicationCheckRead,
            "description": "Existing identical Check registration",
        }
    },
)
def create_check(
    data: ApplicationCheckCreate,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> ApplicationCheckRead:
    budget(actor, response, submit=True)
    check, created = evidence.create_check(db, actor, data)
    response.status_code = 201 if created else 200
    response.headers["Location"] = f"/application/data-quality/checks/{check.id}"
    return check


@router.get("/checks/{check_id}/results", response_model=DataQualityResultPage)
def results(
    check_id: int,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> DataQualityResultPage:
    budget(actor, response)
    return evidence.results(db, actor, check_id, offset, limit)


@router.post(
    "/checks/{check_id}/results",
    response_model=DataQualityResultRead,
    status_code=201,
    responses={
        200: {
            "model": DataQualityResultRead,
            "description": "Existing identical Result observation",
        }
    },
)
def publish_result(
    check_id: int,
    data: ApplicationResultPublish,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> DataQualityResultRead:
    budget(actor, response, submit=True)
    result, created = evidence.publish(db, actor, check_id, data)
    response.status_code = 201 if created else 200
    return result
