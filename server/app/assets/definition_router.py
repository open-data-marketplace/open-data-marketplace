"""Authenticated downloads and bounded workbook review/confirmation endpoints."""

from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile

from app.assets import definition_service as service
from app.assets.definition_schemas import AssetDefinitionPreview, AssetDefinitionResult
from app.core.dependencies import CurrentUser, DatabaseSession
from app.core.request_body import AuthenticatedUploadRoute


class DefinitionUploadRoute(AuthenticatedUploadRoute):
    max_upload_bytes = service.MAX_BYTES + 65536
    upload_limit_message = "Choose a workbook no larger than 5 MB."


router = APIRouter(route_class=DefinitionUploadRoute)


def workbook_bytes(file: UploadFile) -> bytes:
    # File extension and byte limits apply equally to preview and confirmation.
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(422, "Choose an .xlsx workbook.")
    content = file.file.read(service.MAX_BYTES + 1)
    if len(content) > service.MAX_BYTES:
        raise HTTPException(413, "Choose a workbook no larger than 5 MB.")
    return content


@router.get("/assets/{asset_id}/definitions/excel")
def export_definitions(
    asset_id: int, db: DatabaseSession, actor: CurrentUser
) -> Response:
    # Authenticated catalogue readers can download the complete selected hierarchy.
    return Response(
        service.export_definitions(db, asset_id),
        media_type=service.MIME,
        headers={
            "Content-Disposition": f'attachment; filename="asset-{asset_id}-definitions.xlsx"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post(
    "/assets/{asset_id}/definitions/preview", response_model=AssetDefinitionPreview
)
def preview_definitions(
    asset_id: int, db: DatabaseSession, actor: CurrentUser, file: UploadFile = File()
) -> AssetDefinitionPreview:
    # No description is saved while the steward corrects errors or reviews proposed wording.
    return service.preview_definitions(db, asset_id, actor, workbook_bytes(file))


@router.post(
    "/assets/{asset_id}/definitions/import", response_model=AssetDefinitionResult
)
def import_definitions(
    asset_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    file: UploadFile = File(),
    token: str = Form(max_length=100),
) -> AssetDefinitionResult:
    # Confirmation rechecks the exact attachment, permissions and reviewed versions under locks.
    return service.import_definitions(db, asset_id, actor, workbook_bytes(file), token)
