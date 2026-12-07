"""Public branding bootstrap and administrator-only configuration and upload routes."""

from collections.abc import AsyncGenerator, Iterator
from tempfile import SpooledTemporaryFile

from azure.core.exceptions import ResourceNotFoundError
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser
from starlette.requests import ClientDisconnect

from app.branding import service, storage
from app.branding.model import BrandingAsset, BrandingProfile
from app.branding.schemas import (
    AssetKind,
    BrandingAdmin,
    BrandingPublic,
    BrandingUpdate,
    BrandingUpload,
    BrandingValues,
)
from app.core.dependencies import CurrentUser, DatabaseSession
from app.external_agents.service import require_admin

router = APIRouter(tags=["Branding"])
# Allow multipart framing without changing the exact image size limit.
MAX_UPLOAD_BODY_BYTES = service.MAX_BYTES + 64 * 1024


class BrandingMultipartParser(MultiPartParser):
    # The only accepted part is one image. Enforce its byte limit before any excess data is written.
    file_bytes = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        self.file_bytes += end - start
        if self.file_bytes > service.MAX_BYTES:
            raise HTTPException(413, "Choose an image smaller than 8 MiB")
        super().on_part_data(data, start, end)


async def _bounded_upload_stream(request: Request) -> AsyncGenerator[bytes, None]:
    # Refuse both oversized declarations and oversized streams before handing excess bytes to the parser.
    declared_length = request.headers.get("content-length")
    if declared_length is not None:
        try:
            length = int(declared_length)
        except ValueError:
            raise HTTPException(400, "Invalid upload length") from None
        if length < 0:
            raise HTTPException(400, "Invalid upload length")
        if length > MAX_UPLOAD_BODY_BYTES:
            raise HTTPException(413, "Branding upload exceeds the request size limit")
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > MAX_UPLOAD_BODY_BYTES:
            raise HTTPException(413, "Branding upload exceeds the request size limit")
        yield chunk


@router.get("/branding/public", response_model=BrandingPublic)
def read_public(db: DatabaseSession, response: Response):
    # Identity is available before authentication, including on private installations.
    response.headers["Cache-Control"] = "no-store"
    return service.public_profile(db)


@router.get("/admin/branding", response_model=BrandingAdmin)
def read_admin(db: DatabaseSession, actor: CurrentUser, response: Response):
    require_admin(actor)
    response.headers["Cache-Control"] = "no-store"
    profile = db.get(BrandingProfile, 1)
    return BrandingAdmin(
        current=service.public_profile(db),
        defaults=BrandingValues(),
        updated_at=profile.updated_at if profile else None,
        updated_by=profile.updated_by if profile else None,
    )


@router.put("/admin/branding", response_model=BrandingPublic)
def save(data: BrandingUpdate, db: DatabaseSession, actor: CurrentUser):
    # Revision and asset checks are coordinated by the branding service transaction.
    return service.update_profile(db, actor, data)


@router.post(
    "/admin/branding/assets/{kind}",
    response_model=BrandingUpload,
    status_code=201,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def upload(
    kind: AssetKind, request: Request, db: DatabaseSession, actor: CurrentUser
) -> BrandingUpload:
    # A Request parameter leaves the body unread until the session and administrator checks pass.
    require_admin(actor)
    media_type = request.headers.get("content-type", "").partition(";")[0]
    if media_type.strip().lower() != "multipart/form-data":
        raise HTTPException(422, "Choose one image file")

    # The parser closes partial files on malformed or interrupted input, including a size refusal.
    try:
        form = await BrandingMultipartParser(
            request.headers, _bounded_upload_stream(request), max_files=1, max_fields=0
        ).parse()
    except (MultiPartException, ClientDisconnect):
        raise HTTPException(400, "Invalid branding upload") from None
    try:
        file = form.get("file")
        if not isinstance(file, UploadFile):
            raise HTTPException(422, "Choose one image file")
        # Image decoding and persistence stay off the event loop.
        content = await file.read(service.MAX_BYTES + 1)
        identifier = await run_in_threadpool(service.upload, db, actor, kind, content)
        return BrandingUpload(id=identifier, kind=kind)
    finally:
        await form.close()


@router.delete("/admin/branding/assets/{identifier}", status_code=204)
def discard(identifier: str, db: DatabaseSession, actor: CurrentUser):
    # Deleting a draft cannot mutate the saved installation identity.
    service.discard_asset(db, actor, identifier)


@router.get("/branding/assets/{identifier}")
def public_asset(identifier: str, db: DatabaseSession):
    # Only previously activated images are public; registry lookup prevents arbitrary file reads.
    asset = db.get(BrandingAsset, identifier)
    if asset is None or asset.activated_at is None:
        raise HTTPException(404, "Branding asset not found")
    return _asset_response(
        asset,
        headers={
            "Cache-Control": "public, max-age=31536000, immutable",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )


@router.get("/admin/branding/assets/{identifier}/preview")
def preview(identifier: str, db: DatabaseSession, actor: CurrentUser):
    require_admin(actor)
    # Administrator previews can see staged assets without making them public.
    asset = db.get(BrandingAsset, identifier)
    if asset is None:
        raise HTTPException(404, "Branding asset not found")
    return _asset_response(
        asset,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


def _asset_response(asset: BrandingAsset, headers: dict[str, str]) -> Response:
    # Serve private Blob content through the same registry-gated URLs used by local storage.
    with storage.asset_container() as container:
        if container is None:
            path = storage.asset_path(asset.id, asset.kind)
            if not path.is_file():
                raise HTTPException(404, "Branding asset not found")
            return FileResponse(path, media_type="image/png", headers=headers)

        # Buffer before sending headers so storage errors can still return 404 or 503.
        spool = SpooledTemporaryFile(max_size=1024 * 1024, mode="w+b")
        try:
            download = container.download_blob(
                storage.asset_key(asset.id, asset.kind), timeout=30
            )
            for chunk in download.chunks():
                spool.write(chunk)
            headers["Content-Length"] = str(spool.tell())
            spool.seek(0)
        except ResourceNotFoundError:
            spool.close()
            raise HTTPException(404, "Branding asset not found") from None
        except BaseException:
            spool.close()
            raise

    def chunks() -> Iterator[bytes]:
        # Keep large hero images off the response heap once the spool rolls to disk.
        yield from iter(lambda: spool.read(64 * 1024), b"")

    return StreamingResponse(
        chunks(),
        media_type="image/png",
        headers=headers,
        background=BackgroundTask(spool.close),
    )
