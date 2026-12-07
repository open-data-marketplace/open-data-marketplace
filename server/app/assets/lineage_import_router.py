"""HTTP entry points for custom lineage planning, publishing and explicit scope setup."""

import json

from fastapi import APIRouter, HTTPException, Response

from app.application_domains.model import ApplicationDomain
from app.assets import service as asset_service
from app.assets.lineage_access import (
    LineageSourceScope,
    writable_source_ids,
)
from app.assets.lineage_http import LineageRoute
from app.assets.lineage_import_schemas import (
    LineageDocument,
    LineageImportRequest,
    LineageLimits,
    LineageRequestValidationResponse,
    LineageScopeWrite,
    LineageValidation,
    ManualLineageRequest,
)
from app.assets.lineage_import_service import (
    import_lineage,
    manual_lineage,
    validate_import,
)
from app.assets.model import Asset
from app.assets.schemas import AssetPageResponse
from app.audit.service import set_audit_actor
from app.authorization import policy
from app.core.config import lineage_import_max_bytes, lineage_import_settings
from app.core.dependencies import CurrentUser, DatabaseSession
from app.core.http_errors import HttpErrorResponse
from app.source_systems.model import SourceSystem

router = APIRouter(
    tags=["Custom lineage"],
    route_class=LineageRoute,
    responses={
        422: {"model": LineageRequestValidationResponse},
        413: {"model": HttpErrorResponse},
    },
)
TEMPLATE = {
    "version": "1.0",
    "metadata": {
        "name": "Claims Analytics Lineage",
        "description": "Policy data flowing into claims analytics",
        "source": "manual",
        "externalReference": "CLAIMS-001",
    },
    "assets": [
        {"uri": "mysql://policy-db/insurance/policies", "type": "table"},
        {"uri": "mysql://analytics-db/staging/claims", "type": "table"},
        {"uri": "mysql://analytics-db/mart/claims", "type": "table"},
    ],
    "relations": [
        {
            "from": "mysql://policy-db/insurance/policies",
            "to": "mysql://analytics-db/staging/claims",
            "type": "data_flow",
            "transformation": {
                "type": "sql",
                "description": "Extract and normalize policy data",
            },
        },
        {
            "from": "mysql://analytics-db/staging/claims",
            "to": "mysql://analytics-db/mart/claims",
            "type": "data_flow",
            "transformation": {
                "type": "sql",
                "description": "Aggregate claims information",
            },
        },
    ],
}


@router.get("/lineage/import/template", response_model=LineageDocument)
def template(current_user: CurrentUser) -> Response:
    # Download a Marketplace-specific example without consulting external systems.
    return Response(
        json.dumps(TEMPLATE, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="marketplace-lineage.json"'
        },
    )


@router.get("/lineage/import/limits", response_model=LineageLimits)
def limits(current_user: CurrentUser) -> LineageLimits:
    # Show the server's actual bounds before users choose their file.
    return LineageLimits(
        max_bytes=lineage_import_max_bytes(),
        **lineage_import_settings().model_dump(),
    )


@router.get("/assets/{asset_id}/lineage/write-access", response_model=bool)
def write_access(asset_id: int, db: DatabaseSession, current_user: CurrentUser) -> bool:
    # Entry-point permission does not replace the per-endpoint checks during import.
    asset = db.get(Asset, asset_id)
    if asset is None:
        raise HTTPException(404, "Asset not found")
    allowed = writable_source_ids(db, current_user)
    return allowed is None or asset.source_system_id in allowed


@router.post("/lineage/import/validate", response_model=LineageValidation)
def validate(
    data: LineageImportRequest, db: DatabaseSession, current_user: CurrentUser
) -> LineageValidation:
    # Planning is read-only, including when explicit asset mappings are supplied.
    return validate_import(data, db, current_user)


@router.post("/lineage/import", response_model=LineageValidation)
def publish(
    data: LineageImportRequest, db: DatabaseSession, current_user: CurrentUser
) -> LineageValidation:
    # Re-run every check in the publishing transaction; browser reports are untrusted.
    return import_lineage(data, db, current_user)


@router.put("/lineage/source-scopes/{source_id}", response_model=LineageScopeWrite)
def assign_source(
    source_id: int,
    data: LineageScopeWrite,
    db: DatabaseSession,
    current_user: CurrentUser,
) -> LineageScopeWrite:
    # Only administrators can change which Application Domain controls a source.
    policy.require_admin(current_user)
    # Attribute canonical source reassignment and its compatibility record in the same transaction.
    set_audit_actor(db, current_user)
    source = db.get(SourceSystem, source_id)
    if source is None or (
        data.application_domain_id is not None
        and db.get(ApplicationDomain, data.application_domain_id) is None
    ):
        raise HTTPException(
            422, "Select an existing source system and application domain"
        )
    scope = db.get(LineageSourceScope, source_id)
    if scope is None:
        scope = LineageSourceScope(source_system_id=source_id)
        db.add(scope)
    # Keep the compatibility endpoint aligned with the canonical source association.
    source.application_domain_id = data.application_domain_id
    scope.application_domain_id = data.application_domain_id
    db.commit()
    return data


@router.post("/lineage/manual/validate", response_model=LineageValidation)
def validate_manual(
    data: ManualLineageRequest, db: DatabaseSession, current_user: CurrentUser
) -> LineageValidation:
    # Manual and uploaded graphs share matching, permission, constraint and conflict rules.
    return manual_lineage(data, db, current_user)


@router.post("/lineage/manual", response_model=LineageValidation)
def publish_manual(
    data: ManualLineageRequest, db: DatabaseSession, current_user: CurrentUser
) -> LineageValidation:
    # Publishing takes the same transaction path as JSON imports.
    return manual_lineage(data, db, current_user, publish=True)


@router.get("/lineage/assets", response_model=AssetPageResponse)
def selectable_assets(
    db: DatabaseSession, current_user: CurrentUser, search: str = ""
) -> AssetPageResponse:
    # Filter before serialization so resolution pickers never reveal out-of-scope candidates.
    allowed = writable_source_ids(db, current_user)
    if allowed == set():
        return AssetPageResponse(items=[], total=0)
    return asset_service.list_assets(
        db,
        asset_type_ids=None,
        statuses=["active", "deprecated"],
        source_system_ids=list(allowed) if allowed is not None else None,
        origins=None,
        search=search[:255],
        offset=0,
        limit=100,
    )
