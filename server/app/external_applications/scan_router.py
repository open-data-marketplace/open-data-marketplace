"""Application-only catalog scan adapters never expose source administration routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Response

from app.authorization.principal import ApplicationPrincipal
from app.core.dependencies import DatabaseSession
from app.core.rate_limiting import request_throttle
from app.external_applications import scan_service as service
from app.external_applications.authentication import CurrentApplicationPrincipal
from app.external_applications.scan_schemas import (
    CatalogScanJob,
    CatalogScanSubmit,
    ScanScopePage,
)

router = APIRouter(prefix="/application", tags=["Application catalog scanning"])


def budget(
    actor: ApplicationPrincipal, response: Response, *, submit: bool = False
) -> None:
    # Registration budgets span token rotation and multiple credentials; limits are process-local.
    response.headers["Cache-Control"] = "no-store"
    response.headers["Retry-After"] = "5"
    limiter = request_throttle()
    maximum = (
        limiter.settings.expensive_requests_per_minute
        if submit
        else limiter.settings.requests_per_minute
    )
    retry = limiter.admit(
        [
            (
                f"catalog_scan:{'submit' if submit else 'read'}:application:{actor.application_id}",
                maximum,
            )
        ]
    )
    if retry:
        raise HTTPException(
            429,
            "Too many requests. Please retry later.",
            headers={"Retry-After": str(retry), "Cache-Control": "no-store"},
        )


@router.get("/scan-scope", response_model=ScanScopePage)
def scan_scope(
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ScanScopePage:
    # Listing reads only retained observations and cannot start provider requests or source jobs.
    budget(actor, response)
    return service.list_scope(db, actor, offset, limit)


@router.post(
    "/catalog-scan-jobs",
    response_model=CatalogScanJob,
    status_code=202,
    responses={
        200: {"model": CatalogScanJob, "description": "Existing terminal request"}
    },
)
def submit_scan(
    data: CatalogScanSubmit,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
    idempotency_key: Annotated[
        str, Header(alias="Idempotency-Key", min_length=1, max_length=128)
    ],
) -> CatalogScanJob:
    # A successful response follows the atomic queue/receipt commit, including retries after lost responses.
    budget(actor, response, submit=True)
    job, active = service.submit(db, actor, data, idempotency_key)
    response.status_code = 202 if active else 200
    response.headers["Location"] = job.status_url
    return job


@router.get("/catalog-scan-jobs/{job_id}", response_model=CatalogScanJob)
def read_scan(
    job_id: UUID,
    db: DatabaseSession,
    actor: CurrentApplicationPrincipal,
    response: Response,
) -> CatalogScanJob:
    # UUIDs select an owned request; each poll repeats current authorization.
    budget(actor, response)
    return service.read_job(db, actor, str(job_id))
