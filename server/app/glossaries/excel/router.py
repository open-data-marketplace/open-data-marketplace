"""Authenticated Excel downloads, temporary previews and atomic commit operations."""

import re
from io import BytesIO

from fastapi import APIRouter, File, HTTPException, Query, Response, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import JsonValue

from app.business_terms.service import parse_if_match
from app.core.dependencies import CurrentUser, DatabaseSession, IfMatch
from app.core.http_errors import RequestValidationResponse
from app.core.request_body import AuthenticatedUploadRoute
from app.glossaries.excel import service
from app.glossaries.excel.schemas import (
    CommitResult,
    ExcelErrorResponse,
    ExcelImportOptions,
    ImportView,
    RowPatch,
)
from app.glossaries.excel.settings import excel_settings
from app.glossaries.excel.workbook import MIME


class BoundedExcelRoute(AuthenticatedUploadRoute):
    upload_paths = ("/excel-imports",)
    upload_limit_message = {
        "code": "file_too_large",
        "message": "Multipart upload exceeds the configured workbook limit.",
    }

    @property
    def max_upload_bytes(self) -> int:
        # Keep the HTTP envelope aligned with the configured glossary workbook limit.
        return excel_settings().max_upload_bytes + 65536


router = APIRouter(
    route_class=BoundedExcelRoute,
    responses={
        code: {"model": ExcelErrorResponse}
        for code in (400, 401, 403, 404, 409, 410, 412, 413, 428)
    },
)
router.responses[422] = {"model": ExcelErrorResponse | RequestValidationResponse}
DOWNLOAD_RESPONSE: dict[int | str, dict[str, JsonValue]] = {
    200: {"content": {MIME: {"schema": {"type": "string", "format": "binary"}}}}
}


def download(content: bytes, filename: str) -> StreamingResponse:
    # ASCII filenames and private/no-store prevent header injection and shared-cache disclosure of glossary content.
    return StreamingResponse(
        BytesIO(content),
        media_type=MIME,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get(
    "/glossaries/{glossary_id}/excel-import-options", response_model=ExcelImportOptions
)
def import_options(glossary_id: int, db: DatabaseSession, actor: CurrentUser):
    # Managers can inspect the same validated bounds enforced by workbook staging.
    service.access(db, glossary_id, actor)
    settings = excel_settings()
    return ExcelImportOptions(
        max_upload_bytes=settings.max_upload_bytes,
        max_rows=settings.max_rows,
        session_hours=settings.session_hours,
    )


@router.get(
    "/glossaries/{glossary_id}/export/excel",
    response_class=StreamingResponse,
    responses=DOWNLOAD_RESPONSE,
)
def export_excel(
    glossary_id: int, db: DatabaseSession, actor: CurrentUser
) -> StreamingResponse:
    # Export every authorized term within configured bounds, independent of UI pagination.
    glossary, content = service.export(db, glossary_id, actor)
    slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", glossary.name).strip("-")[:60] or "terms"
    return download(content, f"glossary-{glossary.id}-{slug}.xlsx")


@router.get(
    "/glossaries/{glossary_id}/import-template/excel",
    response_class=StreamingResponse,
    responses=DOWNLOAD_RESPONSE,
)
def template_excel(
    glossary_id: int, db: DatabaseSession, actor: CurrentUser
) -> StreamingResponse:
    # The empty template shares the exact protected workbook contract used by exports.
    glossary, content = service.export(db, glossary_id, actor, template=True)
    return download(content, f"glossary-{glossary.id}-template.xlsx")


@router.post(
    "/glossaries/{glossary_id}/excel-imports",
    response_model=ImportView,
    status_code=201,
)
def upload_excel(
    glossary_id: int,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    file: UploadFile = File(),
):
    # Authorization precedes workbook parsing; bounded reading is repeated at the service boundary for non-HTTP callers.
    try:
        service.access(db, glossary_id, actor)
        if file.content_type not in {
            MIME,
            "application/octet-stream",
            "application/zip",
        }:
            raise HTTPException(
                422, {"code": "file_type", "message": "Select an .xlsx workbook."}
            )
        item = service.stage(
            db,
            glossary_id,
            actor,
            file.filename or "",
            file.file.read(excel_settings().max_upload_bytes + 1),
        )
        response.headers["ETag"] = f'"{item.row_version}"'
        response.headers["Cache-Control"] = "private, no-store"
        return service.view(db, item)
    finally:
        file.file.close()


@router.get(
    "/glossaries/{glossary_id}/excel-imports/{import_id}", response_model=ImportView
)
def get_import(
    glossary_id: int,
    import_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
):
    # Review pages reveal staged personal metadata only to the still-authorized original uploader.
    _, item = service.access(db, glossary_id, actor, import_id)
    assert item is not None
    response.headers["ETag"] = f'"{item.row_version}"'
    response.headers["Cache-Control"] = "private, no-store"
    return service.view(db, item, offset=offset, limit=limit)


@router.patch(
    "/glossaries/{glossary_id}/excel-imports/{import_id}/rows/{row_id}",
    response_model=ImportView,
)
def patch_import_row(
    glossary_id: int,
    import_id: str,
    row_id: int,
    data: RowPatch,
    db: DatabaseSession,
    actor: CurrentUser,
    response: Response,
    if_match: IfMatch = None,
):
    # Protected identity fields are absent from the remediation schema and rejected as unexpected input.
    item = service.remediate(
        db, glossary_id, import_id, row_id, data, actor, parse_if_match(if_match)
    )
    response.headers["ETag"] = f'"{item.row_version}"'
    return service.view(db, item)


@router.get(
    "/glossaries/{glossary_id}/excel-imports/{import_id}/errors/excel",
    response_class=StreamingResponse,
    responses=DOWNLOAD_RESPONSE,
)
def import_error_report(
    glossary_id: int, import_id: str, db: DatabaseSession, actor: CurrentUser
):
    # A regenerated workbook contains original rows and text-only diagnostics, never the uploaded ZIP package.
    _, item = service.access(db, glossary_id, actor, import_id)
    assert item is not None
    return download(
        service.error_report(db, item),
        f"glossary-{glossary_id}-import-{import_id}-errors.xlsx",
    )


@router.post(
    "/glossaries/{glossary_id}/excel-imports/{import_id}/commit",
    response_model=CommitResult,
)
def commit_import(
    glossary_id: int,
    import_id: str,
    db: DatabaseSession,
    actor: CurrentUser,
    if_match: IfMatch = None,
):
    # Session locking and the stored receipt make successful retries idempotent across server workers.
    return service.commit(db, glossary_id, import_id, actor, parse_if_match(if_match))
