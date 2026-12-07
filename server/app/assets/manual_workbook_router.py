"""Manual Source system workbook download and two-step import."""

from fastapi import APIRouter, File, Form, Response, UploadFile

from app.assets import manual_workbook as service
from app.assets.definition_router import DefinitionUploadRoute, workbook_bytes
from app.assets.definition_service import MIME
from app.assets.manual_workbook_schemas import (
    ManualWorkbookPreview,
    ManualWorkbookResult,
)
from app.core.dependencies import CurrentUser, DatabaseSession

router = APIRouter(
    prefix="/manual-sources/{source_code}/assets/workbook",
    tags=["Manual Asset maintenance"],
    route_class=DefinitionUploadRoute,
)


@router.get("/template")
def download_template(
    source_code: str, db: DatabaseSession, actor: CurrentUser
) -> Response:
    # Manual source codes are canonical identifiers, safe to use in the attachment name.
    return Response(
        service.template(db, source_code, actor),
        media_type=MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{source_code}-assets.xlsx"',
            "Cache-Control": "private, no-store",
        },
    )


@router.post("/preview", response_model=ManualWorkbookPreview)
def preview(
    source_code: str, db: DatabaseSession, actor: CurrentUser, file: UploadFile = File()
):
    # A preview checks all rows and never changes the catalogue.
    return service.preview_workbook(db, source_code, actor, workbook_bytes(file))


@router.post("/import", response_model=ManualWorkbookResult)
def confirm(
    source_code: str,
    db: DatabaseSession,
    actor: CurrentUser,
    file: UploadFile = File(),
    token: str = Form(max_length=100),
):
    # Confirm only the exact reviewed attachment under current permissions.
    return service.import_workbook(db, source_code, actor, workbook_bytes(file), token)
