from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
)
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from app.core.dependencies import DatabaseSession, get_current_user
from app.core.http_errors import HttpErrorResponse, RequestValidationResponse
from app.core.request_body import AuthenticatedUploadRoute
from app.glossaries.service import get_glossary_or_404, require_glossary_access
from app.taxonomy.schemas import (
    TaxonomyImportIssue,
    TaxonomyImportOptions,
    TaxonomyImportResult,
    TaxonomyImportValidationResponse,
)
from app.taxonomy.service import TaxonomyImportService, sanitize_filename
from app.taxonomy.validator import MAX_TAXONOMY_FILE_SIZE
from app.users.model import User


class TaxonomyUploadRoute(AuthenticatedUploadRoute):
    upload_limit_message = "Taxonomy upload exceeds its byte limit"

    @property
    def max_upload_bytes(self) -> int:
        # Apply the same file limit at HTTP admission and during Turtle validation.
        return MAX_TAXONOMY_FILE_SIZE + 65536


router = APIRouter(
    route_class=TaxonomyUploadRoute, responses={413: {"model": HttpErrorResponse}}
)

taxonomy_imports = TaxonomyImportService()


def parse_options(value: str) -> TaxonomyImportOptions:
    try:
        return TaxonomyImportOptions.model_validate_json(value)
    except ValidationError:
        raise HTTPException(
            status_code=422, detail="Invalid taxonomy resolution options."
        ) from None


@router.post(
    "/glossaries/{glossary_id}/taxonomy-import/validate",
    response_model=TaxonomyImportValidationResponse,
    responses={422: {"model": RequestValidationResponse | HttpErrorResponse}},
)
def validate_glossary_taxonomy(
    glossary_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    file: Annotated[UploadFile | None, File()] = None,
    options: Annotated[str, Form()] = "{}",
) -> TaxonomyImportValidationResponse:
    # Keep glossary access, bounded upload reading and parsing in FastAPI's worker pool.
    glossary = get_glossary_or_404(glossary_id, db, current_user)
    require_glossary_access(db, glossary, current_user)
    if file is None:
        return TaxonomyImportValidationResponse(
            success=False,
            glossary_id=glossary.id,
            filename="",
            summary="Select a Turtle file to validate.",
            error_code="file_required",
            errors=[
                TaxonomyImportIssue(
                    message="A taxonomy file is required.",
                    resolution="Select a Turtle .ttl file and validate it.",
                )
            ],
        )
    filename = sanitize_filename(file.filename)
    content = file.file.read(MAX_TAXONOMY_FILE_SIZE + 1)
    return taxonomy_imports.validate(
        db, glossary, current_user, filename, content, parse_options(options)
    )


@router.post(
    "/glossaries/{glossary_id}/taxonomy-import",
    response_model=TaxonomyImportResult,
    responses={
        409: {"model": TaxonomyImportResult},
        422: {"model": TaxonomyImportResult | RequestValidationResponse},
    },
)
def import_glossary_taxonomy(
    glossary_id: int,
    db: DatabaseSession,
    current_user: Annotated[User, Depends(get_current_user)],
    file: Annotated[UploadFile | None, File()] = None,
    options: Annotated[str, Form()] = "{}",
    preview_token: Annotated[str | None, Form()] = None,
) -> TaxonomyImportResult | JSONResponse:
    # Complete the synchronous import and any rollback together in the worker pool.
    glossary = get_glossary_or_404(glossary_id, db, current_user)
    require_glossary_access(db, glossary, current_user)
    if file is None:
        result = TaxonomyImportResult(
            success=False,
            glossary_id=glossary.id,
            summary="Select a Turtle file to import.",
            error_code="file_required",
            errors=[
                TaxonomyImportIssue(
                    message="A taxonomy file is required.",
                    resolution="Select a Turtle .ttl file, resolve its preview, and then import it.",
                )
            ],
        )
        return JSONResponse(status_code=422, content=result.model_dump(mode="json"))

    filename = sanitize_filename(file.filename)
    content = file.file.read(MAX_TAXONOMY_FILE_SIZE + 1)
    try:
        result = taxonomy_imports.import_taxonomy(
            db,
            glossary,
            current_user,
            filename,
            content,
            parse_options(options),
            preview_token,
        )
    except HTTPException as error:
        db.rollback()
        detail = (
            error.detail
            if isinstance(error.detail, str)
            else "The import could not be completed."
        )
        failed = TaxonomyImportResult(
            success=False,
            glossary_id=glossary.id,
            summary="Import failed. The transaction was rolled back.",
            error_code="import_failed",
            errors=[
                TaxonomyImportIssue(
                    message=detail,
                    subject=filename,
                    object=filename,
                    resolution="Resolve the reported policy or options conflict and preview the file again; no changes were committed.",
                )
            ],
        )
        return JSONResponse(
            status_code=error.status_code, content=failed.model_dump(mode="json")
        )
    if not result.success:
        return JSONResponse(
            status_code=409 if result.error_code == "import_conflict" else 422,
            content=result.model_dump(mode="json"),
        )
    return result
